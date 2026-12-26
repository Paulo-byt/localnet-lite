"""Tests for `lnl doctor`. psutil and the other environment probes are mocked."""

from __future__ import annotations

import socket
from collections import namedtuple

import pytest
from typer.testing import CliRunner

from localnet_lite import __version__, doctor
from localnet_lite.cli import app
from localnet_lite.doctor import GIB, LITE_COMFORT_BYTES, LITE_FLOOR_BYTES, Mode

VMem = namedtuple("VMem", "total available percent used free")
WinMem = namedtuple("WinMem", "rss vms private")  # psutil pmem on Windows has .private
LinuxMem = namedtuple("LinuxMem", "rss vms shared")  # ... on Linux has .shared
MacMem = namedtuple("MacMem", "rss vms")

runner = CliRunner()
WIDE = {"COLUMNS": "200"}  # stop Rich wrapping the lines we assert on


class FakeProc:
    def __init__(self, pid: int, name: str | None, mem) -> None:
        self.info = {"pid": pid, "name": name, "memory_info": mem}


def gib(x: float) -> int:
    return int(x * GIB)


def fake_procs(monkeypatch: pytest.MonkeyPatch, procs: list[FakeProc], own=frozenset()) -> None:
    monkeypatch.setattr(doctor.psutil, "process_iter", lambda attrs=None: iter(procs))
    monkeypatch.setattr(doctor, "own_pids", lambda: set(own))


def fake_env(
    monkeypatch: pytest.MonkeyPatch,
    *,
    total_gib: float = 16.0,
    available_gib: float = 8.0,
    busy_ports: tuple[int, ...] = (),
    docker: str | None = None,
    procs: list[FakeProc] | None = None,
) -> None:
    fake_procs(monkeypatch, procs or [])
    total, available = int(total_gib * GIB), int(available_gib * GIB)
    monkeypatch.setattr(
        doctor.psutil,
        "virtual_memory",
        lambda: VMem(total, available, 0.0, total - available, available),
    )
    monkeypatch.setattr(doctor, "os_info", lambda: ("TestOS", "1.0"))
    monkeypatch.setattr(doctor, "python_version", lambda: "3.13.99")
    monkeypatch.setattr(
        doctor, "is_port_free", lambda port, host="127.0.0.1": port not in busy_ports
    )
    monkeypatch.setattr(doctor, "find_docker", lambda: docker)
    monkeypatch.setattr(doctor, "path_python_version", lambda: None)
    monkeypatch.setattr(doctor, "this_python", lambda: (3, 13))


# --- recommend()--------------------------------------------------------------


def test_recommend_lite_when_enough_memory() -> None:
    mode, reason = doctor.recommend(int(16 * GIB), int(8 * GIB))
    assert mode is Mode.LITE
    assert "8.0 GB of 16.0 GB" in reason


MIB = 1024**2
COMFORTABLE, TIGHT, TOO_LITTLE = doctor.Fit.COMFORTABLE, doctor.Fit.TIGHT, doctor.Fit.TOO_LITTLE


@pytest.mark.parametrize(
    ("free", "fit"),
    [
        (int(8 * GIB), COMFORTABLE),
        (int(1.2 * GIB), COMFORTABLE),
        (LITE_COMFORT_BYTES, COMFORTABLE),  # 0.7 GB exactly: inclusive
        (LITE_COMFORT_BYTES - 1, TIGHT),
        (int(0.5 * GIB), TIGHT),  # the owner's demo: Lite ran fine here
        (int(0.2 * GIB), TIGHT),
        (LITE_FLOOR_BYTES, TIGHT),  # Lite's own measured peak: inclusive
        (LITE_FLOOR_BYTES - 1, TOO_LITTLE),
        (int(0.1 * GIB), TOO_LITTLE),
        (0, TOO_LITTLE),
    ],
)
def test_fit_at_each_free_ram_level(free, fit) -> None:
    got, reason = doctor.assess(int(7.9 * GIB), free, "Windows")
    assert got is fit
    mode, _ = doctor.recommend(int(7.9 * GIB), free, "Windows")
    assert mode is (Mode.REAL if fit is TOO_LITTLE else Mode.LITE)  # Real only if Lite won't fit
    assert "Lite uses up to 168 MB (chain + miner + validator)" in reason
    assert "needs about 0.7" not in reason and "\n" not in reason


def test_messages_word_for_word() -> None:
    total = int(7.9 * GIB)
    assert doctor.assess(total, int(1.2 * GIB))[1] == (
        "1.2 GB of 7.9 GB RAM is free. Lite uses up to 168 MB (chain + miner + validator), "
        "which leaves room for Windows and your other apps."
    )
    assert doctor.assess(total, 512 * MIB)[1] == (
        "512 MB of 7.9 GB RAM is free. Lite uses up to 168 MB (chain + miner + validator), so "
        "it will run; but with under 0.7 GB free, Windows is near its limit and everything may "
        "slow down."
    )
    assert doctor.assess(total, 120 * MIB)[1] == (
        "Only 120 MB of 7.9 GB RAM is free: less than Lite itself needs. Lite uses up to "
        "168 MB (chain + miner + validator). Real mode runs the chain in Codespaces instead."
    )
    assert "macOS is near its limit" in doctor.assess(total, 512 * MIB, "Darwin")[1]


def test_amounts_under_1_gb_print_in_mb_so_they_never_contradict_the_threshold() -> None:
    # 0.69 GB would round to "0.7 GB free" next to "under 0.7 GB"
    reason = doctor.assess(int(7.9 * GIB), LITE_COMFORT_BYTES - 10 * MIB)[1]
    assert reason.startswith("706 MB of 7.9 GB RAM is free.")


def test_thresholds_come_from_the_measurement() -> None:
    # 0.4.0: 167.7 MB (ram_0.4.0.md), as a whole MB rounded up
    assert doctor.LITE_MEASURED_PEAK_MB == 167.7 and LITE_FLOOR_BYTES == 168 * MIB
    assert LITE_FLOOR_BYTES >= doctor.LITE_MEASURED_PEAK_MB * MIB


@pytest.mark.parametrize("below", [1, MIB // 3, MIB // 2, MIB - 1, MIB])
def test_just_below_the_floor_the_free_amount_printed_is_below_the_need(below) -> None:
    fit, reason = doctor.assess(int(7.9 * GIB), LITE_FLOOR_BYTES - below)
    assert fit is doctor.Fit.TOO_LITTLE
    assert reason.startswith("Only 167 MB of 7.9 GB RAM is free") and "up to 168 MB" in reason
    fit, reason = doctor.assess(int(7.9 * GIB), LITE_FLOOR_BYTES)
    assert fit is doctor.Fit.TIGHT and reason.startswith("168 MB of")
    assert LITE_COMFORT_BYTES - LITE_FLOOR_BYTES >= 0.5 * GIB  # D17: >= 0.5 GB headroom


# --- run_checks() -------------------------------------------------------------


def test_run_checks_collects_mocked_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env(
        monkeypatch, total_gib=8, available_gib=3, busy_ports=(9945,), docker="/usr/bin/docker"
    )
    report = doctor.run_checks()
    assert (report.os_name, report.os_release) == ("TestOS", "1.0")
    assert report.python_version == "3.13.99"
    assert report.total_ram_bytes == 8 * GIB
    assert report.available_ram_bytes == 3 * GIB
    assert report.ports_free == {9944: True, 9945: False}
    assert report.busy_ports == [9945]
    assert report.docker_path == "/usr/bin/docker"
    assert report.mode is Mode.LITE


# --- is_port_free() against real sockets (ephemeral ports, closed afterwards) --


def test_is_port_free_detects_listener() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert doctor.is_port_free(port) is False


def test_is_port_free_true_for_unused_port() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert doctor.is_port_free(port) is True


# --- CLI ----------------------------------------------------------------------


def test_cli_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"lnl {__version__}"


def test_cli_doctor_recommends_lite(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env(monkeypatch, total_gib=16, available_gib=8)
    result = runner.invoke(app, ["doctor"], env=WIDE)
    assert result.exit_code == 0, result.output
    out = result.output
    assert "TestOS 1.0" in out
    assert "3.13.99" in out
    assert "16.0 GB" in out
    assert "8.0 GB" in out
    assert "Port 9944" in out
    assert "Port 9945" in out
    assert "not found (not needed)" in out
    assert "in use" not in out
    assert "Recommendation: Lite mode." in out


def test_cli_doctor_recommends_real_and_flags_busy_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env(
        monkeypatch, total_gib=7.9, available_gib=0.1, busy_ports=(9944, 9945), docker="C:/d.exe"
    )
    result = runner.invoke(app, ["doctor"], env=WIDE)
    assert result.exit_code == 0, result.output
    out = result.output
    assert "Recommendation: Real mode." in out
    assert "port(s) 9944, 9945 are in use" in out
    assert "found: C:/d.exe" in out


def test_cli_without_args_shows_help() -> None:
    result = runner.invoke(app, [])
    assert "doctor" in result.output


# --- the SDK's os.fchmod wallet bug (Windows, Python < 3.13) ----------------------


@pytest.mark.parametrize(
    ("os_name", "version", "warns"),
    [
        ("Windows", (3, 12), True),
        ("Windows", (3, 11), True),
        ("Windows", (3, 13), False),
        ("Windows", (3, 14), False),
        ("Linux", (3, 12), False),
        ("Darwin", (3, 12), False),
    ],
)
def test_wallet_python_warning(os_name, version, warns) -> None:
    w = doctor.wallet_python_warning(os_name, version, "This Python")
    assert (w is not None) is warns
    if warns:
        assert "os.fchmod" in w and "3.13" in w and doctor.WALLET_FIX in w


def test_wallet_warnings_check_the_path_python(monkeypatch) -> None:
    monkeypatch.setattr(doctor, "this_python", lambda: (3, 13))
    monkeypatch.setattr(doctor, "path_python_version", lambda: (3, 12))
    (w,) = doctor.wallet_warnings("Windows")
    assert w.startswith("`python` on your PATH is Python 3.12")
    assert doctor.wallet_warnings("Linux") == ()
    monkeypatch.setattr(doctor, "path_python_version", lambda: None)
    assert doctor.wallet_warnings("Windows") == ()
    monkeypatch.setattr(doctor, "path_python_version", lambda: (3, 13))  # this one: no warning
    assert doctor.wallet_warnings("Windows") == ()


# --- D23: Linux and macOS 3.11-3.13, Windows 3.13 only ------------------------------


@pytest.mark.parametrize(
    ("os_name", "version", "refused"),
    [
        ("Windows", (3, 11), True),
        ("Windows", (3, 12), True),
        ("Windows", (3, 13), False),
        ("Linux", (3, 11), False),
        ("Linux", (3, 12), False),
        ("Darwin", (3, 11), False),
        ("Darwin", (3, 13), False),
    ],
)
def test_windows_needs_python_3_13(os_name, version, refused) -> None:
    from localnet_lite import pyversion

    e = pyversion.windows_python_error(os_name, version)
    assert (e is not None) is refused
    if refused:
        assert f"this is Python {version[0]}.{version[1]}" in e and pyversion.FIX in e
        assert "Linux and macOS support 3.11 to 3.13" in e


def test_the_supported_range_matches_the_package_metadata() -> None:
    import tomllib
    from pathlib import Path

    meta = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    assert meta["requires-python"] == ">=3.11,<3.14"
    for v in ("3.11", "3.12", "3.13"):
        assert f"Programming Language :: Python :: {v}" in meta["classifiers"]


def test_cli_doctor_fails_on_windows_before_3_13(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env(monkeypatch, total_gib=8, available_gib=4)
    monkeypatch.setattr(doctor, "os_info", lambda: ("Windows", "11"))
    monkeypatch.setattr(doctor, "this_python", lambda: (3, 12))
    r = runner.invoke(app, ["doctor"], env={"COLUMNS": "200"})
    assert r.exit_code == 1
    assert "Error:" in r.output and "needs Python 3.13" in r.output
    assert "Recommendation:" in r.output  # the rest of the report still prints


def test_cli_doctor_passes_on_linux_3_11(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env(monkeypatch, total_gib=8, available_gib=4)
    monkeypatch.setattr(doctor, "os_info", lambda: ("Linux", "6.8"))
    monkeypatch.setattr(doctor, "this_python", lambda: (3, 11))
    r = runner.invoke(app, ["doctor"], env={"COLUMNS": "200"})
    assert r.exit_code == 0 and "Error:" not in r.output


def test_every_other_command_refuses_on_windows_before_3_13(monkeypatch) -> None:
    from localnet_lite import pyversion

    monkeypatch.setattr(pyversion.platform, "system", lambda: "Windows")
    monkeypatch.setattr(pyversion, "this_python", lambda: (3, 11))
    r = runner.invoke(app, ["status"], env={"COLUMNS": "200"})
    assert r.exit_code == 1 and "needs Python 3.13" in r.output
    v = runner.invoke(app, ["--version"])  # still answers: it tells you what is installed
    assert v.exit_code == 0 and v.output.startswith("lnl ")


def test_path_python_version_handles_a_missing_or_broken_python(monkeypatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _n: None)
    assert doctor.path_python_version() is None

    def broken(*_a, **_k):
        raise OSError("not executable")

    monkeypatch.setattr(doctor.shutil, "which", lambda _n: "python")
    monkeypatch.setattr(doctor.subprocess, "run", broken)
    assert doctor.path_python_version() is None


def test_cli_doctor_prints_the_wallet_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env(monkeypatch, total_gib=8, available_gib=4)
    monkeypatch.setattr(doctor, "os_info", lambda: ("Windows", "11"))
    monkeypatch.setattr(doctor, "path_python_version", lambda: (3, 12))
    r = runner.invoke(app, ["doctor"], env={"COLUMNS": "200"})
    assert r.exit_code == 0  # this Python is 3.13 (fake_env); only the PATH one is old
    assert (
        "Warning:" in r.output and "Python 3.12" in r.output and "uv venv --python 3.13" in r.output
    )
