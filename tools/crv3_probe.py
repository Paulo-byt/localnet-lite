"""Does commit-reveal (CRV3, drand timelock) work end to end on a chain? (readiness A4)

    python tools/crv3_probe.py ws://127.0.0.1:9944        # the official localnet
    LNL_MODE=lite python tools/crv3_probe.py lite          # Lite

Creates a subnet WITH commit-reveal on (the reference owner turns it off), registers a
miner, lets the owner set weights through the SDK's SetWeights (which, with commit-reveal
on, timelock-encrypts them to a drand round and commits), then watches, block by block:
the commit in TimelockedWeightCommits, Drand.LastStoredRound, and the owner's Weights row,
until the weights are revealed or a timeout. Prints one JSON line per observation and a
verdict; exits 0 if the weights were revealed and match.

The verdict is in blocks, not seconds: the commit's block (from its extrinsic id), the reveal
block, and the block the reveal period made it due at (`due_block`). Seconds mislead: on
Real the SDK returns only after the commit is included, so the reveal can already be in by
the probe's first look. The reveal block is the first block whose state has the owner's
Weights row: polled every block, and on Real (which keeps past state) searched between the
last block seen without it and the first seen with it. (Not LastUpdate: with commit-reveal
on, the runtime leaves it at the commit's block; weights.rs step 18.) Lite has no past state
(B2); if its polling ever skipped a block, the verdict says "revealed by block M" instead.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

# Tries of SetWeights when the official localnet's fast pool rejects it (U5): 10, as the
# scenario runner allows for the same pool error at registration (REGISTER_ATTEMPTS). The
# report's `set_weights` line says how many retries were used.
MAX_ATTEMPTS = 10


def due_block(commit: int, last_epoch: int, period: int, tempo: int) -> int:
    """The block a commit is revealed at, if its drand pulse is in. Epochs end every `tempo`
    blocks from any LastEpochBlock (read whenever: before or after the commit). A commit
    belongs to the epoch that ends at the first boundary after its block (in a boundary block
    the epoch has already run: the runtime's lookahead), and is revealed `period` epochs
    later, in the block that ends that epoch."""
    first = last_epoch + ((commit - last_epoch) // tempo + 1) * tempo
    return first + (period - 1) * tempo


async def first_block(has, lo: int, hi: int) -> tuple[int, int]:
    """Narrow (lo, hi], `has(lo)` false and `has(hi)` true, to adjacent blocks (needs a
    chain that keeps past state: Real)."""
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if await has(mid):
            hi = mid
        else:
            lo = mid
    return lo, hi


def blocks(n: int) -> str:
    return f"{n} block" if n == 1 else f"{n} blocks"


def verdict(
    commit: int, reveal: int, due: int, period: int, tempo: int, row, exact: bool = True
) -> str:
    """The last line: parsed by scripts/parity_summary.py (demo step 6)."""
    when = (
        "on time"
        if reveal == due
        else f"{blocks(reveal - due)} after it (waiting for the drand pulse)"
        if reveal > due
        else f"{blocks(due - reveal)} BEFORE it"
    )
    return (
        f"REVEALED: committed at block {commit}, revealed {'at' if exact else 'by'} block {reveal} "
        f"({blocks(reveal - commit)} later); due at block {due}, the end of the commit's epoch "
        f"(reveal period {period} epoch(s) x tempo {tempo}), {when}; weights {row}"
    )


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
    import bittensor as bt

    from localnet_lite.drand_timing import commit_moment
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
    real = os.environ.get("LNL_MODE") != "lite"
    if real:  # commit just after a drand pulse (docs/evidence/pool_flake.md)
        await commit_moment(c, netuid)
    r = await c.execute(bt.SetWeights(netuid=netuid, uids=[1], weights=[1.0]), owner)
    transient = (
        "older than the most recently stored DRAND round",  # the SDK's round, next to a boundary
        "The pool marked the extrinsic invalid after submission",  # the 0.25 s blocks' pool
    )
    attempts = 1
    while (
        not r.success and attempts < MAX_ATTEMPTS and any(m in (r.message or "") for m in transient)
    ):
        # Timing edges of the SDK and the fast localnet (U5), not what this probe tests;
        # the scenario runner retries the same pool error up to 10 times too. Say so, retry.
        print(json.dumps({"retry_after": r.message, "attempt": attempts}), flush=True)
        await c.wait_for_block(await c.block() + 3, timeout=120)
        if real:
            await commit_moment(c, netuid)
        r = await c.execute(bt.SetWeights(netuid=netuid, uids=[1], weights=[1.0]), owner)
        attempts += 1
    rr = (r.data or {}).get("reveal_round")
    print(json.dumps({"set_weights": r.success, "message": r.message, "reveal_round": rr,
                      "retries": attempts - 1}))  # fmt: skip
    if not r.success:
        return 1
    commit_block = int(str(r.extrinsic_id).split("-", 1)[0])
    period, tempo = int(info["reveal_period_epochs"]), int(info["tempo"])
    last_epoch = int(await q(S.LastEpochBlock, [netuid]))
    due = due_block(commit_block, last_epoch, period, tempo)
    print(json.dumps({"commit_block": commit_block, "last_epoch_block": last_epoch, "due": due}))
    lite = os.environ.get("LNL_MODE") == "lite"
    empty_at = commit_block  # a commit's own block can't hold its reveal
    t0, deadline = time.monotonic(), time.monotonic() + 300
    while time.monotonic() < deadline:
        head = await c.block()
        at = None if lite else head  # Real reads that block's state; Lite has only now (B2)
        row = await q(S.Weights, [netuid, 0], block=at)
        seen = head if not lite else await c.block()  # Lite: the row is from <= this block
        commits = await c.query_map(S.TimelockedWeightCommits, [netuid], block=at)
        last_round = await q(bt.storage.Drand.LastStoredRound, block=at)
        print(json.dumps({"t": round(time.monotonic() - t0, 1), "block": head,
                          "commits": len(commits or []), "drand_last_round": last_round,
                          "weights_row": row}, default=str), flush=True)  # fmt: skip
        if row:
            lo, hi = empty_at, seen  # no row at lo; the row at hi
            if not lite:

                async def has_row(b: int) -> bool:
                    return bool(await q(S.Weights, [netuid, 0], block=b))

                lo, hi = await first_block(has_row, lo, hi)
            print(verdict(commit_block, hi, due, period, tempo, row, hi - lo == 1))
            return 0
        empty_at = head
        await c.wait_for_block(head + 1, timeout=120)
    print(f"NOT REVEALED within 300 s: committed at block {commit_block}, due at block {due}")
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
