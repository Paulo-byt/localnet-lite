"""One line per check in a "Real mode and parity" CI artifact (`parity-reports`), in plain words.

    python scripts/parity_summary.py DIR

scripts/demo.ps1 step 6 prints this. The artifact holds two kinds of report:

- `parity-<scenario>.txt` from `lnl parity`: its `Result:` line, plus a pointer to
  LIMITATIONS when the scenario declares a `parity_known_gap` and differences were found;
- the readiness checks, which aren't scenarios: `parity-compat.txt` (the SDK calls real
  subnets' validators use, compared on both chains; last line `PARITY` or `N DIFFERENCES`)
  and `parity-crv3-lite.txt` / `parity-crv3-real.txt` (the commit-reveal probe; last line
  `REVEALED after N s: ...` or `NOT REVEALED ...`).

Every line printed has a result: a report without one says so, rather than showing a blank.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIDTH = 34

CHECKS = {
    "compat": "SDK calls used by real subnets",
    "crv3-lite": "commit-reveal probe, Lite",
    "crv3-real": "commit-reveal probe, Real",
}
NO_RESULT = "no result in the report (see the CI run)"


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def compat_result(text: str) -> str:
    oks = len(re.findall(r"^ok\s", text, re.M))
    last = _last_line(text)
    if last == "PARITY":
        return f"PARITY ({oks} of {oks} checks match)"
    if m := re.fullmatch(r"(\d+) DIFFERENCES", last):
        return f"DIFFERENCES ({m.group(1)} of {oks + int(m.group(1))} checks differ)"
    return NO_RESULT


def crv3_result(text: str) -> str:
    last = _last_line(text)
    if m := re.match(r"REVEALED after (\d+) s", last):
        return f"weights committed, then revealed after {m.group(1)} s"
    if last.startswith("NOT REVEALED"):
        return "FAILED: " + last.lower()
    return NO_RESULT


def scenario_result(name: str, text: str, scenarios: Path) -> str:
    m = re.search(r"^Result: (.+)$", text, re.M)
    if not m:
        return NO_RESULT
    result = m.group(1).strip()
    yaml = scenarios / f"{name}.yaml"
    known_gap = yaml.exists() and re.search(
        r"^parity_known_gap:", yaml.read_text(encoding="utf-8"), re.M
    )
    if "DIFFERENCES" in result and known_gap:
        result += "  (documented gap: LIMITATIONS.md B12)"
    return result


def summary(folder: Path, scenarios: Path = ROOT / "scenarios") -> list[str]:
    """Scenarios first (alphabetical), then the other checks, each `label  result`."""
    reports = {
        p.stem.removeprefix("parity-"): p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(folder.glob("parity-*.txt"))
    }
    lines = []
    for name, text in reports.items():
        if name not in CHECKS:
            lines.append(f"{name:<{WIDTH}} {scenario_result(name, text, scenarios)}")
    for name, label in CHECKS.items():
        if name in reports:
            fn = compat_result if name == "compat" else crv3_result
            lines.append(f"{label:<{WIDTH}} {fn(reports[name])}")
    return lines


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__.split("\n\n")[1].strip(), file=sys.stderr)
        return 2
    for line in summary(Path(argv[0])):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
