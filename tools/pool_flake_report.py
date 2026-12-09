"""Summarize tools/pool_flake_diag.py's JSON lines against the hypotheses H1-H4.

python tools/pool_flake_report.py diag-*.jsonl
"""

from __future__ import annotations

import collections
import json
import sys


def load(paths: list[str]) -> list[dict]:
    rows = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            rows += [json.loads(line) for line in f if line.strip()]
    return rows


NL = chr(10)


def _lead(r: dict) -> int:
    return (r["reveal_round"] or 0) - r["round_at_submit"]


CHECKS = [
    ("H1: nonce moved by other than 1",
     lambda r: r["nonce_after"] - r["nonce_before"] not in (0, 1)),
    ("H2: over 100 blocks to the result", lambda r: r["blocks_to_result"] > 100),
    ("H3: a new drand round stored before the result",
     lambda r: r["round_at_result"] > r["round_at_submit"]),
    ("H3: reveal round at most 1 ahead of the stored round", lambda r: _lead(r) <= 1),
    ("H3: reveal round below the stored round at the result",
     lambda r: (r["reveal_round"] or 0) < r["round_at_result"]),
    ("H4: in the first 120 s of the container", lambda r: r["since_container_s"] < 120),
]  # fmt: skip


def report(rows: list[dict]) -> str:
    fails = [r for r in rows if not r["success"]]
    ok = [r for r in rows if r["success"]]
    pct = 100 * len(fails) / max(1, len(rows))
    out = [f"**{len(fails)} of {len(rows)} commits failed** ({pct:.1f}%)", ""]
    out += ["| outcome | count |", "|---|---|"]
    for msg, n in collections.Counter(r["error"] or r["message"] for r in rows).most_common():
        out.append(f"| {msg} | {n} |")
    if not fails:
        return NL.join(out)

    def frac(pred, of) -> str:
        return f"{sum(1 for r in of if pred(r))} of {len(of)}"

    out += ["", "| check | failed commits | successful commits |", "|---|---|---|"]
    out += [f"| {label} | {frac(pred, fails)} | {frac(pred, ok)} |" for label, pred in CHECKS]
    leads = collections.Counter(_lead(r) for r in rows)
    out += ["", "Reveal round minus stored round at submission, all commits: "
            + ", ".join(f"{k}: {v}" for k, v in sorted(leads.items()))]  # fmt: skip
    pos = collections.Counter((r["epoch_pos"], r["success"]) for r in rows)
    out += ["", "By place in the epoch (block - LastEpochBlock): "
            + ", ".join(f"{p}: {pos[(p, False)]} failed / {pos[(p, True)]} ok"
                        for p in sorted({r["epoch_pos"] for r in rows}))]  # fmt: skip
    return NL.join(out)


if __name__ == "__main__":
    print(report(load(sys.argv[1:])))
