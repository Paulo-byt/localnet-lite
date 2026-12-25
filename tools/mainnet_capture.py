"""Capture mainnet subnets' latest epochs as fixtures, and replay each through Lite's Yuma.

    python tools/mainnet_capture.py --out DIR [--netuids 1 64 ...] [--pause 0.05]

Read-only: storage queries and runtime API calls at past blocks, on the public endpoints
(finney, with the archive node for past state). Nothing is signed or submitted. Run in
GitHub Actions (.github/workflows/mainnet-capture.yml), not on a laptop (Phase 8C rules).

For each subnet (every one but root, unless --netuids), at its latest epoch block: the
fixture `sn<netuid>.json.gz` (localnet_lite/capture.py), then `replay.compare` against what
the chain stored. `summary.json` lists, per subnet: the block, runtime version, consensus
variant, size, and each output field's match count; and the subnets that couldn't be
captured, with the reason. Reads are sequential with a pause between them, and each subnet
is retried with backoff, so the public endpoints are never hammered.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import sys
import time
from pathlib import Path


async def run(out: Path, netuids: list[int] | None, pause: float, retries: int) -> dict:
    import bittensor as bt

    from localnet_lite import capture, replay

    out.mkdir(parents=True, exist_ok=True)
    summary: dict = {"subnets": [], "failed": [], "started": time.strftime("%Y-%m-%dT%H:%M:%SZ")}
    async with capture.connect_mainnet() as c:
        summary["spec_version"] = int(await c.spec_version())
        summary["head"] = int(await c.block())
        if not netuids:
            added = await c.query_map(bt.storage.SubtensorModule.NetworksAdded, [])
            netuids = sorted(int(k) for k, on in added if on and int(k) != 0)
        summary["attempted"] = len(netuids)
        for netuid in netuids:
            for attempt in range(1, retries + 1):
                try:
                    t0 = time.monotonic()
                    fx = await capture.capture_epoch(c, netuid, pause=pause)
                    raw = json.dumps(fx, separators=(",", ":"), sort_keys=True).encode()
                    gz = gzip.compress(raw, 9, mtime=0)
                    (out / f"sn{netuid}.json.gz").write_bytes(gz)
                    rep = replay.compare(fx)
                    row = {
                        "netuid": netuid,
                        "epoch_block": fx["epoch_block"],
                        "spec_version": fx["spec_version"],
                        "variant": rep.variant,
                        "n": fx["neurons"]["n"],
                        "mechanisms": fx["params"]["mechanisms"],
                        "commit_reveal": fx["params"]["commit_reveal"],
                        "bytes_gz": len(gz),
                        "seconds": round(time.monotonic() - t0, 1),
                        "exact": rep.exact,
                        "fields": {k: [f.equal, f.compared] for k, f in rep.fields.items()},
                        "diffs": {k: f.diffs for k, f in rep.fields.items() if not f.exact},
                        "notes": rep.notes,
                    }
                    summary["subnets"].append(row)
                    mark = "EXACT" if rep.exact else "DIFFERS"
                    where = f"sn{netuid} block {row['epoch_block']} {row['variant']}"
                    print(f"{where}: {mark}", flush=True)
                    break
                except Exception as e:  # report and move on; never stop the whole capture
                    msg = f"{type(e).__name__}: {e}"[:300]
                    print(f"sn{netuid} attempt {attempt}: {msg}", flush=True)
                    if attempt == retries:
                        summary["failed"].append({"netuid": netuid, "reason": msg})
                    else:
                        await asyncio.sleep(5 * attempt)
    summary["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ")
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--netuids", type=int, nargs="*")
    ap.add_argument("--pause", type=float, default=0.05, help="seconds between reads")
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument(
        "--strict", action="store_true",
        help="exit 1 unless every subnet was captured and replays exactly (Upstream watch)",
    )  # fmt: skip
    a = ap.parse_args(argv)
    s = asyncio.run(run(a.out, a.netuids, a.pause, a.retries))
    return verdict(s, a.strict)


def verdict(s: dict, strict: bool) -> int:
    ok = s["subnets"]
    exact = sum(1 for r in ok if r["exact"])
    failed = len(s["failed"])
    print(f"captured {len(ok)} of {s['attempted']}; {exact} replay exactly; failed {failed}")
    if strict:
        return 0 if ok and exact == len(ok) == s["attempted"] else 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
