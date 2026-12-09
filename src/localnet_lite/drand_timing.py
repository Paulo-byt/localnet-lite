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
