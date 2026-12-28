"""The pool and the coinbase's TAO side, as the runtime computes them (lite/pool.py, D21)."""

from __future__ import annotations

from fractions import Fraction

import pytest

from localnet_lite.lite import pool
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import Chain

from .test_lite_state import HOT_B, B, C

TAO = 10**9


@pytest.mark.parametrize(
    ("x", "y", "dy"),
    [(1000 * TAO, 1000 * TAO, 20 * TAO), (49_883_102_834_044, 63_599_142_852_116, 357),
     (10 * TAO, 10 * TAO, 1), (998_003_992_015, 1_002_000_000_000, 1_000_000_000)],
)  # fmt: skip
def test_buy_is_the_balancer_at_equal_weights_within_a_rao(x, y, dy) -> None:
    # e = y/(y+dy) is truncated to 1e-18 first, so 1 - e (and the output) can come out a
    # hair above the exact ratio before the final truncation: within one rao either way
    assert abs(pool.buy_alpha(x, y, dy) - Fraction(x * dy, y + dy)) <= 1
    assert abs(pool.sell_alpha(x, y, dy) - Fraction(y * dy, x + dy)) <= 1


def test_the_runtimes_rounding_steps_are_reproduced() -> None:
    # e = floor(y*1e18/(y+dy)); U64F64(e)/1e18; x*(1-e) truncated: worked by hand
    x, y, dy = 1000 * TAO, 1000 * TAO, 20 * TAO
    e = y * 10**18 // (y + dy)
    bits = (e << 64) // 10**18
    assert pool.buy_alpha(x, y, dy) == x * ((1 << 64) - bits) >> 64 == 19_607_843_137


def test_fee_is_truncated_in_u64f64() -> None:
    assert pool.fee_amount(20 * TAO, 33) == 20 * TAO * ((33 << 64) // 65_535) >> 64
    assert pool.fee_amount(20 * TAO, 33) in (10_070_954, 10_070_955)
    assert pool.fee_amount(0, 33) == 0


def first_positive_moving_price(price: int = pool.ONE) -> int:
    m, b = 0, 0
    while m == 0:
        b += 1
        m = pool.next_moving_price(m, price, b, pool.EMA_HALVING_BLOCKS)
    return b


def test_moving_price_stays_zero_until_its_i96f32_storage_can_hold_it() -> None:
    # alpha = 12885 x 2^-32 x b / (b + 201600): below one I96F32 unit (2^-32) until
    # b / (b + h) >= 1/12885, i.e. about 16 blocks after start_call at price 1
    b = first_positive_moving_price()
    assert b == 16
    assert first_positive_moving_price(5 * pool.ONE) == b  # the slow EMA sees min(price, 1)
    assert first_positive_moving_price(pool.ONE // 2) > b
    m = pool.next_moving_price(0, pool.ONE, b, pool.EMA_HALVING_BLOCKS)
    assert pool.next_moving_price(m, pool.ONE, 0, pool.EMA_HALVING_BLOCKS) == m  # b = 0


def test_shares_follow_moving_prices() -> None:
    assert pool.emission_shares({2: 0}) == {2: 0}  # nothing to share yet: 0/0
    assert pool.emission_shares({2: 7}) == {2: pool.ONE}
    two = pool.emission_shares({2: 1 << 32, 3: 3 << 32})
    assert abs(two[2] - pool.ONE // 4) <= 2 and abs(two[3] - 3 * pool.ONE // 4) <= 2
    one = {2: pool.ONE}
    assert pool.gate(one, pool.gate_bar(one)) == one  # one subnet: the gate changes nothing
    assert pool.tao_emission(TAO, pool.ONE) == TAO


def test_shares_are_price_over_total_with_no_second_renormalization() -> None:
    """The 1-rao multi_subnet case (Real mode run 52270100685, D31): on the block where it
    diverged, moving prices 16, 11 and 3 (I96F32 bits), gate bar 1.0 and 1 TAO to share.
    Spec 602 gives subnet 2 a share of 14797296376596570900 and so 802163043 rao. A second
    renormalization of the shares, as Lite's earlier port did, gave 802163044."""
    shares = pool.emission_shares({2: 16, 3: 11, 4: 3})
    total = (16 + 11 + 3) << 32
    assert shares == {n: (m << 32 << 64) // total for n, m in {2: 16, 3: 11, 4: 3}.items()}
    gated = pool.gate(shares, pool.ONE)
    assert gated[2] == 14_797_296_376_596_570_900
    emitted = {n: pool.tao_emission(TAO, s) for n, s in gated.items()}
    assert emitted == {2: 802_163_043, 3: 196_696_248, 4: 1_140_707}
    weight = sum(shares.values())
    twice = {n: (s << 64) // weight for n, s in shares.items()}  # the old port
    assert pool.tao_emission(TAO, pool.gate(twice, pool.ONE)[2]) == 802_163_044


def emitting_chain():
    ch = Chain(load_defaults())
    r = ch.op_submit("SubtensorModule", "register_network", {"hotkey": HOT_B}, C)
    netuid = next(e["attributes"][0] for e in r["events"] if e["event_id"] == "NetworkAdded")
    sn = ch.subnets[netuid]
    return ch, sn


def test_a_new_subnets_first_epoch_is_staggered_by_netuid() -> None:
    _, sn = emitting_chain()
    tempo = int(sn.params["Tempo"])
    assert sn.last_epoch == max(0, sn.registered_at - sn.netuid % tempo)  # subnet.rs 3.1


def test_tao_side_buys_alpha_every_block_from_the_second_emitting_block() -> None:
    ch, sn = emitting_chain()
    for _ in range(int(ch.d.constants.get("SubtensorModule.InitialStartCallDelay") or 0) + 1):
        ch.produce_block()
    r = ch.op_submit("SubtensorModule", "start_call", {"netuid": sn.netuid}, C)
    assert r["success"], r
    tao, alpha = sn.tao_in, sn.alpha_in
    price = pool.price_bits(alpha, tao)
    quiet = first_positive_moving_price(price)
    for _ in range(quiet):  # share 0 while the moving price is 0 (it updates after the coinbase)
        ch.produce_block()
        assert (sn.tao_in, sn.alpha_in, sn.excess_tao) == (tao, alpha, 0)
    assert sn.moving_price > 0
    ch.produce_block()  # from here the whole 1 TAO is excess and buys alpha, fee-free
    assert sn.tao_in == tao + TAO and sn.excess_tao == TAO
    assert sn.alpha_in == alpha - pool.buy_alpha(alpha, tao, TAO)
    assert sn.protocol_alpha == alpha - sn.alpha_in
    assert ch.read("SubtensorModule", "SubnetTAO", [sn.netuid]) == sn.tao_in
    assert ch.read("SubtensorModule", "SubnetMovingPrice", [sn.netuid])["bits"] > 0


def test_unused_names_keep_their_meaning() -> None:
    assert B  # the shared fixtures' names


def test_a_new_subnets_registration_burn_starts_at_one_tao() -> None:
    _, sn = emitting_chain()
    assert int(sn.params["Burn"]) == TAO  # lib.rs DefaultNeuronBurnCost (H6)


def test_fixed_point_ln_and_exp_follow_substrate_fixed() -> None:
    """The emission gate's I32F32 ln/exp (Phase 8B): close to the real functions, with the
    crate's own error (its 23-bit constants), and its exact special cases."""
    import math

    for v in (0.01, 0.5, 1.5, 3.7, 100.0):
        assert abs(pool.ln_i32f32(int(v * 2**32)) / 2**32 - math.log(v)) < 1e-6
    for v in (-2.0, -0.3, 0.7, 2.5, 5.0):
        assert abs(pool.exp_i32f32(int(v * 2**32)) / 2**32 - math.exp(v)) < 1e-6 * math.exp(v)
    assert pool.exp_i32f32(0) == 1 << 32 and pool.exp_i32f32(1 << 32) == pool.E_I32F32
    assert pool.safe_pow(0, pool.GATE_EXPONENT) == 0  # ln(0) fails: 0, as the runtime returns
    huge = pool.safe_pow(1 << 100, pool.GATE_EXPONENT)  # exp overflows: i32::MAX
    assert huge == (((1 << 31) - 1) << 32) << 32


def test_the_gate_reweights_several_subnets_and_leaves_one_alone() -> None:
    one = {2: pool.ONE}
    assert pool.gate(one, pool.gate_bar(one)) == one
    shares = pool.emission_shares({2: 3 << 32, 3: 1 << 32})  # 3/4 and 1/4
    theta = pool.gate_bar(shares)  # fewer than 32 subnets: the smallest positive share
    assert theta == shares[3]
    gated = pool.gate(shares, theta)
    # 1/4 sits at the bar: gate 1/2; 3/4 has (1/3)^3 = 1/27: gate 27/28
    expect = {2: 0.75 * 27 / 28, 3: 0.25 * 0.5}
    total = sum(expect.values())
    for n in shares:
        assert abs(gated[n] / pool.ONE - expect[n] / total) < 1e-6
    assert sum(gated.values()) <= pool.ONE
