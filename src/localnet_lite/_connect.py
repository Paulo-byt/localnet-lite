"""`localnet_lite.connect()`: one line that picks the chain from LNL_MODE.

    client = localnet_lite.connect()            # async bt.Client
    sub = localnet_lite.connect_blocking()      # blocking bt.Subtensor

| LNL_MODE       | returns                                                                |
|----------------|------------------------------------------------------------------------|
| unset / empty  | the plain SDK client, built exactly as the caller asked: unchanged     |
| lite           | a client on LiteSubstrate (lnl-state from `lnl up`), Lite network label |
| real           | a client on the Real-mode endpoint (real_endpoint()), no public fallbacks |
| anything else  | ValueError: never fall through to finney by accident                    |

`connect(in_process=True)` ignores LNL_MODE: a client on a Lite chain inside this process
(lite/inprocess.py), made when it connects and stopped when it closes; `chain=` shares a
LiteChain instead; `block_time=` (default 0: blocks on demand), `fork=`, `commit_reveal=`
go to the new chain.

Only public SDK constructor parameters are used (network, substrate, fallback_endpoints,
archive_endpoints); nothing in the SDK is patched (docs/LITE_CHAIN_SPEC.md §2).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

MODES = ("lite", "real")
REAL_DEFAULT_ENDPOINT = "ws://127.0.0.1:9944"


def state_dir() -> Path:
    """Where `lnl up` keeps its state: $LNL_HOME, else ./.lnl."""
    return Path(os.environ.get("LNL_HOME") or ".lnl")


def lite_address() -> tuple[str, int]:
    """(host, port) of the running lnl-state: $LNL_LITE_ADDR or <state dir>/state.json."""
    if addr := os.environ.get("LNL_LITE_ADDR"):
        host, _, port = addr.rpartition(":")
        return host or "127.0.0.1", int(port)
    path = state_dir() / "state.json"
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RuntimeError(
            f"Lite chain not running (no {path}): start it with `lnl up`, or set LNL_LITE_ADDR"
        ) from None
    return info["host"], int(info["port"])


def real_endpoint() -> str:
    """$LNL_REAL_ENDPOINT, else the port `lnl up --real` forwarded (<state dir>/real.json),
    else ws://127.0.0.1:9944 (the official localnet's own port, e.g. on any Docker host)."""
    if endpoint := os.environ.get("LNL_REAL_ENDPOINT"):
        return endpoint
    try:
        info = json.loads((state_dir() / "real.json").read_text(encoding="utf-8"))
        return str(info["endpoint"])
    except (OSError, ValueError, KeyError, TypeError):
        return REAL_DEFAULT_ENDPOINT


def check_real_link() -> None:
    """Before a Real-mode client is handed out: if `lnl up --real` forwarded the endpoint,
    check it answers, and restart a dead or stalled forwarder (real.ensure_link). Endpoints
    set with LNL_REAL_ENDPOINT, or a node on this machine, aren't ours to manage."""
    if os.environ.get("LNL_REAL_ENDPOINT"):
        return
    import sys

    from . import real

    real.ensure_link(state_dir(), say=lambda m: print(m, file=sys.stderr, flush=True))


def _mode() -> str:
    mode = os.environ.get("LNL_MODE", "").strip().lower()
    if mode and mode not in MODES:
        raise ValueError(
            f"unknown LNL_MODE={os.environ['LNL_MODE']!r}: use 'lite' or 'real', or unset it "
            "for the normal SDK client"
        )
    return mode


def _keep_sdk_cache_local() -> None:
    """The SDK caches token symbols per network in ~/.bittensor on connect. In Lite mode,
    point that cache (the SDK's own BTCLI_TOKEN_SYMBOLS_CACHE setting) into the state dir."""
    if "BTCLI_TOKEN_SYMBOLS_CACHE" not in os.environ:
        d = state_dir()
        d.mkdir(parents=True, exist_ok=True)
        os.environ["BTCLI_TOKEN_SYMBOLS_CACHE"] = str((d / "token_symbols.json").resolve())
    # Real mode's RPC backend caches runtime metadata in ~/.bittensor/runtime-cache (live
    # run, 30 Nov); BITTENSOR_RUNTIME_CACHE_DIR is the SDK's own setting for it.
    if "BITTENSOR_RUNTIME_CACHE_DIR" not in os.environ:
        os.environ["BITTENSOR_RUNTIME_CACHE_DIR"] = str((state_dir() / "runtime-cache").resolve())


def _kwargs(mode: str, network: str | None, kw: dict[str, Any]) -> tuple[tuple, dict]:
    if mode == "lite":
        from .errors import install_error_hook
        from .lite.client import LiteSubstrate
        from .lite.server import LITE_NETWORK

        _keep_sdk_cache_local()
        install_error_hook()
        return (LITE_NETWORK,), {**kw, "substrate": LiteSubstrate(*lite_address())}
    if mode == "real":
        from .errors import install_error_hook

        _keep_sdk_cache_local()
        install_error_hook()
        check_real_link()
        return (real_endpoint(),), {"fallback_endpoints": [], "archive_endpoints": [], **kw}
    return ((network,) if network is not None else ()), kw


CONNECT_ATTEMPTS = 3
CONNECT_TIMEOUT = 60.0  # seconds per connect attempt (the transport retries inside it)
LINK_KEEP_EVERY = 10.0  # seconds between link checks while a Real client is connected


def real_client_class():
    """bt.Client whose connect() survives a stall on the codespace link: on a connection
    failure it closes, checks the link (restarting a dead or stalled forwarder), and tries
    again, up to CONNECT_ATTEMPTS times. Only public SDK methods (connect, close) are used;
    the relay behind `gh` stalls now and then for 10-45 s, longer than the SDK's fixed 10 s
    WebSocket handshake timeout (docs/evidence/real_forwarder_investigation.md)."""
    import asyncio
    import contextlib
    import sys

    import bittensor as bt

    from .errors import is_connection_error

    class RealClient(bt.Client):
        """On a link `lnl up --real` manages (no LNL_REAL_ENDPOINT), it also survives a stall
        in the middle of a long-running command (D19): the SDK's own transport reconnects
        for ever (its public `retry_forever`), a link keeper replaces a stalled forwarder,
        and block waits re-subscribe after a reconnect. Pending requests are resubmitted by
        the transport. If the link can't be restored, the command ends with the one-line
        message, as before."""

        def __init__(self, *args, **kwargs):
            managed = kwargs.pop("lnl_managed", None)
            managed = managed_link() if managed is None else managed
            if managed:
                kwargs.setdefault("retry_forever", True)
            super().__init__(*args, **kwargs)
            self._lnl_setup(managed)

        def _lnl_setup(self, managed: bool) -> None:
            self._lnl_managed = managed
            self._lnl_keeper = None
            self._lnl_lost = None

        async def connect(self):
            for attempt in range(1, CONNECT_ATTEMPTS + 1):
                try:
                    # bounded: with retry_forever the transport itself never gives up
                    result = await asyncio.wait_for(super().connect(), CONNECT_TIMEOUT)
                    self._start_keeper()
                    return result
                except Exception as e:
                    timed_out = isinstance(e, asyncio.TimeoutError | TimeoutError)
                    if attempt == CONNECT_ATTEMPTS or not (timed_out or is_connection_error(e)):
                        raise
                    first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
                    print(
                        f"Real mode: connecting failed ({first}); checking the link and "
                        f"retrying ({attempt}/{CONNECT_ATTEMPTS - 1})",
                        file=sys.stderr,
                        flush=True,
                    )
                    with contextlib.suppress(Exception):  # already failed; we reconnect next
                        await self.close()
                    await asyncio.to_thread(check_real_link)
            raise AssertionError("unreachable")

        async def close(self):
            if self._lnl_keeper is not None:
                self._lnl_keeper.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await self._lnl_keeper
                self._lnl_keeper = None
            await super().close()

        def _start_keeper(self) -> None:
            if self._lnl_managed and self._lnl_keeper is None:
                self._lnl_keeper = asyncio.create_task(self._keep_link())

        async def _keep_link(self) -> None:
            """Every LINK_KEEP_EVERY seconds, one RPC through the link; if it doesn't answer,
            restore the link (restart the forwarder). The transport reconnects by itself."""
            from . import real

            endpoint = real_endpoint()
            while True:
                await asyncio.sleep(LINK_KEEP_EVERY)
                if await asyncio.to_thread(real.rpc_ready, endpoint, real.LINK_CHECK_TIMEOUT):
                    continue
                print("Real mode: the link stopped answering; restoring it", file=sys.stderr,
                      flush=True)  # fmt: skip
                try:
                    await asyncio.to_thread(check_real_link)
                except Exception as e:  # RealLinkLost: nothing more we can do; end the command
                    self._lnl_lost = e
                    with contextlib.suppress(Exception):
                        await bt.Client.close(self)
                    return
                print("Real mode: link restored; carrying on", file=sys.stderr, flush=True)

        async def wait_for_block(self, block=None, *, timeout=None):
            """The SDK's wait, re-subscribed after a reconnect (a reconnect ends block
            subscriptions; plain requests are resubmitted by the transport)."""
            loop = asyncio.get_running_loop()
            target = block if block is not None else await self.block() + 1
            deadline = None if timeout is None else loop.time() + timeout
            while True:
                left = None if deadline is None else max(0.0, deadline - loop.time())
                try:
                    return await super().wait_for_block(target, timeout=left)
                except Exception as e:
                    if deadline is not None and loop.time() >= deadline:
                        raise  # the caller's own timeout
                    ended = isinstance(e, bt.ChainError) and "subscription ended" in str(e)
                    blip = ended or is_connection_error(e) or isinstance(e, TimeoutError)
                    if self._lnl_lost or not blip:
                        raise self._lnl_lost or e from e
                    await asyncio.sleep(1)  # the transport is reconnecting meanwhile

        async def execute(self, intent, wallet, **kwargs):
            """Neuron registration in the clear on Real (D13), for any code using connect().

            The SDK always MEV-shields `BurnedRegister`, and a shielded registration can't
            land through the codespace link. So it is sent as the same `register_limit`
            call, with the intent's own cap (its `max_burn_tao`, else Burn x (1 +
            `rate_tolerance`)), signed by the same coldkey but not shielded, through the
            SDK's substrate layer (registration.register_limit_in_the_clear). Kept as the
            SDK does it: an explicit `shielded=True`, a proxy, or a policy that refuses raw
            calls. Every other intent is untouched."""
            if isinstance(intent, bt.BurnedRegister) and _clear_registration_ok(self, kwargs):
                from localnet_lite.registration import register_limit_in_the_clear

                cap = intent.max_burn_tao
                keep = ("period", "wait_for_inclusion", "wait_for_finalization")
                return await register_limit_in_the_clear(
                    self,
                    wallet,
                    intent.netuid,
                    intent.hotkey_address(wallet, intent.hotkey_ss58),
                    max_burn_rao=None if cap is None else cap.rao,
                    tolerance=intent.rate_tolerance,
                    **{k: kwargs[k] for k in keep if k in kwargs},
                )
            return await super().execute(intent, wallet, **kwargs)

    return RealClient


def _clear_registration_ok(client, kwargs: dict) -> bool:
    if kwargs.get("shielded") is True or kwargs.get("proxy_for"):
        return False
    policy = kwargs.get("policy") or getattr(client, "policy", None)
    return policy is None or bool(getattr(policy, "allow_raw_calls", False))


_real_client = None


def _real_client_cls():
    global _real_client
    if _real_client is None:
        _real_client = real_client_class()
    return _real_client


CHAIN_OPTIONS = ("block_time", "fork", "commit_reveal")


def _in_process(kw: dict[str, Any]) -> tuple[tuple, dict] | None:
    """(args, kwargs) for a client on an in-process chain, or None if not asked for."""
    if not kw.pop("in_process", False):
        for k in ("chain", *CHAIN_OPTIONS):
            if k in kw:
                raise TypeError(f"connect(): {k}= goes with in_process=True")
        return None
    from .lite.inprocess import InProcessSubstrate
    from .lite.server import LITE_NETWORK

    chain = kw.pop("chain", None)
    options = {k: kw.pop(k) for k in CHAIN_OPTIONS if k in kw}
    if chain is not None and options:
        raise TypeError(f"connect(): {', '.join(options)} can't go with chain= (it's made)")
    options.setdefault("block_time", 0)
    return (LITE_NETWORK,), {**kw, "substrate": InProcessSubstrate(chain, **options)}


def connect(network: str | None = None, **kw: Any):
    """An async `bt.Client`; LNL_MODE picks the backend (see the module docstring)."""
    import bittensor as bt

    if (made := _in_process(kw)) is not None:
        return bt.Client(*made[0], **made[1])
    mode = _mode()

    args, kwargs = _kwargs(mode, network, kw)
    if mode == "real":
        return _real_client_cls()(*args, **kwargs)
    return bt.Client(*args, **kwargs)


def connect_blocking(network: str | None = None, **kw: Any):
    """A blocking `bt.Subtensor`; LNL_MODE picks the backend (see the module docstring)."""
    import bittensor as bt

    if (made := _in_process(kw)) is not None:
        return bt.Subtensor(*made[0], **made[1])
    mode = _mode()

    args, kwargs = _kwargs(mode, network, kw)
    if mode == "real" and managed_link():
        kwargs.setdefault("retry_forever", True)
    sub = bt.Subtensor(*args, **kwargs)
    if mode == "real":
        # Its blocking methods run on the Client it wraps; give that Client Real mode's
        # connect retries, link keeping and clear registration.
        sub._client.__class__ = _real_client_cls()
        sub._client._lnl_setup(managed_link())
    return sub


def managed_link() -> bool:
    """The Real endpoint is the `lnl up --real` forward (not an LNL_REAL_ENDPOINT)."""
    return not os.environ.get("LNL_REAL_ENDPOINT")
