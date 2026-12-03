"""What moves a subnet's pool each block on the official localnet? (readiness B1)

    python tools/pool_probe.py ws://127.0.0.1:9944 --blocks 40

Creates a subnet and activates it (StartCall), then reads, at every block for --blocks
blocks, the per-block emission terms run_coinbase.rs writes (SubnetTaoInEmission,
SubnetAlphaInEmission, SubnetExcessTao, SubnetProtocolAlpha) and the pool and price state
(SubnetTAO, SubnetAlphaIn, SubnetAlphaOut, SubnetMovingPrice), for the new subnet and
subnet 1, plus the network-wide gate and weight settings once. One JSON line per block.
Used to port exactly the branches that are active on a localnet.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os

import bittensor as bt

PER_SUBNET = ["SubnetTAO", "SubnetAlphaIn", "SubnetAlphaOut", "SubnetMovingPrice",
              "SubnetTaoInEmission", "SubnetAlphaInEmission", "SubnetAlphaOutEmission",
              "SubnetExcessTao", "SubnetProtocolAlpha", "MinerBurned", "SubnetEmissionEnabled",
              "FirstEmissionBlockNumber", "SubtokenEnabled", "SubnetMovingAlpha"]  # fmt: skip
GLOBAL = ["EmissionGateBar", "EmissionBarRank", "EmissionBarQuantile", "EmissionGateExponent",
          "TaoWeight", "SubnetMovingAlpha", "TotalStake", "BlockEmission"]  # fmt: skip


def plain(v):
    for attr in ("rao", "value", "bits"):
        if hasattr(v, attr):
            return getattr(v, attr)
    return v if isinstance(v, (int, float, str, bool, type(None), list, dict)) else str(v)


async def main(endpoint: str, blocks: int) -> None:
    from localnet_lite.dev_keys import dev_wallet

    os.environ["LNL_MODE"] = "real"
    S = bt.storage.SubtensorModule
    owner = dev_wallet("charlie")
    async with bt.Client(endpoint, fallback_endpoints=[], archive_endpoints=[]) as c:
        r = await c.execute(bt.RegisterSubnet(), owner)
        netuid = int(r.data["netuid"])
        (await c.execute(bt.StartCall(netuid=netuid), owner)).raise_for_failure()
        g = {}
        for name in GLOBAL:
            item = getattr(S, name, None)
            if item is not None:
                try:
                    g[name] = plain(await c.query(item))
                except Exception as e:  # a map, or not there: say so
                    g[name] = f"({type(e).__name__})"
        print(json.dumps({"netuid": netuid, "globals": g}, default=str), flush=True)
        for _ in range(blocks):
            head = await c.block()
            view = await c.at(head)
            row = {"block": head}
            for n in (1, netuid):
                row[n] = {k: plain(await view.query(getattr(S, k), [n])) for k in PER_SUBNET}
            print(json.dumps(row, default=str), flush=True)
            await c.wait_for_block(head + 1, timeout=60)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("endpoint", nargs="?", default="ws://127.0.0.1:9944")
    ap.add_argument("--blocks", type=int, default=40)
    a = ap.parse_args()
    asyncio.run(main(a.endpoint, a.blocks))
