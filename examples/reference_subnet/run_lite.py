"""Run the reference subnet on Lite mode as separate OS processes, and measure RAM.

    python -m examples.reference_subnet.run_lite [--rounds 2] [--block-time 0.02] [--json out]

1. `lnl up` (lnl-state) in a temporary LNL_HOME;
2. owner process: create + activate the subnet (prints the netuid);
3. miner process: register, publish ip:port, serve signed HTTP (runs until stopped);
4. validator process: N rounds of metagraph -> query miner -> score -> SetWeights;
5. stop the miner, `lnl down`, and check that nothing is left running and nothing was
   written to the (temporary) home directory, e.g. ~/.bittensor.

While it runs, a sampler records each role's process-tree RSS every 20 ms (on Windows also
the OS-recorded peak working set). Totals: `peak_sum_mb` (sum of each role's own peak, an
upper bound) and `peak_concurrent_mb` (the highest simultaneous total seen).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil

from localnet_lite.lite import service

REPO = Path(__file__).resolve().parents[2]


def _tree_rss(pid: int) -> tuple[int, int]:
    """(current RSS, OS peak) of a process and its children, in bytes."""
    try:
        procs = [psutil.Process(pid)]
        procs += procs[0].children(recursive=True)
    except psutil.Error:
        return 0, 0
    cur = peak = 0
    for p in procs:
        try:
            mi = p.memory_info()
        except psutil.Error:
            continue
        cur += mi.rss
        peak += getattr(mi, "peak_wset", mi.rss)
    return cur, peak


class Sampler(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.roles: dict[str, int] = {}
        self.peak: dict[str, int] = {}
        self.concurrent = 0
        self.stop = threading.Event()

    def watch(self, role: str, pid: int) -> None:
        self.roles[role] = pid

    def run(self) -> None:
        while not self.stop.is_set():
            total = 0
            for role, pid in list(self.roles.items()):
                cur, os_peak = _tree_rss(pid)
                total += cur
                self.peak[role] = max(self.peak.get(role, 0), cur, os_peak)
            self.concurrent = max(self.concurrent, total)
            time.sleep(0.02)


def _env(home: Path, lnl_home: Path, netuid: int | None = None) -> dict:
    env = {
        **os.environ,
        "LNL_MODE": "lite",
        "LNL_HOME": str(lnl_home),
        "PYTHONPATH": str(REPO) + os.pathsep + os.environ.get("PYTHONPATH", ""),
        # any SDK or user-level write lands in the temporary home, where we check for it
        "HOME": str(home),
        "USERPROFILE": str(home),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",  # children's prints reach our pipes immediately
    }
    if netuid is not None:
        env["LNL_NETUID"] = str(netuid)
    return env


def run(rounds: int = 2, block_time: float = 0.02, timeout: float = 240) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="lnl-e2e-"))
    home, lnl_home = tmp / "home", tmp / "lnl"
    home.mkdir()
    sampler = Sampler()
    procs: list[subprocess.Popen] = []
    out: dict = {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "rounds": rounds,
        "block_time": block_time,
    }
    t0 = time.perf_counter()
    try:
        chain, up_s = service.up(lnl_home, block_time=block_time)
        out["lnl_up_seconds"] = round(up_s, 2)
        sampler.watch("lnl-state", chain.pid)
        sampler.start()
        py = [sys.executable, "-m"]
        owner = subprocess.run(
            [*py, "examples.reference_subnet.owner"],
            env=_env(home, lnl_home),
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=REPO,
        )
        out["owner"] = (owner.stdout + owner.stderr).strip()[-500:]
        m = re.search(r"subnet (\d+) created", owner.stdout)
        if owner.returncode != 0 or not m:
            raise RuntimeError(f"owner failed: {out['owner']}")
        netuid = int(m.group(1))
        out["netuid"] = netuid
        miner = subprocess.Popen(
            [*py, "examples.reference_subnet.miner", "--port", "0"],
            env=_env(home, lnl_home, netuid),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=REPO,
        )
        procs.append(miner)
        sampler.watch("miner", miner.pid)
        lines: queue.Queue[str] = queue.Queue()
        threading.Thread(
            target=lambda: [lines.put(x) for x in miner.stdout], daemon=True
        ).start()  # never block on a child's pipe: read it on a thread, wait with a deadline
        seen: list[str] = []
        deadline = time.monotonic() + timeout
        while not any("serving" in x for x in seen):
            if time.monotonic() > deadline or miner.poll() is not None:
                raise RuntimeError("miner did not start: " + "".join(seen)[-800:])
            with contextlib.suppress(queue.Empty):
                seen.append(lines.get(timeout=0.5))
        out["miner"] = seen[-1].strip()
        validator = subprocess.Popen(
            [
                *py,
                "examples.reference_subnet.validator",
                "--rounds",
                str(rounds),
                "--blocks-per-round",
                "2",
            ],
            env=_env(home, lnl_home, netuid),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=REPO,
        )
        procs.append(validator)
        sampler.watch("validator", validator.pid)
        vout, _ = validator.communicate(timeout=timeout)
        out["validator"] = vout.strip()[-1500:]
        out["validator_exit"] = validator.returncode
        out["rounds_with_weights_set"] = vout.count("'set_weights': True")
        out["status"] = service.status(lnl_home)
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()
        time.sleep(0.1)
        sampler.stop.set()
        service.down(lnl_home)
        out["seconds"] = round(time.perf_counter() - t0, 1)
    time.sleep(0.3)
    leftovers = [
        p.pid
        for p in procs
        if psutil.pid_exists(p.pid) and psutil.Process(p.pid).status() != psutil.STATUS_ZOMBIE
    ]
    servers = [
        p.pid
        for p in psutil.process_iter(["cmdline"])
        if "localnet_lite.lite.server" in " ".join(p.info.get("cmdline") or [])
        and str(lnl_home) in " ".join(p.info.get("cmdline") or [])
    ]
    out["leftover_processes"] = leftovers + servers
    out["home_writes"] = sorted(str(p.relative_to(home)) for p in home.rglob("*"))
    mb = 1024**2
    out["peak_rss_mb"] = {k: round(v / mb, 1) for k, v in sampler.peak.items()}
    out["peak_sum_mb"] = round(sum(sampler.peak.values()) / mb, 1)
    out["peak_concurrent_mb"] = round(sampler.concurrent / mb, 1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--block-time", type=float, default=0.02)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    out = run(args.rounds, args.block_time)
    print(json.dumps({k: v for k, v in out.items() if k not in {"validator", "owner"}}, indent=2))
    if args.json:
        args.json.write_text(json.dumps(out, indent=2), encoding="utf-8")
    ok = (
        out.get("rounds_with_weights_set") == args.rounds
        and not out["leftover_processes"]
        and not out["home_writes"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
