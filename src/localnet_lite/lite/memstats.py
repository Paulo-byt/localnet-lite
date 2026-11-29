"""Current and peak memory of this process in MB, comparable across OSes."""

from __future__ import annotations

import sys

import psutil


def peak_rss_bytes() -> int:
    if sys.platform == "win32":
        return psutil.Process().memory_info().peak_wset
    import resource

    maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return maxrss if sys.platform == "darwin" else maxrss * 1024  # Linux reports KiB


def memory_mb() -> dict[str, float]:
    return {
        "rss_mb": round(psutil.Process().memory_info().rss / 2**20, 1),
        "peak_rss_mb": round(peak_rss_bytes() / 2**20, 1),
    }
