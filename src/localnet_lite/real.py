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

from localnet_lite import winproc

DEFAULT_REPO = "Paulo-byt/localnet-lite"
DISPLAY_NAME = "lnl-real"  # how `lnl up --real` recognises its own codespace
IDLE_TIMEOUT = "30m"
DEVCONTAINER = ".devcontainer/devcontainer.json"
REMOTE_PORTS = (9944, 9945)
SCOPE_HINT = "gh auth refresh -h github.com -s codespace"
STOPPED = frozenset({"Shutdown", "ShuttingDown"})
CREATE_TIMEOUT = 1200.0  # seconds
FORWARD_RESTART_PAUSE = 3.0  # seconds before restarting a forwarder that exited
LINK_CHECK_TIMEOUT = 5.0  # seconds a healthy link takes at most to answer one RPC (~0.2 s RTT)
LINK_RECOVER_TIMEOUT = 120.0  # seconds ensure_link() waits for a restarted forwarder

Gh = Callable[[list[str]], str]  # runs `gh <args>`, returns stdout, raises RealModeError


class RealModeError(RuntimeError):
    """A user-facing failure (the message says what to do)."""


class RealLinkLost(RealModeError):
    """The forwarded endpoint stopped answering and restarting the forwarder didn't help."""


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
    forward_cmd: list[str] | None = None  # how to (re)start the forwarder; gh's by default
    link_restarts: int = 0  # forwarders restarted by ensure_link() after `lnl up --real`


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


# What gh prints when it couldn't reach GitHub (live, 2 Dec: "net/http: TLS handshake timeout").
NETWORK_ERRORS = (
    "tls handshake timeout",
    "i/o timeout",
    "connection reset",
    "connection refused",
    "error connecting to api.github.com",
    "no such host",
    "context deadline exceeded",
    "unexpected eof",
    "temporary failure in name resolution",
    "502 bad gateway",
    "503 service unavailable",
    "504 gateway timeout",
)
NETWORK_RETRIES = 2  # extra attempts after the first
NETWORK_BACKOFF = (3.0, 8.0)  # seconds before each retry
NOT_RETRIED = frozenset({"create", "delete"})  # a repeat could make or remove a second one
NETWORK_HINT = "check your internet connection"


def is_network_error(text: str) -> bool:
    low = text.lower()
    return any(s in low for s in NETWORK_ERRORS)


def make_gh(
    timeout: float = 120.0,
    *,
    run: Callable[..., subprocess.CompletedProcess] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Gh:
    exe = gh_path()

    def gh(args: list[str]) -> str:
        what = " ".join(args[:3])
        retries = 0 if NOT_RETRIED & set(args[:2]) else NETWORK_RETRIES
        for attempt in range(retries + 1):
            try:
                p = (run or subprocess.run)(
                    [exe, *args],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    stdin=subprocess.DEVNULL,
                    **winproc.foreground(),
                )
            except subprocess.TimeoutExpired:
                if attempt < retries:
                    sleep(NETWORK_BACKOFF[min(attempt, len(NETWORK_BACKOFF) - 1)])
                    continue
                raise RealModeError(
                    f"`gh {what} ...` timed out after {timeout:.0f}s; {NETWORK_HINT}"
                ) from None
            if p.returncode == 0:
                return p.stdout
            err = (p.stderr or p.stdout).strip()
            if "codespace" in err and "scope" in err:
                raise RealModeError(f"your gh token lacks the `codespace` scope; run: {SCOPE_HINT}")
            if not is_network_error(err):
                raise RealModeError(f"`gh {what}` failed: {err[-600:]}")
            if attempt < retries:
                sleep(NETWORK_BACKOFF[min(attempt, len(NETWORK_BACKOFF) - 1)])
                continue
            tries = f" ({attempt + 1} tries)" if attempt else ""
            raise RealModeError(
                f"`gh {what}` couldn't reach GitHub{tries}: {err.splitlines()[-1][-200:]}; "
                f"{NETWORK_HINT}"
            )
        raise AssertionError("unreachable")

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


FORWARD_KINDS = ("ssh", "ports")
DEFAULT_FORWARD = "ssh"  # D16: faster for SDK traffic; exits (so it is restarted) when stalled


def forward_kind() -> str:
    kind = os.environ.get("LNL_REAL_FORWARD", "").strip().lower() or DEFAULT_FORWARD
    if kind not in FORWARD_KINDS:
        raise RealModeError(f"LNL_REAL_FORWARD={kind!r}: use one of {', '.join(FORWARD_KINDS)}")
    return kind


def forwarder_cmd(
    exe: str, name: str, ports: tuple[int, int], kind: str | None = None
) -> list[str]:
    """`ports`: `gh codespace ports forward` (Codespaces' port-forwarding service).
    `ssh`: an SSH tunnel to the codespace (`gh codespace ssh -- -N -L ...`), keep-alives on."""
    kind = kind or forward_kind()
    pairs = list(zip(ports, REMOTE_PORTS, strict=True))
    if kind == "ssh":
        tunnels = [arg for local, remote in pairs for arg in ("-L", f"{local}:127.0.0.1:{remote}")]
        return [exe, "codespace", "ssh", "--codespace", name, "--", "-N",
                "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
                "-o", "ServerAliveCountMax=3", *tunnels]  # fmt: skip
    return [
        exe,
        "codespace",
        "ports",
        "forward",
        *(f"{a}:{b}" for a, b in pairs),
        "--codespace",
        name,
    ]


def spawn_detached(cmd: list[str], log: Path) -> int:
    """Start `cmd` so it outlives the command that started it, until `lnl down --real`:
    its own session (POSIX), or no console, its own process group and, where the parent's
    job allows it, out of the parent's Windows job (so closing that job can't kill it)."""
    kwargs: dict = {"stdin": subprocess.DEVNULL, "close_fds": True}
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as f:
        if sys.platform != "win32":
            kwargs.update(winproc.background())
            return subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, **kwargs).pid
        # its own process group and a console with no window (winproc: not DETACHED_PROCESS,
        # whose console-less process makes any console child open a visible window)
        flags = winproc.BACKGROUND_FLAGS
        try:
            breakaway = flags | winproc.CREATE_BREAKAWAY_FROM_JOB
            return subprocess.Popen(
                cmd, stdout=f, stderr=subprocess.STDOUT, creationflags=breakaway, **kwargs
            ).pid
        except OSError:  # the job forbids breakaway: still detached, as before
            return subprocess.Popen(
                cmd, stdout=f, stderr=subprocess.STDOUT, creationflags=flags, **kwargs
            ).pid


def _spawn_forwarder(exe: str, name: str, ports: tuple[int, int], log: Path) -> int:
    return spawn_detached(forwarder_cmd(exe, name, ports), log)


def _alive(pid: int) -> bool:
    """Running, and not a zombie (the forwarder isn't reaped by its detached parent)."""
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def _is_forwarder(pid: int, cmd: list[str] | None = None) -> bool:
    """`pid` is our forwarder (not a reused pid): its arguments match the stored command."""
    try:
        line = psutil.Process(pid).cmdline()
    except psutil.Error:
        return False
    if cmd:
        return line[-len(cmd) + 1 :] == cmd[1:] if len(cmd) > 1 else bool(line)
    joined = " ".join(line)
    return "codespace" in joined and "forward" in joined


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
        and _is_forwarder(existing.forward_pid, existing.forward_cmd)
        and rpc_ready(existing.endpoint)
    ):
        return existing
    if existing is not None:  # stale: a dead forwarder or a stopped codespace
        if _is_forwarder(existing.forward_pid, existing.forward_cmd):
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
    woken: list[str] = []  # codespaces this call asked GitHub to resume or create
    try:
        return _start_and_forward(
            state_dir, gh, slow_gh, exe, repo_name, ports, ours, woken, t0, rpc_timeout, say, sleep
        )
    except BaseException as e:  # a failure (or Ctrl+C) after a resume/create was requested
        if not woken:
            raise
        stopped = _stop_after_failure(state_dir, gh, repo_name, woken[0], say)
        if not isinstance(e, Exception):
            raise
        raise RealModeError(f"{e}. {stopped}") from e


def _stop_after_failure(state_dir: Path, gh: Gh, repo_name: str, name: str, say) -> str:
    """Undo a resume or create that `lnl up --real` requested, so a failed start never leaves
    a codespace running (and using quota) until its idle timeout. Returns what was done."""
    run = read_state(state_dir)
    if run is not None and _is_forwarder(run.forward_pid, run.forward_cmd):
        _kill(run.forward_pid)
    state_file(state_dir).unlink(missing_ok=True)
    try:
        names = [name] if name != "?" else [r["name"] for r in list_ours(gh, repo_name)]
        for n in names:
            stop(gh, n)
        msg = f"Stopped codespace {', '.join(names) or name} again, so it isn't left running."
    except RealModeError as err:
        which = name if name != "?" else DISPLAY_NAME
        msg = (
            f"Couldn't stop codespace {which} ({err}). Stop it with: lnl down --real "
            "(or in the browser at https://github.com/codespaces)."
        )
    say(msg)
    return msg


def _start_and_forward(
    state_dir: Path,
    gh: Gh,
    slow_gh: Gh,
    exe: str,
    repo_name: str,
    ports: tuple[int, int],
    ours: list[dict],
    woken: list[str],
    t0: float,
    rpc_timeout: float,
    say: Callable[[str], None],
    sleep: Callable[[float], None],
) -> RealRun:
    created = False
    if ours:
        cs = ours[0]
        name, machine = cs["name"], cs.get("machineName") or "?"
        if len(ours) > 1:
            say(f"note: {len(ours)} codespaces named {DISPLAY_NAME}; using {name}")
        if cs.get("state") != "Available":
            say(f"resuming codespace {name} ({cs.get('state')})")
            woken.append(name)  # before the call: the request may go through even if gh fails
            start(gh, name)
    else:
        machine = smallest_machine(gh, repo_name)
        say(f"creating codespace on {repo_name} ({machine}, idle timeout {IDLE_TIMEOUT})")
        woken.append("?")  # its name is known only once create returns
        name = create(slow_gh, repo_name, machine)
        woken[0] = name
        created = True
    wait_available(gh, repo_name, name)
    t_available = time.monotonic() - t0
    say(f"codespace {name} available after {t_available:.0f} s; forwarding ports")
    state_dir.mkdir(parents=True, exist_ok=True)
    fwd = forwarder_cmd(exe, name, ports)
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
        forward_cmd=fwd,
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


@contextlib.contextmanager
def _link_lock(state_dir: Path, wait: float):
    """One process at a time restarts the forwarder (a miner and a validator may both
    notice). A lock older than `wait` is left over from a killed process and is taken."""
    path = state_dir / "real-link.lock"
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - path.stat().st_mtime > wait:
                    path.unlink()
                    continue
            if time.monotonic() > deadline:
                raise RealLinkLost(
                    "another process is restarting the Real-mode port forwarder and hasn't "
                    "finished. Run: lnl up --real"
                ) from None
            time.sleep(0.2)
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


def ensure_link(
    state_dir: Path,
    *,
    check_timeout: float = LINK_CHECK_TIMEOUT,
    timeout: float = LINK_RECOVER_TIMEOUT,
    say: Callable[[str], None] = lambda _m: None,
    ready: Callable[..., bool] = rpc_ready,
    sleep: Callable[[float], None] = time.sleep,
) -> RealRun | None:
    """Make sure the endpoint `lnl up --real` forwarded answers before a client uses it.

    Answers: returns at once (one RPC, ~0.2 s through a codespace). Doesn't answer: the
    forwarder is dead, or alive but stalled (it accepts connections and forwards nothing,
    docs/evidence/real_forwarder_investigation.md); either way it is replaced, and this
    waits up to `timeout` seconds for the node, restarting a forwarder that exits. Raises
    RealLinkLost if the node still doesn't answer. Returns None when no `lnl up --real`
    state exists (an endpoint we don't manage, such as a Docker host).
    """
    run = read_state(state_dir)
    if run is None or ready(run.endpoint, timeout=check_timeout):
        return run
    with _link_lock(state_dir, wait=timeout + 30):
        run = read_state(state_dir)
        if run is None or ready(run.endpoint, timeout=check_timeout):
            return run  # another process restored it while we waited for the lock
        alive = _alive(run.forward_pid) and _is_forwarder(run.forward_pid, run.forward_cmd)
        say(
            f"Real mode: no answer on {run.endpoint} (the port forwarder is "
            f"{'not responding' if alive else 'not running'}); restarting it"
        )
        if alive:
            _kill(run.forward_pid)
        cmd = run.forward_cmd or forwarder_cmd(gh_path(), run.codespace, run.local_ports)
        log = state_dir / "real-forward.log"
        t0 = time.monotonic()
        run.forward_pid, run.forward_cmd = spawn_detached(cmd, log), cmd
        run.link_restarts += 1
        _write_state(state_dir, run)
        while not ready(run.endpoint, timeout=check_timeout):
            if time.monotonic() - t0 > timeout:
                raise RealLinkLost(
                    f"Lost the link to the codespace: nothing answered on {run.endpoint} for "
                    f"{timeout:.0f} s, even after restarting the port forwarder. "
                    "Run: lnl up --real"
                )
            if not _alive(run.forward_pid):
                sleep(FORWARD_RESTART_PAUSE)
                run.forward_pid = spawn_detached(cmd, log)
                run.link_restarts += 1
                _write_state(state_dir, run)
            sleep(1)
        say(f"Real mode: the link answers again after {time.monotonic() - t0:.0f} s")
        return run


def down(state_dir: Path, *, delete_codespace: bool = False, gh: Gh | None = None) -> str:
    """Stop the forwarder, then stop (or delete) the codespace. Returns what was done."""
    run = read_state(state_dir)
    gh = gh or make_gh()
    if run is not None and _is_forwarder(run.forward_pid, run.forward_cmd):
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
