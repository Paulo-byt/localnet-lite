"""The epoch branches mainnet uses and Lite's own subnets don't (D24), hand-checked:
Null consensus, the commit-reveal column mask, liquid alpha, the exact stake vector, and
the budget recovery the mainnet replay relies on."""

from __future__ import annotations

import math

from localnet_lite import replay
from localnet_lite.lite import fixed as fx
from localnet_lite.lite import yuma

ONE = 1 << 32


def base(**kw) -> yuma.EpochInput:
    n = kw.pop("n", 3)
    args = dict(
        n=n,
        current_block=100,
        activity_cutoff=1000,
        last_update=[90] * n,
        block_at_registration=[0] * n,
        stake_rao=[0] * n,
        stake_threshold=0,
        owner_uid=None,
        validator_permit=[True] * n,
        max_allowed_validators=64,
        weights={},
        bonds={},
        kappa=32767,
        bonds_penalty=65535,
        bonds_moving_average=900_000,
        bond_cutoff_block=0,
        mining_budget=0,
        dividend_budget=0,
    )
    args.update(kw)
    return yuma.EpochInput(**args)


def test_null_consensus_by_hand() -> None:
    """run_epoch.rs is_null: the highest-stake uid alone sets incentive (its raw u16 weights),
    dividends follow raw stake, both paid out by apportion_units; no consensus, no bonds."""
    inp = base(
        null=True,
        stake_bits=[100 << 64, 300 << 64, 0],
        weights={1: [(0, 65535), (2, 32767)], 0: [(2, 65535)]},  # uid 0's row is ignored
        mining_budget=1000,
        dividend_budget=400,
    )
    out = yuma.epoch(inp)
    assert out.new_validator_permit == [False, True, False]  # the winner, alone
    # 65535 : 0 : 32767 of 65535 -> 43690.22 and 21844.78, truncated
    assert out.incentive == [43690, 0, 21844]
    assert out.dividends == [16383, 49151, 0]  # 1/4 and 3/4 of 65535, truncated
    assert out.consensus == [0, 0, 0] and out.validator_trust == [0, 0, 0]
    # miners: 1000 x 65535/98302 = 666.67 -> 666 to uid 0, the remainder 334 to uid 2
    assert out.server_emission == [666, 0, 334]
    assert out.validator_emission == [100, 300, 0]
    assert out.combined_emission == [766, 300, 334]
    assert out.bonds == {}


def test_null_with_no_weights_pays_every_uid() -> None:
    out = yuma.epoch(base(null=True, stake_bits=[0, 5 << 64, 0], mining_budget=3))
    assert out.server_emission == [1, 1, 1]  # the empty-weight fallback: every uid


def test_commit_reveal_masks_weights_committed_before_a_registration() -> None:
    """uid 0 committed at block 7: its weight on uid 2 (registered at 8) is masked; its
    weight on uid 1 (registered at 5) stands. Without the mask they'd split incentive."""
    kw = dict(
        stake_bits=[1 << 64, 0, 0],
        validator_permit=[True, False, False],
        weights={0: [(1, 65535), (2, 65535)]},
        block_at_registration=[0, 5, 8],
        last_update=[10, 0, 0],
        current_block=12,
    )
    without = yuma.epoch(base(**kw))
    assert without.incentive[1] == without.incentive[2] > 0
    trace = yuma.EpochTrace()
    masked = yuma.epoch(base(commit_blocks=[7, None, None], **kw), trace)
    assert masked.incentive[1] == 65535 and masked.incentive[2] == 0
    assert trace.dropped[(0, 2)] == "commit"
    # a commit at block 9 (after uid 2 registered) masks nothing
    assert yuma.epoch(base(commit_blocks=[9, None, None], **kw)).incentive == without.incentive


def test_liquid_alpha_sigmoid_midpoint_and_bounds() -> None:
    low, high = fx.div(fx.from_int(45875), fx.from_int(65535)), ONE  # 0.7 .. 1.0
    steep = 1000 << 32
    # weight - consensus = 0.5 exactly: sigmoid(0) = 1/2, so alpha is halfway
    mid = yuma.alpha_sigmoid(0, ONE // 2, 0, low, high, steep)
    assert abs(mid - (low + (high - low) // 2)) <= 2
    # rate = steepness / -100 x (diff - 0.5) = -10 x (diff - 0.5): diff 0 gives
    # 1 / (1 + e^5), diff 1 gives 1 / (1 + e^-5); alpha = low + sigmoid x (high - low)
    for diff, sig in ((0, 1 / (1 + math.exp(5))), (ONE, 1 / (1 + math.exp(-5)))):
        got = yuma.alpha_sigmoid(0, diff, 0, low, high, steep) / ONE
        assert abs(got - (low / ONE + sig * (high - low) / ONE)) < 1e-6
    # a weight below its bond sells instead: diff = bond - weight
    assert yuma.alpha_sigmoid(0, 0, ONE, low, high, steep) == yuma.alpha_sigmoid(
        0, ONE, 0, low, high, steep
    )


def test_liquid_alpha_ema_drops_bonds_without_a_weight() -> None:
    """math.rs mat_ema_alpha_sparse keeps only the entries of the new weights."""
    half = ONE // 2
    out = yuma.mat_ema_alpha([[(1, ONE)]], [[(1, half), (2, half)]], [[half, half, half]])
    assert out == [[(1, half + half // 2)]]  # 0.5 x 0.5 + 0.5 x 1; the bond to uid 2 is gone


def test_exact_stake_vector_overrides_whole_rao() -> None:
    """Mainnet stake is alpha + TAO x TaoWeight in I64F64: fractions of a rao count."""
    half = 1 << 63
    a = yuma.epoch(base(stake_bits=[(1 << 64) + half, 1 << 64, 0], validator_permit=[True] * 3))
    # 1.5 : 1 is 0.6 : 0.4; I64F64 division truncates 0.6 to just below it, so 0.6 x 65535
    # (39321.0 exactly in decimals) truncates to 39320, as on the chain
    assert a.stake_weight == [39320, 26213, 0]


def test_solve_budget() -> None:
    assert replay.solve_budget([ONE // 2, ONE // 2], [50, 50], set()) == 100
    assert replay.solve_budget([ONE // 2, ONE // 2], [50, 51], set()) is None
    assert replay.solve_budget([ONE // 2, ONE // 2], [50, 51], {1}) == 100  # uid 1 skipped
    assert replay.solve_budget([0, 0], [0, 0], set()) == 0


def test_variant_names() -> None:
    p = {"consensus": "Yuma", "yuma3": False, "liquid_alpha": False}
    assert replay.variant({"params": p}) == "Yuma (classic bonds)"
    assert replay.variant({"params": p | {"yuma3": True}}) == "Yuma3"
    assert replay.variant({"params": p | {"yuma3": True, "liquid_alpha": True}}) == (
        "Yuma3 + liquid alpha"
    )
    assert replay.variant({"params": p | {"consensus": "Null"}}) == "Null"
