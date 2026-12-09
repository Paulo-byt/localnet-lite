"""Several mechanisms on one subnet: the budget split and the fold, as the runtime does them.

Source: subtensor 24e1fc7b, pallets/subtensor/src/subnets/mechanism.rs
(`split_emissions`, `epoch_per_mechanism_with_budgets`, `weighted_acc_u16`,
`weighted_acc_alpha`). Each mechanism runs its own epoch on its share of the budget; the
subnet-level values are each mechanism's, weighted by its share of the budget (U64F64) and
added up in mechanism order, truncated at every step. Used by Lite's epoch (lite/state.py)
and by the mainnet replay (replay.py).
"""

from __future__ import annotations

U16_MAX = 65535
ONE_U64F64 = 1 << 64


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


def mechanism_of(index: int) -> tuple[int, int]:
    """(netuid, mechanism) from a mechanism storage index (mecid x 4096 + netuid)."""
    return index % 4096, index // 4096
