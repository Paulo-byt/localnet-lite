"""`lnl parity`: run one scenario on Lite and on Real, then report what differs.

Three kinds of finding:

- **match**: the same on both chains (a step's outcome, a neuron's uid, hotkey, axon or
  validator permit, a stored weights row, ...);
- **difference**: not the same, and it should be: a Lite fidelity bug or a behaviour Lite
  doesn't model yet;
- **expected difference**: a field that legitimately depends on block timing, each with
  its cause. Lite ports Yuma and the coinbase from the runtime (D12), so consensus,
  incentive, dividends, emission and bonds are compared exactly. Only two fields can
  differ by timing: `active` (same activity rule, but each run takes a different number
  of blocks) and alpha stake (it accumulates every epoch since start_call). Block
  numbers, the netuid and registration retries are notes.

`compare()` and `render()` are pure (no SDK, no network), so they're tested on every OS.
`run_lite()` / `run_real()` need the `sdk` extra.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Lite ports Yuma and the coinbase from the runtime (D12), so the epoch's outputs are
# compared exactly: no tolerance (the u16 values and rao amounts are integers on both).
EXACT_NEURON = (
    "uid",
    "hotkey",
    "axon",
    "validator_permit",
    "consensus",
    "incentive",
    "dividends",
    "rank",
    "trust",
    "emission_rao",
)
# D21: aligned (Lite replayed Real's block offsets) on a fresh chain (the same netuid on
# both), the pool and stake compare exactly, like every other field. (A 100-rao allowance
# for stake was dropped in Phase 8B once the dividend take split, H8, was ported.)
BUSY_CHAIN_REASON = (
    "chain history: Real's chain has run other scenarios, whose subnets share each block's TAO "
    "emission and the pool's path with this one; Lite's private chain has only this subnet "
    "(compared exactly on a fresh chain: CI gives every scenario its own localnet)"
)
POOL_REASON = BUSY_CHAIN_REASON
ROUNDING_REASON = (
    "fixed-point rounding: this neuron's stake differs by block timing, so the I32F32 "
    "normalization of active stake truncates differently; allowed only up to one I32F32 "
    "unit of the epoch budget (budget / 2^32, rounded up)"
)
STAKE_REASON = (
    "depends on block timing: stake accumulates every epoch since start_call, and the "
    "number of epochs depends on how many blocks each run took"
)

# Both chains apply the same rule (an epoch marks a neuron inactive once last_update +
# 138 blocks has passed, D10), but Real spends more blocks on each step (registration
# retries), so the flag can legitimately differ. Equal values still count as a match.
TIMING_REASON = (
    "depends on block timing: inactive once last_update + 138 blocks has passed at an epoch "
    "(same rule on both; Real spends more blocks, e.g. on registration retries)"
)


@dataclass
class Finding:
    what: str
    lite: str
    real: str
    note: str = ""


@dataclass
class Report:
    scenario: str
    lite_endpoint: str
    real_endpoint: str
    matches: list[Finding] = field(default_factory=list)
    differences: list[Finding] = field(default_factory=list)
    expected: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)
    # each side that stopped with an error or failed its setup: the scenario didn't run in
    # full, so even with no differences it is not parity (both sides can stop at the same
    # step for unrelated reasons)
    stopped: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.differences and not self.stopped

    def to_dict(self) -> dict:
        def rows(xs: list[Finding]) -> list[dict]:
            return [vars(x) for x in xs]

        return {
            "scenario": self.scenario,
            "lite_endpoint": self.lite_endpoint,
            "real_endpoint": self.real_endpoint,
            "ok": self.ok,
            "stopped": self.stopped,
            "steps": self.steps,
            "matches": rows(self.matches),
            "differences": rows(self.differences),
            "expected_differences": rows(self.expected),
            "notes": self.notes,
        }


def _outcome(step: dict | None) -> str:
    if step is None:
        return "not run"
    return "ok" if step["success"] else f"failed: {step['error']}"


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.4f}"
    if isinstance(v, dict):
        return ", ".join(f"{k}={_fmt(x)}" for k, x in sorted(v.items())) or "{}"
    return "-" if v is None else str(v)


RETRY_KINDS = (
    ("AncientBirthBlock", "AncientBirthBlock"),
    ("BadProof", "BadProof"),
    ("shielded inner expiration is not yet finalized", "shield flake"),
    ("The pool marked the extrinsic invalid after submission", "shield flake"),
)


def retry_kinds(errors: list[str]) -> dict[str, int]:
    """Count retried registration failures by kind (D10's evidence categories)."""
    counts: dict[str, int] = {}
    for e in errors:
        kind = next((k for marker, k in RETRY_KINDS if marker in e), "other")
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def compare(lite: dict, real: dict) -> Report:
    """Compare two RunResult.to_dict() outputs (Lite first, then Real)."""
    rep = Report(lite["scenario"], lite["endpoint"], real["endpoint"])

    def put(what: str, a: Any, b: Any, note: str = "") -> None:
        f = Finding(what, _fmt(a), _fmt(b), note)
        (rep.matches if a == b else rep.differences).append(f)

    for side, run in (("Lite", lite), ("Real", real)):
        if run.get("fatal"):
            rep.notes.append(f"{side} stopped with an error: {run['fatal']}")
            rep.stopped.append(side)
        for s in run.get("setup") or []:
            if not s.get("ok"):
                rep.notes.append(f"{side} setup failed: {s['what']}: {s.get('error')}")
                if side not in rep.stopped:
                    rep.stopped.append(side)
    if real.get("setup"):
        rep.notes.append(
            "Real-only setup (not compared): " + "; ".join(s["what"] for s in real["setup"])
        )

    ls, rs = lite.get("steps") or [], real.get("steps") or []
    for i in range(max(len(ls), len(rs))):
        a = ls[i] if i < len(ls) else None
        b = rs[i] if i < len(rs) else None
        ref = a or b
        label = f"step {ref['index']} {ref['action']}" + (
            f" as {ref['role']}" if ref["role"] else ""
        )
        expect = ref["expected_error"]
        rep.steps.append(
            {
                "index": ref["index"],
                "action": ref["action"],
                "role": ref["role"],
                "call": ref["call"],
                "expect": f"error {expect}" if expect else "ok",
                "lite": _outcome(a),
                "real": _outcome(b),
                "match": _outcome(a) == _outcome(b),
            }
        )
        put(f"{label} ({ref['call']})", _outcome(a), _outcome(b))
        if b is not None and b.get("attempts", 1) > 1:
            kinds = retry_kinds(b.get("retry_errors") or [])
            why = ", ".join(f"{k} x{n}" for k, n in kinds.items())
            rep.notes.append(
                f"{label}: Real needed {b['attempts']} attempts"
                + (f" (retried after: {why})" if why else "")
                + "; Lite lands it first time"
            )

    if lite.get("netuid") != real.get("netuid"):
        rep.notes.append(
            f"netuid: Lite {lite.get('netuid')}, Real {real.get('netuid')} (the next free "
            "netuid depends on the chain's history; not a difference)"
        )

    lo, ro = lite.get("observed") or {}, real.get("observed") or {}
    if not lo or not ro:
        if lo or ro:
            rep.notes.append("chain state was observed on only one side, so it isn't compared")
        return rep
    rep.notes.append(f"chain state read at block: Lite {lo.get('block')}, Real {ro.get('block')}")
    if lite.get("aligned"):
        misses = lite.get("align_misses") or []
        base = (lite.get("base_block"), real.get("base_block"))
        rep.notes.append(
            f"Lite replayed each step at Real's block offset from the subnet's registration "
            f"(Lite block {base[0]}, Real block {base[1]}): "
            + (
                "every step landed at the same offset"
                if not misses
                else "missed by "
                + ", ".join(
                    f"step {m['step']} (offset {m['got_offset']}, wanted {m['want_offset']})"
                    for m in misses
                )
            )
        )
    put("subnet: number of neurons", lo.get("num_uids"), ro.get("num_uids"))
    # The pool (SubnetTAO, SubnetAlphaIn, SubnetMovingPrice) is reported, not yet judged:
    # the coinbase's TAO side (D21) is being verified against the chain (Phase 8 A,
    # docs/evidence/staking_gap.md). Its effect on stake and dividends is compared above.
    fresh = bool(lite.get("aligned")) and lite.get("netuid") == real.get("netuid")
    pools = [("pool", lo.get("pool") or {}, ro.get("pool") or {})]
    lop, rop = lo.get("other_pools") or {}, ro.get("other_pools") or {}
    pools += [(f"pool of {r}'s subnet", lop.get(r) or {}, rop.get(r) or {})
              for r in sorted(set(lop) | set(rop))]  # fmt: skip
    for label, lp, rp in pools:
        for name in sorted(set(lp) | set(rp)):
            a, b = lp.get(name), rp.get(name)
            if fresh or a == b:
                put(f"{label}: {name}", a, b)
            else:
                reason = BUSY_CHAIN_REASON if lite.get("aligned") else STAKE_REASON
                rep.expected.append(Finding(f"{label}: {name}", _fmt(a), _fmt(b), reason))
    put("subnet: tempo", lo.get("tempo"), ro.get("tempo"))
    put(
        "subnet: commit-reveal weights enabled",
        lo.get("commit_reveal_weights_enabled"),
        ro.get("commit_reveal_weights_enabled"),
    )
    ls, rs = lo.get("yuma_settings") or {}, ro.get("yuma_settings") or {}
    for name in sorted(set(ls) | set(rs)):
        put(f"subnet: {name}", ls.get(name), rs.get(name))
    ln, rn = lo.get("neurons") or {}, ro.get("neurons") or {}
    # One I32F32 unit (2^-32) of the epoch's emission budget, in rao, rounded up: the
    # largest emission difference that fixed-point truncation alone can cause when the
    # stakes feeding the epoch differ (D12). Exact equality is required otherwise.
    aligned = bool(lite.get("aligned"))
    fresh = aligned and lite.get("netuid") == real.get("netuid")
    stake_reason = BUSY_CHAIN_REASON if aligned else STAKE_REASON
    budget = sum(int(n.get("emission_rao") or 0) for n in ln.values())
    rounding_bound = -(-budget // 2**32)
    for who in sorted(set(ln) | set(rn)):
        a, b = ln.get(who), rn.get(who)
        if a is None or b is None:
            put(f"{who}: registered", a is not None, b is not None)
            continue
        stake_differs = a.get("alpha_stake_rao") != b.get("alpha_stake_rao")
        for f in EXACT_NEURON:
            ea, eb = a.get(f), b.get(f)
            if (
                f == "emission_rao"
                and ea != eb
                and stake_differs
                and abs(int(ea or 0) - int(eb or 0)) <= rounding_bound
            ):
                rep.expected.append(
                    Finding(
                        f"{who}.{f}",
                        _fmt(ea),
                        _fmt(eb),
                        f"{ROUNDING_REASON} (here {rounding_bound} rao)",
                    )
                )
                continue
            put(f"{who}.{f}", ea, eb)
        for f, reason in (("active", TIMING_REASON), ("alpha_stake_rao", stake_reason)):
            if a.get(f) == b.get(f):
                put(f"{who}.{f}", a.get(f), b.get(f))
                continue
            if f == "alpha_stake_rao" and fresh:  # exact on a fresh chain: no allowance
                put(f"{who}.{f}", a.get(f), b.get(f))
                continue
            la, lb = _fmt(a.get(f)), _fmt(b.get(f))
            if f == "active":
                la += f" (last_update {a.get('last_update')})"
                lb += f" (last_update {b.get('last_update')})"
            rep.expected.append(Finding(f"{who}.{f}", la, lb, reason))
    for kind in ("weights", "bonds"):
        lw, rw = lo.get(kind) or {}, ro.get(kind) or {}
        for who in sorted(set(lw) | set(rw)):
            put(f"{kind} of {who} (u16)", lw.get(who), rw.get(who))
    return rep


def render(rep: Report) -> str:
    """A plain-text report (terminal, CI logs and the job summary alike)."""
    out = [
        f"lnl parity: scenario {rep.scenario!r}",
        f"  Lite: {rep.lite_endpoint}",
        f"  Real: {rep.real_endpoint}",
    ]
    if rep.expected:
        out += ["", "Expected differences, by cause (details below)"]
        for reason in dict.fromkeys(f.note for f in rep.expected):
            count = sum(1 for f in rep.expected if f.note == reason)
            out.append(f"  - {count} field{'s' if count != 1 else ''}: {reason}")
    out += ["", "Steps (one chain call each)"]
    w = max([len(f"{s['index']}. {s['action']} as {s['role']}") for s in rep.steps] + [10])
    for s in rep.steps:
        head = f"{s['index']}. {s['action']}" + (f" as {s['role']}" if s["role"] else "")
        mark = "match" if s["match"] else "DIFFERS"
        out.append(
            f"  {head:<{w}}  expect {s['expect']:<28} lite {s['lite']:<28} "
            f"real {s['real']:<28} {mark}"
        )
    out += ["", f"Differences ({len(rep.differences)})"]
    out += [f"  {f.what}: lite {f.lite} | real {f.real}" for f in rep.differences] or ["  none"]
    out += ["", f"Expected differences ({len(rep.expected)})"]
    if not rep.expected:
        out.append("  none")
    for reason in dict.fromkeys(f.note for f in rep.expected):
        out.append(f"  {reason}:")
        out += [
            f"    {f.what}: lite {f.lite} | real {f.real}" for f in rep.expected if f.note == reason
        ]
    state = [f for f in rep.matches if not f.what.startswith("step ")]
    out += ["", f"Matching chain state ({len(state)})"]
    out += [f"  {f.what}: {f.lite}" for f in state] or ["  none"]
    if rep.notes:
        out += ["", "Notes"] + [f"  - {n}" for n in rep.notes]
    out += [
        "",
        f"Result: {len(rep.matches)} matching, {len(rep.differences)} differing, "
        f"{len(rep.expected)} expected differences -> "
        + (
            "PARITY"
            if rep.ok
            else "DIFFERENCES FOUND"
            if rep.differences
            else f"NOT RUN IN FULL ({' and '.join(rep.stopped)} stopped)"
        ),
    ]
    return "\n".join(out)


# --- running each side (needs the sdk extra) ----------------------------------------------


def _local_symbol_cache(d: Path) -> None:
    # The SDK caches token symbols, and (RPC backend) runtime metadata, in ~/.bittensor;
    # keep both in a temp dir.
    os.environ.setdefault("BTCLI_TOKEN_SYMBOLS_CACHE", str(d / "token_symbols.json"))
    os.environ.setdefault("BITTENSOR_RUNTIME_CACHE_DIR", str(d / "runtime-cache"))


def run_lite(
    scenario,
    *,
    block_time: float | None = None,
    attach: bool = False,
    align: dict | None = None,
    in_process: bool = False,
) -> dict:
    """Run on a private Lite chain started for this run and stopped afterwards (rule b),
    or, with attach=True, on the chain `lnl up` started, or, with in_process=True, on a
    Lite chain inside this process (lite/inprocess.py). `align`: a finished run
    (RunResult.to_dict()); each Lite step then lands at that run's block offset (D21)."""
    import asyncio

    import bittensor as bt

    from ._connect import lite_address
    from .lite import service
    from .lite.client import LiteSubstrate
    from .lite.server import LITE_NETWORK
    from .runner import block_offsets, run_scenario

    offsets = block_offsets(align) if align else None
    if in_process:
        from .lite.inprocess import LiteChain

        with tempfile.TemporaryDirectory(prefix="lnl-scenario-", ignore_cleanup_errors=True) as t:
            _local_symbol_cache(Path(t))
            with LiteChain(block_time=block_time) as chain:
                endpoint = f"{LITE_NETWORK} (in-process)"
                result = asyncio.run(
                    run_scenario(chain.client(), scenario, "lite", endpoint, offsets)
                )
        return result.to_dict()
    with tempfile.TemporaryDirectory(prefix="lnl-scenario-", ignore_cleanup_errors=True) as tmp:
        home = Path(tmp)
        _local_symbol_cache(home)
        if attach:
            host, port = lite_address()
            started = False
        else:
            run, _ = service.up(home, block_time)
            host, port, started = run.host, run.port, True
        try:
            client = bt.Client(LITE_NETWORK, substrate=LiteSubstrate(host, port))
            endpoint = f"{LITE_NETWORK} (lnl-state {host}:{port})"
            result = asyncio.run(run_scenario(client, scenario, "lite", endpoint, offsets))
        finally:
            if started:
                service.down(home)
    return result.to_dict()


def run_real(scenario, endpoint: str, *, managed_link: bool = False) -> dict:
    """`managed_link`: the endpoint is the `lnl up --real` forward, so connecting retries
    through a stalled link (_connect.real_client_class) instead of failing at once."""
    import asyncio

    import bittensor as bt

    from .runner import run_scenario

    with tempfile.TemporaryDirectory(prefix="lnl-parity-", ignore_cleanup_errors=True) as tmp:
        _local_symbol_cache(Path(tmp))
        if managed_link:
            from ._connect import real_client_class

            cls = real_client_class()
        else:
            cls = bt.Client
        client = cls(endpoint, fallback_endpoints=[], archive_endpoints=[])
        result = asyncio.run(run_scenario(client, scenario, "real", endpoint))
    return result.to_dict()


def save(rep: Report, lite: dict, real: dict, path: Path) -> None:
    path.write_text(
        json.dumps({"report": rep.to_dict(), "lite": lite, "real": real}, indent=2, default=str),
        encoding="utf-8",
    )
