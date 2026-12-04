"""Where the reference miner's memory goes, on Linux (Phase 8B, the ~5 MB rise).

    python tools/miner_mem_profile.py [--python PATH]

Starts a private Lite chain, the reference owner, then the reference miner with the given
interpreter (default: this one), waits until it serves, and reads /proc/<pid>/smaps: the
miner's RSS grouped by mapping (each shared library, the heap, anonymous memory), largest
first, plus Python's own view (sys.version, the allocator, installed packages with
compiled bytecode). Stops everything afterwards. Linux only.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def smaps(pid: int) -> dict[str, int]:
    out: collections.Counter[str] = collections.Counter()
    name = "?"
    for line in Path(f"/proc/{pid}/smaps").read_text().splitlines():
        parts = line.split()
        if parts and "-" in parts[0] and len(parts) >= 5 and ":" not in parts[0]:
            name = parts[5] if len(parts) > 5 else "[anon]"
        elif line.startswith("Rss:"):
            out[name] += int(parts[1])
    return dict(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=sys.executable)
    a = ap.parse_args()
    from localnet_lite.lite import service

    home = Path(tempfile.mkdtemp(prefix="lnl-memprof-"))
    env = dict(os.environ, LNL_MODE="lite", LNL_HOME=str(home), PYTHONUNBUFFERED="1")
    service.up(home, block_time=0.25)
    miner = None
    try:
        subprocess.run([a.python, "-m", "examples.reference_subnet.owner"], env=env, check=True)
        miner = subprocess.Popen(
            [a.python, "-m", "examples.reference_subnet.miner", "--port", "8091"],
            env=env, stdout=subprocess.PIPE, text=True,
        )  # fmt: skip
        deadline = time.time() + 120
        for line in miner.stdout:
            if "serving" in line or time.time() > deadline:
                break
        time.sleep(3)
        rss = smaps(miner.pid)
        total = sum(rss.values())
        top = sorted(rss.items(), key=lambda kv: -kv[1])[:15]
        info = subprocess.run(
            [a.python, "-c", "import sys, sysconfig as s; print(sys.version); "
             "print(s.get_config_var('WITH_PYMALLOC'), s.get_config_var('CONFIG_ARGS'))"],
            capture_output=True, text=True,
        ).stdout  # fmt: skip
        site = Path(subprocess.run(
            [a.python, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
            capture_output=True, text=True).stdout.strip())  # fmt: skip
        pyc = sum(1 for _ in site.rglob("*.pyc"))
        print(json.dumps({"miner_rss_kb": total, "pyc_files_in_site_packages": pyc,
                          "python": info.strip().splitlines()}, indent=1))  # fmt: skip
        for name, kb in top:
            print(f"{kb:8d} kB  {name}")
    finally:
        if miner is not None:
            miner.kill()
            miner.wait()
        service.down(home)
    return 0


if __name__ == "__main__":
    sys.exit(main())
