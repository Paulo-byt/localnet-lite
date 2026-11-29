"""Current and peak memory of this process, comparable across OSes."""

from __future__ import annotations

import sys

import psutil


def memory_mb() -> dict[str, float]:
    mi = psutil.Process().memory_info()
    if sys.platform == "win32":
        peak = mi.peak_wset
    else:
        import resource

        maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak = maxrss if sys.platform == "darwin" else maxrss * 1024
    return {"rss_mb": round(mi.rss / 2**20, 1), "peak_rss_mb": round(peak / 2**20, 1)}
