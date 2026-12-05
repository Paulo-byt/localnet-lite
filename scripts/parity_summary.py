"""One line per check in a "Real mode and parity" CI artifact (`parity-reports`), in plain words.

    python scripts/parity_summary.py DIR

scripts/demo.ps1 step 6 prints this. The artifact holds two kinds of report:

- `parity-<scenario>.txt` from `lnl parity`: its `Result:` line, plus a pointer to
  LIMITATIONS when the scenario declares a `parity_known_gap` and differences were found;
- the readiness checks, which aren't scenarios: `parity-compat.txt` (the SDK calls real
  subnets' validators use, compared on both chains; last line `PARITY` or `N DIFFERENCES`)
  and `parity-crv3-lite.txt` / `parity-crv3-real.txt` (the commit-reveal probe; last line
  `REVEALED: committed at block N, revealed at block M ...; due at block D ...` or
  `NOT REVEALED ...`). Reveals are reported in blocks against the block the reveal period
  made them due at, never in seconds (on Real the SDK returns after inclusion, so a reveal
  can be in before the probe's first look, which read as "0 s");
- `parity-why-real.txt`: `lnl why --real`, an epoch read off the official localnet and
  replayed through Lite's Yuma (`This replay matches what the chain stored (...)`).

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
    "why-real": "lnl why on Real, replayed",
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


REVEAL = re.compile(
    r"REVEALED: committed at block (?P<commit>\d+), "
    r"revealed (?P<by>at|by) block (?P<reveal>\d+) .*?"
    r"due at block (?P<due>\d+), .*?\(reveal period (?P<period>\d+) epoch\(s\) x "
    r"tempo (?P<tempo>\d+)\)"
)


def crv3_reveal(text: str) -> dict[str, int | bool] | None:
    """The probe's verdict (tools/crv3_probe.py `verdict`), as numbers."""
    m = REVEAL.match(_last_line(text))
    if not m:
        return None
    nums = {k: int(v) for k, v in m.groupdict().items() if k != "by"}
    return nums | {"exact": m.group("by") == "at"}


RETRIES = re.compile(r'^\{"set_weights":.*"retries": (\d+)', re.M)


def crv3_retries(text: str) -> int | None:
    """How many times the probe retried SetWeights after the pool rejected it (U5)."""
    m = RETRIES.search(text)
    return int(m.group(1)) if m else None


def crv3_result(text: str) -> str:
    result = _crv3_verdict(text)
    if (n := crv3_retries(text)) is not None:
        result += f" [pool retries: {n}]"
    return result


def _crv3_verdict(text: str) -> str:
    last = _last_line(text)
    if r := crv3_reveal(text):
        waited = r["reveal"] - r["commit"]
        epochs = "epoch" if r["period"] == 1 else "epochs"
        at = "at" if r["exact"] else "by"
        head = f"committed at block {r['commit']}, revealed {at} block {r['reveal']}"
        head += f" ({waited} block{'s' if waited != 1 else ''} later)"
        rule = f"reveal period {r['period']} {epochs} of {r['tempo']} blocks"
        if r["reveal"] == r["due"]:
            return f"{head}: due then, at the end of the commit's epoch ({rule})"
        late = r["reveal"] - r["due"]
        return f"{head}: {late} blocks after its due block {r['due']} ({rule}); drand pulse late"
    if last.startswith("REVEALED after"):  # an older report, in seconds
        return "revealed (this older report has no block numbers)"
    if last.startswith("NOT REVEALED"):
        return "FAILED: " + last.replace("NOT REVEALED", "not revealed", 1)
    return NO_RESULT


def crv3_comparison(lite: str, real: str) -> str | None:
    """Why the two probes waited a different number of blocks, in one line."""
    a, b = crv3_reveal(lite), crv3_reveal(real)
    if not (a and b):
        return None
    on_time = [r["reveal"] == r["due"] for r in (a, b)]
    if all(on_time):
        return (
            "same rule, both on time: revealed in the block that ends the commit's epoch; "
            "the wait differs only by where in its epoch each commit landed"
        )
    late = " and ".join(n for n, ok in zip(("Lite", "Real"), on_time, strict=True) if not ok)
    return f"same rule; {late} revealed after the due block, waiting for its drand pulse"


WHY = re.compile(r"This replay (matches|DIFFERS from) what the chain stored \((.+)\)\.")


def why_result(text: str) -> str:
    """`lnl why --real`: did each replayed epoch match what the chain stored?"""
    found = WHY.findall(text)
    if not found:
        return NO_RESULT
    if all(v == "matches" for v, _ in found):
        return f"replay matches the chain ({found[-1][1]})"
    return "DIFFERS: " + "; ".join(f for v, f in found if v != "matches")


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
            fn = {"compat": compat_result, "why-real": why_result}.get(name, crv3_result)
            lines.append(f"{label:<{WIDTH}} {fn(reports[name])}")
    pair = reports.get("crv3-lite"), reports.get("crv3-real")
    if all(pair) and (why := crv3_comparison(*pair)):
        lines.append(f"{'commit-reveal, Lite vs Real':<{WIDTH}} {why}")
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
