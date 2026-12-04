"""Run the commands a doc shows, exactly as written (the fresh-user CI test).

    python scripts/run_doc_commands.py docs/QUICKSTART.md quickstart --shell bash --workdir DIR

Collects every fenced block whose info string is `<shell> <tag>` (for example
```` ```bash quickstart ````), in order, and runs them as one script in DIR: bash with
`set -euo pipefail`, or PowerShell 7 with native-command failures made fatal. Two
substitutions, so CI tests the commit under test rather than whatever main is: with
`--repo PATH`, `git clone https://github.com/Paulo-byt/localnet-lite` is cloned from PATH
instead; with `--wheel FILE`, the install spec `"localnet-lite[sdk]"` (from PyPI) becomes
`"FILE[sdk]"` (a wheel built from the checkout: the same install, at the commit under test).
Afterwards it
always runs `lnl down` (in the clone, or with the docs' `.venv`), so a failure leaves nothing
running.

With `--emit PATH` it only writes the script there (for running it somewhere else, such as
inside the devcontainer: CI's Codespace check).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

REPO_URL = "https://github.com/Paulo-byt/localnet-lite"
SPEC = '"localnet-lite[sdk]"'  # the docs' install spec, quoted as the docs write it
FENCE = re.compile(r"^```([^\n]*)\n(.*?)^```", re.M | re.S)


def blocks(markdown: str, shell: str, tag: str) -> list[str]:
    want = {f"{shell} {tag}", f"sh {tag}"}  # `sh` blocks are valid in both shells
    return [body for info, body in FENCE.findall(markdown) if info.strip() in want]


def script(markdown: str, shell: str, tag: str, repo: str | None, wheel: str | None = None) -> str:
    body = "\n".join(blocks(markdown, shell, tag))
    if not body.strip():
        raise SystemExit(f"no ```{shell} {tag} blocks found")
    if repo:
        body = body.replace(f"git clone {REPO_URL}", f"git clone {repo} localnet-lite")
    if wheel:
        if SPEC not in body:
            raise SystemExit(f"--wheel given but no `{SPEC}` in the {tag} blocks")
        body = body.replace(SPEC, f'"{Path(wheel).resolve().as_posix()}[sdk]"')
    if shell == "bash":
        return "set -euo pipefail\n" + body
    return (
        "$ErrorActionPreference = 'Stop'\n$PSNativeCommandUseErrorActionPreference = $true\n" + body
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("doc", type=Path)
    ap.add_argument("tag")
    ap.add_argument("--shell", choices=["bash", "powershell"], required=True)
    ap.add_argument("--workdir", type=Path, default=None)
    ap.add_argument("--emit", type=Path, default=None, help="write the script here; don't run")
    ap.add_argument("--repo", default=None, help="clone this path instead of GitHub")
    ap.add_argument("--wheel", default=None, help="install this wheel instead of from GitHub")
    args = ap.parse_args()
    doc = args.doc.read_text(encoding="utf-8")
    text = script(doc, args.shell, args.tag, args.repo, args.wheel)
    if args.emit:
        args.emit.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {args.emit} ({len(text.splitlines())} lines)")
        return 0
    if args.workdir is None:
        ap.error("--workdir is required unless --emit is given")
    args.workdir.mkdir(parents=True, exist_ok=True)
    ext = ".sh" if args.shell == "bash" else ".ps1"
    path = args.workdir / f"doc-commands{ext}"
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"--- running {path} ({len(text.splitlines())} lines) ---\n{text}\n---", flush=True)
    cmd = (
        ["bash", str(path)] if args.shell == "bash" else ["pwsh", "-NoProfile", "-File", str(path)]
    )
    t0 = time.monotonic()
    try:
        code = subprocess.run(cmd, cwd=args.workdir).returncode
    finally:  # never leave a chain running (CLAUDE.md rule b)
        clone = args.workdir / "localnet-lite"
        if clone.exists():
            subprocess.run(["uv", "run", "--no-sync", "lnl", "down"], cwd=clone, check=False)
        for lnl in (args.workdir / ".venv/Scripts/lnl.exe", args.workdir / ".venv/bin/lnl"):
            if lnl.exists():
                subprocess.run([str(lnl), "down"], cwd=args.workdir, check=False)
    print(f"--- exit {code} after {time.monotonic() - t0:.0f} s ---")
    return code


if __name__ == "__main__":
    sys.exit(main())
