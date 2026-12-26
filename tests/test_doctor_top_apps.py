"""`lnl doctor` lists the top apps by memory when RAM is short: below the comfortable level
(Lite, but close apps first) or below what Lite itself uses (Real).

The process table is mocked (psutil.process_iter), so results are deterministic.
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from localnet_lite import doctor
from localnet_lite.cli import app
from localnet_lite.doctor import (
    HEADROOM_GB,
    LITE_COMFORT_BYTES,
    LITE_FLOOR_BYTES,
    LITE_MEASURED_PEAK_MB,
)

from .test_doctor import WIDE, FakeProc, LinuxMem, MacMem, WinMem, fake_env, fake_procs, gib

runner = CliRunner()


def chrome_code_procs() -> list[FakeProc]:
    return [
        FakeProc(10, "chrome.exe", WinMem(gib(0.6), gib(2), gib(0.5))),
        FakeProc(11, "chrome.exe", WinMem(gib(0.6), gib(2), gib(0.5))),
        FakeProc(12, "CHROME.EXE", WinMem(gib(0.3), gib(1), gib(0.5))),  # min(rss, private)
        FakeProc(20, "Code.exe", WinMem(gib(0.8), gib(2), gib(0.8))),
        FakeProc(21, "Code.exe", WinMem(gib(0.4), gib(1), gib(0.4))),
        FakeProc(30, "slack.exe", WinMem(gib(0.5), gib(1), gib(0.5))),
        FakeProc(40, "notepad.exe", WinMem(gib(0.01), gib(0.1), gib(0.01))),
    ]


def test_thresholds_are_the_measured_peak_and_0_7_gb() -> None:
    # D9: Lite itself (chain + miner + validator); D17: >= 0.5 GB headroom, rounded up
    assert LITE_MEASURED_PEAK_MB == 167.7 and HEADROOM_GB == 0.5
    assert LITE_FLOOR_BYTES == 168 * 1024**2  # 167.7 MB, rounded up to a whole MB
    assert gib(0.7) == LITE_COMFORT_BYTES


def test_groups_all_processes_of_an_app_and_ranks_top_three(monkeypatch) -> None:
    fake_procs(monkeypatch, chrome_code_procs())
    apps = doctor.top_apps()
    assert [(a.name, a.processes) for a in apps] == [("chrome", 3), ("Code", 2), ("slack", 1)]
    assert apps[0].bytes == gib(0.5) + gib(0.5) + gib(0.3)
    assert apps[1].bytes == gib(1.2)


def test_skips_own_process_tree_uncloseable_and_access_denied(monkeypatch) -> None:
    procs = [
        FakeProc(1, "python.exe", WinMem(gib(3), gib(3), gib(3))),  # doctor itself
        FakeProc(2, "svchost.exe", WinMem(gib(2), gib(2), gib(2))),  # OS service
        FakeProc(3, "MsMpEng.exe", WinMem(gib(2), gib(2), gib(2))),  # antivirus
        FakeProc(4, None, None),  # AccessDenied leaves name/memory_info None
        FakeProc(5, "chrome.exe", WinMem(gib(1), gib(1), gib(1))),
    ]
    fake_procs(monkeypatch, procs, own={1})
    assert [a.name for a in doctor.top_apps()] == ["chrome"]


@pytest.mark.parametrize(
    ("mem", "expected"),
    [
        (WinMem(rss=gib(1), vms=gib(4), private=gib(0.25)), gib(0.25)),
        (WinMem(rss=gib(0.5), vms=gib(4), private=gib(2)), gib(0.5)),
        (LinuxMem(rss=gib(1), vms=gib(4), shared=gib(0.25)), gib(0.75)),
        (LinuxMem(rss=gib(0.1), vms=gib(4), shared=gib(0.5)), 0),
        (MacMem(rss=gib(0.7), vms=gib(4)), gib(0.7)),
    ],
)
def test_reclaimable_bytes_per_platform(mem, expected) -> None:
    assert doctor.reclaimable_bytes(mem) == expected


def test_app_key_strips_exe_only() -> None:
    assert doctor.app_key("chrome.exe") == "chrome"
    assert doctor.app_key("Code.EXE") == "Code"
    assert doctor.app_key("firefox") == "firefox"


def test_cli_real_below_lites_own_use_lists_apps_and_says_closing_is_enough(monkeypatch) -> None:
    fake_env(monkeypatch, total_gib=7.9, available_gib=0.1, procs=chrome_code_procs())
    out = runner.invoke(app, ["doctor"], env=WIDE).output
    assert "Recommendation: Real mode." in out
    assert "less than Lite itself needs" in out
    assert "Top apps by memory:" in out
    after = out.split("Top apps by memory:", 1)[1].splitlines()
    lines = [line.split() for line in after if line.startswith("  ")]
    assert [ln[0] for ln in lines] == ["chrome", "Code", "slack"]
    assert "3 processes" in out
    assert "1 process " in out
    # 1.3 + 1.2 + 0.5 = 3.0 GB; 0.1 + 3.0 >= 0.7 GB
    assert "Closing these would free ~3.0 GB, enough to run Lite comfortably." in out


def test_cli_tight_says_lite_will_run_but_close_apps_first(monkeypatch) -> None:
    fake_env(monkeypatch, total_gib=7.9, available_gib=0.5, procs=chrome_code_procs())
    out = runner.invoke(app, ["doctor"], env=WIDE).output
    assert "Recommendation: Lite mode, but close apps first." in out
    assert "so it will run; but with under 0.7 GB free" in out
    assert "Top apps by memory:" in out  # still listed
    assert "Closing these would free ~3.0 GB, enough to run Lite comfortably." in out
    assert "Real mode" not in out


def test_cli_says_when_closing_top_apps_still_leaves_it_tight(monkeypatch) -> None:
    procs = [FakeProc(1, "chrome.exe", WinMem(gib(0.2), gib(1), gib(0.2)))]
    fake_env(monkeypatch, total_gib=4, available_gib=0.3, procs=procs)  # 0.3 + 0.2 < 0.7
    out = runner.invoke(app, ["doctor"], env=WIDE).output
    assert "Recommendation: Lite mode, but close apps first." in out
    assert (
        "Closing these would free ~0.2 GB, enough for Lite mode, still short of the "
        "comfortable 0.7 GB." in out
    )


def test_cli_says_when_closing_top_apps_is_still_not_enough(monkeypatch) -> None:
    procs = [FakeProc(1, "chrome.exe", WinMem(gib(0.02), gib(1), gib(0.02)))]
    fake_env(monkeypatch, total_gib=4, available_gib=0.1, procs=procs)  # 0.1 GiB < 167.7 MB
    out = runner.invoke(app, ["doctor"], env=WIDE).output
    assert "Recommendation: Real mode." in out
    assert "Closing these would free ~0.0 GB, still not enough for Lite mode." in out


def test_lite_recommendation_does_not_scan_processes(monkeypatch) -> None:
    fake_env(monkeypatch, total_gib=16, available_gib=8)

    def boom(*_a, **_k):
        raise AssertionError("process table must not be scanned when Lite fits")

    monkeypatch.setattr(doctor.psutil, "process_iter", boom)
    out = runner.invoke(app, ["doctor"], env=WIDE).output
    assert "Recommendation: Lite mode." in out
    assert "Top apps" not in out
