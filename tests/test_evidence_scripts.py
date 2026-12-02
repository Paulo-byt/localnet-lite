"""The scripts that produce landing-page evidence: the remote-link history totals what the
CI reports say, and the transcript recorder refuses personal paths."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


history = load("remote_link_history")
capture = load("capture_transcript")


def report(ok: bool, attempts: int, success: bool = True, diffs=()) -> dict:
    return {
        "report": {"ok": ok, "differences": [{"what": d} for d in diffs]},
        "real": {
            "steps": [
                {"action": "register_subnet", "success": True},
                {"action": "register", "success": success, "attempts": attempts},
            ]
        },
    }


def test_registration_is_read_from_the_register_step_only() -> None:
    r = history.registration(report(True, 1))
    assert r == {
        "landed": 1,
        "tried": 1,
        "attempts": [1],
        "parity": "PARITY",
        "differences": [],
    }
    r = history.registration(report(False, 3, success=False, diffs=["bonds of owner (u16)"]))
    assert (r["landed"], r["attempts"], r["parity"]) == (0, [3], "DIFFERENCES FOUND")


def test_render_totals_and_lists_differences() -> None:
    rows = [
        {"url": "https://x/1", "commit": "aaaaaaa", "date": "2026-12-02", "job": "success",
         **history.registration(report(True, 1))},
        {"url": "https://x/2", "commit": "bbbbbbb", "date": "2026-12-01", "job": "failure",
         **history.registration(report(False, 2, diffs=["bonds of owner (u16)"]))},
    ]  # fmt: skip
    text = history.render(rows)
    assert "**Miner registrations landed: 2 of 2, 1 on the first attempt, across 2 runs.**" in text
    assert "| [run](https://x/2) | 2026-12-01 | `bbbbbbb` | 1/1 | 2 | DIFFERENCES FOUND |" in text
    assert "- `bbbbbbb` (job failure): registration 1/1; differences: bonds of owner (u16)" in text


def test_committed_history_matches_its_own_totals() -> None:
    text = (ROOT / "docs" / "evidence" / "remote_link_ci_history.md").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.startswith("| [run](")]
    landed = sum(int(r.split("|")[4].strip().split("/")[0]) for r in rows)
    assert f"landed: {landed} of {len(rows)}," in text


def test_capture_refuses_the_home_dir_and_user_name(monkeypatch) -> None:
    monkeypatch.setattr(capture.Path, "home", staticmethod(lambda: Path(r"C:\Users\someone")))
    monkeypatch.setattr(capture.getpass, "getuser", lambda: "someone")
    assert capture.personal(r"state in C:\Users\someone\code\.lnl")
    assert capture.personal("hello someone")
    assert not capture.personal("Docker found: C:\\Program Files\\Docker\\docker.EXE; a user")
