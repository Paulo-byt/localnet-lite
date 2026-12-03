"""Soak test: Lite + the reference miner and validator for N minutes; memory must stay flat.

    python tools/soak.py --minutes 60 --json soak.json --markdown soak.md

Starts the Lite chain (0.25 s blocks, as captured), the reference owner, miner and a
validator that runs until stopped, as separate processes (examples/reference_subnet/
run_lite.py's helpers). Every --every seconds it samples each process tree's RSS. After a
warm-up of --warmup minutes it fits a least-squares line per process and fails if:

- a process grows more than --max-growth-mb from the warm-up's end to the run's end
  (median of the first 3 samples vs the last 3, so one noisy sample can't fail it), or
- its slope exceeds --max-slope-mb-h, or
- the validator stopped setting weights (no "weights set" in the last 5 minutes), or
- anything is left running afterwards.

Writes the samples and the verdict as JSON and as a Markdown table. Exits 1 on failure.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import platform
import queue
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "src"))
from examples.reference_subnet.run_lite import _env, _tree_rss  # noqa: E402
from localnet_lite.lite import service  # noqa: E402

MB = 1024**2


def alive(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def slope_per_hour(xs: list[float], ys: list[float]) -> float:
    """Least-squares slope, in y units per hour (x in minutes)."""
    if len(xs) < 2:
        return 0.0
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return (
        0.0
        if den == 0
        else 60 * sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / den
    )


def count_weights(lines: list[tuple[float, str]]) -> int:
    return sum("weights set" in ln for _, ln in lines)


def judge(samples: list[dict], roles: list[str], a) -> dict:
    after = [s for s in samples if s["minute"] >= a.warmup]
    verdict: dict = {"roles": {}, "ok": True, "reasons": []}
    for role in roles:
        xs = [s["minute"] for s in after]
        ys = [s["rss_mb"][role] for s in after]
        if len(ys) < 2:
            verdict["ok"] = False
            verdict["reasons"].append(f"{role}: too few samples after the warm-up")
            continue
        start, end = statistics.median(ys[:3]), statistics.median(ys[-3:])
        growth, slope = round(end - start, 1), round(slope_per_hour(xs, ys), 2)
        ok = growth <= a.max_growth_mb and slope <= a.max_slope_mb_h
        verdict["roles"][role] = {
            "start_mb": round(start, 1),
            "end_mb": round(end, 1),
            "growth_mb": growth,
            "slope_mb_per_h": slope,
            "min_mb": min(ys),
            "max_mb": max(ys),
            "ok": ok,
        }
        if not ok:
            verdict["ok"] = False
            verdict["reasons"].append(f"{role}: grew {growth} MB, slope {slope} MB/h")
    return verdict


def run(a) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="lnl-soak-"))
    home, lnl_home = tmp / "home", tmp / "lnl"
    home.mkdir()
    procs: list[subprocess.Popen] = []
    roles: dict[str, int] = {}
    samples: list[dict] = []
    validator_lines: list[tuple[float, str]] = []
    t0 = time.monotonic()
    out: dict = {
        "minutes": a.minutes,
        "every_s": a.every,
        "warmup_min": a.warmup,
        "platform": f"{platform.system()} {platform.release()}",
        "python": sys.version.split()[0],
        "block_time": a.block_time,
    }
    try:
        chain, _ = service.up(lnl_home, block_time=a.block_time)
        roles["lnl-state"] = chain.pid
        py = [sys.executable, "-m"]
        owner = subprocess.run(
            [*py, "examples.reference_subnet.owner"],
            env=_env(home, lnl_home),
            capture_output=True,
            text=True,
            timeout=300,
            cwd=REPO,
        )
        m = re.search(r"subnet (\d+) created", owner.stdout)
        if owner.returncode != 0 or not m:
            raise RuntimeError(f"owner failed: {owner.stdout}{owner.stderr}")
        netuid = int(m.group(1))

        def start(role: str, args: list[str]) -> queue.Queue:
            p = subprocess.Popen(
                [*py, *args],
                env=_env(home, lnl_home, netuid),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                cwd=REPO,
            )
            procs.append(p)
            roles[role] = p.pid
            q: queue.Queue = queue.Queue()
            threading.Thread(target=lambda: [q.put(x) for x in p.stdout], daemon=True).start()
            return q

        mq = start("miner", ["examples.reference_subnet.miner", "--port", "0"])
        deadline = time.monotonic() + 300
        while True:
            with contextlib.suppress(queue.Empty):
                if "serving" in mq.get(timeout=1):
                    break
            if time.monotonic() > deadline:
                raise RuntimeError("the miner didn't start")
        vq = start("validator", ["examples.reference_subnet.validator", "--rounds", "0"])
        end = time.monotonic() + a.minutes * 60
        next_sample = time.monotonic()
        while time.monotonic() < end:
            with contextlib.suppress(queue.Empty):
                while True:
                    validator_lines.append((time.monotonic() - t0, vq.get_nowait().strip()))
            for p in procs:
                if p.poll() is not None:
                    raise RuntimeError(f"a process exited early (pid {p.pid}, code {p.returncode})")
            if time.monotonic() >= next_sample:
                rss = {r: round(_tree_rss(pid)[0] / MB, 1) for r, pid in roles.items()}
                s = {
                    "minute": round((time.monotonic() - t0) / 60, 2),
                    "rss_mb": rss,
                    "total_mb": round(sum(rss.values()), 1),
                    "weights_set_so_far": count_weights(validator_lines),
                }
                samples.append(s)
                print(json.dumps(s), flush=True)
                next_sample += a.every
            time.sleep(0.5)
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()
        service.down(lnl_home)
    time.sleep(0.5)
    pids = [p.pid for p in procs] + [roles.get("lnl-state", -1)]
    left = [pid for pid in pids if alive(pid)]
    out["samples"] = samples
    out["verdict"] = judge(samples, ["lnl-state", "miner", "validator"], a)
    recent = [ln for t, ln in validator_lines if t > (time.monotonic() - t0) - 300]
    out["weights_set_total"] = sum("weights set" in ln for _, ln in validator_lines)
    out["weights_set_last_5_min"] = sum("weights set" in ln for ln in recent)
    if out["weights_set_last_5_min"] == 0:
        out["verdict"]["ok"] = False
        out["verdict"]["reasons"].append("the validator set no weights in the last 5 minutes")
    out["leftover_processes"] = left
    if left:
        out["verdict"]["ok"] = False
        out["verdict"]["reasons"].append(f"left running: {left}")
    return out


def markdown(r: dict) -> str:
    v = r["verdict"]
    lines = [
        f"Soak: {r['minutes']} min on {r['platform']}, Python {r['python']}, "
        f"{r['block_time']} s blocks; sampled every {r['every_s']} s; "
        f"warm-up {r['warmup_min']} min.",
        "",
        f"**{'FLAT' if v['ok'] else 'NOT FLAT'}.** Weights set {r['weights_set_total']} times "
        f"({r['weights_set_last_5_min']} in the last 5 minutes); left running: "
        f"{r['leftover_processes'] or 'nothing'}.",
        "",
        "| Process | after warm-up | at the end | growth | slope | min / max |",
        "|---|---|---|---|---|---|",
    ]
    for role, s in v["roles"].items():
        lines.append(
            f"| {role} | {s['start_mb']} MB | {s['end_mb']} MB | {s['growth_mb']:+} MB | "
            f"{s['slope_mb_per_h']:+} MB/h | {s['min_mb']} / {s['max_mb']} MB |"
        )
    if v["reasons"]:
        lines += ["", "Why not flat: " + "; ".join(v["reasons"])]
    lines += [
        "",
        "| Minute | lnl-state | miner | validator | total | weights set so far |",
        "|---|---|---|---|---|---|",
    ]
    for s in r["samples"]:
        m = s["rss_mb"]
        lines.append(
            f"| {s['minute']:.1f} | {m['lnl-state']} | {m['miner']} | "
            f"{m['validator']} | {s['total_mb']} | {s['weights_set_so_far']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--every", type=float, default=60, help="seconds between samples")
    ap.add_argument("--warmup", type=float, default=2, help="minutes before judging")
    ap.add_argument("--block-time", type=float, default=0.25)
    ap.add_argument("--max-growth-mb", type=float, default=5.0)
    ap.add_argument("--max-slope-mb-h", type=float, default=6.0)
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--markdown", type=Path, default=None)
    a = ap.parse_args()
    r = run(a)
    if a.json:
        a.json.write_text(json.dumps(r, indent=2), encoding="utf-8")
    md = markdown(r)
    if a.markdown:
        a.markdown.write_text(md, encoding="utf-8")
    print(md)
    return 0 if r["verdict"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
