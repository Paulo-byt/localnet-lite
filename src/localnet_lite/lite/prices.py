"""Registration prices as the runtime computes them (readiness B3; subtensor 24e1fc7b).

- Burn (subnets/registration.rs): every block it decays by f, where f^BurnHalfLife = 1/2
  (`update_registration_prices_for_networks`, the first thing `block_step` does); each burned
  registration multiplies it by BurnIncreaseMult (`bump_registration_price_after_registration`);
  always kept within [MinBurn, MaxBurn].
- Network lock cost (coinbase/root.rs `get_network_lock_cost`): twice the last lock, minus
  last_lock / NetworkLockReductionInterval per block since then, at least NetworkMinLockCost;
  the very first registration (no last block yet) costs the last lock itself.

Q32 and U64F64 arithmetic on integers, so the results match the runtime to the rao.
"""

from __future__ import annotations

from fractions import Fraction
from functools import lru_cache

ONE_Q32 = 1 << 32
DEFAULT_BURN_HALF_LIFE = 360  # DefaultBurnHalfLife
# DefaultBurnIncreaseMult = U64F64::from_num(1.26): the f64 1.26 is exact in 64 fraction bits
DEFAULT_BURN_INCREASE_MULT_BITS = int(Fraction(1.26) * (1 << 64))
LOCK_REDUCTION_INTERVAL = 14 * 7200  # SubtensorInitialNetworkLockReductionInterval
U64_MAX = (1 << 64) - 1


def mul_by_q32(value: int, factor_q32: int) -> int:
    return min((value * factor_q32) >> 32, U64_MAX)


def pow_q32(base_q32: int, exp: int) -> int:
    result, factor, power = ONE_Q32, base_q32, exp
    while power > 0:
        if power & 1:
            result = mul_by_q32(result, factor)
        power >>= 1
        if power > 0:
            factor = mul_by_q32(factor, factor)
    return result


@lru_cache(maxsize=64)
def decay_factor_q32(half_life: int) -> int:
    """utils/misc.rs: the largest Q32 f with f^half_life <= 1/2 (binary search)."""
    if half_life == 0:
        return ONE_Q32
    half, lo, hi = ONE_Q32 >> 1, 0, ONE_Q32
    while lo + 1 < hi:
        mid = lo + ((hi - lo) >> 1)
        if pow_q32(mid, half_life) > half:
            hi = mid
        else:
            lo = mid
    return lo


def decayed_burn(value: int, low: int, high: int, half_life: int, block: int) -> int:
    """The burn after this block's decay (none at block <= 1 or a zero half-life)."""
    if half_life > 0 and block > 1:
        value = mul_by_q32(value, decay_factor_q32(half_life))
    return min(max(value, low), high)


def bumped_burn(value: int, low: int, high: int, mult_bits: int) -> int:
    """value * mult (U64F64, truncated), within [low, high]; mult is at least 1."""
    mult_bits = max(mult_bits, 1 << 64)
    return min(max(min((value * mult_bits) >> 64, U64_MAX), low), high)


def network_lock_cost(
    last_lock: int, min_lock: int, last_block: int, block: int, interval: int
) -> int:
    """coinbase/root.rs get_network_lock_cost, exactly."""
    mult = 1 if last_block == 0 else 2
    reduction = (last_lock // interval if interval else 0) * max(0, block - last_block)
    return max(last_lock * mult - reduction, min_lock, 0)
