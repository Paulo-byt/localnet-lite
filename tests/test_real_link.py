"""Real mode keeps its link: real.ensure_link() restarts a forwarder that died or stalled.

No codespace and no SDK: a tiny JSON-RPC server stands in for the node, and the delay proxy
(tools/delay_proxy.py) stands in for `gh codespace ports forward`, started exactly as the
real forwarder is (real.spawn_detached). A stalled forwarder is a suspended one: the OS
still accepts connections on its port, but nothing answers, as in the live failure
(docs/evidence/real_forwarder_investigation.md).
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil
import pytest

from localnet_lite import real

ROOT = Path(__file__).resolve().parents[1]
FAST = {"check_timeout": 1.0, "timeout": 20.0}


class Node(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"number": "0x2a"}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a):
        pass


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def node():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Node)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def link(tmp_path, node):
    """real.json as `lnl up --real` writes it, with the proxy as the forwarder."""
    port = free_port()
    cmd = [sys.executable, str(ROOT / "tools" / "delay_proxy.py"), "--listen", str(port),
           "--target", f"127.0.0.1:{node}"]  # fmt: skip
    pid = real.spawn_detached(cmd, tmp_path / "real-forward.log")
    run = real.RealRun(
        codespace="lnl-real-test",
        repo="o/r",
        endpoint=f"ws://127.0.0.1:{port}",
        forward_pid=pid,
        local_ports=(port, port + 1),
        machine="test",
        created=False,
        started_at=time.time(),
        forward_cmd=cmd,
    )
    real._write_state(tmp_path, run)
    deadline = time.monotonic() + 20
    while not real.rpc_ready(run.endpoint, timeout=1):
        assert time.monotonic() < deadline, "proxy never answered"
        time.sleep(0.1)
    yield tmp_path, run
    # nothing left running: the forwarder in the state file, and the first one
    for p in {pid, (real.read_state(tmp_path) or run).forward_pid}:
        real._kill(p)


def test_a_healthy_link_is_left_alone(link) -> None:
    state, run = link
    got = real.ensure_link(state, **FAST)
    assert got.forward_pid == run.forward_pid and got.link_restarts == 0


def test_no_state_means_not_ours_to_manage(tmp_path) -> None:
    assert real.ensure_link(tmp_path, **FAST) is None


def test_a_dead_forwarder_is_restarted(link) -> None:
    state, run = link
    real._kill(run.forward_pid)
    assert not real.rpc_ready(run.endpoint, timeout=1)
    said: list[str] = []
    got = real.ensure_link(state, say=said.append, **FAST)
    assert got.forward_pid != run.forward_pid and got.link_restarts == 1
    assert real.rpc_ready(run.endpoint, timeout=2)
    assert "not running" in said[0] and "answers again" in said[-1]
    assert real.read_state(state).forward_pid == got.forward_pid  # recorded for lnl down


def tree(pid: int) -> list[psutil.Process]:
    # a venv's python.exe on Windows is a launcher: the proxy is its child
    p = psutil.Process(pid)
    return [p, *p.children(recursive=True)]


def test_a_stalled_forwarder_is_replaced(link) -> None:
    state, run = link
    procs = tree(run.forward_pid)
    for p in procs:
        p.suspend()  # the port still accepts connections; nothing answers
    try:
        assert not real.rpc_ready(run.endpoint, timeout=1)
        said: list[str] = []
        got = real.ensure_link(state, say=said.append, **FAST)
    finally:
        for p in procs:
            if p.is_running():
                p.resume()
    assert "not responding" in said[0]
    assert not real._alive(run.forward_pid)  # the stalled one was killed
    assert got.link_restarts == 1 and real.rpc_ready(run.endpoint, timeout=2)


def test_two_processes_noticing_at_once_restart_it_once(link) -> None:
    state, run = link
    real._kill(run.forward_pid)
    results: list = []
    threads = [
        threading.Thread(target=lambda: results.append(real.ensure_link(state, **FAST)))
        for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(40)
    assert len(results) == 2
    assert real.read_state(state).link_restarts == 1
    assert not (state / "real-link.lock").exists()


def test_gives_up_with_a_plain_next_step(link) -> None:
    state, run = link
    real._kill(run.forward_pid)
    run.forward_cmd = [sys.executable, "-c", "import time; time.sleep(60)"]  # never forwards
    real._write_state(state, run)
    with pytest.raises(real.RealLinkLost) as e:
        real.ensure_link(state, check_timeout=0.5, timeout=2.0)
    assert "Lost the link to the codespace" in str(e.value)
    assert str(e.value).endswith("Run: lnl up --real")
    assert not (state / "real-link.lock").exists()


def test_forwarder_outlives_the_process_that_started_it(tmp_path) -> None:
    """Rule: the forwarder runs until `lnl down --real`, not until its parent exits."""
    out = tmp_path / "pid.txt"
    code = (
        "import sys; from pathlib import Path; from localnet_lite import real; "
        f"pid = real.spawn_detached([sys.executable, '-c', 'import time; time.sleep(60)'], "
        f"Path(r'{tmp_path}') / 'f.log'); Path(r'{out}').write_text(str(pid))"
    )
    import subprocess

    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)
    pid = int(out.read_text())
    try:
        time.sleep(0.5)
        assert real._alive(pid)
    finally:
        real._kill(pid)


def test_lnl_down_recognises_a_restarted_forwarder(link) -> None:
    state, run = link
    real._kill(run.forward_pid)
    got = real.ensure_link(state, **FAST)
    assert real._is_forwarder(got.forward_pid, got.forward_cmd)
    assert not real._is_forwarder(psutil.Process().pid, got.forward_cmd)
