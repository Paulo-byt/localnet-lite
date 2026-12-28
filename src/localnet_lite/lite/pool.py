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
    """subnet_emissions.rs (spec 602) evaluate_emission_gate, its fast path (the localnet's
    FlowPriceMaturityLambda 0 and FlowGateEnabled false): each subnet's moving price over their
    sum (0 when the sum is 0), and nothing more. Lite's earlier port renormalized these shares
    a second time (`scale_price_shares_by_miner_burn`), which spec 602 doesn't do; that put
    a subnet's TAO emission 1 rao off on some blocks (D31). The emission gate then changes
    nothing for one subnet (its share renormalizes back to 1); for several, `gate` below
    applies it."""
    prices = {n: m << 32 for n, m in moving_i96f32.items()}
    total = sum(prices.values())
    return {n: (p << 64) // total if total else 0 for n, p in prices.items()}


# -- substrate-fixed v0.6.0 transcendental ln / exp on I32F32 (the emission gate's power) ---
I32F32_ONE = 1 << 32
I64_MIN, I64_MAX = -(1 << 63), (1 << 63) - 1
# consts.rs LOG2_E (U1F127) and E (U2F126), cut to I9F23 as transcendental.rs does, then
# widened losslessly to I32F32 (From<I9F23>)
LOG2_E_I32F32 = (0xB8AA_3B29_5C17_F0BB_BE87_FED0_691D_3E88 >> 104) << 9
E_I32F32 = (0xADF8_5458_A2BB_4A9A_AFDC_5620_273D_3CF1 >> 103) << 9
GATE_EXPONENT = 3 << 64  # EmissionGateExponent on the localnet (U64F64 3.0)


class _Overflow(Exception):
    pass


def _fits(x: int) -> int:
    if not I64_MIN <= x <= I64_MAX:
        raise _Overflow
    return x


def _mul(a: int, b: int) -> int:
    """I32F32 checked_mul: the exact product, floored (arithmetic shift), or overflow."""
    return _fits((a * b) >> 32)


def _div(a: int, b: int) -> int:
    """I32F32 checked_div: (a << 32) / b, truncated toward zero, or overflow."""
    if b == 0:
        raise _Overflow
    n = a << 32
    q = abs(n) // abs(b)
    return _fits(q if (n < 0) == (b < 0) else -q)


def _rs(x: int) -> int:
    """transcendental.rs rs: a right shift that rounds half up."""
    return (x >> 1) + (x & 1)


def _log2_inner(x: int) -> int:
    result = 0
    while x >= 2 * I32F32_ONE:
        result += 1
        x = _rs(x)
    if x == I32F32_ONE:
        return result << 32
    for _ in range(32):
        x = _mul(x, x)
        result <<= 1
        if x >= 2 * I32F32_ONE:
            result |= 1
            x = _rs(x)
    return result


def ln_i32f32(x: int) -> int:
    """transcendental.rs ln: log2(x) / LOG2_E. Raises _Overflow where the crate errs."""
    if x <= 0:
        raise _Overflow
    log2 = -_log2_inner(_div(I32F32_ONE, x)) if x < I32F32_ONE else _log2_inner(x)
    return _div(log2, LOG2_E_I32F32)


def exp_i32f32(x: int) -> int:
    """transcendental.rs exp: the Taylor series to 31 terms, inverted for negative x."""
    if x == 0:
        return I32F32_ONE
    if x == I32F32_ONE:
        return E_I32F32
    neg = x < 0
    if neg:
        x = _fits(-x)
    result = _fits(x + I32F32_ONE)
    term = x
    for i in range(2, 32):
        term = _div(_mul(term, x), i << 32)
        result = _fits(result + term)
    return _div(I32F32_ONE, result) if neg else result


def safe_pow(val: int, p: int) -> int:
    """subnet_emissions.rs safe_pow(val, p) on U64F64 bits, through I32F32 ln and exp:
    0 when ln fails; I32F32::MAX-ish (i32::MAX) when exp overflows."""
    v = min(val >> 32, I64_MAX)  # I32F32::saturating_from_num(U64F64): truncate, saturate
    try:
        lnv = ln_i32f32(v)
    except _Overflow:
        return 0
    prod = max(I64_MIN, min(I64_MAX, ((p >> 32) * lnv) >> 32))  # saturating_mul
    try:
        e = exp_i32f32(prod)
    except _Overflow:
        e = ((1 << 31) - 1) << 32  # unwrap_or(I32F32::saturating_from_num(i32::MAX))
    return max(e, 0) << 32  # U64F64::saturating_from_num: negatives saturate to 0


def gate(shares: dict[int, int], theta: int, exponent: int = GATE_EXPONENT) -> dict[int, int]:
    """subnet_emissions.rs apply_emission_gate, exactly: s x 1 / (1 + safe_pow(theta / s, h)),
    renormalized; the ungated shares when every gated one underflows to 0."""
    if theta <= 0:
        return shares
    gated = {}
    for n, s in shares.items():
        if s <= 0:
            gated[n] = s
            continue
        ratio = (theta << 64) // s
        g = (ONE << 64) // min(ONE + safe_pow(ratio, exponent), (1 << 128) - 1)
        gated[n] = min((s * g) >> 64, (1 << 128) - 1)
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
