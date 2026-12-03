"""CI drill: Real mode recovers when its port forwarder dies or stalls mid-session.

    python tools/real_link_drill.py --node 127.0.0.1:9944 --delay-ms 150

Needs a running official localnet (scripts/ci_start_localnet.sh) and the sdk extra. Plays
`lnl up --real` without a codespace: the delay proxy (tools/delay_proxy.py, 150 ms each way
like the codespace link) is started as the forwarder and recorded in <LNL_HOME>/real.json
with its command, exactly as `lnl up --real` records `gh codespace ports forward`. Then:

1. connect() and read the chain: works;
2. kill the forwarder, connect() and read: recovers (the forwarder is restarted);
3. stall the forwarder (suspend it: its port accepts connections, nothing answers, as in
   the live failure), connect() and read: recovers;
4. kill it, then `python -m localnet_lite.real_setup`: exits 0;
5. stall it, then `lnl parity scenarios/basic.yaml`: PARITY.

Prints one line per step; exits 1 on the first failure. Leaves nothing running.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from localnet_lite import real  # noqa: E402

PORT = 19955


def tree(pid: int) -> list[psutil.Process]:
    p = psutil.Process(pid)
    return [p, *p.children(recursive=True)]


def stall(state: Path) -> None:
    for p in tree(real.read_state(state).forward_pid):
        p.suspend()


def kill(state: Path) -> None:
    real._kill(real.read_state(state).forward_pid)


async def read_block() -> int:
    import bittensor as bt

    import localnet_lite

    async with localnet_lite.connect() as client:
        return int(await client.query(bt.storage.System.Number))


async def stays_connected(state: Path) -> str:
    """D19: ONE client, connected once, reading and waiting for blocks for ~2 minutes while
    the forwarder is killed (at ~15 s) and then stalled (at ~60 s). It must carry on: block
    numbers keep rising after each, with no reconnect by the caller."""
    import bittensor as bt

    import localnet_lite

    async with localnet_lite.connect() as client:
        t0 = time.monotonic()
        first = await client.block()
        marks: dict[str, int] = {}
        last = first
        while time.monotonic() - t0 < 120:
            await client.wait_for_block(timeout=180)
            last = int(await client.query(bt.storage.System.Number))
            elapsed = time.monotonic() - t0
            if elapsed > 15 and "killed" not in marks:
                kill(state)
                marks["killed"] = last
            elif elapsed > 60 and "stalled" not in marks:
                stall(state)
                marks["stalled"] = last
        if not (marks.get("stalled", last) < last and marks["killed"] < marks["stalled"]):
            raise RuntimeError(f"blocks didn't advance after each disruption: {marks}, {last}")
        return (
            f"block {first} -> {last} in {time.monotonic() - t0:.0f} s on one connection; "
            f"killed at block {marks['killed']}, stalled at {marks['stalled']}; "
            f"forwarder restarts so far: {real.read_state(state).link_restarts}"
        )


def step(n: int, what: str, fn) -> None:
    t0 = time.monotonic()
    try:
        detail = fn()
    except Exception as e:
        print(f"{n}. {what}: FAILED after {time.monotonic() - t0:.1f} s: {type(e).__name__}: {e}")
        raise SystemExit(1) from None
    print(f"{n}. {what}: ok in {time.monotonic() - t0:.1f} s ({detail})", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", default="127.0.0.1:9944")
    ap.add_argument("--delay-ms", default="150")
    a = ap.parse_args()
    state = Path(tempfile.mkdtemp(prefix="lnl-drill-"))
    os.environ.update(LNL_HOME=str(state), LNL_MODE="real")
    os.environ.pop("LNL_REAL_ENDPOINT", None)
    cmd = [sys.executable, str(ROOT / "tools" / "delay_proxy.py"), "--listen", str(PORT),
           "--target", a.node, "--delay-ms", a.delay_ms]  # fmt: skip
    run = real.RealRun(
        codespace="drill", repo="-", endpoint=f"ws://127.0.0.1:{PORT}",
        forward_pid=real.spawn_detached(cmd, state / "real-forward.log"),
        local_ports=(PORT, PORT + 1), machine="ci", created=False, started_at=time.time(),
        forward_cmd=cmd,
    )  # fmt: skip
    real._write_state(state, run)
    try:
        deadline = time.monotonic() + 30
        while not real.rpc_ready(run.endpoint):
            if time.monotonic() > deadline:
                print("the proxy never answered")
                return 1
            time.sleep(0.2)

        def restarts() -> str:
            return f"forwarder restarts so far: {real.read_state(state).link_restarts}"

        def block_and_restarts() -> str:
            return f"block {asyncio.run(read_block())}, {restarts()}"

        step(1, "connect and read through the forwarder", block_and_restarts)
        kill(state)
        step(2, "forwarder killed: connect and read", block_and_restarts)
        stall(state)
        step(3, "forwarder stalled: connect and read", block_and_restarts)

        def setup() -> str:
            p = subprocess.run([sys.executable, "-m", "localnet_lite.real_setup"],
                               capture_output=True, text=True, timeout=300)  # fmt: skip
            if p.returncode != 0:
                raise RuntimeError(p.stdout + p.stderr)
            return f"{p.stdout.strip().splitlines()[-1]}; {restarts()}"

        kill(state)
        step(4, "forwarder killed: python -m localnet_lite.real_setup", setup)

        def parity() -> str:
            p = subprocess.run(["lnl", "parity", str(ROOT / "scenarios" / "basic.yaml")],
                               capture_output=True, text=True, timeout=900)  # fmt: skip
            result = [x for x in p.stdout.splitlines() if x.startswith("Result:")]
            if p.returncode != 0 or not result or "PARITY" not in result[0]:
                raise RuntimeError(p.stdout[-3000:] + p.stderr[-2000:])
            return f"{result[0]}; {restarts()}"

        stall(state)
        step(5, "forwarder stalled: lnl parity basic", parity)

        def long_running() -> str:
            return asyncio.run(stays_connected(state))

        step(6, "one long-running connection: forwarder killed, then stalled, mid-command",
             long_running)  # fmt: skip
        return 0
    finally:
        last = real.read_state(state)
        for pid in {run.forward_pid, last.forward_pid if last else run.forward_pid}:
            for p in tree(pid) if psutil.pid_exists(pid) else []:
                with contextlib.suppress(psutil.Error):
                    p.resume()
            real._kill(pid)


if __name__ == "__main__":
    sys.exit(main())
