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

    @property
    def exact(self) -> bool:
        return all(f.exact for f in self.fields.values())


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

    outs = []
    for k, m in enumerate(fixture["mechs"]):
        events = m["outputs"].get("server_emission")
        mining = sum(events) if events else 0
        trace = yuma.EpochTrace()
        first = yuma.epoch(epoch_input(fixture, k, mining=mining), trace)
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
        rep.notes.append(
            f"{p['mechanisms']} mechanisms: compared per mechanism; the subnet-level folds "
            "(weighted by each mechanism's emission split) are not compared"
        )
    return rep


def _at(xs: list, i: int):
    return xs[i] if xs is not None and i < len(xs) else None


def explain_inputs(fixture: dict, mech: int = 0) -> tuple[yuma.EpochInput, int | None]:
    """The EpochInput with the recovered budget, for `lnl why` on a captured epoch."""
    m = fixture["mechs"][mech]
    events = m["outputs"].get("server_emission")
    mining = sum(events) if events else 0
    trace = yuma.EpochTrace()
    yuma.epoch(epoch_input(fixture, mech, mining=mining), trace)
    skip = set(fixture.get("registered_in_epoch_block") or [])
    rao = solve_budget(trace.norm_combined, fixture["outputs"]["emission"], skip)
    if rao is None:
        return epoch_input(fixture, mech, mining=mining), None
    return epoch_input(fixture, mech, rao=rao, mining=mining, dividend=rao - mining), rao


__all__ = ["FieldResult", "Report", "compare", "epoch_input", "solve_budget", "variant"]
