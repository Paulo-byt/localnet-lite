"""Record a real terminal transcript for the landing page (run in CI, never invented).

    python scripts/capture_transcript.py site/transcript.json

Runs a short Localnet Lite session and stores every command with its exact output and
duration, plus the commit, the CI run that produced it, and the OS. The page replays this
file as is. Output is plain text (no colours) at 88 columns.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

COMMANDS = [
    "lnl --version",
    "lnl doctor",
    "lnl up",
    "lnl scenario run scenarios/basic.yaml",
    "lnl status",
    "lnl down",
]


def main() -> int:
    out = Path(sys.argv[1])
    env = {**os.environ, "COLUMNS": "88", "NO_COLOR": "1", "TERM": "dumb"}
    entries = []
    for cmd in COMMANDS:
        t0 = time.monotonic()
        p = subprocess.run(
            ["uv", "run", "--no-sync", *cmd.split()],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=600,
        )
        entries.append(
            {
                "cmd": cmd,
                "output": (p.stdout + p.stderr).rstrip(),
                "exit": p.returncode,
                "seconds": round(time.monotonic() - t0, 1),
            }
        )
        if p.returncode != 0:
            print(f"{cmd} exited {p.returncode}:\n{p.stdout}{p.stderr}", file=sys.stderr)
            return 1
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo, run_id = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
    record = {
        "commit": os.environ.get("GITHUB_SHA")
        or subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip(),
        "run_url": f"{server}/{repo}/actions/runs/{run_id}" if repo and run_id else None,
        "os": f"{platform.system()} {platform.release()}",
        "captured_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "entries": entries,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(f"wrote {out}: {len(entries)} commands")
    return 0


if __name__ == "__main__":
    sys.exit(main())
