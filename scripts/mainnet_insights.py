"""How incentive is distributed on mainnet: the why engine on every neuron of every subnet
and mechanism in the 133 stored mainnet epochs (tests/fixtures/mainnet), offline.

    python scripts/mainnet_insights.py --summary     # the headline and findings
    python scripts/mainnet_insights.py --write       # docs/evidence/mainnet_insights.{md,json,svg}
    python scripts/mainnet_insights.py --check       # CI: the committed files are what it makes

Every number comes from values that don't depend on the epoch's budget (incentive,
consensus, weights, validator permits: the 285,908-value group in mainnet_yuma.md), and
each epoch's replayed incentive is checked against what mainnet stored before it is used.
No emission amounts are used. The Markdown is aggregate only; the per-subnet detail is in
the JSON.

A "miner" here is a uid without a validator permit in that epoch. Each miner with zero
incentive gets the first cause `lnl why` gives, in the epoch's order.
"""

from __future__ import annotations

import argparse
import gzip
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "mainnet"
OUT = ROOT / "docs" / "evidence"
REPRO = "python scripts/mainnet_insights.py --summary"

# lnl why's first cause for zero incentive (why._zero_reasons) -> a category
CAUSES = [
    ("no validator with a permit gave it any weight", "no_weight"),
    ("Null consensus", "null_consensus"),
    ("every weight it was given was dropped", "dropped"),
    ("consensus for it is 0", "clipped_to_zero"),
    ("only validators with no active stake", "inactive_validators"),
    ("its rank rounds to 0", "rounds_to_zero"),
]
LABELS = {
    "earned": "earned incentive",
    "no_weight": "no permitted validator weighted it",
    "null_consensus": "Null consensus: only the top-stake neuron's weights count",
    "dropped": "every weight it got was dropped by the epoch's rules",
    "clipped_to_zero": "weighted, but consensus clipped every weight to 0",
    "inactive_validators": "weighted only by validators with no active stake",
    "rounds_to_zero": "weighted, but its share rounds to 0 (u16)",
}
COLORS = {
    "earned": "#2a9d8f",
    "no_weight": "#8d99ae",
    "null_consensus": "#e9c46a",
    "dropped": "#f4a261",
    "clipped_to_zero": "#e76f51",
    "inactive_validators": "#b5838d",
    "rounds_to_zero": "#6d597a",
}


def cause(text: str) -> str:
    for prefix, code in CAUSES:
        if text.startswith(prefix):
            return code
    raise ValueError(f"an lnl why cause this script doesn't know: {text!r}")


def fixtures() -> list[dict]:
    paths = sorted(FIXTURES.glob("sn*.json.gz"), key=lambda p: int(p.name[2:].split(".")[0]))
    return [json.loads(gzip.decompress(p.read_bytes())) for p in paths]


def analyse() -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    from localnet_lite import replay, why

    epochs = []
    for fx in fixtures():
        net = fx["netuid"]
        inps, _, _ = replay.explain_all(fx)
        for m, inp in enumerate(inps):
            run = why.traced_epoch(inp)
            t, out = run
            stored = fx["mechs"][m]["outputs"]["incentive"][: inp.n]
            if list(out.incentive) != list(stored):  # the replay must be mainnet's
                raise SystemExit(f"subnet {net} mechanism {m}: replayed incentive differs")
            total = sum(out.incentive)
            owner = fx.get("owner_uid")
            counts: Counter[str] = Counter()
            drops: Counter[str] = Counter()
            clipped_earners = 0
            for uid in range(inp.n):
                if t.permits[uid]:
                    continue  # a validator in this epoch, not a miner
                if out.incentive[uid]:
                    counts["earned"] += 1
                    r = why.explain(inp, uid, netuid=net, block=0, source="", run=run)
                    clipped_earners += r["as_miner"]["clipped"] > 0
                else:
                    r = why.explain(inp, uid, netuid=net, block=0, source="", run=run)
                    code = cause(r["zero"]["incentive"])
                    counts[code] += 1
                    if code == "dropped":  # which rule dropped its weights
                        kinds = {d["reason"] for d in r["as_miner"]["dropped"]}
                        drops["no_permit" if kinds == {"permit"} else "registered_after"] += 1
            top = max(range(inp.n), key=out.incentive.__getitem__) if inp.n else None
            epochs.append(
                {
                    "netuid": net,
                    "mechanism": m,
                    "epoch_block": fx["epoch_block"],
                    "captured_at": fx["captured_at"],
                    "consensus": fx["params"]["consensus"],
                    "commit_reveal": bool(fx["params"]["commit_reveal"]),
                    "uids": inp.n,
                    "validator_permits": sum(1 for p in t.permits if p),
                    "uids_with_incentive": sum(1 for x in out.incentive if x),
                    "top_uid": top,
                    "top_share": round(out.incentive[top] / total, 6) if total else 0.0,
                    "owner_uid": owner,
                    "owner_share": (
                        round(out.incentive[owner] / total, 6)
                        if total and owner is not None and owner < inp.n
                        else 0.0
                    ),
                    "miners": dict(sorted(counts.items())),
                    "earning_miners_with_a_clipped_weight": clipped_earners,
                    "dropped_by": dict(sorted(drops.items())),
                }
            )
    return summarize(epochs)


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.1f}%" if b else "0%"


def summarize(epochs: list[dict]) -> dict:
    miners: Counter[str] = Counter()
    drops: Counter[str] = Counter()
    for e in epochs:
        miners.update(e["miners"])
        drops.update(e["dropped_by"])
    all_miners = sum(miners.values())
    earned = miners["earned"]
    zero = all_miners - earned
    n_ep = len(epochs)
    subnets = len({e["netuid"] for e in epochs})
    top50 = sum(e["top_share"] >= 0.5 for e in epochs)
    top90 = sum(e["top_share"] >= 0.9 for e in epochs)
    owner50 = sum(e["owner_share"] >= 0.5 for e in epochs)
    owner_any = sum(e["owner_share"] > 0 for e in epochs)
    paid = [e["uids_with_incentive"] for e in epochs]
    clipped = sum(e["earning_miners_with_a_clipped_weight"] for e in epochs)
    dates = sorted(e["captured_at"] for e in epochs)
    blocks = sorted(e["epoch_block"] for e in epochs)
    return {
        "source": "tests/fixtures/mainnet: each subnet's latest epoch on finney, read-only",
        "captured": {"from": dates[0], "to": dates[-1]},
        "epoch_blocks": {"from": blocks[0], "to": blocks[-1]},
        "subnets": subnets,
        "epochs": n_ep,
        "two_mechanism_subnets": n_ep - subnets,
        "miners": all_miners,
        "outcomes": {k: miners[k] for k in LABELS if miners[k]},
        "zero_incentive": zero,
        "top_uid_at_least_half": top50,
        "top_uid_at_least_90pct": top90,
        "owner_at_least_half": owner50,
        "owner_any": owner_any,
        "median_uids_with_incentive": statistics.median(paid),
        "median_uids": statistics.median(e["uids"] for e in epochs),
        "earning_miners_with_a_clipped_weight": clipped,
        "dropped_by": dict(sorted(drops.items())),
        "per_epoch": epochs,
    }


def findings(s: dict) -> list[str]:
    o, m, n = s["outcomes"], s["miners"], s["epochs"]
    z, earned = s["zero_incentive"], o.get("earned", 0)
    nw, clip = o.get("no_weight", 0), s["earning_miners_with_a_clipped_weight"]
    top50, top90 = s["top_uid_at_least_half"], s["top_uid_at_least_90pct"]
    own = s["owner_at_least_half"]
    d = s["dropped_by"]
    return [
        f"**Why a miner earned nothing:** for {nw:,} of the {z:,} miners with zero incentive "
        f"({pct(nw, z)}), the first cause is that no validator with a permit weighted them. "
        "That is what `lnl why` shows for a single miner, and the first thing to check when "
        "a miner on your own subnet earns nothing.",
        f"**How incentive is spread:** {earned:,} of {m:,} miners ({pct(earned, m)}) earned "
        f"incentive in their subnet's latest epoch, and {z:,} ({pct(z, m)}) earned none. The "
        "count includes idle and newly registered uids, and many subnets pay only their top "
        "miners by design (winner-takes-all), so a high share of zeros is often intended.",
        f"**Concentration:** in {top50} of {n} epochs ({pct(top50, n)}), one uid received at "
        f"least half of the incentive, and in {top90} at least 90%. The median epoch paid "
        f"incentive to {s['median_uids_with_incentive']:g} of its {s['median_uids']:g} uids. "
        "In a winner-takes-all design, that is the intended outcome.",
        f"**The owner's hotkey:** in {own} of {n} epochs ({pct(own, n)}), at least half of "
        "the incentive went to the uid holding the subnet owner's hotkey, and some went to "
        f"it in {s['owner_any']}. Subnets often weight the owner's hotkey on purpose, to burn "
        "or recycle emission when there is no useful work to pay for. This data can't tell "
        "burning apart from other reasons, and it implies no wrongdoing.",
        f"**Consensus clipping is routine:** {pct(clip, earned)} of the miners that earned "
        f"({clip:,} of {earned:,}) had at least one validator's weight on them reduced to "
        f"consensus; {o.get('clipped_to_zero', 0):,} were reduced to 0.",
        f"**The epoch's rules account for the other zeros:** {o.get('null_consensus', 0):,} "
        "under Null consensus (only the top-stake neuron's weights count); "
        f"{o.get('dropped', 0):,} whose every weight was dropped ({d.get('no_permit', 0):,} "
        f"only by validators without a permit, {d.get('registered_after', 0):,} with "
        "weights set or committed before the miner registered); and "
        f"{o.get('rounds_to_zero', 0):,} whose share rounds to 0 at u16 precision.",
    ]


def headline(s: dict) -> str:
    nw = pct(s["outcomes"].get("no_weight", 0), s["zero_incentive"])
    return (
        f"When a mainnet miner earned no incentive, the usual reason ({nw} of cases) was "
        "that no validator weighted it at all: the first cause `lnl why` shows for a miner"
    )


CONTEXT = [
    "- **Winner-takes-all is a common design.** Many subnets pay only their top miners, so "
    "a high share of zero-incentive uids, or a few uids paid per epoch, can be exactly what "
    "the subnet intends.",
    "- **Owner-hotkey weight is often a burn.** Many subnets direct weight to the owner's "
    "hotkey on purpose, to burn or recycle emission when there is no useful work to pay "
    "for. This data can't tell that apart from other reasons, and implies no wrongdoing.",
    "- **Idle and newly registered uids count among the zeros.** A uid that has just "
    "registered, or doesn't serve, earns nothing until a validator weights it.",
]


def markdown(s: dict) -> str:
    n, m = s["epochs"], s["miners"]
    lines = [
        "# How incentive is distributed on mainnet",
        "",
        f"**{headline(s)}.**",
        "",
        f"`lnl why`'s engine on every neuron of every subnet and mechanism Localnet Lite "
        f"replays exactly: {s['subnets']} subnets, {n} epochs ({s['two_mechanism_subnets']} "
        f"subnets have a second mechanism), {m:,} miners. Each subnet's latest epoch, "
        f"blocks {s['epoch_blocks']['from']:,} to {s['epoch_blocks']['to']:,}, captured "
        f"read-only on {s['captured']['from'][:10]} between {s['captured']['from'][11:16]} "
        f"and {s['captured']['to'][11:16]} UTC. Everything here is aggregate: no subnet is "
        "named.",
        "",
        "Reproduce (offline, from the stored epochs): `" + REPRO + "`",
        "",
        "## Read the numbers with this context",
        "",
        "The data can't separate these, and each one changes what a number means:",
        "",
        *CONTEXT,
        "",
        "![Miners by outcome](mainnet_insights.svg)",
        "",
        "## Findings",
        "",
    ]
    for i, f in enumerate(findings(s), 1):
        lines.append(f"{i}. {f}")
    lines += [
        "",
        "## Every miner, by outcome",
        "",
        "| Outcome (`lnl why`'s first cause) | Miners | Share |",
        "|---|---|---|",
    ]
    for k, v in s["outcomes"].items():
        lines.append(f"| {LABELS[k]} | {v:,} | {pct(v, m)} |")
    lines += [
        "",
        "## How it was computed",
        "",
        "- **Data:** the stored mainnet epochs in `tests/fixtures/mainnet` (read-only "
        "captures, [mainnet_yuma.md](mainnet_yuma.md)). Before an epoch is used, its "
        "replayed incentive is checked equal to what mainnet stored, uid by uid.",
        "- **Values:** only those that don't depend on the epoch's budget (incentive, "
        "consensus, weights, validator permits: the 285,908-value group). No emission "
        "amounts are used.",
        "- **A miner** is a uid without a validator permit in that epoch. A miner with zero "
        "incentive is counted under the first cause `lnl why` gives, in the epoch's order.",
        "- **The owner** is the uid holding the subnet owner's hotkey at capture.",
        "- **Per-epoch counts** (outcomes, top-uid and owner shares), for reproducing these "
        "totals, are in [mainnet_insights.json](mainnet_insights.json); this page is "
        "aggregate only.",
        "",
        "## What this data can't show",
        "",
        "- **One epoch per subnet,** all captured within about 35 minutes: a snapshot, not "
        "a trend. A miner with zero incentive here may earn in the next epoch.",
        "- **Why validators weighted as they did.** Their scoring is off-chain. A miner no "
        "validator weighted may be offline, new, not yet scored, or simply not chosen.",
        "- **Intent behind owner weights.** The data shows the owner's hotkey received the "
        "incentive, not why: burning or recycling emission is a common reason.",
        "- **Money.** Emission amounts depend on the epoch's budget, which isn't stored on "
        "chain; they are left out.",
    ]
    return "\n".join(lines) + "\n"


def svg(s: dict) -> str:
    """A static bar: every miner by outcome, readable on light and dark pages."""
    # 600 wide, so that the legend stays readable when a phone scales it down
    w, bar_y, bar_h, left = 600, 72, 46, 20
    width = w - 2 * left
    total = s["miners"]
    parts, x = [], float(left)
    legend = []
    for i, (k, v) in enumerate(s["outcomes"].items()):
        seg = width * v / total
        parts.append(
            f'<rect x="{x:.1f}" y="{bar_y}" width="{seg:.1f}" height="{bar_h}" '
            f'fill="{COLORS[k]}"><title>{LABELS[k]}: {v:,} ({pct(v, total)})</title></rect>'
        )
        x += seg
        ly = 150 + 24 * i
        legend.append(
            f'<rect x="{left}" y="{ly - 12}" width="14" height="14" fill="{COLORS[k]}"/>'
            f'<text x="{left + 22}" y="{ly}" class="t">{LABELS[k]}: {v:,} ({pct(v, total)})</text>'
        )
    h = 150 + 24 * len(s["outcomes"]) + 10
    title = "How incentive is distributed on mainnet"
    sub = (
        f"{s['miners']:,} miners, {s['subnets']} subnets, {s['captured']['from'][:10]}: "
        "each one's outcome in its latest epoch"
    )
    return (
        "\n".join(
            [
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
                f'viewBox="0 0 {w} {h}" role="img" aria-label="{title}: {sub}">',
                "<style>.t{font:14px sans-serif;fill:#222}"
                ".h{font:bold 16px sans-serif;fill:#222}</style>",
                f'<rect width="{w}" height="{h}" fill="#fff"/>',
                f'<text x="{left}" y="32" class="h">{title}</text>',
                f'<text x="{left}" y="56" class="t">{sub}</text>',
                *parts,
                *legend,
                "</svg>",
            ]
        )
        + "\n"
    )


def write(s: dict) -> dict[Path, str]:
    detail = {k: v for k, v in s.items()}
    return {
        OUT / "mainnet_insights.md": markdown(s),
        OUT / "mainnet_insights.json": json.dumps(detail, indent=1) + "\n",
        OUT / "mainnet_insights.svg": svg(s),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", action="store_true", help="print the headline and findings")
    ap.add_argument("--write", action="store_true", help="write the docs/evidence files")
    ap.add_argument("--check", action="store_true", help="fail if the committed files differ")
    a = ap.parse_args()
    s = analyse()
    files = write(s)
    if a.write:
        for path, text in files.items():
            path.write_text(text, encoding="utf-8", newline="\n")
    if a.check:
        stale = [p.name for p, t in files.items() if p.read_text(encoding="utf-8") != t]
        if stale:
            print(f"stale: {', '.join(stale)}: run {Path(__file__).name} --write")
            return 1
        print("mainnet insights: the committed files are what the stored epochs give")
    if a.summary or not (a.write or a.check):
        print(headline(s).replace("`", "") + ".")
        print(
            f"({s['subnets']} subnets, {s['epochs']} epochs, {s['miners']:,} miners; blocks "
            f"{s['epoch_blocks']['from']:,} to {s['epoch_blocks']['to']:,}, captured "
            f"{s['captured']['from'][:10]})"
        )
        for i, f in enumerate(findings(s), 1):
            print(f"{i}. {f.replace('**', '').replace('`', '')}")
        print("Context the data can't separate:")
        for c in CONTEXT:
            print("  " + c.replace("- ", "", 1).replace("**", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
