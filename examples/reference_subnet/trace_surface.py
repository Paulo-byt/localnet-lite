"""Record every `Substrate` call the reference owner, miner and validator make.

This is the evidence behind the method list in docs/LITE_CHAIN_SPEC.md: LiteSubstrate must
answer exactly these calls.

    LNL_FAKE_SUBSTRATE=path/to/fake_substrate.py \
      uv run python -m examples.reference_subnet.trace_surface

It runs the real reference code (owner.create_subnet, miner.setup/refresh, validator
ensure_registered/run_round, client.wait_for_block) in one process against a
RecordingSubstrate. That wrapper logs each call and forwards it to upstream's in-memory
FakeSubstrate (tests/harness/fake_substrate.py, Apache-2.0, fetched by CI and not vendored).
FakeSubstrate never applies writes, so the tracer keeps a tiny "observed" state from the calls
it sees (registrations, served endpoints) and serves it back through get_metagraph. Each
step can then proceed, as it would on a chain. The miner's HTTP server is real (localhost),
so the validator's signed request is a genuine btauth/1 exchange.

Prints Markdown; writes JSON to $LNL_TRACE_JSON if set.
"""

from __future__ import annotations

import asyncio
import importlib.util
import ipaddress
import json
import os
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

import bittensor as bt

from localnet_lite.dev_keys import dev_wallet
from localnet_lite.lite.mlkem import encapsulation_key

from . import miner as miner_mod
from . import owner as owner_mod
from . import validator as validator_mod
from .chain import ensure_registered
from .recording import RecordingSubstrate, call_params, call_target

NETUID = 1


def load_fake():
    path = os.environ.get("LNL_FAKE_SUBSTRATE")
    if not path:
        raise SystemExit("set LNL_FAKE_SUBSTRATE to upstream's tests/harness/fake_substrate.py")
    spec = importlib.util.spec_from_file_location("fake_substrate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


class Observed:
    """What the chain would now contain, reconstructed from the calls we saw."""

    def __init__(self, owner_hotkey: str, owner_coldkey: str) -> None:
        self.owner = (owner_hotkey, owner_coldkey)
        self.neurons: list[dict] = []  # ordered by uid

    def register(self, hotkey: str, coldkey: str, block: int) -> None:
        if all(n["hotkey"] != hotkey for n in self.neurons):
            self.neurons.append(
                {"hotkey": hotkey, "coldkey": coldkey, "block": block, "axon": None}
            )

    def serve(self, hotkey: str, ip: int, port: int) -> None:
        for n in self.neurons:
            if n["hotkey"] == hotkey:
                n["axon"] = {"ip": ip, "port": port, "ip_type": 4}

    def metagraph(self, block: int) -> dict:
        n = len(self.neurons)
        return {
            "netuid": NETUID,
            "name": list(b"reference"),
            "symbol": list(b"\xce\xb1"),  # UTF-8 for the Greek letter alpha
            "block": block,
            "tempo": 360,
            "last_step": 0,
            "blocks_since_last_step": block,
            "owner_hotkey": self.owner[0],
            "owner_coldkey": self.owner[1],
            "network_registered_at": 0,
            "num_uids": n,
            "max_uids": 256,
            "hotkeys": [x["hotkey"] for x in self.neurons],
            "coldkeys": [x["coldkey"] for x in self.neurons],
            "axons": [x["axon"] for x in self.neurons],
            "active": [True] * n,
            "validator_permit": [True] * n,
            "block_at_registration": [x["block"] for x in self.neurons],
        }


def observer(observed: Observed, fake):
    """on_write hook: FakeSubstrate applies nothing, so keep what a chain would now hold."""

    def on_write(method: str, args: tuple, kwargs: dict) -> None:
        if len(args) < 2 or not hasattr(args[1], "ss58_address"):
            return
        target, params, signer = call_target(args[0]), call_params(args[0]), args[1].ss58_address
        if target.endswith("burned_register"):
            observed.register(str(params.get("hotkey", signer)), signer, fake.block)
        elif target.endswith("serve_axon"):
            observed.serve(signer, int(params["ip"]), int(params["port"]))

    return on_write


async def trace() -> tuple[Counter, dict]:
    os.environ["LNL_MODE"] = "lite"  # an in-memory fake only: dev keys are safe here
    # Client.connect caches token symbols per network name in ~/.bittensor for 7 days; keep
    # the fake's (empty) symbols out of the user's real cache for "local".
    cache_dir = tempfile.mkdtemp(prefix="lnl-trace-")
    os.environ["BTCLI_TOKEN_SYMBOLS_CACHE"] = os.path.join(cache_dir, "token_symbols.json")
    fake_mod = load_fake()
    fake = fake_mod.FakeSubstrate()
    fake.finalized = 10**9  # instant finality (the shielded path waits for it)
    fake.mev_key = encapsulation_key()  # registration requires MEV Shield (D8: no library)

    owner, miner_w, validator_w = dev_wallet("charlie"), dev_wallet("bob"), dev_wallet("alice")
    observed = Observed(owner.hotkey.ss58_address, owner.coldkey.ss58_address)
    fake.seed_runtime(
        "SubnetInfoRuntimeApi", "get_metagraph", lambda params: observed.metagraph(fake.block)
    )
    rec = RecordingSubstrate(fake, on_write=observer(observed, fake))
    client = bt.Client("local", substrate=rec)
    outcome: dict = {}

    async with client:
        rec.role = "owner"
        await owner_mod.create_subnet(client, owner)

        rec.role = "miner"
        server = miner_mod.MinerServer(miner_w.hotkey.ss58_address).start()
        try:
            outcome["miner_uid"] = await miner_mod.setup(
                client, miner_w, NETUID, "127.0.0.1", server.port
            )
            rec.role = "validator"
            outcome["validator_uid"] = await ensure_registered(client, validator_w, NETUID)
            rec.role = "miner"
            outcome["miner_trusts"] = await miner_mod.refresh(client, server, NETUID)
            rec.role = "validator"
            outcome["round"] = await validator_mod.run_round(
                client, validator_w, NETUID, random.Random(0)
            )
            outcome["miner_served"] = server.served
            rec.role = "validator"
            target = await client.block() + 1
            await asyncio.wait_for(client.wait_for_block(target), timeout=10)
        finally:
            server.stop()
    outcome["endpoint"] = str(ipaddress.IPv4Address(observed.neurons[0]["axon"]["ip"]))
    return rec.log, outcome


def main() -> int:
    log, outcome = asyncio.run(trace())
    rows = sorted(log.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2]))
    print(f"bittensor {bt.__version__}; Python {sys.version.split()[0]} on {sys.platform}")
    print(f"outcome: {outcome}\n")
    print("| Substrate method | Target | Role | Calls |\n|---|---|---|---|")
    for (method, target, role), n in rows:
        print(f"| `{method}` | {f'`{target}`' if target else ''} | {role} | {n} |")
    methods = sorted({m for (m, _, _) in log})
    print(f"\n{len(methods)} distinct Substrate methods: {', '.join(methods)}")
    if p := os.environ.get("LNL_TRACE_JSON"):
        Path(p).write_text(
            json.dumps(
                {
                    "outcome": outcome,
                    "calls": [
                        {"method": m, "target": t, "role": r, "count": n} for (m, t, r), n in rows
                    ],
                },
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
    ok = outcome.get("miner_served", 0) >= 1 and outcome["round"]["set_weights"] is True
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
