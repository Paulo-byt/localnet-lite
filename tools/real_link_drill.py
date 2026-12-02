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
