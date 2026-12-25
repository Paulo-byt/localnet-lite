"""Replay a captured epoch (capture.py's fixture) through Lite's Yuma and compare every output.

    from localnet_lite import replay
    report = replay.compare(fixture)      # each output field: compared, equal, first diffs

Pure Python, no SDK and no network: the mainnet accuracy test (tests/test_mainnet_yuma.py)
runs it on every push over the stored fixtures, and `lnl why` in Real mode uses it to explain
an epoch it read off the chain.

Exact comparisons: per mechanism, incentive, the mechanism's consensus, the stored bonds, and
each miner's paid units (the chain's IncentiveAlphaEmittedToMiners event); for the subnet,
consensus, dividends, validator trust, active, validator permits, stake weight and emission.

The epoch's budget is the one input not stored anywhere after the epoch: the coinbase drains
it from pending storage in the same block. It is recovered from the chain's own outputs: the
miners' budget is the sum of the miner-emission event, and the whole budget is the single
integer that reproduces every uid's stored emission from Lite's emission shares
(`solve_budget`). A fixture where no such integer exists fails the emission comparison.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from localnet_lite.lite import yuma
from localnet_lite.lite.mechanisms import (
    emission_summed,
    fold,
    fold_emission,
    split_emissions,
    sub_weights,
)

U16_MAX = 65535


@dataclass
class FieldResult:
    compared: int = 0
    equal: int = 0
    diffs: list[str] = field(default_factory=list)  # the first few, "uid 3: lite 10 chain 11"

    @property
    def exact(self) -> bool:
        return self.compared == self.equal

    def add(self, key: str, lite, chain) -> None:
        self.compared += 1
        if lite == chain:
            self.equal += 1
        elif len(self.diffs) < 5:
            self.diffs.append(f"{key}: lite {lite!r} chain {chain!r}")


@dataclass
class Report:
    netuid: int
    epoch_block: int
    variant: str
    fields: dict[str, FieldResult] = field(default_factory=dict)
    budget: int | None = None  # the recovered whole budget (rao), single mechanism
    notes: list[str] = field(default_factory=list)
    # False when stored values could not be compared at all (no budget reproduces the
    # emissions through the fold): such an epoch is not counted as exact
    complete: bool = True

    @property
    def exact(self) -> bool:
        return self.complete and all(f.exact for f in self.fields.values())


def variant(fx_: dict) -> str:
    """The consensus variant a fixture's subnet runs, in the runtime's own terms."""
    p = fx_["params"]
    if p["consensus"] == "Null":
        return "Null"
    if not p["yuma3"]:
        return "Yuma (classic bonds)"
    return "Yuma3 + liquid alpha" if p["liquid_alpha"] else "Yuma3"


def _rows(d: dict) -> dict[int, list[tuple[int, int]]]:
    return {int(k): [(int(j), int(w)) for j, w in v] for k, v in (d or {}).items()}


def epoch_input(
    fixture: dict, mech: int = 0, *, rao: int | None = None, mining: int = 0, dividend: int = 0
) -> yuma.EpochInput:
    """The EpochInput the runtime's epoch saw, for one mechanism."""
    p, nr, m = fixture["params"], fixture["neurons"], fixture["mechs"][mech]
    n = nr["n"]
    # get_tao_weight: TaoWeight's u64 parts / u64::MAX as U96F32 (normalize_tao_weight), then
    # I64F64::saturating_from_num (lossless); x an integer TAO stake is exact in I64F64
    tao_weight_f64 = ((int(p["tao_weight"]) << 32) // ((1 << 64) - 1)) << 32
    stake_bits = [
        (int(a) << 64) + int(t) * tao_weight_f64
        for a, t in zip(nr["alpha_stake"], nr["tao_stake"], strict=True)
    ]
    la = None
    if p["yuma3"] and p["liquid_alpha"]:
        low, high = (p["alpha_values"] + [0, 0])[:2]
        la = yuma.LiquidAlpha(
            alpha_low=low,
            alpha_high=high,
            steepness=p["alpha_sigmoid_steepness"],
            mode=p["liquid_alpha_consensus_mode"],
            previous_consensus=m.get("previous_consensus") or None,
        )
    return yuma.EpochInput(
        n=n,
        current_block=fixture["epoch_block"],
        activity_cutoff=max(1, p["activity_cutoff_factor_milli"] * p["tempo"] // 1000),
        last_update=(list(m["last_update"]) + [0] * n)[:n],
        block_at_registration=list(nr["block_at_registration"]),
        stake_rao=[0] * n,
        stake_bits=stake_bits,
        stake_threshold=p["stake_threshold"],
        owner_uid=fixture.get("owner_uid"),
        validator_permit=(list(nr["validator_permit"]) + [False] * n)[:n],
        max_allowed_validators=p["max_allowed_validators"],
        weights=_rows(m["weights"]),
        bonds=_rows(m["bonds"]),
        kappa=p["kappa"],
        bonds_penalty=p["bonds_penalty"],
        bonds_moving_average=p["bonds_moving_average"],
        bond_cutoff_block=fixture["bond_cutoff_block"],
        mining_budget=mining,
        dividend_budget=dividend,
        yuma3=p["yuma3"],
        commit_blocks=m.get("commit_blocks") if p["commit_reveal"] else None,
        liquid_alpha=la,
        null=p["consensus"] == "Null",
        rao_emission=rao,
        fallback_budget=None,
    )


def solve_budget(shares: list[int], emission: list[int], skip: set[int]) -> int | None:
    """The smallest whole budget T with floor(share_u x T / 2^32) == emission_u for every uid
    (fx.mul then fx.to_int, as the epoch computes it); None if no T reproduces them all."""
    lo, hi = 0, None
    for u, (v, e) in enumerate(zip(shares, emission, strict=False)):
        if u in skip:
            continue
        if v <= 0:
            if e != 0:
                return None
            continue
        a = -(-(e << 32) // v)  # ceil(e x 2^32 / v)
        b = -(-((e + 1) << 32) // v) - 1
        lo = max(lo, a)
        hi = b if hi is None else min(hi, b)
    if hi is None:
        return 0 if not any(emission) else None
    return lo if lo <= hi else None


def compare(fixture: dict) -> Report:
    """Replay the fixture's epoch and compare every output the chain stored."""
    p, nr = fixture["params"], fixture["neurons"]
    n = nr["n"]
    skip = set(fixture.get("registered_in_epoch_block") or [])
    rep = Report(fixture["netuid"], fixture["epoch_block"], variant(fixture))
    if fixture.get("dissolving"):
        rep.notes.append("subnet is dissolving: the metagraph hides settled hotkeys' stake")
    if skip:
        rep.notes.append(f"uids registered in the epoch block itself, not compared: {sorted(skip)}")
    null = p["consensus"] == "Null"
    single = p["mechanisms"] == 1

    outs, traces = [], []
    for k, m in enumerate(fixture["mechs"]):
        events = m["outputs"].get("server_emission")
        mining = sum(events) if events else 0
        trace = yuma.EpochTrace()
        first = yuma.epoch(epoch_input(fixture, k, mining=mining), trace)
        traces.append(trace)
        rao = None
        if single and not null:
            rao = solve_budget(trace.norm_combined, fixture["outputs"]["emission"], skip)
            if rao is None:
                rep.notes.append("no single budget reproduces every stored emission")
            rep.budget = rao
        if null:
            emission = fixture["outputs"]["emission"]
            v_units = [max(0, e - s) for e, s in zip(emission, events or [0] * n, strict=False)]
            out = yuma.epoch(epoch_input(fixture, k, mining=mining, dividend=sum(v_units)))
            if single:
                rep.budget = mining + sum(v_units)
        elif rao is not None:
            out = yuma.epoch(epoch_input(fixture, k, rao=rao, mining=mining, dividend=rao - mining))
        else:
            out = first
        outs.append(out)

        tag = f"mech {k} " if not single else ""
        f = rep.fields.setdefault(f"{tag}incentive", FieldResult())
        for u in range(n):
            if u not in skip:
                f.add(f"uid {u}", out.incentive[u], _at(m["outputs"]["incentive"], u))
        if not null:
            f = rep.fields.setdefault(f"{tag}consensus (mechanism)", FieldResult())
            for u in range(n):
                if u not in skip:
                    f.add(f"uid {u}", out.consensus[u], _at(m["outputs"]["consensus"], u))
            f = rep.fields.setdefault(f"{tag}bonds", FieldResult())
            expected = _rows(m["bonds"])
            for u, row in out.bonds.items():
                if row:
                    expected[u] = row
                else:
                    expected.pop(u, None)
            stored = _rows(m["outputs"]["bonds"])
            for u in range(n):
                if u in skip:
                    continue
                f.add(
                    f"uid {u} row",
                    [(j, w) for j, w in expected.get(u, []) if j not in skip],
                    [(j, w) for j, w in stored.get(u, []) if j not in skip],
                )
        if events is not None:
            f = rep.fields.setdefault(f"{tag}miner emission (event)", FieldResult())
            for u in range(n):
                if u not in skip:
                    f.add(f"uid {u}", out.server_emission[u], _at(events, u))

    if single:
        out, chain = outs[0], fixture["outputs"]
        for name, lite in (
            ("consensus", out.consensus),
            ("dividends", out.dividends),
            ("validator trust", out.validator_trust),
            ("active", out.active),
            ("validator permit", out.new_validator_permit),
            ("stake weight", out.stake_weight),
            ("emission", out.combined_emission),
        ):
            key = name.replace(" ", "_")
            if not chain.get(key):
                continue
            f = rep.fields.setdefault(name, FieldResult())
            for u in range(n):
                if u not in skip:
                    f.add(f"uid {u}", lite[u], _at(chain[key], u))
    else:
        _compare_folds(rep, fixture, outs, traces, skip)
    return rep


def solve_folds(
    fixture: dict, outs, traces, skip: set[int]
) -> tuple[list[int], list[int], int] | None:
    """Several mechanisms (epoch_per_mechanism_with_budgets): the subnet-level u16 outputs
    are each mechanism's, weighted by its share of the epoch's budget and folded in order;
    each uid's emission is the mechanisms' sum from spec 499, and weighted the same way
    before it (mechanisms.fold_emission, picked by the capture's spec version). The whole
    budget is recovered as the one integer for which that fold reproduces every stored
    emission (Yuma); for Null, the validators' budget per mechanism likewise.
    Returns (each mechanism's weight in the fold, the folded emission, the budget) or None."""
    p, n = fixture["params"], fixture["neurons"]["n"]
    k = len(outs)
    split = p.get("mechanism_split")
    stored = fixture["outputs"]["emission"]
    keep = [u for u in range(n) if u not in skip]
    events = [m["outputs"].get("server_emission") or [0] * n for m in fixture["mechs"]]
    if p["consensus"] != "Null":
        norms = [t.norm_combined for t in traces]
        # Each mechanism's emission is share x its budget (split_emissions(T)). Summed (spec
        # 499 on), the stored emissions add up to about T; weighted (before), the fold weights
        # each again by budget / T, so they add up to about T x sum(w^2). Either way less
        # truncation (one per uid and mechanism, and shares summing to just under 1), so T
        # is searched around sum / sum(w^2) (or around sum), wide enough for both.
        summed = emission_summed(fixture.get("spec_version"))
        stored_sum = sum(stored[u] for u in keep)
        probe = split_emissions(10**18, split, k)
        w2 = 1.0 if summed else sum((s * s) for s in probe) / 10**36
        centre = int(stored_sum / w2) if w2 else stored_sum
        width = int((2 * n * k + 64) / max(w2, 1e-9)) + centre // 10**8 + 64
        for total in range(max(stored_sum, centre - width), centre + width + 1):
            subs = split_emissions(total, split, k)
            ws = sub_weights(subs, total)
            per = [[(norms[m][u] * subs[m]) >> 32 for u in range(n)] for m in range(k)]
            folded = fold_emission(per, ws, summed)
            if all(folded[u] == stored[u] for u in keep):
                return ws, folded, total
        return None
    miners = [sum(e) for e in events]
    validators_total = sum(max(0, stored[u] - sum(e[u] for e in events)) for u in range(n))
    inp = epoch_input(fixture, 0)
    shares = [s if s > 0 else 0 for s in inp.stake_bits]
    # the validators' budget is split per pool (local and root separately), so a
    # mechanism's part can differ from split(total) by a few units: try those
    base = split_emissions(validators_total, split, k)
    for d in sorted(range(-4 * k, 4 * k + 1), key=abs):
        v = [base[0] + d, *base[1:-1], base[-1] - d] if k > 1 else base
        if min(v) < 0:
            continue
        paid = [yuma.apportion_units(shares, v[m]) for m in range(k)]
        trial = [sum(events[m][u] + paid[m][u] for m in range(k)) for u in range(n)]
        if all(trial[u] == stored[u] for u in keep):
            subs = [miners[m] + v[m] for m in range(k)]
            return sub_weights(subs, sum(subs)), trial, sum(subs)
    return None


def _compare_folds(rep: Report, fixture: dict, outs, traces, skip: set[int]) -> None:
    n = fixture["neurons"]["n"]
    chain = fixture["outputs"]
    keep = [u for u in range(n) if u not in skip]
    solved = solve_folds(fixture, outs, traces, skip)
    if solved is None:
        rep.notes.append("no budget reproduces every stored emission through the fold")
        rep.complete = False
        return
    weights, emission, rep.budget = solved
    for name, values, cap in (
        ("consensus", [o.consensus for o in outs], U16_MAX),
        ("dividends", [o.dividends for o in outs], U16_MAX),
        ("validator trust", [o.validator_trust for o in outs], U16_MAX),
        ("stake weight", [o.stake_weight for o in outs], U16_MAX),
    ):
        lite = fold(values, weights, cap)
        f = rep.fields.setdefault(name, FieldResult())
        for u in keep:
            f.add(f"uid {u}", lite[u], _at(chain[name.replace(" ", "_")], u))
    for name, lite in (
        ("active", [any(o.active[u] for o in outs) for u in range(n)]),
        ("validator permit", [any(o.new_validator_permit[u] for o in outs) for u in range(n)]),
        ("emission", emission),
    ):
        f = rep.fields.setdefault(name, FieldResult())
        for u in keep:
            f.add(f"uid {u}", lite[u], _at(chain[name.replace(" ", "_")], u))


def _at(xs: list, i: int):
    return xs[i] if xs is not None and i < len(xs) else None


def explain_inputs(fixture: dict, mech: int = 0) -> tuple[yuma.EpochInput, int | None]:
    """The EpochInput with the recovered budget, for `lnl why` on a captured epoch (one
    mechanism; `explain_all` for every mechanism and their weights in the fold)."""
    inps, _, budget = explain_all(fixture)
    return inps[mech], budget


def explain_all(fixture: dict) -> tuple[list[yuma.EpochInput], list[int] | None, int | None]:
    """Every mechanism's EpochInput with its share of the recovered budget, each one's
    weight in the subnet-level fold (None for a single mechanism), and the budget."""
    p, n = fixture["params"], fixture["neurons"]["n"]
    skip = set(fixture.get("registered_in_epoch_block") or [])
    k = p["mechanisms"]
    mining = [sum(m["outputs"].get("server_emission") or []) for m in fixture["mechs"]]
    outs, traces = [], []
    for m in range(k):
        t = yuma.EpochTrace()
        outs.append(yuma.epoch(epoch_input(fixture, m, mining=mining[m]), t))
        traces.append(t)
    if p["consensus"] == "Null":
        stored = fixture["outputs"]["emission"]
        if k == 1:
            events = fixture["mechs"][0]["outputs"].get("server_emission") or [0] * n
            v = sum(max(0, e - s) for e, s in zip(stored, events, strict=False))
            return [epoch_input(fixture, 0, mining=mining[0], dividend=v)], None, mining[0] + v
        solved = solve_folds(fixture, outs, traces, skip)
        if solved is None:
            return [epoch_input(fixture, m, mining=mining[m]) for m in range(k)], None, None
        weights, _, total = solved
        return [epoch_input(fixture, m, mining=mining[m]) for m in range(k)], weights, total
    if k == 1:
        rao = solve_budget(traces[0].norm_combined, fixture["outputs"]["emission"], skip)
        if rao is None:
            return [epoch_input(fixture, 0, mining=mining[0])], None, None
        return (
            [epoch_input(fixture, 0, rao=rao, mining=mining[0], dividend=rao - mining[0])],
            None,
            rao,
        )
    solved = solve_folds(fixture, outs, traces, skip)
    if solved is None:
        return [epoch_input(fixture, m, mining=mining[m]) for m in range(k)], None, None
    weights, _, total = solved
    subs = split_emissions(total, p.get("mechanism_split"), k)
    inps = [
        epoch_input(fixture, m, rao=subs[m], mining=mining[m], dividend=subs[m] - mining[m])
        for m in range(k)
    ]
    return inps, weights, total


__all__ = [
    "FieldResult",
    "Report",
    "compare",
    "epoch_input",
    "explain_all",
    "solve_budget",
    "solve_folds",
    "variant",
]
