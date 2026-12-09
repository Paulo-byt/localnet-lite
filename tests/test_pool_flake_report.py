"""tools/pool_flake_report.py: the hypothesis table from pool_flake_diag.py's JSON lines."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "pfr", Path(__file__).resolve().parents[1] / "tools" / "pool_flake_report.py"
)
pfr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pfr)


def row(ok: bool, **kw) -> dict:
    base = dict(
        i=0, since_container_s=300.0, head=100, epoch_pos=3, tempo=10, nonce_before=5,
        nonce_after=6 if ok else 5, reveal_round=1002, round_at_submit=1000,
        round_at_result=1000, success=ok, message="Success" if ok else "invalid",
        error=None if ok else "Invalid", head_after=101, blocks_to_result=1, seconds=0.3,
    )  # fmt: skip
    return base | kw


def test_report_counts_each_hypothesis() -> None:
    rows = [row(True), row(True), row(False, reveal_round=1001, round_at_result=1002)]
    text = pfr.report(rows)
    assert "**1 of 3 commits failed** (33.3%)" in text
    assert "| H3: a new drand round stored before the result | 1 of 1 | 0 of 2 |" in text
    assert "| H3: reveal round below the stored round at the result | 1 of 1 | 0 of 2 |" in text
    assert "| H1: nonce moved by other than 1 | 0 of 1 | 0 of 2 |" in text


def test_no_failures() -> None:
    assert "**0 of 2 commits failed**" in pfr.report([row(True), row(True)])
