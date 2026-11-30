"""Yuma consensus, ported from the subtensor runtime the localnet image was built from.

Source: RaoFoundation/subtensor @ 24e1fc7b12ea7ce9d390925dac602ba961997824 (the
`org.opencontainers.image.revision` of the captured image; DECISIONS.md D12):

- pallets/subtensor/src/epoch/run_epoch.rs   `epoch_mechanism_with_budgets` (Yuma branch,
  classic bonds: `Yuma3On` is false and liquid alpha is off by default)
- pallets/subtensor/src/epoch/math.rs        the sparse-matrix helpers and weighted median

All arithmetic is I32F32/I64F64 on integer bits (`fixed.py`), in the runtime's order, so the
u16 outputs (consensus, incentive, dividends, validator trust) and rao emissions round the
same way. Not ported: commit-reveal masking (Lite has no commit-reveal), the Null consensus
type, and multiple mechanisms (the localnet uses mechanism 0 and Yuma).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import fixed as fx
from .fixed import F32, F64, ONE32

Sparse = list[list[tuple[int, int]]]  # row i -> [(column j, I32F32 bits)]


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


# -- the epoch ------------------------------------------------------------------------------


def epoch(inp: EpochInput) -> EpochOutput:
    n = inp.n
    inactive = [lu + inp.activity_cutoff < inp.current_block for lu in inp.last_update]
    active = [not x for x in inactive]

    # stake: I64F64, threshold-filtered (owner exempt), normalized, then I32F32
    total_stake = [fx.from_int(s, F64) for s in inp.stake_rao]
    filtered = [
        0 if (inp.owner_uid != uid and (s >> F64) < inp.stake_threshold) else s
        for uid, s in enumerate(total_stake)
    ]
    stake = [fx.f64_to_f32(s) for s in fx.normalize64(filtered)]

    permits = list(inp.validator_permit)
    if inp.owner_uid is not None and inp.owner_uid < n:
        permits[inp.owner_uid] = True
    forbids = [not p for p in permits]
    new_permits = is_topk_nonzero(stake, inp.max_allowed_validators)
    if inp.owner_uid is not None and inp.owner_uid < n:
        new_permits[inp.owner_uid] = True

    active_stake = [0 if (inactive[i] or forbids[i]) else s for i, s in enumerate(stake)]
    active_stake = fx.normalize(active_stake)

    # weights: stored u16 -> I32F32 (not proportions), masks, row-normalize
    weights: Sparse = [
        [(j, fx.from_int(w)) for j, w in inp.weights.get(i, []) if j < n] for i in range(n)
    ]
    weights = [[] if forbids[i] else row for i, row in enumerate(weights)]
    owner = inp.owner_uid
    weights = [
        [(j, v) for j, v in row if i != j or (owner is not None and i == owner == j)]
        for i, row in enumerate(weights)
    ]
    weights = [
        [(j, v) for j, v in row if not (inp.last_update[i] <= inp.block_at_registration[j])]
        for i, row in enumerate(weights)
    ]
    weights = row_normalize(weights)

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
    alpha = ONE32 - fx.f64_to_f32(bma)  # compute_disabled_liquid_alpha (liquid alpha off)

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
        ema = mat_ema(weights_for_bonds, stored_bonds(True), alpha)
        ema_norm = col_normalize(ema, n)
        per_validator = [sum(fx.mul(v, incentive[j]) for j, v in row if j < n) for row in ema_norm]
        dividends = fx.normalize([fx.mul(per_validator[i], active_stake[i]) for i in range(n)])
        ema_store = ema
    else:
        # classic: stored u16 -> I32F32, normalized; delta = W x S, normalized; EMA,
        # normalized; dividends = B x incentive; stored column max-upscaled
        bonds = col_normalize(stored_bonds(False), n)
        delta = [
            [(j, fx.mul(v, active_stake[i])) for j, v in row]
            for i, row in enumerate(weights_for_bonds)
        ]
        delta = col_normalize(delta, n)
        ema = col_normalize(mat_ema(delta, bonds, alpha), n)
        dividends = [sum(fx.mul(incentive[j], v) for j, v in row) for row in ema]
        dividends = fx.normalize(dividends)
        ema_store = col_max_upscale(ema, n)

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
    rao = inp.mining_budget + inp.dividend_budget
    rao_fx = fx.from_int(rao)
    validator_emission = [fx.to_int(fx.mul(v, rao_fx)) for v in norm_validator]
    combined_emission = [fx.to_int(fx.mul(v, rao_fx)) for v in norm_combined]
    server_emission = apportion_units([v if v > 0 else 0 for v in incentive], inp.mining_budget)

    new_bonds: dict[int, list[tuple[int, int]]] = {}
    for i in range(n):
        if new_permits[i]:
            new_bonds[i] = [(j, fx.proportion_to_u16(v)) for j, v in ema_store[i]]
        elif permits[i]:
            new_bonds[i] = []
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
    )


__all__ = ["F32", "EpochInput", "EpochOutput", "epoch"]
