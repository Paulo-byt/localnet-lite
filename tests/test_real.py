"""Real mode (Codespaces via gh), with gh, the forwarder and the clock faked (no SDK, no
network). Plus: the devcontainer pins the same image digest as the capture."""

from __future__ import annotations

import json
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from typer.testing import CliRunner

from localnet_lite import _connect, real
from localnet_lite.cli import app

ROOT = Path(__file__).resolve().parents[1]
runner = CliRunner()


# --- the devcontainer ---------------------------------------------------------------------


def _capture_digest() -> str:
    path = ROOT / "src" / "localnet_lite" / "defaults" / "localnet_capture.json"
    return json.loads(path.read_text(encoding="utf-8"))["image"]["digest"]


def test_devcontainer_runs_the_captured_image_digest() -> None:
    import yaml

    compose = yaml.safe_load((ROOT / ".devcontainer" / "compose.yaml").read_text(encoding="utf-8"))
    digest = _capture_digest()
    assert re.fullmatch(r"ghcr\.io/raofoundation/subtensor-localnet@sha256:[0-9a-f]{64}", digest)
    assert compose["services"]["localnet"]["image"] == digest
    assert "command" not in compose["services"]["localnet"]  # the image's own entrypoint
    assert compose["services"]["workspace"]["network_mode"] == "service:localnet"
    # published on the codespace VM's loopback only, never on all interfaces
    assert compose["services"]["localnet"]["ports"] == [
        "127.0.0.1:9944:9944",
        "127.0.0.1:9945:9945",
    ]


def test_devcontainer_forwards_9944_and_9945() -> None:
    text = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")
    body = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("//"))
    cfg = json.loads(body)
    assert cfg["forwardPorts"] == [9944, 9945]
    assert cfg["dockerComposeFile"] == "compose.yaml" and cfg["service"] == "workspace"
    # Codespaces' forwarding runs node in the container; gh codespace ssh/logs need sshd
    assert "ghcr.io/devcontainers/features/node:1" in cfg["features"]
    assert "ghcr.io/devcontainers/features/sshd:1" in cfg["features"]
    assert real.DEVCONTAINER == ".devcontainer/devcontainer.json"


# --- a fake gh ----------------------------------------------------------------------------


class FakeGh:
    def __init__(self, codespaces=None, machines=None) -> None:
        self.calls: list[list[str]] = []
        self.codespaces = list(codespaces or [])
        self.machines = machines or [
            {"name": "standardLinux32gb", "cpus": 4, "memory_in_bytes": 16 << 30},
            {"name": "basicLinux32gb", "cpus": 2, "memory_in_bytes": 8 << 30},
            {"name": "premiumLinux", "cpus": 8, "memory_in_bytes": 32 << 30},
        ]

    def __call__(self, args: list[str]) -> str:
        self.calls.append(args)
        if args[:2] == ["codespace", "list"]:
            return json.dumps(self.codespaces)
        if args[0] == "api" and args[1].endswith("/codespaces/machines"):
            return json.dumps({"machines": self.machines})
        if args[:2] == ["codespace", "create"]:
            machine = args[args.index("--machine") + 1]
            self.codespaces.append(
                {
                    "name": "lnl-real-abc123",
                    "displayName": real.DISPLAY_NAME,
                    "state": "Available",
                    "machineName": machine,
                }
            )
            return "lnl-real-abc123\n"
        if args[:3] == ["api", "-X", "POST"]:
            for c in self.codespaces:
                if args[3] == f"user/codespaces/{c['name']}/start":
                    c["state"] = "Available"
            return "{}"
        if args[:2] in (["codespace", "stop"], ["codespace", "delete"]):
            name = args[args.index("--codespace") + 1]
            for c in self.codespaces:
                if c["name"] == name:
                    c["state"] = "Shutdown" if args[1] == "stop" else "Deleted"
            return ""
        raise AssertionError(f"unexpected gh call {args}")

    def did(self, *prefix: str) -> list[list[str]]:
        return [c for c in self.calls if c[: len(prefix)] == list(prefix)]


@pytest.fixture
def forwarder(monkeypatch):
    """No real gh process or network: the forwarder is a pid that 'exists' until killed."""
    alive: set[int] = set()
    spawned: list[tuple] = []

    def spawn(exe, name, ports, log):
        spawned.append((exe, name, ports, log))
        alive.add(4242)
        return 4242

    monkeypatch.setattr(real, "_spawn_forwarder", spawn)
    monkeypatch.setattr(real, "_is_forwarder", lambda pid, cmd=None: pid in alive)
    monkeypatch.setattr(real, "_alive", lambda pid: pid in alive)
    monkeypatch.setattr(real, "_kill", lambda pid: alive.discard(pid))
    monkeypatch.setattr(real, "rpc_ready", lambda endpoint, timeout=3.0: bool(alive))
    monkeypatch.setattr(real.psutil, "pid_exists", lambda pid: pid in alive)
    monkeypatch.delenv("LNL_REAL_REPO", raising=False)
    return spawned, alive


def free(_port: int) -> bool:
    return True


def test_up_creates_one_codespace_on_the_smallest_machine(tmp_path, forwarder) -> None:
    spawned, _ = forwarder
    gh = FakeGh()
    run = real.up(tmp_path, gh=gh, exe="gh", port_free=free)
    (create,) = gh.did("codespace", "create")
    opt = {create[i]: create[i + 1] for i in range(2, len(create) - 1, 2)}
    assert opt["--machine"] == "basicLinux32gb"  # 2 cores: the smallest offered
    assert opt["--idle-timeout"] == "30m"
    assert opt["--display-name"] == real.DISPLAY_NAME
    assert opt["--repo"] == real.DEFAULT_REPO
    assert opt["--devcontainer-path"] == ".devcontainer/devcontainer.json"
    assert run.created and run.codespace == "lnl-real-abc123"
    assert run.endpoint == "ws://127.0.0.1:9944" and run.local_ports == (9944, 9945)
    assert spawned[0][1:3] == ("lnl-real-abc123", (9944, 9945))
    assert real.read_state(tmp_path) == run


def test_create_gets_the_long_timeout(tmp_path, forwarder, monkeypatch) -> None:
    """`gh codespace create` waits through provisioning; the quick calls keep 120 s."""
    shared = FakeGh()
    made: dict[float, FakeGh] = {}

    def make_gh(timeout: float = 120.0):
        made[timeout] = shared

        def gh(args):
            out = shared(args)
            if args[:2] == ["codespace", "create"]:
                assert timeout == real.CREATE_TIMEOUT, "create ran with the short timeout"
            return out

        return gh

    monkeypatch.setattr(real, "make_gh", make_gh)
    real.up(tmp_path, exe="gh", port_free=free)
    assert real.CREATE_TIMEOUT in made and 120.0 in made
    assert shared.did("codespace", "create")


def test_up_resumes_a_stopped_codespace_instead_of_creating(tmp_path, forwarder) -> None:
    gh = FakeGh(
        [
            {"name": "cs-1", "displayName": real.DISPLAY_NAME, "state": "Shutdown"},
            {"name": "other", "displayName": "my own work", "state": "Available"},
        ]
    )
    run = real.up(tmp_path, gh=gh, exe="gh", port_free=free)
    assert run.codespace == "cs-1" and not run.created
    assert gh.did("api", "-X", "POST", "user/codespaces/cs-1/start")
    assert not gh.did("codespace", "create")


def test_up_is_idempotent_while_running(tmp_path, forwarder) -> None:
    gh = FakeGh()
    first = real.up(tmp_path, gh=gh, exe="gh", port_free=free)
    again = real.up(tmp_path, gh=gh, exe="gh", port_free=free)
    assert again == first and len(gh.did("codespace", "create")) == 1


def test_up_refuses_busy_local_ports(tmp_path, forwarder) -> None:
    with pytest.raises(real.RealModeError, match="9945 in use"):
        real.up(tmp_path, gh=FakeGh(), exe="gh", port_free=lambda p: p != 9945)


def test_up_with_another_port(tmp_path, forwarder) -> None:
    run = real.up(tmp_path, port=19944, gh=FakeGh(), exe="gh", port_free=free)
    assert run.endpoint == "ws://127.0.0.1:19944" and run.local_ports == (19944, 19945)


def test_down_stops_the_forwarder_and_the_codespace(tmp_path, forwarder) -> None:
    _, alive = forwarder
    gh = FakeGh()
    real.up(tmp_path, gh=gh, exe="gh", port_free=free)
    msg = real.down(tmp_path, gh=gh)
    assert "stopped codespace lnl-real-abc123" in msg
    assert not alive and real.read_state(tmp_path) is None
    assert gh.did("codespace", "stop") and not gh.did("codespace", "delete")
    assert "already stopped" in real.down(tmp_path, gh=gh)


def test_down_delete(tmp_path, forwarder) -> None:
    gh = FakeGh()
    real.up(tmp_path, gh=gh, exe="gh", port_free=free)
    assert "deleted codespace" in real.down(tmp_path, delete_codespace=True, gh=gh)
    assert gh.did("codespace", "delete", "--codespace", "lnl-real-abc123", "--force")


def test_down_with_nothing_there(tmp_path, forwarder) -> None:
    assert real.down(tmp_path, gh=FakeGh()) == "no Real-mode codespace found"


def test_wait_available_times_out_on_the_fake_clock() -> None:
    gh = FakeGh([{"name": "cs", "displayName": real.DISPLAY_NAME, "state": "Starting"}])
    t = [0.0]

    def sleep(s: float) -> None:
        t[0] += s

    with pytest.raises(real.RealModeError, match="still Starting"):
        real.wait_available(gh, "o/r", "cs", timeout=10, clock=lambda: t[0], sleep=sleep)


def test_missing_scope_gives_the_fix(monkeypatch) -> None:
    monkeypatch.setattr(real.shutil, "which", lambda _n: "gh")

    def fake_run(cmd, **_k):
        return subprocess.CompletedProcess(
            cmd, 1, "", 'HTTP 403: This API operation needs the "codespace" scope.'
        )

    monkeypatch.setattr(real.subprocess, "run", fake_run)
    with pytest.raises(real.RealModeError, match=re.escape(real.SCOPE_HINT)):
        real.list_ours(real.make_gh(), "o/r")


def test_no_gh_installed(monkeypatch) -> None:
    monkeypatch.setattr(real.shutil, "which", lambda _n: None)
    with pytest.raises(real.RealModeError, match=re.escape("cli.github.com")):
        real.make_gh()


def test_rpc_ready_against_a_local_http_node() -> None:
    class Node(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"number": "0x10"}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a) -> None:
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Node)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        assert real.rpc_ready(f"ws://127.0.0.1:{srv.server_address[1]}")
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(5)
    assert not real.rpc_ready(f"ws://127.0.0.1:{srv.server_address[1]}", timeout=0.5)


def test_connect_uses_the_forwarded_endpoint(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LNL_HOME", str(tmp_path))
    monkeypatch.delenv("LNL_REAL_ENDPOINT", raising=False)
    assert _connect.real_endpoint() == "ws://127.0.0.1:9944"
    (tmp_path / "real.json").write_text(json.dumps({"endpoint": "ws://127.0.0.1:19944"}))
    assert _connect.real_endpoint() == "ws://127.0.0.1:19944"
    monkeypatch.setenv("BTCLI_TOKEN_SYMBOLS_CACHE", str(tmp_path / "symbols.json"))
    # setenv-then-delenv registers the variable with monkeypatch, so connect()'s write to it
    # is undone after the test
    monkeypatch.setenv("BITTENSOR_RUNTIME_CACHE_DIR", "x")
    monkeypatch.delenv("BITTENSOR_RUNTIME_CACHE_DIR")
    args, kwargs = _connect._kwargs("real", None, {})
    assert args == ("ws://127.0.0.1:19944",)
    assert kwargs["fallback_endpoints"] == [] and kwargs["archive_endpoints"] == []
    # the RPC backend's runtime-metadata cache goes to the state dir, never ~/.bittensor
    import os

    assert os.environ["BITTENSOR_RUNTIME_CACHE_DIR"] == str((tmp_path / "runtime-cache").resolve())
    monkeypatch.setenv("LNL_REAL_ENDPOINT", "ws://10.0.0.5:9944")  # any Docker host
    assert _connect.real_endpoint() == "ws://10.0.0.5:9944"


def test_cli_up_real_reports_the_scope_problem(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LNL_HOME", str(tmp_path))

    def boom(*_a, **_k):
        raise real.RealModeError(
            f"your gh token lacks the `codespace` scope; run: {real.SCOPE_HINT}"
        )

    monkeypatch.setattr(real, "up", boom)
    r = runner.invoke(app, ["up", "--real"], env={"COLUMNS": "200"})
    assert r.exit_code == 1 and real.SCOPE_HINT in r.output


def test_cli_down_delete_needs_real_and_confirmation(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LNL_HOME", str(tmp_path))
    r = runner.invoke(app, ["down", "--delete"])
    assert r.exit_code == 2
    calls = []
    monkeypatch.setattr(
        real, "down", lambda d, delete_codespace: calls.append(delete_codespace) or "ok"
    )
    r = runner.invoke(app, ["down", "--real", "--delete"], input="n\n")
    assert r.exit_code != 0 and calls == []  # declined: nothing deleted
    r = runner.invoke(app, ["down", "--real", "--delete", "--yes"])
    assert r.exit_code == 0 and calls == [True]


def test_forwarder_is_restarted_while_the_node_starts(tmp_path, forwarder, monkeypatch) -> None:
    """Live run (30 Nov): gh's forwarder exits on the first refused connection while the
    localnet inside the codespace is still starting. It's restarted until the node answers."""
    _, alive = forwarder
    spawned: list[int] = []

    def spawn(exe, name, ports, log):
        pid = 5000 + len(spawned)
        spawned.append(pid)
        if len(spawned) == 3:  # the node is up by the third forwarder
            alive.add(pid)
        return pid  # the first two exit at once (never alive)

    monkeypatch.setattr(real, "_spawn_forwarder", spawn)
    monkeypatch.setattr(real, "rpc_ready", lambda endpoint, timeout=3.0: 5002 in alive)
    run = real.up(tmp_path, gh=FakeGh(), exe="gh", port_free=free, sleep=lambda _s: None)
    assert run.forward_restarts == 2 and run.forward_pid == 5002
    assert real.read_state(tmp_path).forward_restarts == 2


def test_cli_up_real_says_the_chain_starts_from_block_0(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LNL_HOME", str(tmp_path))
    run = real.RealRun(
        codespace="cs",
        repo="o/r",
        endpoint="ws://127.0.0.1:9944",
        forward_pid=1,
        local_ports=(9944, 9945),
        machine="basicLinux32gb",
        created=False,
        started_at=0.0,
        seconds_to_rpc=80.0,
    )
    monkeypatch.setattr(real, "up", lambda *_a, **_k: run)
    monkeypatch.setattr(real, "forwarder_rss_mb", lambda _pid: 38.0)
    r = runner.invoke(app, ["up", "--real"], env={"COLUMNS": "300"})
    assert r.exit_code == 0, r.output
    assert "starts from block 0 every time the codespace starts" in r.output
