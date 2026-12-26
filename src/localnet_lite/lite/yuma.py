"""Yuma consensus, ported from the subtensor runtime.

Source: RaoFoundation/subtensor @ 24e1fc7b12ea7ce9d390925dac602ba961997824 (spec 497, the
`org.opencontainers.image.revision` of the first captured image; DECISIONS.md D12). Spec 498
(d0263cbc3f) changes nothing in these files (D24). Spec 602, the runtime of the localnet
image Lite now follows (v602, 2b776f21) and of mainnet on 25 Dec 2026, computes the same
numbers here except one change from spec 499 that reaches stored outputs: the emission fold
across mechanisms, which lite/mechanisms.py selects by spec (D27).

- pallets/subtensor/src/epoch/run_epoch.rs   `epoch_mechanism_with_budgets`: the Yuma
  branch (classic bonds, or Yuma3 with or without liquid alpha), the commit-reveal column
  mask, and the Null consensus branch
- pallets/subtensor/src/epoch/math.rs        the sparse-matrix helpers and weighted median

All arithmetic is I32F32/I64F64 on integer bits (`fixed.py`), in the runtime's order, so the
u16 outputs (consensus, incentive, dividends, validator trust) and rao emissions round the
same way. One call runs one mechanism; the mainnet replay (`localnet_lite/replay.py`) runs
each mechanism of a subnet that has several.

`epoch(inp, trace)` fills `trace` (an `EpochTrace`) with every intermediate the runtime
computes, for `lnl why`; without one it costs nothing extra.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import fixed as fx
from .fixed import F32, F64, ONE32
from .pool import _Overflow, exp_i32f32

Sparse = list[list[tuple[int, int]]]  # row i -> [(column j, I32F32 bits)]
I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)


@dataclass
class LiquidAlpha:
    """LiquidAlphaOn (only read on Yuma3 subnets): per-bond EMA rates from a sigmoid."""

    alpha_low: int  # u16 (AlphaValues.0)
    alpha_high: int  # u16 (AlphaValues.1)
    steepness: int  # i16 (AlphaSigmoidSteepness)
    mode: str = "Auto"  # LiquidAlphaConsensusMode: Current | Previous | Auto
    previous_consensus: list[int] | None = None  # u16, ConsensusByMechanism before the epoch


@dataclass
class EpochInput:
    n: int
    current_block: int
    activity_cutoff: int
    last_update: list[int]
    block_at_registration: list[int]
    stake_rao: list[int]  # per uid: alpha stake (+ weighted root stake: 0 on localnet)
    stake_threshold: int
    owner_uid: int | None
    validator_permit: list[bool]  # as stored before this epoch
    max_allowed_validators: int
    weights: dict[int, list[tuple[int, int]]]  # uid -> [(uid, u16)] as stored
    bonds: dict[int, list[tuple[int, int]]]  # uid -> [(uid, u16)] as stored
    kappa: int  # u16
    bonds_penalty: int  # u16
    bonds_moving_average: int  # per million
    bond_cutoff_block: int
    mining_budget: int  # rao
    dividend_budget: int  # rao
    yuma3: bool = True  # Yuma3On: on for localnet subnets (parity CI bonds, D12)
    # -- what mainnet needs and Lite's own subnets don't (D24) --------------------------------
    # The exact I64F64 stake vector (inherited alpha + inherited TAO x TaoWeight); when None,
    # `stake_rao` is used as whole rao.
    stake_bits: list[int] | None = None
    # CommitRevealWeightsEnabled: each uid's earliest unexpired commit block (None: no commit).
    # None for the whole list means commit-reveal is off and no mask applies.
    commit_blocks: list[int | None] | None = None
    liquid_alpha: LiquidAlpha | None = None  # LiquidAlphaOn (Yuma3 only)
    null: bool = False  # SubnetEpochConsensus::Null
    rao_emission: int | None = None  # this mechanism's budget; default mining + dividend
    fallback_budget: int | None = None  # Null: the miners' budget when no validator has stake


@dataclass
class EpochOutput:
    active: list[bool]
    new_validator_permit: list[bool]
    consensus: list[int]  # u16
    incentive: list[int]  # u16
    dividends: list[int]  # u16
    validator_trust: list[int]  # u16
    server_emission: list[int]  # rao
    validator_emission: list[int]  # rao
    combined_emission: list[int]  # rao
    bonds: dict[int, list[tuple[int, int]]] = field(default_factory=dict)  # new rows, u16
    stake_weight: list[int] = field(default_factory=list)  # u16 (StakeWeight)


@dataclass
class EpochTrace:
    """Every intermediate of one epoch, as I32F32 bits unless noted (for `lnl why`)."""

    stake: list[int] = field(default_factory=list)  # normalized, threshold-filtered
    active_stake: list[int] = field(default_factory=list)
    inactive: list[bool] = field(default_factory=list)
    permits: list[bool] = field(default_factory=list)  # as used (owner forced on)
    raw_weights: Sparse = field(default_factory=list)  # stored u16, as I32F32 integers
    # (i, j) -> why a stored weight was dropped: permit | self | outdated | commit
    dropped: dict[tuple[int, int], str] = field(default_factory=dict)
    weights: Sparse = field(default_factory=list)  # masked, row-normalized
    consensus: list[int] = field(default_factory=list)
    clipped: Sparse = field(default_factory=list)
    validator_trust: list[int] = field(default_factory=list)
    ranks: list[int] = field(default_factory=list)  # before normalizing
    incentive: list[int] = field(default_factory=list)
    weights_for_bonds: Sparse = field(default_factory=list)
    bonds_before: Sparse = field(default_factory=list)  # stored bonds as used, after masking
    ema_bonds: Sparse = field(default_factory=list)
    ema_bonds_norm: Sparse = field(default_factory=list)  # column-normalized (dividends use it)
    bond_alphas: list[list[int]] | None = None  # liquid alpha's per-bond rates
    bond_alpha: int = 0  # the single EMA rate otherwise
    dividends_raw: list[int] = field(default_factory=list)  # before normalizing
    dividends: list[int] = field(default_factory=list)
    emission_sum: int = 0
    norm_combined: list[int] = field(default_factory=list)  # each uid's share of the budget
    rao_emission: int = 0
    mining_budget: int = 0
    null_winner: int | None = None


# -- math.rs helpers ----------------------------------------------------------------------


def is_topk_nonzero(vector: list[int], k: int) -> list[bool]:
    result = [v != 0 for v in vector]
    if len(vector) < k:
        return result
    idxs = sorted(range(len(vector)), key=lambda i: vector[i])  # stable, ascending
    for i in idxs[: max(0, len(vector) - k)]:
        result[i] = False
    return result


def row_normalize(m: Sparse) -> Sparse:
    out = []
    for row in m:
        s = sum(v for _, v in row)
        out.append([(j, fx.div(v, s)) for j, v in row] if s > 0 else list(row))
    return out


def col_normalize(m: Sparse, n: int) -> Sparse:
    sums = [0] * n
    for row in m:
        for j, v in row:
            if j < n:
                sums[j] += v
    return [[(j, fx.div(v, sums[j]) if j < n and sums[j] else v) for j, v in row] for row in m]


def col_max_upscale(m: Sparse, n: int) -> Sparse:
    mx = [0] * n
    for row in m:
        for j, v in row:
            if j < n and mx[j] < v:
                mx[j] = v
    return [[(j, fx.div(v, mx[j]) if j < n and mx[j] else v) for j, v in row] for row in m]


def weighted_median(
    stake: list[int], score: list[int], idx: list[int], minority: int, lo: int, hi: int
) -> int:
    current = list(idx)
    limit = len(idx)
    count = 0
    while True:
        if not current:
            return 0
        if len(current) == 1:
            return score[current[0]]
        pivot = score[current[len(current) // 2]]
        lo_stake = hi_stake = 0
        lower, upper = [], []
        for i in current:
            if score[i] == pivot:
                continue
            if score[i] < pivot:
                lo_stake += stake[i]
                lower.append(i)
            else:
                hi_stake += stake[i]
                upper.append(i)
        if minority < lo + lo_stake and lower:
            current, hi = lower, lo + lo_stake
        elif fx.sub(hi, hi_stake) <= minority and upper:
            current, lo = upper, fx.sub(hi, hi_stake)
        else:
            return pivot
        count += 1
        if count > limit:
            return 0


def weighted_median_col_sparse(stake: list[int], score: Sparse, n: int, majority: int) -> list[int]:
    use_stake = fx.normalize([s for s in stake if s > 0])
    stake_sum = sum(use_stake)
    minority = fx.sub(stake_sum, majority)
    use_score = [[0] * len(use_stake) for _ in range(n)]
    k = 0
    for s, row in zip(stake, score, strict=False):
        if s > 0:
            for c, v in row:
                if c < n:
                    use_score[c][k] = v
            k += 1
    idx = list(range(len(use_stake)))
    return [weighted_median(use_stake, col, idx, minority, 0, stake_sum) for col in use_score]


def col_clip(m: Sparse, threshold: list[int]) -> Sparse:
    out = []
    for row in m:
        r = []
        for j, v in row:
            th = threshold[j] if j < len(threshold) else 0
            if th < v:
                if th > 0:
                    r.append((j, th))
            else:
                r.append((j, v))
        out.append(r)
    return out


def interpolate(a: Sparse, b: Sparse, n: int, ratio: int) -> Sparse:
    if ratio == 0:
        return [list(r) for r in a]
    if ratio == ONE32:
        return [list(r) for r in b]
    out = []
    for ra, rb in zip(a, b, strict=True):
        da, db = [0] * n, [0] * n
        for j, v in ra:
            da[j] = v
        for j, v in rb:
            db[j] = v
        row = []
        for j in range(n):
            # saturating: a + ratio * (b - a), with (b - a) floored at 0 as I32F32 would
            # only matter for negative values, which clipping never produces (b <= a)
            d = db[j] - da[j]
            step = -fx.mul(ratio, -d) if d < 0 else fx.mul(ratio, d)
            v = da[j] + step
            if v > 0:
                row.append((j, v))
        out.append(row)
    return out


def mat_ema(new: Sparse, old: Sparse, alpha: int) -> Sparse:
    n = len(new)
    one_minus = ONE32 - alpha
    out = []
    for i, row in enumerate(new):
        acc = [0] * n
        for j, v in row:
            if j < n:
                acc[j] += fx.mul(alpha, v)
        for j, v in old[i] if i < len(old) else []:
            if j < n:
                acc[j] += fx.mul(one_minus, v)
        out.append([(j, v) for j, v in enumerate(acc) if v > 0])
    return out


def apportion_units(shares: list[int], budget: int) -> list[int]:
    total = sum(shares)
    if total == 0:
        return [0] * len(shares)
    out, prefix, allocated = [], 0, 0
    for s in shares:
        prefix += s
        through = prefix * budget // total
        out.append(through - allocated)
        allocated = through
    return out


# -- signed I32F32, for liquid alpha's sigmoid (the only signed arithmetic in the epoch) ---


def _sat(x: int) -> int:
    return max(I64_MIN, min(I64_MAX, x))


def _smul(a: int, b: int) -> int:
    """I32F32 saturating_mul: the exact product, floored (arithmetic shift), saturated."""
    return _sat((a * b) >> F32)


def _sdiv(a: int, b: int) -> int:
    """I32F32 saturating_div: (a << 32) / b truncated toward zero, saturated."""
    if b == 0:
        return I64_MAX if a >= 0 else I64_MIN
    n = a << F32
    q = abs(n) // abs(b)
    return _sat(q if (n < 0) == (b < 0) else -q)


def exp_safe(x: int) -> int:
    """math.rs exp_safe: exp of x clamped to [-20, 20]; 0 or I32F32::MAX where exp fails."""
    lo, hi = -20 << F32, 20 << F32
    x = lo if x < lo else hi if x > hi else x
    try:
        return exp_i32f32(x)
    except _Overflow:
        return 0 if x <= 0 else I64_MAX


def alpha_sigmoid(
    consensus: int, weight: int, bond: int, low: int, high: int, steepness: int
) -> int:
    """run_epoch.rs alpha_sigmoid, on I32F32 bits."""
    zero, one = 0, ONE32
    diff_buy = max(zero, min(one, _sat(weight - consensus)))
    diff_sell = max(zero, min(one, _sat(bond - weight)))
    combined = diff_buy if weight >= bond else diff_sell
    rate = _smul(_sdiv(steepness, -100 << F32), _sat(combined - (1 << 31)))
    sigmoid = _sdiv(one, _sat(one + exp_safe(rate)))
    alpha = _sat(low + _smul(sigmoid, _sat(high - low)))
    return max(low, min(high, alpha))


def _walk(row: list[tuple[int, int]], n: int) -> dict[int, int]:
    """The value compute_liquid_alpha_values_sparse reads for each column j = 0..n-1: it walks
    the row with a forward-only iterator, skipping entries whose column is below j. A row in
    ascending column order reads exactly; an unsorted one (stored weights keep the order the
    validator sent them, and bonds the order of those weights) reads 0 for every entry after
    the first one out of order. That is what the runtime does, so it is what Lite does."""
    out: dict[int, int] = {}
    k = 0
    for j in range(n):
        while k < len(row):
            col, val = row[k]
            if col < j:
                k += 1
                continue
            if col == j:
                out[j] = val
            break
    return out


def liquid_alphas(
    weights: Sparse, bonds: Sparse, consensus: list[int], la: LiquidAlpha
) -> list[list[int]]:
    """compute_liquid_alpha_values_sparse: one rate per (validator, miner), dense rows."""
    low = fx.div(fx.from_int(la.alpha_low), fx.from_int(fx.U16_MAX))
    high = fx.div(fx.from_int(la.alpha_high), fx.from_int(fx.U16_MAX))
    steep = int(la.steepness) << F32
    out = []
    n = len(consensus)
    for w_row, b_row in zip(weights, bonds, strict=True):
        w, b = _walk(w_row, n), _walk(b_row, n)
        out.append(
            [
                alpha_sigmoid(c, w.get(j, 0), b.get(j, 0), low, high, steep)
                for j, c in enumerate(consensus)
            ]
        )
    return out


def mat_ema_alpha(new: Sparse, old: Sparse, alphas: list[list[int]]) -> Sparse:
    """math.rs mat_ema_alpha_sparse: (1 - a) x old + a x new, clamped to [0, 1]. Only the
    entries in `new` are kept: a bond whose weight is gone is dropped, as the runtime does."""
    out = []
    for new_row, old_row, a_row in zip(new, old, alphas, strict=True):
        decayed = [0] * len(a_row)
        for j, v in old_row:
            if j < len(a_row):
                decayed[j] = _smul(_sat(ONE32 - a_row[j]), v)
        row = []
        for j, v in new_row:
            if j < len(a_row):
                val = min(ONE32, _sat(decayed[j] + max(0, _smul(a_row[j], v))))
                if val > 0:
                    row.append((j, val))
        out.append(row)
    return out


def _consensus_for_liquid_alpha(
    current: list[int], la: LiquidAlpha, bonds_penalty: int
) -> list[int]:
    use_previous = la.mode == "Previous" or (la.mode == "Auto" and bonds_penalty == fx.U16_MAX)
    if not use_previous or not la.previous_consensus:
        return list(current)
    prev = [fx.div(fx.from_int(v), fx.from_int(fx.U16_MAX)) for v in la.previous_consensus]
    return (prev + [0] * len(current))[: len(current)]


# -- the epoch ------------------------------------------------------------------------------


def _mask(weights: Sparse, drop, reason: str, trace: EpochTrace | None) -> Sparse:
    """Drop the entries (i, j) for which drop(i, j) holds, noting why in the trace."""
    out = []
    for i, row in enumerate(weights):
        kept = []
        for j, v in row:
            if drop(i, j):
                if trace is not None:
                    trace.dropped.setdefault((i, j), reason)
            else:
                kept.append((j, v))
        out.append(kept)
    return out


def epoch(inp: EpochInput, trace: EpochTrace | None = None) -> EpochOutput:
    n = inp.n
    inactive = [lu + inp.activity_cutoff < inp.current_block for lu in inp.last_update]
    active = [not x for x in inactive]

    # stake: I64F64, threshold-filtered (owner exempt), normalized, then I32F32
    total_stake = (
        list(inp.stake_bits)
        if inp.stake_bits is not None
        else [fx.from_int(s, F64) for s in inp.stake_rao]
    )
    filtered = [
        0 if (inp.owner_uid != uid and (s >> F64) < inp.stake_threshold) else s
        for uid, s in enumerate(total_stake)
    ]
    stake = [fx.f64_to_f32(s) for s in fx.normalize64(filtered)]

    null = inp.null
    null_winner = None
    if null:  # null_validator_winner: highest unrounded stake, the first uid on ties
        for uid, s in enumerate(total_stake):
            if null_winner is None or s > total_stake[null_winner]:
                null_winner = uid

    owner = inp.owner_uid
    permits = list(inp.validator_permit)
    if not null and owner is not None and owner < n:
        permits[owner] = True
    forbids = [not p for p in permits]
    if null:
        new_permits = [uid == null_winner for uid in range(n)]
    else:
        new_permits = is_topk_nonzero(stake, inp.max_allowed_validators)
        if owner is not None and owner < n:
            new_permits[owner] = True

    active_stake = [0 if (inactive[i] or forbids[i]) else s for i, s in enumerate(stake)]
    active_stake = fx.normalize(active_stake)

    # weights: stored u16 -> I32F32 (not proportions), masks, row-normalize
    raw: Sparse = [
        [(j, fx.from_int(w)) for j, w in inp.weights.get(i, []) if j < n] for i in range(n)
    ]
    if null:  # Null loads only the elected validator's row
        weights = [row if i == null_winner else [] for i, row in enumerate(raw)]
    else:
        weights = _mask(raw, lambda i, j: forbids[i], "permit", trace)
    weights = _mask(
        weights, lambda i, j: i == j and not (owner is not None and i == owner), "self", trace
    )
    weights = _mask(
        weights,
        lambda i, j: inp.last_update[i] <= inp.block_at_registration[j],
        "outdated",
        trace,
    )
    if inp.commit_blocks is not None:  # commit-reveal: weights committed before j registered
        cb = inp.commit_blocks
        weights = _mask(
            weights,
            lambda i, j: cb[i] is not None and cb[i] < inp.block_at_registration[j],
            "commit",
            trace,
        )
    if not null:
        weights = row_normalize(weights)

    bonds_out: Sparse = []
    alpha = 0
    alphas = None
    if null:
        dividend_shares = [s if s > 0 else 0 for s in total_stake]
        dividends = [fx.f64_to_f32(s) for s in fx.normalize64(list(dividend_shares))]
        incentive_shares = [0] * n
        if null_winner is not None:
            for j, w in weights[null_winner]:
                if j < n:
                    incentive_shares[j] = min(fx.U16_MAX, w >> F32)
        if not any(incentive_shares):
            incentive_shares = [1] * n  # the empty-weight fallback: every uid
        incentive = [fx.f64_to_f32(s) for s in fx.normalize64([s << F64 for s in incentive_shares])]
        consensus = [0] * n
        validator_trust = [0] * n
        clipped: Sparse = [[] for _ in range(n)]
        ranks = list(incentive)
        weights_for_bonds = [[] for _ in range(n)]
        bonds_before: Sparse = [[] for _ in range(n)]
        ema_store: Sparse = []
        ema_norm: Sparse = []
        dividends_raw = list(dividends)
    else:
        kappa = fx.div(fx.from_int(inp.kappa), fx.from_int(fx.U16_MAX))
        consensus = weighted_median_col_sparse(active_stake, weights, n, kappa)
        clipped = col_clip(weights, consensus)
        validator_trust = [sum(v for _, v in row) for row in clipped]

        ranks = [0] * n
        for i, row in enumerate(clipped):
            for j, v in row:
                ranks[j] += fx.mul(active_stake[i], v)
        incentive = fx.normalize(ranks)

        penalty = fx.div(fx.from_int(inp.bonds_penalty), fx.from_int(fx.U16_MAX))
        weights_for_bonds = interpolate(weights, clipped, n, penalty)

        bma = fx.div(fx.from_int(inp.bonds_moving_average, F64), fx.from_int(1_000_000, F64), F64)
        alpha = ONE32 - fx.f64_to_f32(bma)  # compute_disabled_liquid_alpha

        def stored_bonds(as_proportion: bool) -> Sparse:
            """Stored u16 bonds, minus those to neurons registered since the last epoch."""
            return [
                [
                    (j, fx.u16_proportion(b) if as_proportion else fx.from_int(b))
                    for j, b in inp.bonds.get(i, [])
                    if j < n and not (inp.bond_cutoff_block <= inp.block_at_registration[j])
                ]
                for i in range(n)
            ]

        if inp.yuma3:
            # Yuma3: bonds are fixed proportions, the EMA of the bond weights themselves
            # (compute_bonds_sparse), stored as is; dividends use a column-normalized copy.
            bonds_before = stored_bonds(True)
            ema = None
            la = inp.liquid_alpha
            if la is not None:
                selected = _consensus_for_liquid_alpha(consensus, la, inp.bonds_penalty)
                if selected and any(selected):
                    alphas = liquid_alphas(weights_for_bonds, bonds_before, selected, la)
                    ema = mat_ema_alpha(weights_for_bonds, bonds_before, alphas)
            if ema is None:
                ema = mat_ema(weights_for_bonds, bonds_before, alpha)
            ema_norm = col_normalize(ema, n)
            dividends_raw = [
                sum(fx.mul(v, incentive[j]) for j, v in row if j < n) for row in ema_norm
            ]
            dividends = fx.normalize([fx.mul(dividends_raw[i], active_stake[i]) for i in range(n)])
            ema_store = ema
        else:
            # classic: stored u16 -> I32F32, normalized; delta = W x S, normalized; EMA,
            # normalized; dividends = B x incentive; stored column max-upscaled
            bonds_before = col_normalize(stored_bonds(False), n)
            delta = [
                [(j, fx.mul(v, active_stake[i])) for j, v in row]
                for i, row in enumerate(weights_for_bonds)
            ]
            delta = col_normalize(delta, n)
            ema_norm = col_normalize(mat_ema(delta, bonds_before, alpha), n)
            dividends_raw = [sum(fx.mul(incentive[j], v) for j, v in row) for row in ema_norm]
            dividends = fx.normalize(dividends_raw)
            ema_store = col_max_upscale(ema_norm, n)
        bonds_out = ema_store

    # emission
    combined = [incentive[i] + dividends[i] for i in range(n)]
    emission_sum = sum(combined)
    norm_validator = (
        [fx.div(d, emission_sum) for d in dividends] if emission_sum else list(dividends)
    )
    norm_combined = fx.normalize(combined)
    if emission_sum == 0:
        source = stake if not any(active_stake) else active_stake
        norm_validator, norm_combined = list(source), list(source)
    rao = (
        inp.rao_emission
        if inp.rao_emission is not None
        else inp.mining_budget + inp.dividend_budget
    )
    rao_fx = fx.from_int(rao)
    validator_emission = [fx.to_int(fx.mul(v, rao_fx)) for v in norm_validator]
    combined_emission = [fx.to_int(fx.mul(v, rao_fx)) for v in norm_combined]
    if null:
        has_validators = any(dividend_shares)
        fallback = (
            inp.fallback_budget
            if inp.fallback_budget is not None
            else inp.mining_budget + inp.dividend_budget
        )
        server_emission = apportion_units(
            incentive_shares, inp.mining_budget if has_validators else fallback
        )
        validator_emission = apportion_units(
            dividend_shares, inp.dividend_budget if has_validators else 0
        )
        combined_emission = [
            a + b for a, b in zip(server_emission, validator_emission, strict=True)
        ]
    else:
        server_emission = apportion_units([v if v > 0 else 0 for v in incentive], inp.mining_budget)

    new_bonds: dict[int, list[tuple[int, int]]] = {}
    if not null:
        for i in range(n):
            if new_permits[i]:
                new_bonds[i] = [(j, fx.proportion_to_u16(v)) for j, v in bonds_out[i]]
            elif permits[i]:
                new_bonds[i] = []

    if trace is not None:
        trace.stake, trace.active_stake, trace.inactive = stake, active_stake, inactive
        trace.permits, trace.raw_weights, trace.weights = permits, raw, weights
        trace.consensus, trace.clipped, trace.validator_trust = consensus, clipped, validator_trust
        trace.ranks, trace.incentive = ranks, incentive
        trace.weights_for_bonds, trace.bonds_before = weights_for_bonds, bonds_before
        trace.ema_bonds, trace.ema_bonds_norm = bonds_out, ema_norm
        trace.bond_alphas, trace.bond_alpha = alphas, alpha
        trace.dividends_raw, trace.dividends = dividends_raw, dividends
        trace.emission_sum, trace.rao_emission = emission_sum, rao
        trace.norm_combined = norm_combined
        trace.mining_budget, trace.null_winner = inp.mining_budget, null_winner

    return EpochOutput(
        active=active,
        new_validator_permit=new_permits,
        consensus=[fx.proportion_to_u16(x) for x in consensus],
        incentive=[fx.proportion_to_u16(x) for x in incentive],
        dividends=[fx.proportion_to_u16(x) for x in dividends],
        validator_trust=[fx.proportion_to_u16(x) for x in validator_trust],
        server_emission=server_emission,
        validator_emission=validator_emission,
        combined_emission=combined_emission,
        bonds=new_bonds,
        stake_weight=[fx.proportion_to_u16(x) for x in stake],
    )


__all__ = ["F32", "EpochInput", "EpochOutput", "EpochTrace", "LiquidAlpha", "epoch"]
