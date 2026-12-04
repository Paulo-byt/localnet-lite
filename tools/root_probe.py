"""Can anyone stake on root (netuid 0) on this chain? (Phase 8B, LIMITATIONS B12)

    python tools/root_probe.py ws://127.0.0.1:9944        # the official localnet
    LNL_MODE=lite python tools/root_probe.py lite          # Lite

The coinbase injects TAO and alpha into a subnet's pool as liquidity only in proportion to
root's TAO (`root_proportion`). With no root stake there is no injection. This reads
SubtokenEnabled[0] and SubnetTAO[0], then tries to stake 10 TAO on root from //Alice, and
prints one JSON line with the outcome.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys


async def main(target: str) -> int:
    import bittensor as bt

    import localnet_lite
    from localnet_lite.dev_keys import dev_wallet

    os.environ["LNL_MODE"] = "real" if target != "lite" else "lite"
    if target != "lite":
        os.environ["LNL_REAL_ENDPOINT"] = target
    S = bt.storage.SubtensorModule
    alice = dev_wallet("alice")
    async with localnet_lite.connect() as c:
        before = {
            "SubtokenEnabled[0]": await c.query(S.SubtokenEnabled, [0]),
            "SubnetTAO[0]": int(await c.query(S.SubnetTAO, [0]) or 0),
        }
        try:
            r = await c.execute(
                bt.AddStake(
                    hotkey_ss58=alice.hotkey.ss58_address,
                    netuid=0,
                    amount_tao=10,
                    slippage_protection=False,
                ),
                alice,
            )
            outcome = "ok" if r.success else f"refused: {getattr(r.error, 'name', r.message)}"
        except bt.BittensorError as e:
            outcome = f"refused: {getattr(e, 'name', None) or e}"
        after = int(await c.query(S.SubnetTAO, [0]) or 0)
    print(json.dumps({"chain": target, **before, "root stake of 10 TAO": outcome,
                      "SubnetTAO[0] after": after}))  # fmt: skip
    return 0


def run(target: str) -> int:
    if target != "lite":
        return asyncio.run(main(target))
    import tempfile
    from pathlib import Path

    from localnet_lite.lite import service

    home = Path(tempfile.mkdtemp(prefix="lnl-root-"))
    os.environ["LNL_HOME"] = str(home)
    service.up(home, block_time=0.25)
    try:
        return asyncio.run(main(target))
    finally:
        service.down(home)


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:9944"))
