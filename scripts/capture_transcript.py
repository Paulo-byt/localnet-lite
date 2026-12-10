"""Record a real terminal transcript for the landing page (never invented).

    python scripts/capture_transcript.py site/transcript.json --machine "a 7.9 GB Windows 11 laptop"
    python scripts/capture_transcript.py site/transcript-fork.json --flow fork --machine "..."

Runs a short Localnet Lite session and stores every command with its exact output and
duration, plus the commit, the machine, the OS, and the CI run if there is one. The page
replays this file as is. Output is plain text (no colours) at 88 columns.

`--flow fork` records `scripts/demo.ps1 -Fork`'s commands, as it runs them: a stored capture
of mainnet subnet 64 loaded offline, `lnl why` on its top miner (uid 21) in mainnet's own
epoch, a warp of one tempo plus a block (361), `lnl why` on its best-staked validator (uid 1)
in Lite's epoch, then `lnl down`.

`lnl status` comes before `lnl scenario run`: a scenario runs on its own temporary chain,
so the chain `lnl status` shows never has the scenario's subnet.

Refuses to write a transcript containing the home directory or the user name, and refuses
to record from a commit with uncommitted changes (the page links the commit).
"""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

COMMANDS = [
    "lnl --version",
    "lnl doctor",
    "lnl up",
    "lnl status",
    "lnl scenario run scenarios/basic.yaml",
    "lnl down",
]
FORK_COMMANDS = [
    "lnl fork load tests/fixtures/mainnet/sn64.json.gz --commit-reveal off --block-time 1",
    "lnl why 21 --netuid 64",
    "lnl warp 361",
    "lnl why 1 --netuid 64",
    "lnl down",
]
FLOWS = {"quickstart": COMMANDS, "fork": FORK_COMMANDS}


def os_label() -> str:
    if platform.system() == "Windows":
        build = int(platform.version().split(".")[-1] or 0)
        return f"Windows {'11' if build >= 22000 else platform.release()}"
    return f"{platform.system()} {platform.release()}"


def personal(text: str) -> list[str]:
    """Personal strings found in `text`: the home directory or the user name."""
    home, user = str(Path.home()), getpass.getuser()
    found = [s for s in {home, home.replace("\\", "/")} if s.lower() in text.lower()]
    if user and len(user) > 2 and re.search(rf"\b{re.escape(user)}\b", text):
        found.append(f"user name {user!r}")
    return found


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True).stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--machine", required=True, help='e.g. "a 7.9 GB Windows 11 laptop"')
    ap.add_argument("--flow", choices=sorted(FLOWS), default="quickstart")
    a = ap.parse_args()
    if git("status", "--porcelain", "--untracked-files=no"):
        print("commit or stash your changes first: the page links the commit", file=sys.stderr)
        return 1
    env = {**os.environ, "COLUMNS": "88", "NO_COLOR": "1", "TERM": "dumb"}
    env.pop("LNL_HOME", None)  # the default state dir: `lnl up` then prints no path
    entries = []
    for cmd in FLOWS[a.flow]:
        t0 = time.monotonic()
        p = subprocess.run(
            ["uv", "run", "--no-sync", *cmd.split()],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env={**env, "PYTHONIOENCODING": "utf-8"},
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
            subprocess.run(["uv", "run", "--no-sync", "lnl", "down"], capture_output=True)
            return 1
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo, run_id = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
    record = {
        "commit": os.environ.get("GITHUB_SHA") or git("rev-parse", "HEAD"),
        "run_url": f"{server}/{repo}/actions/runs/{run_id}" if repo and run_id else None,
        "flow": a.flow,
        "machine": a.machine,
        "os": os_label(),
        "captured_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "entries": entries,
    }
    text = json.dumps(record, indent=2, ensure_ascii=False)
    leaks = personal(text)
    if leaks:
        print(f"not written: the transcript contains {leaks}", file=sys.stderr)
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text + "\n", encoding="utf-8")
    print(f"wrote {a.out}: {len(entries)} commands on {record['os']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
