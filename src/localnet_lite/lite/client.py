"""LiteSubstrate: the SDK's `Substrate` protocol, backed by the lnl-state server.

    import bittensor as bt
    client = bt.Client(LITE_NETWORK, substrate=LiteSubstrate("127.0.0.1", port))

Covers every method the reference workload calls, as recorded against the official
localnet (docs/LITE_CHAIN_SPEC.md §4). The 18 from the original trace, plus decode_scale,
which the real chain's trace showed. Anything else raises NotImplementedError naming the
method. Decisions that keep Lite's call sequence identical to the real chain's:

- `compose` returns bytes-only calls (like the RPC backend's CallBytes), so the SDK asks
  `decode_scale("Call", ...)` exactly as it does against a node;
- `sign_extrinsic` signs with the real keypair and records the call, so a MEV Shield
  carrier is applied from that record: no decryption (§5.3);
- results are the SDK's own ExtrinsicResult / ChainError / Balance, errors carry the
  chain's exact name and the text from the SDK's generated error catalog.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import bittensor as bt

from ..errors import LiteUnsupportedError
from . import wire

MAGIC = b"LNL\x01"


@dataclass(frozen=True)
class LiteCallBytes:
    """A composed call. Like the SDK's CallBytes, it exposes only data and spec_version."""

    data: bytes
    spec_version: int

    @property
    def call_hash(self) -> bytes:
        return hashlib.blake2b(self.data, digest_size=32).digest()


def _plain(value: Any) -> Any:
    """Turn generated-call params (incl. nested composed calls) into wire-able values."""
    if isinstance(value, LiteCallBytes):
        return {"__call__": decode_call(value.data)}
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def encode_call(module: str, function: str, params: dict) -> bytes:
    body = {"module": module, "function": function, "params": _plain(params)}
    return MAGIC + wire.encode(body).rstrip(b"\n")


def decode_call(data: bytes) -> dict:
    data = bytes(data)
    if not data.startswith(MAGIC):
        raise NotImplementedError("LiteSubstrate can only decode calls it composed itself")
    return wire.decode(data[len(MAGIC) :])


def _as_scale_dict(call: dict) -> dict:
    """The decoded-call shape the SDK expects from decode_scale("Call", ...)."""

    def value(v: Any) -> Any:
        if isinstance(v, dict) and "__call__" in v:
            return _as_scale_dict(v["__call__"])
        return v

    return {
        "call_module": call["module"],
        "call_function": call["function"],
        "call_args": [{"name": k, "value": value(v)} for k, v in call["params"].items()],
    }


_DOCS: dict[str, str] | None = None


def chain_error(name: str, fallback: str = "") -> bt.ChainError:
    """ChainError with the chain's own text for `name` (SDK's generated error catalog)."""
    global _DOCS
    if _DOCS is None:
        try:  # generated data table shipped with the SDK; read-only use
            from bittensor._generated.errors import ERRORS

            _DOCS = {info.name: (info.docs or info.name) for info in ERRORS.values()}
        except Exception:
            _DOCS = {}
    return bt.ChainError(_DOCS.get(name) or fallback or name, name)


def pool_error(code: int, pallet_error: str) -> bt.ChainError:
    """The ChainError the SDK builds when a node refuses a submission with
    InvalidTransaction::Custom(code): the same parser, fed the node's own wording."""
    try:
        from bittensor.result import chain_error_from_substrate_request

        return chain_error_from_substrate_request(
            Exception(f"1010: Invalid Transaction: Custom error: {code}")
        )
    except Exception:  # SDK moved its parser: still a failed result, named by the pallet
        return bt.ChainError(f"Invalid Transaction: Custom error: {code}", pallet_error)


# lnl-state ops with no side effects: resent once on a new connection if one drops.
READ_ONLY_OPS = frozenset(
    {
        "hello",
        "info",
        "block_hash",
        "block",
        "events",
        "header",
        "nonce",
        "mev_key",
        "query",
        "query_map",
        "exists",
        "has_entries",
        "weight",
        "runtime_call",
        "constant",
        "fee",
        "find_extrinsic",
        "wait_block",
        "block_time",
        "stats",
        "clients",
    }
)


# Why each remaining refusal (LIMITATIONS B8), and what to do on Lite instead
OFFLINE_SIGNING = (
    "Lite's extrinsics aren't SCALE-encoded, so an external signer would have nothing it can "
    "verify; on Lite, sign in-process by passing the wallet to execute()"
)
MULTISIG = (
    "the SDK sizes an as_multi call by the inner call's benchmarked dispatch weight, which "
    "Lite doesn't have; on Lite, test each signer's inner call directly"
)


class LiteSubstrate:
    def __init__(self, host: str, port: int) -> None:
        self.host, self.port = host, int(port)
        self.token_symbols: dict[int, str] = {}
        self._rw: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None
        self._lock: asyncio.Lock | None = None
        self._next_id = 0
        self._spec_version: int | None = None
        self._block_time: float | None = None
        self._signed: dict[str, dict] = {}  # ext hash -> {module, function, params, signer}
        self._last_signed: dict[str, str] = {}  # signer -> latest ext hash

    # -- transport -------------------------------------------------------------------------
    async def _open(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        try:
            return await asyncio.open_connection(self.host, self.port, limit=wire.MAX_LINE)
        except OSError as e:
            raise bt.RpcConnectionError(
                f"Lite chain not running at {self.host}:{self.port}: start it with `lnl up` ({e})"
            ) from e

    async def _call(self, op: str, **args: Any) -> Any:
        return self._unwrap(await self._exchange(op, args))

    async def _exchange(self, op: str, args: dict) -> dict:
        """One request to lnl-state and its response ({"ok": ...}), over the socket."""
        for attempt in (1, 2):
            if self._rw is None:
                await self.connect()
            assert self._lock is not None and self._rw is not None
            try:
                async with self._lock:
                    reader, writer = self._rw
                    self._next_id += 1
                    writer.write(wire.encode({"id": self._next_id, "op": op, "args": args}))
                    await writer.drain()
                    line = await reader.readline()
                break
            except (ConnectionError, OSError) as e:
                # The OS can drop a local connection (live run, 30 Nov: Windows
                # "WinError 64" during a long wait). A read is safe to resend on a new
                # connection; a write might already have been applied, so it isn't.
                self._drop()
                if op not in READ_ONLY_OPS or attempt == 2:
                    raise bt.RpcConnectionError(
                        f"lost the connection to the Lite chain during {op!r}: {e}"
                    ) from e
        if not line:
            raise bt.RpcConnectionError("Lite chain closed the connection (was `lnl down` run?)")
        return wire.decode(line)

    @staticmethod
    def _unwrap(resp: dict) -> Any:
        if resp.get("ok"):
            return resp.get("result")
        if resp.get("chain_error") == "LiteUnsupported":
            raise LiteUnsupportedError(str(resp.get("error"))) from None
        if resp.get("chain_error"):
            raise chain_error(resp["chain_error"], resp.get("error", ""))
        raise bt.RpcConnectionError(f"lnl-state error: {resp.get('error')}")

    # -- display metadata ----------------------------------------------------------------
    def balance(self, rao: int, netuid: int = 0) -> bt.Balance:
        return bt.Balance.from_rao(int(rao), netuid, self.token_symbols.get(netuid))

    # -- lifecycle -------------------------------------------------------------------------
    async def connect(self) -> None:
        if self._rw is not None:
            return
        self._lock = asyncio.Lock()
        self._rw = await self._open()
        # tell lnl-state who we are, so `lnl top` can show this process and its RAM
        await self._call("hello", pid=os.getpid(), name=Path(sys.argv[0] or "python").stem)
        info = await self._call("info")
        self._spec_version = int(info["spec_version"])

    def _drop(self) -> None:
        """Forget a broken connection without waiting on it; the next call reconnects."""
        if self._rw is not None:
            _, writer = self._rw
            self._rw = None
            with contextlib.suppress(Exception):
                writer.transport.abort()

    async def close(self) -> None:
        if self._rw is not None:
            _, writer = self._rw
            self._rw = None
            writer.close()
            with contextlib.suppress(ConnectionError, OSError):
                await writer.wait_closed()

    # -- reads -----------------------------------------------------------------------------
    async def block_hash(self, block: int | None = None) -> str:
        return await self._call("block_hash", block=block)

    async def block_number(self) -> int:
        return int((await self._call("info"))["head"])

    async def finalized_block_number(self) -> int:
        return int((await self._call("info"))["finalized"])  # instant finality

    async def block_time(self) -> float:
        if self._block_time is None:
            self._block_time = float(await self._call("block_time"))
        return self._block_time

    async def spec_version(self, block_hash: str | None = None) -> int:
        if self._spec_version is None:
            await self.connect()
        return int(self._spec_version or 0)

    async def query(self, module, storage_function, params=None, block_hash=None) -> Any:
        # Lite keeps no history: reads pinned to an older block see the current state.
        return await self._call("query", module=module, item=storage_function, params=params)

    async def query_map(self, module, storage_function, params=None, block_hash=None) -> list:
        rows = await self._call("query_map", module=module, item=storage_function, params=params)
        return [(k, v) for k, v in rows]

    async def runtime_call(self, api, method, params, block_hash=None) -> Any:
        return await self._call("runtime_call", api=api, method=method, params=list(params))

    async def constant(self, module, name, block_hash=None) -> Any:
        return await self._call("constant", module=module, name=name)

    async def decode_scale(self, type_string: str, data: Any) -> Any:
        if type_string != "Call":
            raise NotImplementedError(f"LiteSubstrate cannot decode {type_string!r}")
        raw = (
            bytes.fromhex(data[2:] if data.startswith("0x") else data)
            if isinstance(data, str)
            else bytes(data)
        )
        return _as_scale_dict(decode_call(raw))

    async def blocks(self, *, finalized: bool = False):
        """An endless stream of new heads (finalized == head in Lite)."""
        reader, writer = await self._open()
        try:
            last = await self.block_number()
            n = 0
            while True:
                n += 1
                writer.write(wire.encode({"id": n, "op": "wait_block", "args": {"after": last}}))
                await writer.drain()
                resp = wire.decode(await reader.readline())
                header = resp["result"]
                last = int(header["number"])
                yield {"header": header}
        finally:
            writer.close()

    # -- calls and fees ------------------------------------------------------------------
    async def compose(self, call) -> LiteCallBytes:
        if hasattr(call, "data"):
            return call
        module, function, params = call
        return LiteCallBytes(encode_call(module, function, dict(params)), await self.spec_version())

    async def estimate_fee(self, call, keypair, *, period=None) -> bt.Balance:
        c = decode_call((await self.compose(call)).data)
        return self.balance(await self._call("fee", module=c["module"], function=c["function"]))

    async def estimate_shielded_carrier_fee(
        self,
        call,
        keypair,
        *,
        period: int,
        carrier_real: str | None = None,
        carrier_proxy_type: str | None = None,
    ) -> bt.Balance:
        if carrier_real is not None:
            self._unsupported("a proxied Shield carrier (Lite has no Proxy pallet)")
        return self.balance(
            await self._call("fee", module="MevShield", function="submit_encrypted")
        )

    async def account_next_index(self, address: str) -> int:
        return int(await self._call("nonce", address=address))

    async def reserve_nonce_pair(self, address: str) -> int:
        """The carrier's and the inner extrinsic's nonces (N, N + 1) for a Shield submission.
        Lite applies both in one block, in order, so nothing else can take them."""
        return int(await self._call("nonce", address=address))

    async def mev_next_key(self) -> tuple[bytes, int] | None:
        """MevShield NextKey and NextKeyExpiresAt. A key is good for the next block only, as
        on the official localnet; Lite includes a carrier in the very next block."""
        key = await self._call("mev_key")
        if key is None:
            return None
        return key, await self.block_number() + 2

    async def chain_type(self) -> str:
        """system_chainType: "Local", as the official localnet's chain spec says."""
        return "Local"

    async def sign_extrinsic(
        self,
        call,
        keypair,
        *,
        nonce: int,
        period: int,
        era_start: int | None = None,
        era_start_hash: str | None = None,
        hashed_generation_offset: int = 0,
        expected_spec_version: int | None = None,
        shield_nonce_reserved: bool = False,
        hashed_signing_snapshot=None,
    ) -> tuple[bytes, str]:
        """A signed extrinsic, not submitted (the inner one of a Shield submission). Lite has
        no eras or runtime upgrades, so the era and spec arguments only get checked."""
        if expected_spec_version is not None and expected_spec_version != (
            await self.spec_version()
        ):
            raise ValueError(
                f"Lite runs spec {await self.spec_version()}, not {expected_spec_version}"
            )
        composed = await self.compose(call)
        address = keypair.ss58_address
        payload = composed.data + address.encode() + int(nonce).to_bytes(8, "little")
        signature = keypair.sign(payload)  # a real signature with the caller's key
        ext_hash = "0x" + hashlib.blake2b(payload + bytes(signature), digest_size=32).hexdigest()
        self._signed[ext_hash] = {**decode_call(composed.data), "signer": address}
        self._last_signed[address] = ext_hash
        return payload + bytes(signature), ext_hash

    async def submit(
        self,
        call,
        keypair,
        *,
        nonce=None,
        period=None,
        era_start: int | None = None,
        era_start_hash: str | None = None,
        hashed_signing_snapshot=None,
        shield_key_expires_at: int | None = None,
        shield_key: bytes | None = None,
        expected_spec_version: int | None = None,
        shield_nonce_reserved: bool = False,
        wait_for_inclusion: bool = True,
        wait_for_finalization: bool = True,
    ) -> bt.ExtrinsicResult:
        """Apply the call in its own new block. A Shield carrier lands in the very next block,
        so its key (good until `shield_key_expires_at`) is always still valid on Lite."""
        if expected_spec_version is not None and expected_spec_version != (
            await self.spec_version()
        ):
            raise ValueError(
                f"Lite runs spec {await self.spec_version()}, not {expected_spec_version}"
            )
        c = decode_call((await self.compose(call)).data)
        signer = keypair.ss58_address
        if (c["module"], c["function"]) == ("MevShield", "submit_encrypted"):
            inner_hash = self._last_signed.pop(signer, None)
            inner = self._signed.pop(inner_hash, None) if inner_hash else None
            if inner is None:
                raise NotImplementedError(
                    "LiteSubstrate can only apply shielded extrinsics it signed itself"
                )
            res = await self._call(
                "submit_shielded", carrier_signer=signer, inner=inner, inner_hash=inner_hash
            )
        else:
            res = await self._call(
                "submit",
                module=c["module"],
                function=c["function"],
                params=c["params"],
                signer=signer,
            )
        return self._result(res)

    async def find_extrinsic(self, extrinsic_hash: str, block_hash: str):
        res = await self._call("find_extrinsic", ext_hash=extrinsic_hash, block_hash=block_hash)
        return None if res is None else self._result(res)

    def _result(self, r: dict) -> bt.ExtrinsicResult:
        if r.get("pool_rejected"):  # refused before inclusion: no block, fee or events
            err = pool_error(int(r["custom_code"]), r["error_name"])
            return bt.ExtrinsicResult(success=False, message=err.message, error=err)
        err = None if r["success"] else chain_error(r["error_name"], r.get("message", ""))
        return bt.ExtrinsicResult(
            success=bool(r["success"]),
            message="Success" if r["success"] else err.message,
            block_hash=r["block_hash"],
            extrinsic_id=r["extrinsic_id"],
            fee=self.balance(r.get("fee_rao") or 0),
            events=list(r.get("events") or []),
            error=err,
        )

    # -- not used by the reference workload (LITE_CHAIN_SPEC.md §4) ------------------------
    def _unsupported(self, name: str, instead: str | None = None):
        raise LiteUnsupportedError(f"the SDK method {name}", instead)

    async def storage_exists(self, module, storage_function, params=None, block_hash=None):
        return bool(await self._call("exists", module=module, item=storage_function, params=params))

    async def map_has_entries(self, module, storage_function, params, block_hash=None):
        return bool(
            await self._call("has_entries", module=module, item=storage_function, params=params)
        )

    async def query_batch(self, module, storage_function, param_sets, block_hash=None):
        return [await self.query(module, storage_function, p) for p in param_sets]

    async def get_block(self, block_number: int | None = None, block_hash: str | None = None):
        """The SDK's substrate.get_block: {"header": ..., "extrinsics": [...]} or None."""
        return await self._call("block", number=block_number, block_hash=block_hash)

    async def events(self, block_hash: str | None = None):
        """The SDK's substrate.events(block_hash): that block's events."""
        return await self._call("events", block_hash=block_hash)

    async def decode_commitment_registration(self, *a, **k):
        self._unsupported("decode_commitment_registration")

    async def estimate_weight(self, call, keypair=None, *, period: int | None = None) -> dict:
        """The dispatch weight {ref_time, proof_size} the official localnet declares for this
        call (defaults/weights.json). Lite has no benchmarks, so other calls are refused."""
        c = decode_call((await self.compose(call)).data)
        weight = await self._call("weight", module=c["module"], function=c["function"])
        if weight is None:
            self._unsupported(
                f"estimate_weight for {c['module']}.{c['function']} (Lite knows the weights "
                "the official localnet declares for the calls its users submit: "
                "defaults/weights.json)"
            )
        return weight

    async def prepare_hashed_snapshot(self, *a, **k):
        self._unsupported(
            "prepare_hashed_snapshot (hashed accounts)",
            "a hashed account authorizes through MEV Shield against finalized authority "
            "snapshots, which Lite doesn't keep; on Lite, use an ordinary wallet",
        )

    def release_nonce_reservation(self, address: str, first: int, count: int) -> None:
        return None

    async def prepare(self, *a, **k):
        self._unsupported("prepare (out-of-process signing)", OFFLINE_SIGNING)

    async def prepare_mldsa(self, *a, **k):
        self._unsupported("prepare_mldsa", OFFLINE_SIGNING)

    async def submit_signature(self, *a, **k):
        self._unsupported("submit_signature", OFFLINE_SIGNING)

    async def submit_signed(self, *a, **k):
        self._unsupported("submit_signed", OFFLINE_SIGNING)

    def multisig_account(self, *a, **k):
        self._unsupported("multisig_account", MULTISIG)

    async def submit_multisig(self, *a, **k):
        self._unsupported("submit_multisig", MULTISIG)
