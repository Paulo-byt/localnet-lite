"""Replay stored mainnet epochs through Lite's Yuma, offline, and print the result as a table.

    python tools/mainnet_replay.py [DIR]          # default tests/fixtures/mainnet
    python tools/mainnet_replay.py --summary FILE # a capture run's summary.json, as a table

Exit status 1 when any fixture's replay differs from what mainnet stored. CI runs it on
every push (ci.yml) and writes the table to the job summary; docs/evidence/mainnet_yuma.md
quotes it.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "tests" / "fixtures" / "mainnet"


def load(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes()))


def rows_from_dir(folder: Path) -> list[dict]:
    from localnet_lite import replay

    rows = []
    for path in sorted(folder.glob("sn*.json.gz"), key=lambda p: int(p.name[2:].split(".")[0])):
        fx = load(path)
        rep = replay.compare(fx)
        rows.append(
            {
                "netuid": fx["netuid"],
                "epoch_block": fx["epoch_block"],
                "spec_version": fx["spec_version"],
                "captured_at": fx["captured_at"],
                "variant": rep.variant,
                "n": fx["neurons"]["n"],
                "mechanisms": fx["params"]["mechanisms"],
                "commit_reveal": fx["params"]["commit_reveal"],
                "exact": rep.exact,
                "fields": {k: [f.equal, f.compared] for k, f in rep.fields.items()},
                "diffs": {k: f.diffs for k, f in rep.fields.items() if not f.exact},
                "notes": rep.notes,
            }
        )
    return rows


def table(rows: list[dict], failed: list[dict] | None = None) -> str:
    exact = sum(1 for r in rows if r["exact"])
    values = sum(c for r in rows for _, c in r["fields"].values())
    equal = sum(e for r in rows for e, _ in r["fields"].values())
    variants = collections.Counter(r["variant"] for r in rows)
    specs = sorted({r["spec_version"] for r in rows})
    out = [
        f"**{exact} of {len(rows)} mainnet epochs replay exactly** "
        f"({equal:,} of {values:,} stored values equal; runtime spec {', '.join(map(str, specs))})",
        "",
        "Variants: " + ", ".join(f"{v} {n}" for v, n in sorted(variants.items())),
        "",
        "| netuid | epoch block | variant | uids | commit-reveal | result |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        result = (
            "exact"
            if r["exact"]
            else "DIFFERS: "
            + "; ".join(f"{k} {e}/{c}" for k, (e, c) in r["fields"].items() if e != c)
        )
        mech = f" ({r['mechanisms']} mechanisms)" if r.get("mechanisms", 1) > 1 else ""
        out.append(
            f"| {r['netuid']} | {r['epoch_block']} | {r['variant']}{mech} | {r['n']} | "
            f"{'on' if r['commit_reveal'] else 'off'} | {result} |"
        )
    for f in failed or []:
        out.append(f"| {f['netuid']} | | not captured | | | {f['reason']} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", type=Path, default=DEFAULT)
    ap.add_argument("--summary", type=Path, help="a capture run's summary.json")
    a = ap.parse_args(argv)
    if a.summary:
        s = json.loads(a.summary.read_text(encoding="utf-8"))
        print(table(s["subnets"], s.get("failed")))
        return 0 if all(r["exact"] for r in s["subnets"]) else 1
    rows = rows_from_dir(a.folder)
    if not rows:
        print(f"no fixtures in {a.folder}", file=sys.stderr)
        return 1
    print(table(rows))
    return 0 if all(r["exact"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
