"""lnl-state over TCP, and `lnl up` / `status` / `down` (no SDK; every OS).

Each test uses its own temporary LNL_HOME and checks no process is left running.
"""

from __future__ import annotations

import socket
import threading
import time

import psutil
import pytest
from typer.testing import CliRunner

from localnet_lite.cli import app
from localnet_lite.lite import service, wire
from localnet_lite.lite.server import LITE_NETWORK
from localnet_lite.lite.state import DEV_COLDKEYS

runner = CliRunner()


def no_server_running(pid: int) -> bool:
    try:
        p = psutil.Process(pid)
        return p.status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


@pytest.fixture
def lite(tmp_path):
    run, seconds = service.up(tmp_path, block_time=0.02)
    yield run, seconds, tmp_path
    service.down(tmp_path)
    assert no_server_running(run.pid)


def test_up_is_fast_and_writes_state(lite) -> None:
    run, seconds, home = lite
    assert seconds < 10  # Lite target: up in under 10 s
    assert run.network == LITE_NETWORK and run.network != "local"
    assert (home / "state.json").exists()
    assert service.up(home)[1] == 0.0  # already running: reused, not started twice


def test_read_state_tolerates_a_momentarily_locked_file(tmp_path, monkeypatch) -> None:
    """Windows CI: lnl up polled state.json while lnl-state replaced it (PermissionError)."""
    (tmp_path / "state.json").write_text("{}", encoding="utf-8")

    def locked(*_a, **_k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(type(tmp_path), "read_text", locked)
    assert service.read_state(tmp_path) is None  # "not yet", so the caller keeps polling


def test_down_cleans_up(tmp_path) -> None:
    run, _ = service.up(tmp_path, block_time=0.02)
    assert service.down(tmp_path) is True
    assert not (tmp_path / "state.json").exists()
    time.sleep(0.2)
    assert no_server_running(run.pid)
    assert service.down(tmp_path) is False  # idempotent


def test_status_reports_chain_and_memory(lite) -> None:
    run, _, home = lite
    s = service.status(home)
    assert s["pid"] == run.pid and s["subnets"] == [0, 1]
    assert 0 < s["rss_mb"] < 200


def test_blocks_advance_and_wait_block_long_polls(lite) -> None:
    run, _, _ = lite
    head = service.call(run, "info")["head"]
    header = service.call(run, "wait_block", after=head)
    assert header["number"] > head and header["parentHash"].startswith("0x")


def test_dev_accounts_funded(lite) -> None:
    run, _, _ = lite
    for addr in DEV_COLDKEYS.values():
        acct = service.call(run, "query", module="System", item="Account", params=[addr])
        assert acct["data"]["free"] > 0


def test_errors_cross_the_wire(lite) -> None:
    run, _, _ = lite
    with pytest.raises(RuntimeError, match="unknown op"):
        service.call(run, "nope")
    with pytest.raises(RuntimeError, match="Lite does not support"):
        service.call(run, "query", module="X", item="Y", params=[])


def test_concurrent_clients_are_serialised(lite) -> None:
    run, _, _ = lite
    errors: list[BaseException] = []

    def worker(i: int) -> None:
        try:
            with socket.create_connection((run.host, run.port), timeout=5) as s:
                f = s.makefile("rwb")
                for j in range(50):
                    f.write(wire.encode({"id": j, "op": "info", "args": {}}))
                    f.flush()
                    resp = wire.decode(f.readline())
                    assert resp["ok"] and resp["id"] == j
        except BaseException as e:  # surfaced below
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors


def test_cli_up_status_down(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LNL_HOME", str(tmp_path))
    wide = {"COLUMNS": "200"}
    r = runner.invoke(app, ["up", "--block-time", "0.02"], env=wide)
    assert r.exit_code == 0, r.output
    assert "Lite chain up" in r.output and "//Alice" in r.output
    run = service.read_state(tmp_path)
    r = runner.invoke(app, ["status"], env=wide)
    assert r.exit_code == 0 and "running" in r.output and "RSS" in r.output
    r = runner.invoke(app, ["down"], env=wide)
    assert r.exit_code == 0 and "stopped" in r.output
    r = runner.invoke(app, ["status"], env=wide)
    assert r.exit_code == 1 and "not running" in r.output
    time.sleep(0.2)
    assert no_server_running(run.pid)
