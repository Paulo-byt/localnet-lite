"""In-process mode against server mode: time and memory per scenario (Phase 8D, Part B).

    python tools/inprocess_bench.py [--json bench.json]       # a Markdown table on stdout

Each scenario runs in a fresh Python process per mode, with blocks on demand (block_time
0) in both, so the work is the same and only the transport differs:

- server: the scenario's client process, plus the lnl-state process it starts (a socket);
- in-process: one process, the chain on a thread (lite/inprocess.py).

Memory is the peak of the summed RSS of the process tree, sampled every 20 ms with psutil
(a sampled peak: short spikes between samples are missed). Time is the run's wall time
inside the process: the scenario only, not Python's start-up or importing the SDK.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import subprocess
import sys
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]

ONE = """
import json, sys, time
import bittensor  # imported before the clock starts: the time is the scenario's
from localnet_lite import parity
from localnet_lite.scenario import load
t0 = time.perf_counter()
r = parity.run_lite(load(sys.argv[1]), block_time=0, in_process=sys.argv[2] == "in-process")
print(json.dumps({"seconds": time.perf_counter() - t0, "passed": r["passed"]}))
"""


def tree_rss(p: psutil.Process) -> int:
    total = 0
    for q in [p, *p.children(recursive=True)]:
        with contextlib.suppress(psutil.Error):
            total += q.memory_info().rss
    return total


def measure(scenario: Path, mode: str) -> dict:
    proc = subprocess.Popen(
        [sys.executable, "-c", ONE, str(scenario), mode], stdout=subprocess.PIPE, text=True
    )
    ps, peak = psutil.Process(proc.pid), 0
    while proc.poll() is None:
        with contextlib.suppress(psutil.Error):
            peak = max(peak, tree_rss(ps))
        time.sleep(0.02)
    out = proc.stdout.read() if proc.stdout else ""
    proc.wait()
    result = json.loads(out.strip().splitlines()[-1])
    return {"seconds": round(result["seconds"], 2), "passed": result["passed"],
            "peak_mb": round(peak / 2**20, 1)}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=Path, default=None)
    a = ap.parse_args()
    rows = []
    for path in sorted((ROOT / "scenarios").glob("*.yaml")):
        s, i = measure(path, "server"), measure(path, "in-process")
        rows.append({"scenario": path.stem, "server": s, "in_process": i})
    print("| Scenario | Server: seconds | In-process: seconds | Speed-up "
          "| Server: peak MB (2 processes) | In-process: peak MB (1 process) |")  # fmt: skip
    print("|---|---|---|---|---|---|")
    for r in rows:
        s, i = r["server"], r["in_process"]
        print(f"| {r['scenario']} | {s['seconds']} | {i['seconds']} "
              f"| {s['seconds'] / max(i['seconds'], 0.01):.1f}x | {s['peak_mb']} "
              f"| {i['peak_mb']} |")  # fmt: skip
    st = sum(r["server"]["seconds"] for r in rows)
    it = sum(r["in_process"]["seconds"] for r in rows)
    print(f"\nAll {len(rows)} scenarios: server {st:.1f} s, in-process {it:.1f} s "
          f"({st / max(it, 0.01):.1f}x).")  # fmt: skip
    if a.json:
        a.json.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    failed = [
        r["scenario"] for r in rows if not (r["server"]["passed"] and r["in_process"]["passed"])
    ]
    if failed:
        print(f"FAILED: {failed}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
