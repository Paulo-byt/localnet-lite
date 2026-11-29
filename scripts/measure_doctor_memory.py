"""Run `lnl doctor` in this process and report the process's peak memory.

Usage:  uv run python scripts/measure_doctor_memory.py

The last line printed is `peak_rss_mb=<float>`. It covers the whole Python process:
interpreter start-up, CLI imports, psutil and the checks themselves. Peak working
set on Windows, ru_maxrss on Linux/macOS.
"""

from __future__ import annotations

import sys


def peak_rss_bytes() -> int:
    if sys.platform == "win32":
        import psutil  # already imported by doctor, so this adds nothing

        return psutil.Process().memory_info().peak_wset
    import resource

    maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return maxrss if sys.platform == "darwin" else maxrss * 1024  # Linux reports KiB


def main() -> int:
    from typer.main import get_command

    from localnet_lite.cli import app

    get_command(app).main(["doctor"], prog_name="lnl", standalone_mode=False)
    print(f"peak_rss_mb={peak_rss_bytes() / 1024**2:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
