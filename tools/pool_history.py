"""Block by block, what the coinbase did to a scenario's subnet on the official localnet.
(Phase 8 A, the staking gap: docs/evidence/staking_gap.md)

    python tools/pool_history.py ws://127.0.0.1:9944 parity-basic.json

Reads the Real run in an `lnl parity --json` file (its netuid, its registration block and the
block its state was read at). Then, for every block from the registration to that block,
reads the chain's own state AT that block (the node keeps past state): the pool (SubnetTAO,
SubnetAlphaIn), the per-block emission terms run_coinbase.rs writes (SubnetExcessTao,
SubnetTaoInEmission, SubnetAlphaInEmission, SubnetProtocolAlpha), the moving price, and
root's TAO. One JSON line per block, with the change from the block before.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import bittensor as bt

S = bt.storage.SubtensorModule
PER_SUBNET = ["SubnetTAO", "SubnetAlphaIn", "SubnetExcessTao", "SubnetTaoInEmission",
              "SubnetAlphaInEmission", "SubnetProtocolAlpha", "SubnetMovingPrice",
              "FirstEmissionBlockNumber"]  # fmt: skip


def plain(v):
    if isinstance(v, dict) and "bits" in v:
        return v["bits"]
    for attr in ("rao", "bits"):
        if hasattr(v, attr):
            return getattr(v, attr)
    return v if isinstance(v, (int, float, str, bool, type(None))) else str(v)


async def main(endpoint: str, parity_json: str) -> None:
    real = json.loads(Path(parity_json).read_text(encoding="utf-8"))["real"]
    netuid, base = int(real["netuid"]), int(real["base_block"])
    end = int((real.get("observed") or {}).get("block") or base)
    print(json.dumps({"netuid": netuid, "from": base, "to": end}), flush=True)
    prev: dict = {}
    async with bt.Client(endpoint, fallback_endpoints=[], archive_endpoints=[]) as c:
        for block in range(base, end + 1):
            row = {"block": block, "offset": block - base}
            for name in PER_SUBNET:
                row[name] = plain(await c.query(getattr(S, name), [netuid], block=block))
            row["root_SubnetTAO"] = plain(await c.query(S.SubnetTAO, [0], block=block))
            for name in ("SubnetTAO", "SubnetAlphaIn", "SubnetProtocolAlpha"):
                if isinstance(row[name], int) and isinstance(prev.get(name), int):
                    row["d_" + name] = row[name] - prev[name]
            print(json.dumps(row, default=str), flush=True)
            prev = row


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("endpoint")
    ap.add_argument("parity_json")
    a = ap.parse_args()
    asyncio.run(main(a.endpoint, a.parity_json))
