"""No console window on Windows (LIMITATIONS L27): every process `lnl` starts uses
CREATE_NO_WINDOW, never DETACHED_PROCESS. A console-less (DETACHED_PROCESS) venv python.exe
redirector starts the real interpreter in a brand-new, visible console window (0.3.3).
Mocked here so it runs on every OS; tools/windows_window_check.py checks real windows on
Windows in CI."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from localnet_lite import doctor, real, winproc
from localnet_lite.lite import service

SRC = Path(__file__).resolve().parents[1] / "src" / "localnet_lite"


class Stop(Exception):
    pass


def test_the_flags() -> None:
    win = winproc.background("win32")
    assert win == {"creationflags": winproc.CREATE_NEW_PROCESS_GROUP | winproc.CREATE_NO_WINDOW}
    assert not win["creationflags"] & winproc.DETACHED_PROCESS  # the cause of the window
    assert winproc.background("linux") == {"start_new_session": True}  # unchanged
    assert winproc.background("darwin") == {"start_new_session": True}
    assert winproc.foreground("win32") == {"creationflags": winproc.CREATE_NO_WINDOW}
    assert winproc.foreground("linux") == {}
    # the documented Windows values, whatever OS runs the test
    assert (winproc.CREATE_NO_WINDOW, winproc.CREATE_NEW_PROCESS_GROUP) == (0x08000000, 0x200)


def capture_popen(monkeypatch, fail_first: bool = False) -> list[dict]:
    calls: list[dict] = []

    def fake(cmd, **kw):
        calls.append(kw)
        if fail_first and len(calls) == 1:
            raise OSError("breakaway not allowed")
        raise Stop

    monkeypatch.setattr(subprocess, "Popen", fake)
    return calls


def test_lnl_up_starts_the_chain_with_no_window(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("sys.platform", "win32")
    calls = capture_popen(monkeypatch)
    with pytest.raises(Stop):
        service.up(tmp_path)
    (kw,) = calls
    assert kw["creationflags"] == winproc.BACKGROUND_FLAGS
    assert "start_new_session" not in kw


def test_lnl_up_on_posix_keeps_its_own_session(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    calls = capture_popen(monkeypatch)
    with pytest.raises(Stop):
        service.up(tmp_path)
    (kw,) = calls
    assert kw["start_new_session"] is True and "creationflags" not in kw


@pytest.mark.parametrize("breakaway_refused", [False, True])
def test_the_real_mode_forwarder_starts_with_no_window(
    monkeypatch, tmp_path, breakaway_refused
) -> None:
    monkeypatch.setattr("sys.platform", "win32")
    calls = capture_popen(monkeypatch, fail_first=breakaway_refused)
    with pytest.raises(Stop):
        real.spawn_detached(["gh", "codespace", "ports", "forward"], tmp_path / "f.log")
    for kw in calls:
        assert kw["creationflags"] & winproc.CREATE_NO_WINDOW
        assert not kw["creationflags"] & winproc.DETACHED_PROCESS
    assert bool(calls[0]["creationflags"] & winproc.CREATE_BREAKAWAY_FROM_JOB)
    if breakaway_refused:  # retried without breakaway, still no window
        assert calls[1]["creationflags"] == winproc.BACKGROUND_FLAGS


def test_short_helpers_open_no_window(monkeypatch) -> None:
    monkeypatch.setattr("sys.platform", "win32")
    seen: list[dict] = []

    def run(cmd, **kw):
        seen.append(kw)
        return subprocess.CompletedProcess(cmd, 0, stdout="3 13\n", stderr="")

    monkeypatch.setattr(real, "gh_path", lambda: "gh")  # no real gh needed
    gh = real.make_gh(run=run)
    gh(["--version"])
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: "python")
    assert doctor.path_python_version() == (3, 13)
    assert len(seen) == 2
    assert all(kw["creationflags"] == winproc.CREATE_NO_WINDOW for kw in seen)


def test_every_spawn_in_the_package_goes_through_winproc() -> None:
    """No module starts a process without winproc's flags, and none uses DETACHED_PROCESS."""
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if path.name == "winproc.py":
            continue
        assert not re.search(r"subprocess\.DETACHED_PROCESS|CREATE_NEW_CONSOLE", text), path
        if re.search(r"subprocess\.(Popen|run|call|check_output)\(|\brun or subprocess", text):
            assert "winproc." in text, f"{path.name} starts a process without winproc"
