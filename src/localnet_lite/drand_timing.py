"""When to submit a timelocked weight commit on the official localnet (Real mode).

The runtime rejects a commit whose reveal round is below `Drand.LastStoredRound`
(guards/check_weights.rs). On the localnet's 0.25 s blocks, the round the SDK puts in the
commit is usually the round stored right now, so if the next drand pulse (every 3 s) is
stored before the commit is included, the pool marks it invalid. Diagnosed in
docs/evidence/pool_flake.md (hypothesis H3, 132 of 132 failures).

The fix is ours, not the SDK's: submit just after a new pulse is stored, which leaves almost
a whole drand period for the commit to be included. It polls on time, not blocks, so it
works the same whether blocks come every 0.25 s or on demand.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

DRAND_PERIOD_S = 3.0  # drand quicknet's round length
POLL_S = 0.1


async def after_drand_pulse(
    client: Any,
    item: Any = None,
    timeout: float = 2 * DRAND_PERIOD_S,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Wait until `Drand.LastStoredRound` moves. True when it moved, False on timeout
    (the caller submits anyway: this lowers the chance of the flake, it never blocks)."""
    if item is None:
        import bittensor as bt  # lazy: Real mode only, never on Lite's import path

        item = bt.storage.Drand.LastStoredRound
    start = await client.query(item)
    deadline = clock() + timeout
    while clock() < deadline:
        await sleep(POLL_S)
        if await client.query(item) != start:
            return True
    return False


# Blocks before the next epoch where, just after a pulse, the SDK's reveal round is one round
# behind the round just stored, so the runtime rejects the commit at once (InvalidRevealRound).
# Pool flake diagnosis (docs/evidence/pool_flake.md): every such rejection was built 2 or 3
# blocks before the epoch (65 of 65 in run 48378002723), and every commit built elsewhere just
# after a pulse landed (235 of 235 in run 48398511615). The guard keeps a margin around it.
TOO_CLOSE_TO_EPOCH = (2, 6)
# After the epoch boundary, a commit still goes in if the pulse was at most this long ago:
# that leaves a second before the next pulse, and inclusion takes 1 or 2 blocks (0.5 s).
PAST_PULSE_S = 2.0


async def commit_moment(
    client: Any,
    netuid: int,
    items: dict[str, Any] | None = None,
    tries: int = 3,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int | None:
    """Wait for the moment to submit a timelocked weight commit on the official localnet:
    just after a drand pulse, and not 2 to 6 blocks before the subnet's next epoch. In that
    stretch, wait for the epoch to begin, and go then if the pulse was under PAST_PULSE_S
    ago; else wait for the next pulse. (Waiting for the next pulse alone isn't enough: when a
    drand period is about a tempo long, every pulse lands at the same place in the epoch,
    run 48398511615.) Returns the head it chose, or None after `tries` pulses: then submit
    anyway (it never blocks for long)."""
    if items is None:
        import bittensor as bt  # lazy: Real mode only

        S = bt.storage.SubtensorModule
        items = {
            "round": bt.storage.Drand.LastStoredRound,
            "last_epoch": S.LastEpochBlock,
            "tempo": S.Tempo,
        }
    lo, hi = TOO_CLOSE_TO_EPOCH
    for _ in range(tries):
        await after_drand_pulse(client, items["round"], sleep=sleep, clock=clock)
        pulse_at = clock()
        head = int(await client.block())
        last = int(await client.query(items["last_epoch"], [netuid]) or 0)
        tempo = int(await client.query(items["tempo"], [netuid]) or 0)
        left = tempo - (head - last)
        if not (tempo and lo <= left <= hi):
            return head
        # too close to the epoch: let it run (LastEpochBlock moves), then go if the pulse
        # is still recent
        began = False
        while not began and clock() - pulse_at < PAST_PULSE_S:
            await sleep(POLL_S)
            began = int(await client.query(items["last_epoch"], [netuid]) or 0) != last
        if began and clock() - pulse_at < PAST_PULSE_S:
            return int(await client.block())
    return None
