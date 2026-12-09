"""Pick CI's matrices for this run (docs/CI.md): `push` or `full` from .github/ci_matrix.json.

    python scripts/ci_plan.py JOB [JOB ...]      # writes JOB=<json> lines to $GITHUB_OUTPUT

Full on a schedule (nightly), on a manual or reusable-workflow run asked for full=true (the
PyPI publish does), and nowhere else. Stdlib only: it runs before anything is installed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MATRIX = Path(__file__).resolve().parents[1] / ".github" / "ci_matrix.json"


def full(event: str, requested: str) -> bool:
    return event == "schedule" or requested.lower() == "true"


def plan(jobs: list[str], event: str, requested: str) -> dict[str, str]:
    m = json.loads(MATRIX.read_text(encoding="utf-8"))
    which = "full" if full(event, requested) else "push"
    out = {job: json.dumps({"include": m[job][which]}, separators=(",", ":")) for job in jobs}
    out["set"] = which
    return out


def main(argv: list[str]) -> int:
    out = plan(argv, os.environ.get("GITHUB_EVENT_NAME", ""), os.environ.get("FULL", ""))
    lines = "".join(f"{k}={v}\n" for k, v in out.items())
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as f:
            f.write(lines)
    print(lines, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
