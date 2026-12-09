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
# Pool flake diagnosis run 48378002723: 65 of 65 such rejections landed 2 or 3 blocks before
# the epoch; at every other place, 235 of 235 commits made just after a pulse landed. Run
# 48385489579 (guarding 2 to 3): 22 still landed there, checked a block earlier, since the
# SDK's own reads come between this check and the submission. So the guard is one block
# wider than the danger.
TOO_CLOSE_TO_EPOCH = (2, 4)


async def commit_moment(
    client: Any,
    netuid: int,
    items: dict[str, Any] | None = None,
    tries: int = 3,
    **wait: Any,
) -> bool:
    """Wait for the moment to submit a timelocked weight commit on the official localnet:
    just after a drand pulse, and not 2 to 4 blocks before the subnet's next epoch (then
    wait for the next pulse). True when found within `tries` pulses; False means submit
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
        await after_drand_pulse(client, items["round"], **wait)
        head = int(await client.block())
        last = int(await client.query(items["last_epoch"], [netuid]) or 0)
        tempo = int(await client.query(items["tempo"], [netuid]) or 0)
        left = tempo - (head - last)
        if not (tempo and lo <= left <= hi):
            return True
    return False
