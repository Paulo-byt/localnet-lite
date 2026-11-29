"""Spike 3 (spikes/state_server): two client processes share one state server.

Runs the throwaway prototype end to end at a small size on every CI OS. It
checks consistency, real interleaving, and that no process is left running
(CLAUDE.md rule b).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RUN = Path(__file__).resolve().parents[1] / "spikes" / "state_server" / "run_spike.py"


def test_two_processes_share_state_consistently() -> None:
    result = subprocess.run(
        [sys.executable, str(RUN), "--count", "100", "--block-time", "0.02"],
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "| no process left running | PASS |" in result.stdout
    assert "FAIL" not in result.stdout
