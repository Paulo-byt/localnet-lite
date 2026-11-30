"""Real mode: the official subtensor localnet in a GitHub Codespace, forwarded to the laptop.

    lnl up --real            # create or resume ONE codespace, forward 9944/9945, wait for RPC
    lnl down --real          # stop the forwarder and the codespace (it keeps its disk)
    lnl down --real --delete # ... and delete the codespace

Everything goes through the GitHub CLI (`gh`), which must be logged in with the
`codespace` scope (`gh auth refresh -h github.com -s codespace`). The codespace is built
from this repository's `.devcontainer/`, which runs the official localnet image pinned to
the digest Lite's defaults were captured from (`localnet_capture.json`).

`lnl up --real` leaves exactly one local process running: `gh codespace ports forward`
(rule b allows that for `lnl up`); its pid lives in <state dir>/real.json. Nothing here
needs Docker or a Rust toolchain on the laptop.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import psutil

DEFAULT_REPO = "Paulo-byt/localnet-lite"
DISPLAY_NAME = "lnl-real"  # how `lnl up --real` recognises its own codespace
IDLE_TIMEOUT = "30m"
DEVCONTAINER = ".devcontainer/devcontainer.json"
REMOTE_PORTS = (9944, 9945)
SCOPE_HINT = "gh auth refresh -h github.com -s codespace"
STOPPED = frozenset({"Shutdown", "ShuttingDown"})
CREATE_TIMEOUT = 1200.0  # seconds
FORWARD_RESTART_PAUSE = 3.0  # seconds before restarting a forwarder that exited

Gh = Callable[[list[str]], str]  # runs `gh <args>`, returns stdout, raises RealModeError


class RealModeError(RuntimeError):
    """A user-facing failure (the message says what to do)."""


@dataclass
class RealRun:
    codespace: str
    repo: str
    endpoint: str
    forward_pid: int
    local_ports: tuple[int, int]
    machine: str
    created: bool
    started_at: float
    seconds_to_available: float = 0.0
    seconds_to_rpc: float = 0.0
    forward_restarts: int = 0  # the forwarder exits while the node is still starting


def repo() -> str:
    return os.environ.get("LNL_REAL_REPO") or DEFAULT_REPO


def gh_path() -> str:
    path = shutil.which("gh")
    if path is None:
        raise RealModeError(
            "Real mode needs the GitHub CLI: install it from https://cli.github.com, then run "
            f"`gh auth login` and `{SCOPE_HINT}`"
        )
    return path


def make_gh(timeout: float = 120.0) -> Gh:
    exe = gh_path()

    def gh(args: list[str]) -> str:
        try:
            p = subprocess.run(
                [exe, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            raise RealModeError(
                f"`gh {' '.join(args[:3])} ...` timed out after {timeout:.0f}s"
            ) from None
        if p.returncode != 0:
            err = (p.stderr or p.stdout).strip()
            if "codespace" in err and "scope" in err:
                raise RealModeError(f"your gh token lacks the `codespace` scope; run: {SCOPE_HINT}")
            raise RealModeError(f"`gh {' '.join(args[:3])}` failed: {err[-600:]}")
        return p.stdout

    return gh


# --- codespace lifecycle -------------------------------------------------------------------


def list_ours(gh: Gh, repo_name: str) -> list[dict]:
    out = gh(
        ["codespace", "list", "--repo", repo_name, "--json", "name,displayName,state,machineName"]
    )
    rows = json.loads(out or "[]")
    return [r for r in rows if r.get("displayName") == DISPLAY_NAME]


def smallest_machine(gh: Gh, repo_name: str) -> str:
    """The machine type with the fewest cores, then the least memory."""
    data = json.loads(gh(["api", f"repos/{repo_name}/codespaces/machines"]) or "{}")
    machines = data.get("machines") or []
    if not machines:
        raise RealModeError(f"GitHub offers no codespace machine types for {repo_name}")
    best = min(machines, key=lambda m: (m.get("cpus", 1 << 30), m.get("memory_in_bytes", 1 << 62)))
    return best["name"]


def create(gh: Gh, repo_name: str, machine: str) -> str:
    out = gh(
        [
            "codespace",
            "create",
            "--repo",
            repo_name,
            "--machine",
            machine,
            "--idle-timeout",
            IDLE_TIMEOUT,
            "--display-name",
            DISPLAY_NAME,
            "--devcontainer-path",
            DEVCONTAINER,
            "--default-permissions",
        ]
    )
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if not lines:
        raise RealModeError("`gh codespace create` printed no codespace name")
    return lines[-1]


def start(gh: Gh, name: str) -> None:
    gh(["api", "-X", "POST", f"user/codespaces/{name}/start"])


def state_of(gh: Gh, repo_name: str, name: str) -> str | None:
    for r in list_ours(gh, repo_name):
        if r["name"] == name:
            return r.get("state")
    return None


def wait_available(
    gh: Gh,
    repo_name: str,
    name: str,
    timeout: float = 900,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    deadline = clock() + timeout
    state = None
    while clock() < deadline:
        state = state_of(gh, repo_name, name)
        if state == "Available":
            return
        if state in {"Failed", "Deleted", None}:
            raise RealModeError(f"codespace {name} is {state or 'gone'}")
        sleep(3)
    raise RealModeError(f"codespace {name} still {state} after {timeout:.0f}s")


def stop(gh: Gh, name: str) -> None:
    gh(["codespace", "stop", "--codespace", name])


def delete(gh: Gh, name: str) -> None:
    gh(["codespace", "delete", "--codespace", name, "--force"])


# --- the local forwarder ------------------------------------------------------------------


def rpc_ready(endpoint: str, timeout: float = 3.0) -> bool:
    """True once the node answers `chain_getHeader` (the RPC port speaks HTTP and WS)."""
    url = endpoint.replace("wss://", "https://").replace("ws://", "http://")
    body = json.dumps({"id": 1, "jsonrpc": "2.0", "method": "chain_getHeader", "params": []})
    req = urllib.request.Request(
        url, data=body.encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return "number" in json.loads(resp.read()).get("result", {})
    except (OSError, ValueError, AttributeError, urllib.error.URLError):
        return False


def _spawn_forwarder(exe: str, name: str, ports: tuple[int, int], log: Path) -> int:
    pairs = [f"{local}:{remote}" for local, remote in zip(ports, REMOTE_PORTS, strict=True)]
    cmd = [exe, "codespace", "ports", "forward", *pairs, "--codespace", name]
    kwargs: dict = {"stdin": subprocess.DEVNULL, "close_fds": True}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    with open(log, "ab") as f:
        proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, **kwargs)
    return proc.pid


def _alive(pid: int) -> bool:
    """Running, and not a zombie (the forwarder isn't reaped by its detached parent)."""
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def _is_forwarder(pid: int) -> bool:
    try:
        cmd = " ".join(psutil.Process(pid).cmdline())
    except psutil.Error:
        return False
    return "codespace" in cmd and "forward" in cmd


def _kill(pid: int) -> None:
    with contextlib.suppress(psutil.Error):
        p = psutil.Process(pid)
        for child in p.children(recursive=True):
            with contextlib.suppress(psutil.Error):
                child.kill()
        p.kill()
        p.wait(5)


def forwarder_rss_mb(pid: int) -> float | None:
    try:
        p = psutil.Process(pid)
        procs = [p, *p.children(recursive=True)]
        return round(sum(x.memory_info().rss for x in procs) / 1024**2, 1)
    except psutil.Error:
        return None


# --- state file ---------------------------------------------------------------------------


def state_file(state_dir: Path) -> Path:
    return state_dir / "real.json"


def read_state(state_dir: Path) -> RealRun | None:
    try:
        d = json.loads(state_file(state_dir).read_text(encoding="utf-8"))
        d["local_ports"] = tuple(d["local_ports"])
        return RealRun(**d)
    except (OSError, ValueError, TypeError, KeyError):
        return None


def endpoint_from_state(state_dir: Path) -> str | None:
    run = read_state(state_dir)
    return None if run is None else run.endpoint


def _write_state(state_dir: Path, run: RealRun) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    state_file(state_dir).write_text(json.dumps(asdict(run), indent=2), encoding="utf-8")


# --- lnl up --real / lnl down --real ------------------------------------------------------


def up(
    state_dir: Path,
    *,
    port: int = REMOTE_PORTS[0],
    gh: Gh | None = None,
    exe: str | None = None,
    rpc_timeout: float = 600,
    port_free: Callable[[int], bool] | None = None,
    say: Callable[[str], None] = lambda _m: None,
    sleep: Callable[[float], None] = time.sleep,
) -> RealRun:
    """Create or resume the codespace, forward its ports, wait until the node answers."""
    # gh codespace create waits while the codespace is provisioned (minutes on a cold
    # build), so it gets a longer timeout than the quick list/start/stop calls.
    slow_gh = gh or make_gh(timeout=CREATE_TIMEOUT)
    gh = gh or make_gh()
    exe = exe or gh_path()
    repo_name = repo()
    ports = (port, port + 1)
    existing = read_state(state_dir)
    if (
        existing is not None
        and _is_forwarder(existing.forward_pid)
        and rpc_ready(existing.endpoint)
    ):
        return existing
    if existing is not None:  # stale: a dead forwarder or a stopped codespace
        if _is_forwarder(existing.forward_pid):
            _kill(existing.forward_pid)
        state_file(state_dir).unlink(missing_ok=True)
    if port_free is None:
        from .doctor import is_port_free as port_free
    busy = [p for p in ports if not port_free(p)]
    if busy:
        raise RealModeError(
            f"local port(s) {', '.join(map(str, busy))} in use (another node or `lnl up --real`?); "
            "free them or pick others with --port"
        )
    t0 = time.monotonic()
    ours = list_ours(gh, repo_name)
    created = False
    if ours:
        cs = ours[0]
        name, machine = cs["name"], cs.get("machineName") or "?"
        if len(ours) > 1:
            say(f"note: {len(ours)} codespaces named {DISPLAY_NAME}; using {name}")
        if cs.get("state") != "Available":
            say(f"resuming codespace {name} ({cs.get('state')})")
            start(gh, name)
    else:
        machine = smallest_machine(gh, repo_name)
        say(f"creating codespace on {repo_name} ({machine}, idle timeout {IDLE_TIMEOUT})")
        name = create(slow_gh, repo_name, machine)
        created = True
    wait_available(gh, repo_name, name)
    t_available = time.monotonic() - t0
    say(f"codespace {name} available after {t_available:.0f} s; forwarding ports")
    state_dir.mkdir(parents=True, exist_ok=True)
    pid = _spawn_forwarder(exe, name, ports, state_dir / "real-forward.log")
    run = RealRun(
        codespace=name,
        repo=repo_name,
        endpoint=f"ws://127.0.0.1:{ports[0]}",
        forward_pid=pid,
        local_ports=ports,
        machine=machine,
        created=created,
        started_at=time.time(),
        seconds_to_available=round(t_available, 1),
    )
    _write_state(state_dir, run)
    # The node may still be starting inside the codespace. `gh codespace ports forward`
    # exits on the first refused connection (live run, 30 Nov), so restart it until the
    # node answers or the timeout passes.
    deadline = time.monotonic() + rpc_timeout
    log = state_dir / "real-forward.log"
    while not rpc_ready(run.endpoint):
        if time.monotonic() > deadline:
            raise RealModeError(f"the localnet didn't answer on {run.endpoint} in {rpc_timeout}s")
        if not _alive(run.forward_pid):
            sleep(FORWARD_RESTART_PAUSE)
            run.forward_pid = _spawn_forwarder(exe, name, ports, log)
            run.forward_restarts += 1
            _write_state(state_dir, run)
        sleep(1)
    run.seconds_to_rpc = round(time.monotonic() - t0, 1)
    _write_state(state_dir, run)
    return run


def down(state_dir: Path, *, delete_codespace: bool = False, gh: Gh | None = None) -> str:
    """Stop the forwarder, then stop (or delete) the codespace. Returns what was done."""
    run = read_state(state_dir)
    gh = gh or make_gh()
    if run is not None and _is_forwarder(run.forward_pid):
        _kill(run.forward_pid)
    rows = list_ours(gh, run.repo if run is not None else repo())
    if run is not None:
        rows = [r for r in rows if r["name"] == run.codespace]
    state_file(state_dir).unlink(missing_ok=True)
    if not rows:
        return "no Real-mode codespace found"
    done = []
    for r in rows:
        name = r["name"]
        if delete_codespace:
            delete(gh, name)
            done.append(f"deleted codespace {name}")
        elif r.get("state") in STOPPED:
            done.append(f"codespace {name} was already stopped")
        else:
            stop(gh, name)
            done.append(f"stopped codespace {name} (its disk is kept; `--delete` removes it)")
    return "; ".join(done)
