"""Probe the Real-mode link (`gh codespace ports forward`) over time; prints one JSON per check.

    LNL_MODE=real python tools/forwarder_probe.py --gaps 0,60,120,300,600 --idle-ws 120 --restart

Run after `lnl up --real`. At each checkpoint (after waiting `gap` seconds with no traffic
through the forwarder) it records, independently:
- http: a JSON-RPC POST (what `lnl up --real` waits on), with its latency;
- ws:   a raw WebSocket handshake plus one request, 10 s handshake timeout (the SDK's);
- sdk:  `localnet_lite.connect()` and one storage read, as real_setup does;
- the forwarder: alive or not, whether the local port is still listening, and its log tail.
Then optionally an open WebSocket left idle for `--idle-ws` seconds before one more request,
and `--restart`: kill the forwarder, start a new one, and time its first good answer.
Used for docs/evidence/real_forwarder_investigation.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import psutil
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from localnet_lite import _connect, real

REQ = json.dumps({"id": 1, "jsonrpc": "2.0", "method": "chain_getHeader", "params": []})


def timed(fn):
    t0 = time.monotonic()
    try:
        out = fn()
        return {"ok": bool(out), "s": round(time.monotonic() - t0, 2)}
    except Exception as e:  # recorded, not raised: this is a probe
        return {
            "ok": False,
            "s": round(time.monotonic() - t0, 2),
            "error": f"{type(e).__name__}: {e}",
        }


async def ws_once(endpoint: str) -> bool:
    async with websockets.connect(endpoint, open_timeout=10) as ws:
        await ws.send(REQ)
        return "number" in await asyncio.wait_for(ws.recv(), 10)


async def sdk_once() -> bool:
    import bittensor as bt

    async with _connect.connect() as client:
        return (await client.query(bt.storage.System.Number)) is not None


def listening(port: int) -> list[int]:
    return sorted(
        {
            c.pid
            for c in psutil.net_connections("tcp")
            if c.laddr.port == port and c.status == "LISTEN"
        }
    )


def checkpoint(label: str, state_dir: Path) -> dict:
    run = real.read_state(state_dir)
    log = (state_dir / "real-forward.log").read_text(encoding="utf-8", errors="replace")
    rec = {
        "at": label,
        "forwarder_pid": run.forward_pid,
        "forwarder_alive": real._alive(run.forward_pid),
        "listening_pids": listening(run.local_ports[0]),
        "http": timed(lambda: real.rpc_ready(run.endpoint, timeout=10)),
        "ws": timed(lambda: asyncio.run(ws_once(run.endpoint))),
        "sdk": timed(lambda: asyncio.run(sdk_once())),
        "log_tail": log.strip().splitlines()[-3:],
    }
    print(json.dumps(rec), flush=True)
    return rec


async def idle_ws(endpoint: str, idle: float) -> dict:
    async with websockets.connect(endpoint, open_timeout=10) as ws:
        await ws.send(REQ)
        await ws.recv()
        await asyncio.sleep(idle)
        t0 = time.monotonic()
        try:
            await ws.send(REQ)
            ok = "number" in await asyncio.wait_for(ws.recv(), 15)
            return {"ok": ok, "s": round(time.monotonic() - t0, 2)}
        except Exception as e:
            return {"ok": False, "s": round(time.monotonic() - t0, 2), "error": repr(e)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gaps", default="0,60,120,300,600")
    ap.add_argument("--idle-ws", type=float, default=0)
    ap.add_argument("--restart", action="store_true")
    a = ap.parse_args()
    state_dir = _connect.state_dir()
    for gap in [float(g) for g in a.gaps.split(",") if g]:
        time.sleep(gap)
        checkpoint(f"after {gap:.0f} s idle", state_dir)
    run = real.read_state(state_dir)
    if a.idle_ws:
        r = asyncio.run(idle_ws(run.endpoint, a.idle_ws))
        print(json.dumps({"at": f"open websocket idle {a.idle_ws:.0f} s", **r}), flush=True)
    if a.restart:
        real._kill(run.forward_pid)
        t0 = time.monotonic()
        pid = real._spawn_forwarder(real.gh_path(), run.codespace, run.local_ports,
                                    state_dir / "real-forward.log")  # fmt: skip
        run.forward_pid = pid
        real._write_state(state_dir, run)
        first = None
        while time.monotonic() - t0 < 60:
            if real.rpc_ready(run.endpoint, timeout=3):
                first = round(time.monotonic() - t0, 2)
                break
            time.sleep(0.25)
        print(json.dumps({"at": "forwarder restarted", "first_answer_s": first}), flush=True)
        checkpoint("after restart", state_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
