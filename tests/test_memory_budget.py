"""`lnl doctor` must stay under its 150 MB peak-memory budget (see docs/DECISIONS.md)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BUDGET_MB = 150
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "measure_doctor_memory.py"


def test_doctor_peak_memory_under_budget() -> None:
    # A fresh interpreter, so pytest's own imports don't count towards the peak.
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        encoding="utf-8",  # Rich draws box characters; Windows would default to cp1252
        timeout=60,
        env={**os.environ, "COLUMNS": "120", "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    last = result.stdout.strip().splitlines()[-1]
    assert last.startswith("peak_rss_mb="), result.stdout
    peak = float(last.split("=", 1)[1])
    assert peak < BUDGET_MB, f"lnl doctor peaked at {peak} MB (budget {BUDGET_MB} MB)"
