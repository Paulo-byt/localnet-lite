"""The subnet pool and the coinbase's TAO side, computed exactly as the runtime does it
(subtensor 24e1fc7b, the commit D12 ports; D21).

The swap pallet is a balancer (`pallets/swap/src/pallet/balancer.rs`). Its weights start at
0.5 and change only when the protocol injects TAO or alpha as liquidity
(`adjust_protocol_liquidity`). An injection needs root stake (`root_proportion` > 0), and
Lite has none, so the weights stay at exactly 0.5. The balancer's exponent w2/w1 is then 1/1,
and `safe_bigmath::pow_ratio_scaled` takes its exact branch: floor(r * 1e18 / (r + dr)). What
follows reproduces each U64F64 truncation from there to the rao.

U64F64 values are held as integer bits (value x 2^64); I96F32 values as bits x 2^32.
"""

from __future__ import annotations

ONE = 1 << 64  # 1.0 in U64F64
ACCURACY = 10**18  # balancer.rs ACCURACY (Perquintill)
FEE_DENOMINATOR = 65_535  # FeeRate is a u16 fraction of u16::MAX

# SubnetMovingAlpha on the localnet (I96F32 bits; real-mode pool probe, 3 Dec) and the
# default EMAPriceHalvingBlocks (capture: InitialEmaPriceHalvingPeriod).
MOVING_ALPHA_I96F32 = 12_885
EMA_HALVING_BLOCKS = 201_600


def fee_amount(amount: int, fee_rate: int) -> int:
    """impls.rs calculate_fee_amount: amount x (FeeRate / u16::MAX), each step in U64F64."""
    rate_bits = (fee_rate << 64) // FEE_DENOMINATOR
    return amount * rate_bits >> 64


def _ratio_bits(reserve: int, delta: int) -> int:
    """balancer.rs exp_scaled at equal weights: (r / (r + dr)) to 1e-18, as U64F64 bits."""
    if reserve + delta <= 0:
        return 0
    scaled = reserve * ACCURACY // (reserve + delta)  # pow_ratio_scaled, exponent 1/1
    return min((scaled << 64) // ACCURACY, ONE)


def buy_alpha(alpha_reserve: int, tao_reserve: int, tao: int) -> int:
    """swap_step.rs convert_deltas (TAO in, alpha out): x * (1 - y / (y + dy)), truncated."""
    if tao <= 0:
        return 0
    return alpha_reserve * (ONE - _ratio_bits(tao_reserve, tao)) >> 64


def sell_alpha(alpha_reserve: int, tao_reserve: int, alpha: int) -> int:
    """swap_step.rs convert_deltas (alpha in, TAO out): y * (1 - x / (x + dx)), truncated."""
    if alpha <= 0:
        return 0
    return tao_reserve * (ONE - _ratio_bits(alpha_reserve, alpha)) >> 64


def price_bits(alpha_reserve: int, tao_reserve: int) -> int:
    """balancer.rs calculate_price at equal weights: (w1 / w2 = 1) x (y / x), U64F64 bits."""
    return (tao_reserve << 64) // alpha_reserve if alpha_reserve else 0


def next_moving_price(
    moving_i96f32: int, price: int, blocks_since_start_call: int, halving: int
) -> int:
    """stake_utils.rs update_moving_price, for a subnet that has started emitting:
    alpha = SubnetMovingAlpha x b / (b + h);
    moving = alpha x min(price, 1) + (1 - alpha) x moving, stored as I96F32."""
    b = blocks_since_start_call
    ratio = (b << 64) // (b + halving) if b + halving else 0
    alpha = (MOVING_ALPHA_I96F32 << 32) * ratio >> 64
    current = alpha * min(price, ONE) >> 64
    previous = (ONE - alpha) * (moving_i96f32 << 32) >> 64
    return (current + previous) >> 32


def emission_shares(moving_i96f32: dict[int, int]) -> dict[int, int]:
    """subnet_emissions.rs get_shares for subnets with MinerBurned 0: each subnet's moving
    price over their sum (0 when the sum is 0), renormalized by `scale_price_shares_by_miner_burn`.
    The emission gate then changes nothing for one subnet (its share renormalizes back to 1);
    for several, `gate` below applies it."""
    prices = {n: m << 32 for n, m in moving_i96f32.items()}
    total = sum(prices.values())
    shares = {n: (p << 64) // total if total else 0 for n, p in prices.items()}
    weight = sum(shares.values())
    return {n: (s << 64) // weight for n, s in shares.items()} if weight else shares


def gate(shares: dict[int, int], theta: int, exponent: float = 3.0) -> dict[int, int]:
    """subnet_emissions.rs apply_emission_gate: s x 1 / (1 + (theta / s)^h), renormalized.

    Exact for a single subnet (it renormalizes to 1). With several, the runtime's
    fixed-point ln/exp power is approximated in floating point: shares can then differ
    from the chain's in their last bits (LIMITATIONS B12)."""
    if theta <= 0 or len([s for s in shares.values() if s > 0]) <= 1:
        return shares
    gated = {}
    for n, s in shares.items():
        if s <= 0:
            gated[n] = s
            continue
        g = 1.0 / (1.0 + (theta / s) ** exponent)
        gated[n] = int(s * g)
    total = sum(gated.values())
    return {n: (s << 64) // total for n, s in gated.items()} if total else shares


def gate_bar(shares: dict[int, int], rank: int = 32) -> int:
    """subnet_emissions.rs maybe_update_emission_gate_bar, rank mode: the rank-th largest
    positive share, or the smallest positive one when fewer subnets have demand."""
    positive = sorted((s for s in shares.values() if s > 0), reverse=True)
    if not positive:
        return 0
    return positive[rank - 1] if len(positive) >= rank else positive[-1]


def tao_emission(block_emission: int, share: int) -> int:
    """get_subnet_block_emissions then tou64!: block_emission x share, U64F64 -> U96F32,
    truncated to whole rao."""
    return (block_emission * share >> 32) >> 32
