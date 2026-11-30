"""Spike 3 orchestrator: server + 2 concurrent client processes, then verify and measure.

Run: python run_spike.py [--count 200] [--block-time 0.05] [--json out.json]

Starts server.py, creates subnet 1, starts a miner and a validator process at the
same time, waits for both, checks the final shared state is consistent, collects
each process's RSS, shuts the server down, and checks no process is left running.
Exit code 0 only if every check passed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import psutil

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from client import StateClient  # noqa: E402

PY = sys.executable


def start_server(block_time: float) -> tuple[subprocess.Popen, int]:
    proc = subprocess.Popen(
        [PY, str(HERE / "server.py"), "--port", "0", "--block-time", str(block_time)],
        stdout=subprocess.PIPE,
        text=True,
        cwd=HERE,
    )
    line = proc.stdout.readline().strip()  # type: ignore[union-attr]
    if not line.startswith("LISTENING "):
        proc.kill()
        raise RuntimeError(f"server did not start: {line!r}")
    return proc, int(line.split()[1])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--block-time", type=float, default=0.05)
    ap.add_argument("--json", type=Path)
    ap.add_argument(
        "--allow-no-interleave",
        action="store_true",
        help="don't fail if the validator never saw a partial miner set (timing-dependent)",
    )
    args = ap.parse_args()

    t_start = time.perf_counter()
    procs: list[subprocess.Popen] = []
    checks: dict[str, bool] = {}
    reports: dict[str, dict] = {}
    try:
        server, port = start_server(args.block_time)
        procs.append(server)
        startup_s = time.perf_counter() - t_start
        with StateClient(port) as admin:
            netuid = admin.call("create_subnet", owner="owner-coldkey")["netuid"]

        clients = {
            role: subprocess.Popen(
                [
                    PY,
                    str(HERE / "client.py"),
                    "--port",
                    str(port),
                    "--role",
                    role,
                    "--netuid",
                    str(netuid),
                    "--count",
                    str(args.count),
                ],
                stdout=subprocess.PIPE,
                text=True,
                cwd=HERE,
            )
            for role in ("miner", "validator")
        }
        procs += clients.values()
        for role, p in clients.items():
            out, _ = p.communicate(timeout=120)
            checks[f"{role} exited 0"] = p.returncode == 0
            reports[role] = json.loads(out.strip().splitlines()[-1])

        with StateClient(port) as admin:
            mg = admin.call("metagraph", netuid=netuid)
            reports["server"] = admin.call("stats")
            neurons = mg["neurons"].values()
            miners = [n for n in neurons if n["hotkey"].startswith("miner-")]
            vuid = next(u for u, n in mg["neurons"].items() if n["hotkey"] == "validator-hk")
            row = mg["weights"].get(vuid, {})
            checks["all miners registered once"] = len(miners) == args.count
            checks["uids unique and dense"] = sorted(map(int, mg["neurons"])) == list(
                range(args.count + 1)
            )
            checks["every miner served an axon"] = all(n["axon"] for n in miners)
            # Interleaving is a measurement, not a correctness invariant: with few ops the
            # miner can finish before the validator's first read. Tests opt out of it.
            interleaved = reports["validator"]["distinct_counts"] > 1
            if not args.allow_no_interleave:
                checks["validator read state mid-write (interleaved)"] = interleaved
            checks["latest weights cover what validator saw"] = (
                len(row) == reports["validator"]["max_miners_seen"]
            )
            # an empty row is consistent when the validator saw no miners yet (checked above;
            # windows CI run 46415243862 finished the whole small run in 0.39 s)
            checks["weights normalised"] = not row or abs(sum(row.values()) - 1.0) < 1e-9
            checks["block clock advanced"] = mg["block"] > 0
            admin.call("shutdown")
        server.wait(timeout=10)
        checks["server exited cleanly"] = server.returncode == 0
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=10)
    time.sleep(0.2)
    checks["no process left running"] = not any(psutil.pid_exists(p.pid) for p in procs)

    total = time.perf_counter() - t_start
    rows = [
        ("server (state + clock)", reports.get("server", {})),
        ("miner process", reports.get("miner", {})),
        ("validator process", reports.get("validator", {})),
    ]
    print(
        f"Python {sys.version.split()[0]} on {sys.platform}; {args.count} ops/role; "
        f"server ready in {startup_s * 1000:.0f} ms; whole run {total:.2f} s"
    )
    print("\n| Process | RSS at end (MB) | Peak RSS (MB) | Calls | p50 ms | p99 ms |")
    print("|---|---|---|---|---|---|")
    for name, r in rows:
        print(
            f"| {name} | {r.get('rss_mb', '?')} | {r.get('peak_rss_mb', '?')} | "
            f"{r.get('calls', r.get('ops', '?'))} | {r.get('p50_ms', '-')} | "
            f"{r.get('p99_ms', '-')} |"
        )
    peak_sum = sum(r.get("peak_rss_mb", 0) for _, r in rows)
    print(f"\nSum of peaks: {peak_sum:.1f} MB")
    print("\n| Check | Result |\n|---|---|")
    for k, v in checks.items():
        print(f"| {k} | {'PASS' if v else 'FAIL'} |")
    if args.json:
        args.json.write_text(
            json.dumps({"reports": reports, "checks": checks, "startup_s": startup_s}, indent=2)
        )
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
