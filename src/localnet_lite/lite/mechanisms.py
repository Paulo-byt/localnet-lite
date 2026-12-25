"""Several mechanisms on one subnet: the budget split and the fold, as the runtime does them.

Source: subtensor 24e1fc7b and v602, pallets/subtensor/src/subnets/mechanism.rs
(`split_emissions`, `epoch_per_mechanism_with_budgets`, `weighted_acc_u16`). Each mechanism
runs its own epoch on its share of the budget. The subnet-level u16 values (consensus,
dividends, validator trust, stake weight) are each mechanism's, weighted by its share of the
budget (U64F64) and added up in mechanism order, truncated at every step.

Each uid's stored emission changed at runtime spec 499 (`fold_emission`, DECISIONS.md D27):
before it, the mechanisms' emissions were weighted the same way (`weighted_acc_alpha`); from
499 on they are summed (RaoFoundation/subtensor 5b97d152, "fix: sum stored emission across
subnet mechanisms", released in v499). Lite's own chain sums, as current runtimes do; the
mainnet replay picks the fold by the capture's spec version. Used by Lite's epoch
(lite/state.py), the mainnet replay (replay.py) and `lnl why` (why.py).
"""

from __future__ import annotations

U16_MAX = 65535
ONE_U64F64 = 1 << 64
# The first runtime spec whose per-uid emission is the mechanisms' plain sum (5b97d152)
EMISSION_SUM_SPEC = 499


def split_emissions(alpha: int, split: list[int] | None, count: int) -> list[int]:
    """split_emissions: by MechanismEmissionSplit (u16 shares), or evenly; the truncation's
    remainder goes to mechanism 0."""
    if split is not None and len(split) == count:
        out = [alpha * s // U16_MAX for s in split]
    else:
        out = [alpha // count] * count
    out[0] += alpha - sum(out)
    return out


def sub_weights(subs: list[int], total: int) -> list[int]:
    """Each mechanism's weight in the fold: its budget / the whole (U64F64 bits); the first
    mechanism takes it all when the budget is 0."""
    if total == 0:
        return [ONE_U64F64 if m == 0 else 0 for m in range(len(subs))]
    return [(s << 64) // total for s in subs]


def acc(existing: int, added: int, weight: int, cap: int | None = None) -> int:
    """weighted_acc_u16 (cap 65535) / weighted_acc_alpha: existing + added x weight, floored."""
    v = ((existing << 64) + added * weight) >> 64
    return min(v, cap) if cap is not None else v


def fold(values: list[list[int]], weights: list[int], cap: int | None) -> list[int]:
    """One subnet-level vector from each mechanism's, in mechanism order."""
    out = [0] * len(values[0])
    for vals, w in zip(values, weights, strict=True):
        out = [acc(a, v, w, cap) for a, v in zip(out, vals, strict=True)]
    return out


def emission_summed(spec_version: int | None) -> bool:
    """Whether a runtime of this spec sums the mechanisms' emissions (499 and later), rather
    than weighting them by budget share. None (Lite's own chain) means the current runtime."""
    return spec_version is None or int(spec_version) >= EMISSION_SUM_SPEC


def fold_emission(values: list[list[int]], weights: list[int], summed: bool) -> list[int]:
    """Each uid's subnet-level emission from each mechanism's: their plain sum (spec 499 on),
    or, before it, weighted by budget share like the u16 values (`weighted_acc_alpha`)."""
    if summed:
        return [sum(col) for col in zip(*values, strict=True)]
    return fold(values, weights, None)


def mechanism_of(index: int) -> tuple[int, int]:
    """(netuid, mechanism) from a mechanism storage index (mecid x 4096 + netuid)."""
    return index % 4096, index // 4096
