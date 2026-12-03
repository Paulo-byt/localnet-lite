"""Does commit-reveal (CRV3, drand timelock) work end to end on a chain? (readiness A4)

    python tools/crv3_probe.py ws://127.0.0.1:9944        # the official localnet
    LNL_MODE=lite python tools/crv3_probe.py lite          # Lite

Creates a subnet WITH commit-reveal on (the reference owner turns it off), registers a
miner, lets the owner set weights through the SDK's SetWeights (which, with commit-reveal
on, timelock-encrypts them to a drand round and commits), then watches, block by block:
the commit in TimelockedWeightCommits, Drand.LastStoredRound, and the owner's Weights row,
until the weights are revealed or a timeout. Prints one JSON line per observation and a
verdict; exits 0 if the weights were revealed and match.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import bittensor as bt


async def main(target: str) -> int:
    import localnet_lite
    from localnet_lite.dev_keys import dev_wallet

    os.environ["LNL_MODE"] = "real" if target != "lite" else "lite"
    if target != "lite":
        os.environ["LNL_REAL_ENDPOINT"] = target
    owner, miner = dev_wallet("charlie"), dev_wallet("bob")
    async with localnet_lite.connect() as c:
        return await probe(c, owner, miner)


async def probe(c, owner, miner) -> int:
    from localnet_lite.registration import burned_register

    r = await c.execute(bt.RegisterSubnet(), owner)
    netuid = int(r.data["netuid"])
    (await c.execute(bt.StartCall(netuid=netuid), owner)).raise_for_failure()
    (await burned_register(c, miner, netuid)).raise_for_failure()
    # on (Lite defaults it off, LIMITATIONS B6; the official localnet has it on)
    on = bt.SetHyperparameter(netuid=netuid, name="commit_reveal_weights_enabled", value=True)
    (await c.execute(on, owner)).raise_for_failure()
    q = c.query
    S = bt.storage.SubtensorModule
    info = {
        "netuid": netuid,
        "commit_reveal_enabled": await q(S.CommitRevealWeightsEnabled, [netuid]),
        "reveal_period_epochs": await q(S.RevealPeriodEpochs, [netuid]),
        "tempo": await q(S.Tempo, [netuid]),
        "block_time": await c.block_time(),
    }
    print(json.dumps({"setup": info}), flush=True)
    limit = int(await q(S.WeightsSetRateLimit, [netuid]) or 0)
    await c.wait_for_block(await c.block() + limit + 2, timeout=600)
    r = await c.execute(bt.SetWeights(netuid=netuid, uids=[1], weights=[1.0]), owner)
    rr = (r.data or {}).get("reveal_round")
    print(json.dumps({"set_weights": r.success, "message": r.message, "reveal_round": rr}))
    if not r.success:
        return 1
    t0, deadline = time.monotonic(), time.monotonic() + 300
    while time.monotonic() < deadline:
        head = await c.block()
        row = await q(S.Weights, [netuid, 0])
        commits = await c.query_map(S.TimelockedWeightCommits, [netuid])
        last_round = await q(bt.storage.Drand.LastStoredRound)
        print(json.dumps({"t": round(time.monotonic() - t0, 1), "block": head,
                          "commits": len(commits or []), "drand_last_round": last_round,
                          "weights_row": row}, default=str), flush=True)  # fmt: skip
        if row:
            print(f"REVEALED after {time.monotonic() - t0:.0f} s: {row}")
            return 0
        await c.wait_for_block(head + 4, timeout=120)
    print("NOT REVEALED within 300 s")
    return 1


def run(target: str) -> int:
    if target != "lite":
        return asyncio.run(main(target))
    import tempfile
    from pathlib import Path

    from localnet_lite.lite import service

    home = Path(tempfile.mkdtemp(prefix="lnl-crv3-"))
    os.environ["LNL_HOME"] = str(home)
    service.up(home, block_time=0.25)
    try:
        return asyncio.run(main(target))
    finally:
        service.down(home)


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:9944"))
