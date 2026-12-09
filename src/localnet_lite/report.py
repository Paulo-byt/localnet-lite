"""`lnl scenario report`: run scenarios and report every neuron's incentive, dividends and
emission, with `lnl why` for each neuron that earned no incentive, and the change against a
base report. The GitHub Action (action.yml, docs/ACTION.md) writes this to the job summary
and diffs pull requests against the base branch.

Each scenario runs on its own in-process Lite chain (lite/inprocess.py) with blocks on
demand, so a report is the same on every run and the explanations come from the very epoch
the numbers come from. The chain stays open until every zero-incentive neuron is explained.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPORT_VERSION = 1
RAO = 1e9


def run_one(path: Path, fork: Path | None = None) -> dict[str, Any]:
    """One scenario on a fresh in-process chain: its result, per-neuron numbers and whys."""
    import asyncio

    from .lite.inprocess import LiteChain
    from .lite.server import LITE_NETWORK
    from .runner import run_scenario
    from .scenario import load

    sc = load(path)
    with LiteChain(fork=fork, commit_reveal=False if fork else None) as chain:
        endpoint = f"{LITE_NETWORK} (in-process)"
        result = asyncio.run(run_scenario(chain.client(), sc, "lite", endpoint)).to_dict()
        netuid = result.get("netuid")
        neurons: dict[str, dict] = {}
        for role, n in ((result.get("observed") or {}).get("neurons") or {}).items():
            entry = {
                "uid": n["uid"],
                "incentive": round(float(n["incentive"]), 6),
                "dividends": round(float(n["dividends"]), 6),
                "emission_rao": int(n["emission_rao"]),
            }
            if entry["incentive"] == 0 and netuid is not None:
                try:
                    entry["why"] = str(chain.why(int(n["uid"]), int(netuid)))
                except RuntimeError as e:
                    entry["why"] = f"(lnl why: {str(e).removeprefix('ValueError: ')})"
            neurons[role] = entry
    failed = next(
        (s for s in result.get("steps") or [] if not _as_expected(s)),
        None,
    )
    return {
        "name": sc.name,
        "file": path.as_posix(),
        "passed": bool(result.get("passed")),
        "netuid": netuid,
        "block": (result.get("observed") or {}).get("block"),
        "failed_step": None if failed is None else _step_text(failed),
        "fatal": result.get("fatal"),
        "neurons": neurons,
    }


def _as_expected(s: dict) -> bool:
    return (s["success"] and s["expected_error"] is None) or (
        not s["success"] and s["error"] == s["expected_error"]
    )


def _step_text(s: dict) -> str:
    who = f" as {s['role']}" if s.get("role") else ""
    got = "ok" if s["success"] else f"failed: {s['error']}"
    return f"step {s['index']}, {s['action']}{who}: {got} (expected {s['expected_error'] or 'ok'})"


def build(paths: list[Path], fork: Path | None = None) -> dict[str, Any]:
    from . import __version__

    scenarios = [run_one(p, fork) for p in paths]
    return {
        "version": REPORT_VERSION,
        "localnet_lite": __version__,
        "fork": None if fork is None else Path(fork).name,
        "passed": all(s["passed"] for s in scenarios),
        "scenarios": scenarios,
    }


def diff(report: dict, base: dict) -> dict[str, dict[str, dict]]:
    """{scenario: {neuron: {"base": incentive or None, "now": incentive or None}}} for every
    neuron whose incentive changed, appeared or disappeared."""
    old = {s["name"]: s["neurons"] for s in base.get("scenarios") or []}
    out: dict[str, dict[str, dict]] = {}
    for s in report["scenarios"]:
        before = old.get(s["name"], {})
        roles = list(s["neurons"]) + [r for r in before if r not in s["neurons"]]
        for role in roles:
            a = before.get(role, {}).get("incentive")
            b = s["neurons"].get(role, {}).get("incentive")
            if a != b:
                out.setdefault(s["name"], {})[role] = {"base": a, "now": b}
    return out


def _num(x: float | None) -> str:
    return "-" if x is None else f"{x:.4f}"


def markdown(report: dict, base: dict | None = None, base_label: str = "the base branch") -> str:
    """The job summary: a table per scenario, the whys, and the diff against `base`."""
    n = len(report["scenarios"])
    ok = sum(s["passed"] for s in report["scenarios"])
    lines = [
        "## Localnet Lite: scenario report",
        "",
        f"{ok} of {n} scenario{'s' if n != 1 else ''} passed on Lite "
        f"(localnet-lite {report['localnet_lite']}"
        + (f", forked from {report['fork']}" if report.get("fork") else "")
        + "). Each ran on a fresh in-process chain with blocks on demand.",
        "",
    ]
    changes = diff(report, base) if base is not None else None
    if changes is not None:
        lines += ["### Incentive changes against " + base_label, ""]
        if not changes:
            lines += ["No neuron's incentive changed.", ""]
        else:
            lines += [
                "| Scenario | Neuron | Base | This change | Change |",
                "|---|---|---|---|---|",
            ]
            for name, roles in changes.items():
                for role, c in roles.items():
                    delta = (
                        f"{c['now'] - c['base']:+.4f}"
                        if None not in (c["base"], c["now"])
                        else ("new" if c["base"] is None else "gone")
                    )
                    lines.append(
                        f"| {name} | {role} | {_num(c['base'])} | {_num(c['now'])} | {delta} |"
                    )
            lines.append("")
    for s in report["scenarios"]:
        mark = "passed" if s["passed"] else "**FAILED**"
        lines += [f"### {s['name']}: {mark}", ""]
        if not s["passed"]:
            lines += [f"`{s['file']}`: {s['failed_step'] or s['fatal'] or 'failed'}", ""]
        if s["neurons"]:
            lines += [
                f"Subnet {s['netuid']}, observed at block {s['block']}.",
                "",
                "| Neuron | uid | Incentive | Dividends | Emission (alpha) |",
                "|---|---|---|---|---|",
            ]
            for role, x in s["neurons"].items():
                lines.append(
                    f"| {role} | {x['uid']} | {x['incentive']:.4f} | {x['dividends']:.4f} "
                    f"| {x['emission_rao'] / RAO:.6f} |"
                )
            lines.append("")
            for role, x in s["neurons"].items():
                if "why" in x:
                    lines += [
                        f"<details><summary>Why {role} (uid {x['uid']}) earned no incentive "
                        "(<code>lnl why</code>)</summary>",
                        "",
                        "```",
                        x["why"],
                        "```",
                        "</details>",
                        "",
                    ]
    return "\n".join(lines)


def load_report(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") != REPORT_VERSION:
        raise ValueError(f"{path}: not a localnet-lite report (version {data.get('version')})")
    return data
