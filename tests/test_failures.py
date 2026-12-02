"""Failures read as one plain line with the next step; the traceback goes to a log file."""

from __future__ import annotations

import io
import sys

import pytest

from localnet_lite import _connect, errors, real, real_setup


class RpcConnectionError(Exception):  # same name as the SDK's: matched by name
    pass


class MaxRetriesExceeded(Exception):
    pass


def lost_link() -> Exception:
    try:
        try:
            raise TimeoutError(
                "no response during the WebSocket handshake with ws://127.0.0.1:9944 after 10s"
            )
        except TimeoutError as inner:
            raise MaxRetriesExceeded(f"could not connect to any endpoint: {inner}") from inner
    except MaxRetriesExceeded as mid:
        try:
            raise RpcConnectionError(str(mid)) from mid
        except RpcConnectionError as e:
            return e


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LNL_HOME", str(tmp_path))
    return tmp_path


def test_connection_errors_are_found_anywhere_in_the_chain() -> None:
    assert errors.is_connection_error(lost_link())
    wrapped = RuntimeError("outer")
    wrapped.__cause__ = ConnectionRefusedError(10061, "refused")
    assert errors.is_connection_error(wrapped)
    assert not errors.is_connection_error(ValueError("bad"))


def test_messages_name_the_next_step() -> None:
    msg = errors.failure_message(lost_link(), mode="real")
    assert msg.startswith("Lost the link to the codespace (could not connect")
    assert msg.endswith("Run: lnl up --real")
    assert errors.failure_message(lost_link(), mode="lite").endswith("Run: lnl up")
    link = real.RealLinkLost("Lost the link to the codespace: ... Run: lnl up --real")
    assert errors.failure_message(link) == str(link)
    assert errors.failure_message(ValueError("bad\nmore")) == "ValueError: bad"


def test_report_prints_one_line_and_logs_the_traceback(home) -> None:
    out = io.StringIO()
    errors.report(lost_link(), file=out)
    lines = out.getvalue().splitlines()
    assert lines[0].startswith("localnet-lite: Lost the")
    assert lines[1] == f"  Full details: {home / errors.LOG_NAME}"
    assert "Traceback" not in out.getvalue()
    log = (home / errors.LOG_NAME).read_text(encoding="utf-8")
    assert "Traceback" in log and "WebSocket handshake" in log


def test_hook_prints_connection_errors_plainly(home, monkeypatch, capsys) -> None:
    monkeypatch.setattr(errors, "_installed", False)
    monkeypatch.setattr(sys, "excepthook", lambda *a: pytest.fail("fell through"))
    monkeypatch.setenv("LNL_MODE", "real")
    errors.install_error_hook()
    e = lost_link()
    sys.excepthook(type(e), e, e.__traceback__)
    err = capsys.readouterr().err
    assert "Run: lnl up --real" in err and "Traceback" not in err


def test_hook_leaves_your_own_bugs_alone(home, monkeypatch) -> None:
    seen = []
    monkeypatch.setattr(errors, "_installed", False)
    monkeypatch.setattr(sys, "excepthook", lambda *a: seen.append(a[1]))
    errors.install_error_hook()
    e = KeyError("mine")
    sys.excepthook(KeyError, e, None)
    assert seen == [e]


def test_real_setup_fails_with_one_line(home, monkeypatch, capsys) -> None:
    monkeypatch.setenv("LNL_MODE", "real")

    async def boom():
        raise lost_link()

    monkeypatch.setattr(real_setup, "_main", boom)
    assert real_setup.main() == 1
    err = capsys.readouterr().err
    assert "Lost the link to the codespace" in err and "Traceback" not in err
    assert (home / errors.LOG_NAME).exists()


def test_lnl_reports_an_unexpected_failure_without_a_traceback(home, monkeypatch, capsys):
    from localnet_lite import cli

    def boom():
        raise lost_link()

    monkeypatch.setattr(cli, "_state_dir", boom)  # `lnl status` reads it first
    with pytest.raises(SystemExit) as e:
        cli.app(["status"], prog_name="lnl")
    assert e.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith("localnet-lite: Lost the connection") and "Traceback" not in err


def test_real_connect_checks_the_forwarded_link_first(home, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(real, "ensure_link", lambda d, **kw: calls.append(d))
    monkeypatch.delenv("LNL_REAL_ENDPOINT", raising=False)
    _connect.check_real_link()
    assert calls == [home]
    monkeypatch.setenv("LNL_REAL_ENDPOINT", "ws://elsewhere:9944")  # not ours to manage
    _connect.check_real_link()
    assert calls == [home]
