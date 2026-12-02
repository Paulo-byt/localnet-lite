"""Prepare the Real-mode localnet the way Lite starts: owner hyperparameter calls allowed.

    LNL_MODE=real python -m localnet_lite.real_setup

On the official localnet, AdminFreezeWindow is 10 at tempo 10, so an owner's hyperparameter
call (such as turning commit-reveal off, which the reference owner does) is rejected in
every block but the epoch block. Root (//Alice, the localnet's sudo key) sets it to 0, as
the capture, the scenario runner and Lite itself do (DECISIONS.md D8). The chain restarts
from block 0 whenever the codespace starts, so run this once after each `lnl up --real`.
Dev keys only, so this refuses anything but LNL_MODE=real.
"""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Any

from .dev_keys import dev_wallet


async def open_admin_window(client: Any) -> dict:
    """Set AdminFreezeWindow to 0 as root if it isn't already; returns what was done."""
    import bittensor as bt  # here, so the LNL_MODE guard in main() works without the SDK

    before = int(await client.query(bt.storage.SubtensorModule.AdminFreezeWindow) or 0)
    if before == 0:
        return {"what": "AdminFreezeWindow is already 0", "ok": True}
    alice = dev_wallet("alice", allow_any_network=True)
    inner = await client.compose(bt.calls.AdminUtils.sudo_set_admin_freeze_window(0))
    r = await client.submit_call(bt.calls.Sudo.sudo(call=inner), alice)
    out = {"what": f"root (//Alice): AdminFreezeWindow {before} -> 0", "ok": r.success}
    if not r.success:
        out["error"] = getattr(r.error, "name", None) or r.message
    return out


async def _main() -> int:
    import localnet_lite

    async with localnet_lite.connect() as client:
        result = await open_admin_window(client)
    print(result["what"] + ("" if result["ok"] else f" FAILED: {result.get('error')}"))
    return 0 if result["ok"] else 1


def main() -> int:
    if os.environ.get("LNL_MODE", "").strip().lower() != "real":
        print("real_setup only runs with LNL_MODE=real (it uses //Alice, a public dev key)")
        return 2
    try:
        return asyncio.run(_main())
    except Exception as e:  # one plain line; the traceback goes to the log
        from .errors import report

        report(e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
