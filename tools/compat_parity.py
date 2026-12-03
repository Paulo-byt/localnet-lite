"""Parity for the calls added for real subnets (readiness A3): block_info and the epoch API.

    python tools/compat_parity.py --real ws://127.0.0.1:9944

Needs the sdk extra and a running official localnet. Starts a private Lite chain itself.
Values that can't match between two chains (hashes, times, block numbers) aren't compared;
what the SDK and subnet code rely on is:

- block_info(head): the same header fields, and a Timestamp.set inherent first, whose time
  equals Timestamp.Now at that block on Real;
- SubnetInfoRuntimeApi.get_next_epoch_start_block(netuid) == LastEpochBlock + Tempo, for
  subnets 0 and 1 (and a missing subnet, which reads the storage defaults), checked on each
  chain against its own storage at one pinned block; and the same default for the missing
  subnet on both.

Prints one line per check; exits 1 if any differs. Leaves nothing running.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import tempfile
from pathlib import Path

import bittensor as bt

MISSING = 99


async def facts(client) -> dict:
    head = await client.block()
    info = await client.block_info(head)
    view = await client.at(head)
    out = {
        "header_keys": sorted(info.header),
        "first_extrinsic": (lambda c: f"{c.get('call_module')}.{c.get('call_function')}")(
            (info.extrinsics[0] or {}).get("call") or {}
        ),
        "stamp_matches_now": int(info.timestamp.timestamp() * 1000)
        == int(await view.query(bt.storage.Timestamp.Now)),
        "epochs": {},
    }
    for netuid in (0, 1, MISSING):
        nxt = await view.read("next_epoch_start_block", netuid=netuid)
        last = int(await view.query(bt.storage.SubtensorModule.LastEpochBlock, [netuid]) or 0)
        tempo = int(await view.query(bt.storage.SubtensorModule.Tempo, [netuid]) or 0)
        out["epochs"][netuid] = {
            "next": nxt,
            "last+tempo": (last + tempo) if tempo else None,
            "tempo": tempo,
        }
    return out


async def real_facts(endpoint: str) -> dict:
    async with bt.Client(endpoint, fallback_endpoints=[], archive_endpoints=[]) as c:
        return await facts(c)


async def lite_facts() -> dict:
    import localnet_lite

    async with localnet_lite.connect() as c:
        await c.wait_for_block(await c.block() + 3, timeout=60)
        return await facts(c)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", default="ws://127.0.0.1:9944")
    a = ap.parse_args()
    home = Path(tempfile.mkdtemp(prefix="lnl-compat-"))
    os.environ.update(LNL_MODE="lite", LNL_HOME=str(home))
    from localnet_lite.lite import service

    real = asyncio.run(real_facts(a.real))
    service.up(home, block_time=0.25)
    try:
        lite = asyncio.run(lite_facts())
    finally:
        service.down(home)
    checks = [
        ("block_info header fields", real["header_keys"], lite["header_keys"]),
        ("first extrinsic: timestamp", real["first_extrinsic"], lite["first_extrinsic"]),
        ("block_info time == Timestamp.Now", real["stamp_matches_now"], lite["stamp_matches_now"]),
        ("missing subnet: next epoch start (storage defaults)",
         real["epochs"][MISSING]["next"], lite["epochs"][MISSING]["next"]),
    ] + [
        (f"subnet {n}: Tempo", real["epochs"][n]["tempo"], lite["epochs"][n]["tempo"])
        for n in (0, 1, MISSING)
    ]  # fmt: skip
    bad = 0
    for name, r, li in checks:
        ok = r == li
        bad += not ok
        print(f"{'ok  ' if ok else 'DIFF'} {name}: real {r} | lite {li}")
    for side, f in (("real", real), ("lite", lite)):
        for netuid, e in f["epochs"].items():
            ok = e["next"] == e["last+tempo"]
            bad += not ok
            print(f"{'ok  ' if ok else 'DIFF'} {side} subnet {netuid}: get_next_epoch_start_block "
                  f"{e['next']} == LastEpochBlock + Tempo {e['last+tempo']}")  # fmt: skip
    print("PARITY" if not bad else f"{bad} DIFFERENCES")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
