"""Registration prices (readiness B3): the runtime's burn decay and bump, and the network lock
cost, ported to the rao (lite/prices.py; subtensor 24e1fc7b registration.rs, root.rs)."""

from __future__ import annotations

from fractions import Fraction

from localnet_lite.lite import prices
from localnet_lite.lite.defaults import UNCAPTURED_SUBNET_PARAMS, load_defaults
from localnet_lite.lite.state import Chain

from .test_lite_state import HOT_B, HOT_C, HOT_D, B, C, D, new_subnet, register

TAO = 10**9


def test_the_decay_factor_halves_the_burn_over_the_half_life() -> None:
    f = prices.decay_factor_q32(360)
    half = prices.ONE_Q32 >> 1
    assert prices.pow_q32(f, 360) <= half < prices.pow_q32(f + 1, 360)  # the largest such f
    assert prices.decay_factor_q32(0) == prices.ONE_Q32
    assert abs(f / prices.ONE_Q32 - 0.5 ** (1 / 360)) < 1e-9


def test_burn_decays_each_block_within_its_bounds() -> None:
    f = prices.decay_factor_q32(360)
    assert prices.decayed_burn(TAO, 500_000, 100 * TAO, 360, 5) == (TAO * f) >> 32
    assert prices.decayed_burn(TAO, 500_000, 100 * TAO, 360, 1) == TAO  # not at block 1
    assert prices.decayed_burn(TAO, 500_000, 100 * TAO, 0, 5) == TAO  # zero half-life
    assert prices.decayed_burn(500_000, 500_000, 100 * TAO, 360, 5) == 500_000  # floor


def test_burn_is_bumped_by_1_26_per_registration() -> None:
    mult = UNCAPTURED_SUBNET_PARAMS["BurnIncreaseMult"]
    assert mult == int(Fraction(1.26) * (1 << 64))  # U64F64::from_num(1.26)
    assert prices.bumped_burn(TAO, 500_000, 100 * TAO, mult) == 1_260_000_000
    assert prices.bumped_burn(90 * TAO, 0, 100 * TAO, mult) == 100 * TAO  # capped
    assert prices.bumped_burn(TAO, 0, 100 * TAO, 0) == TAO  # a mult below 1 counts as 1


def test_lock_cost_doubles_then_decays() -> None:
    lc = prices.network_lock_cost
    assert lc(1000 * TAO, 1000 * TAO, 0, 50, 100_800) == 1000 * TAO  # first: no last block
    per_block = 1000 * TAO // 100_800
    assert lc(1000 * TAO, 1000 * TAO, 40, 50, 100_800) == 2000 * TAO - per_block * 10
    assert lc(1000 * TAO, 1000 * TAO, 40, 10**9, 100_800) == 1000 * TAO  # floored at the min


def test_the_chain_charges_and_records_the_lock_cost() -> None:
    ch = Chain(load_defaults())
    first = ch.network_lock_cost()
    before = ch.free[C]
    n1 = new_subnet(ch)
    assert ch.subnets[n1].locked == first  # the first registration: the minimum lock
    assert before - ch.free[C] >= first  # plus the transaction fee
    for _ in range(10):
        ch.produce_block()
    second = ch.network_lock_cost()
    assert second == 2 * first - (first // 100_800) * 10
    assert (
        ch.op_runtime_call("SubnetRegistrationRuntimeApi", "get_network_registration_cost")
        == second
    )
    n2 = new_subnet(ch, owner=D, hot=HOT_D)
    at = ch.subnets[n2].registered_at  # its own block (Lite gives each transaction one)
    want = prices.network_lock_cost(first, first, ch.subnets[n1].registered_at, at, 100_800)
    assert (
        ch.subnets[n2].locked
        == want
        == 2 * first - (first // 100_800) * (at - ch.subnets[n1].registered_at)
    )
    assert ch.subnets[n2].tao_in == want  # the pool starts with the lock, as on the chain


def test_registration_bumps_and_blocks_decay_the_burn() -> None:
    ch = Chain(load_defaults())
    n = new_subnet(ch, hot=HOT_C)
    sn = ch.subnets[n]
    burn = int(sn.params["Burn"])
    assert register(ch, n, B, HOT_B)["success"]
    # the registration's own block decayed it first, then the registration bumped it
    decayed = prices.decayed_burn(burn, int(sn.params["MinBurn"]), int(sn.params["MaxBurn"]),
                                  360, ch.head)  # fmt: skip
    assert int(sn.params["Burn"]) == prices.bumped_burn(
        decayed, int(sn.params["MinBurn"]), int(sn.params["MaxBurn"]),
        UNCAPTURED_SUBNET_PARAMS["BurnIncreaseMult"],
    )  # fmt: skip
    bumped = int(sn.params["Burn"])
    ch.produce_block()
    assert int(sn.params["Burn"]) < bumped
