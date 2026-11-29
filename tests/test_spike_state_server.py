"""Spike 3 (spikes/state_server): two client processes share one state server.

Runs the throwaway prototype end to end at a small size on every CI OS. It
checks consistency and that no process is left running (CLAUDE.md rule b).
Real interleaving is timing-dependent, so it is asserted only in CI's full-size run.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RUN = Path(__file__).resolve().parents[1] / "spikes" / "state_server" / "run_spike.py"


def test_two_processes_share_state_consistently() -> None:
    result = subprocess.run(
        # Interleaving depends on scheduling, so it isn't asserted here (it is in CI's
        # full-size Spike 3 summary run); every consistency and cleanup check still is.
        [
            sys.executable,
            str(RUN),
            "--count",
            "100",
            "--block-time",
            "0.02",
            "--allow-no-interleave",
        ],
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "| no process left running | PASS |" in result.stdout
    assert "FAIL" not in result.stdout
