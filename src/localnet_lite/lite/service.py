"""Start, stop and inspect the lnl-state service (`lnl up` / `lnl down` / `lnl status`).

`lnl up` is the only command allowed to leave a process running (CLAUDE.md rule b). The
service's pid, address and network label live in <state dir>/state.json, its log in
<state dir>/lnl-state.log.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

from . import wire


@dataclass
class Running:
    pid: int
    host: str
    port: int
    network: str
    block_time: float
    started_at: float


def read_state(state_dir: Path) -> Running | None:
    try:
        info = json.loads((state_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        # missing, half-written, or (Windows) momentarily locked while lnl-state replaces
        # it atomically: not readable *yet*; callers poll
        return None
    return Running(
        int(info["pid"]),
        info["host"],
        int(info["port"]),
        info["network"],
        float(info["block_time"]),
        float(info["started_at"]),
    )


def call(run: Running, op: str, timeout: float = 5.0, **args) -> object:
    """One request/response to the service (blocking; for the CLI)."""
    with socket.create_connection((run.host, run.port), timeout=timeout) as s:
        f = s.makefile("rwb")
        f.write(wire.encode({"id": 1, "op": op, "args": args}))
        f.flush()
        resp = wire.decode(f.readline())
    if not resp.get("ok"):
        raise RuntimeError(resp.get("error"))
    return resp.get("result")


def alive(run: Running) -> bool:
    if not psutil.pid_exists(run.pid):
        return False
    try:
        call(run, "info", timeout=2)
        return True
    except OSError:
        return False


def up(
    state_dir: Path,
    block_time: float | None = None,
    timeout: float = 15.0,
    fork: Path | None = None,
    fork_commit_reveal: str = "mainnet",
) -> tuple[Running, float]:
    """Start lnl-state detached; returns (service, seconds until it answered). With `fork`,
    the chain starts from that capture (lnl fork); a chain already running is stopped first."""
    existing = read_state(state_dir)
    if existing is not None and alive(existing):
        if fork is None:
            return existing, 0.0
        down(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "state.json").unlink(missing_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "localnet_lite.lite.server",
        "--port",
        "0",
        "--state-dir",
        str(state_dir),
    ]
    if block_time is not None:
        cmd += ["--block-time", str(block_time)]
    if fork is not None:
        cmd += ["--fork", str(Path(fork).resolve()), "--fork-commit-reveal", fork_commit_reveal]
    log = open(state_dir / "lnl-state.log", "ab")  # noqa: SIM115 (handed to the child)
    kwargs: dict = {
        "stdout": log,
        "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    t0, spawned_at = time.perf_counter(), time.time()
    proc = subprocess.Popen(cmd, **kwargs)
    log.close()
    while time.perf_counter() - t0 < timeout:
        run = read_state(state_dir)
        # Not `run.pid == proc.pid`: on Windows a venv's python.exe is a redirector that
        # starts the real interpreter as a child, so the server's own pid differs.
        if run is not None and run.started_at >= spawned_at - 1 and alive(run):
            return run, time.perf_counter() - t0
        if proc.poll() is not None:
            raise RuntimeError(
                f"lnl-state exited with {proc.returncode}; see {state_dir / 'lnl-state.log'}"
            )
        time.sleep(0.05)
    proc.kill()
    raise RuntimeError(f"lnl-state did not start within {timeout:.0f}s")


def down(state_dir: Path, timeout: float = 10.0) -> bool:
    """Stop the service cleanly (then forcefully). True if one was running."""
    run = read_state(state_dir)
    if run is None:
        return False
    with contextlib.suppress(OSError):
        call(run, "shutdown", timeout=2)
    deadline = time.monotonic() + timeout
    while psutil.pid_exists(run.pid) and time.monotonic() < deadline:
        try:
            if psutil.Process(run.pid).status() == psutil.STATUS_ZOMBIE:
                break
        except psutil.NoSuchProcess:
            break
        time.sleep(0.05)
    if psutil.pid_exists(run.pid):
        try:
            p = psutil.Process(run.pid)
            if "localnet_lite.lite.server" in " ".join(p.cmdline()):
                p.kill()
                p.wait(5)
        except psutil.Error:
            pass
    (state_dir / "state.json").unlink(missing_ok=True)
    return True


def status(state_dir: Path) -> dict | None:
    run = read_state(state_dir)
    if run is None or not alive(run):
        return None
    stats = dict(call(run, "stats"))  # type: ignore[arg-type]
    stats.update(pid=run.pid, address=f"{run.host}:{run.port}", network=run.network)
    return stats


def env_hint(run: Running) -> str:
    return "LNL_MODE=lite" + (
        ""
        if Path(".lnl") == Path(os.environ.get("LNL_HOME", ".lnl"))
        else f" LNL_HOME={os.environ['LNL_HOME']}"
    )
