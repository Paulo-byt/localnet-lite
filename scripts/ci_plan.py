"""Pick CI's matrices for this run (docs/CI.md): `push`, `macos` or `full` from
.github/ci_matrix.json.

    python scripts/ci_plan.py JOB [JOB ...]      # writes JOB=<json> lines to $GITHUB_OUTPUT

SET (the reusable workflows' `set` input) picks one by name: the macOS workflow asks for
`macos`. Otherwise full on a schedule (nightly) or when full=true is asked for (the PyPI
publish does), and push everywhere else. Stdlib only: it runs before anything is installed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MATRIX = Path(__file__).resolve().parents[1] / ".github" / "ci_matrix.json"


def full(event: str, requested: str) -> bool:
    return event == "schedule" or requested.lower() == "true"


SETS = ("push", "macos", "full")


def plan(jobs: list[str], event: str, requested: str, named: str = "") -> dict[str, str]:
    m = json.loads(MATRIX.read_text(encoding="utf-8"))
    if named and named not in SETS:
        raise SystemExit(f"unknown matrix set {named!r}: use one of {', '.join(SETS)}")
    which = named or ("full" if full(event, requested) else "push")
    out = {job: json.dumps({"include": m[job][which]}, separators=(",", ":")) for job in jobs}
    out["set"] = which
    return out


def main(argv: list[str]) -> int:
    out = plan(
        argv,
        os.environ.get("GITHUB_EVENT_NAME", ""),
        os.environ.get("FULL", ""),
        os.environ.get("SET", ""),
    )
    lines = "".join(f"{k}={v}\n" for k, v in out.items())
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as f:
            f.write(lines)
    print(lines, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
