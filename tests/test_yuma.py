"""Yuma (lite/yuma.py) on small, hand-checked matrices, plus the real chain's numbers.

The port follows subtensor 24e1fc7b run_epoch.rs/math.rs (DECISIONS.md D12). Expected values
below are worked out by hand from that code. Where Real numbers are quoted, they come from the
CI parity runs against the official localnet.
"""

from __future__ import annotations

from localnet_lite.lite import fixed as fx
from localnet_lite.lite import yuma

U16 = 65535
KAPPA = 32767  # localnet default (0.5)


def run(**kw) -> yuma.EpochOutput:
    base = dict(
        current_block=500,
        activity_cutoff=138,
        stake_threshold=0,
        owner_uid=0,
        max_allowed_validators=64,
        bonds={},
        kappa=KAPPA,
        bonds_penalty=U16,
        bonds_moving_average=900_000,
        bond_cutoff_block=491,
        mining_budget=1000,
        dividend_budget=1000,
    )
    base.update(kw)
    n = base["n"]
    base.setdefault("last_update", [490] * n)
    base.setdefault("block_at_registration", [10] * n)
    base.setdefault("validator_permit", [True] + [False] * (n - 1))
    return yuma.epoch(yuma.EpochInput(**base))


def test_fixed_point_basics() -> None:
    assert fx.proportion_to_u16(fx.ONE32) == U16
    assert fx.proportion_to_u16(fx.ONE32 // 2) == 32767  # truncated, as the runtime does
    assert fx.div(fx.from_int(1), 0) == 0  # safe_div
    assert fx.sub(1, 5) == 0  # saturating
    assert yuma.apportion_units([1, 1, 1], 10) == [3, 3, 4]  # remainder to later uids
    assert yuma.apportion_units([0, 0], 10) == [0, 0]
    assert yuma.is_topk_nonzero([5, 0, 3, 9], 2) == [True, False, False, True]


def test_one_validator_one_miner() -> None:
    """Owner uid0 (all stake) weights uid1 only: uid1 gets all incentive, the owner all
    dividends; each takes half of the 2000-rao epoch budget."""
    o = run(n=2, stake_rao=[5_000_000_000, 0], weights={0: [(1, U16)]})
    assert o.incentive == [0, U16] and o.consensus == [0, U16]
    assert o.dividends == [U16, 0] and o.validator_trust == [U16, 0]
    assert o.combined_emission == [1000, 1000]
    assert o.server_emission == [0, 1000] and o.validator_emission == [1000, 0]
    assert o.bonds == {0: [(1, 6553)]}  # Yuma3: 0.1 x weight 1, stored as is


def test_zero_weights_pay_validators_by_stake() -> None:
    """No weights: emission_sum is 0, so validators get the whole budget by active stake."""
    o = run(n=2, stake_rao=[5_000_000_000, 0], weights={})
    assert o.incentive == [0, 0] and o.dividends == [0, 0]
    assert o.validator_emission == [2000, 0] and o.combined_emission == [2000, 0]
    assert o.server_emission == [0, 0]


def test_zero_weights_and_no_stake_pay_nobody() -> None:
    o = run(n=2, stake_rao=[0, 0], weights={})
    assert o.validator_emission == [0, 0] and o.combined_emission == [0, 0]


def test_self_weight_is_masked_except_for_the_owner() -> None:
    """uid1 (permit, 25% stake) weights only itself: the diagonal is masked, so it gets
    no incentive, dividends or trust. The owner (75%) weights uid2.
    Consensus for uid2: stake [0.75, 0.25], scores [1, 0], minority 1 - kappa ~ 0.500008:
    pivot 0 -> upper [owner] with hi_stake 0.75; 1 - 0.75 <= minority -> median = 1."""
    o = run(
        n=3,
        stake_rao=[3_000_000_000, 1_000_000_000, 0],
        validator_permit=[True, True, False],
        weights={0: [(2, U16)], 1: [(1, U16)]},
    )
    assert o.incentive == [0, 0, U16] and o.consensus == [0, 0, U16]
    assert o.dividends == [U16, 0, 0] and o.validator_trust == [U16, 0, 0]
    o2 = run(n=2, stake_rao=[1, 0], weights={0: [(0, U16)]})  # the owner may self-weight
    assert o2.incentive == [U16, 0]


def test_validator_without_permit_is_ignored_but_earns_a_permit_by_stake() -> None:
    """uid1 has stake but no permit yet: its row is masked (uid3 gets nothing) and its
    stake leaves active stake. Permits are recomputed from stake at the epoch's end."""
    o = run(
        n=4,
        stake_rao=[3_000_000_000, 1_000_000_000, 0, 0],
        validator_permit=[True, False, False, False],
        weights={0: [(2, U16)], 1: [(3, U16)]},
    )
    assert o.incentive == [0, 0, U16, 0] and o.dividends == [U16, 0, 0, 0]
    assert o.new_validator_permit == [True, True, False, False]


def test_consensus_clips_a_minority_validator() -> None:
    """Owner (60%) weights uid2, v1 (40%) weights uid3. Column 3's stake-weighted median is
    0 (only 40% vote for it), so v1's weight is clipped away: uid3 earns nothing and v1 has
    no trust. Column 2's median is 1."""
    o = run(
        n=4,
        stake_rao=[6_000_000_000, 4_000_000_000, 0, 0],
        validator_permit=[True, True, False, False],
        weights={0: [(2, U16)], 1: [(3, U16)]},
    )
    assert o.consensus == [0, 0, U16, 0]
    assert o.incentive == [0, 0, U16, 0]
    assert o.validator_trust[0] == U16 and o.validator_trust[1] == 0
    assert o.dividends == [U16, 0, 0, 0]


def test_majority_agreement_splits_dividends_by_stake_and_bonds() -> None:
    """Both validators weight uid2: consensus 1, no clipping, dividends by stake (60/40)."""
    o = run(
        n=3,
        stake_rao=[6_000_000_000, 4_000_000_000, 0],
        validator_permit=[True, True, False],
        weights={0: [(2, U16)], 1: [(2, U16)]},
    )
    assert o.incentive == [0, 0, U16]
    assert (
        abs(o.dividends[0] - round(0.6 * U16)) <= 1 and abs(o.dividends[1] - round(0.4 * U16)) <= 1
    )
    # 0.6 and 0.4 aren't exact in I32F32 and each payout is floored, as in the runtime:
    # 1000 rao of budget pays 599 + 399 (the remaining 2 rao are never minted)
    assert o.validator_emission[:2] == [599, 399]


def test_yuma3_bonds_ema_across_epochs_match_the_real_chain() -> None:
    """Yuma3 (on for localnet subnets): bonds are the EMA of the bond weights, stored as
    proportions. Epoch 1: 0.1 x 1 -> 6553. Epoch 2: 0.1 + 0.9 x 6553/65535 -> 12451, the
    value the official localnet stored in the basic scenario (parity CI)."""
    first = run(n=2, stake_rao=[1_000_000_000, 0], weights={0: [(1, U16)]})
    assert first.bonds == {0: [(1, 6553)]}
    second = run(n=2, stake_rao=[1_000_000_000, 0], weights={0: [(1, U16)]}, bonds=first.bonds)
    assert second.bonds == {0: [(1, 12451)]} and second.dividends == [U16, 0]


def test_yuma3_bonds_follow_each_weight() -> None:
    """many_miners on Real stored m1..m4 = 4980, 3735, 2489, 1244 after two epochs."""
    w = {0: [(1, 65535), (2, 49151), (3, 32768), (4, 16384)]}
    kw = dict(n=5, stake_rao=[1_000_000_000, 0, 0, 0, 0], weights=w)
    first = run(**kw)
    second = run(**kw, bonds=first.bonds)
    assert second.bonds == {0: [(1, 4980), (2, 3735), (3, 2489), (4, 1244)]}


def test_classic_bonds_when_yuma3_is_off() -> None:
    """Classic Yuma: column-normalized EMA, stored column max-upscaled (65535)."""
    first = run(n=2, stake_rao=[1_000_000_000, 0], weights={0: [(1, U16)]}, yuma3=False)
    assert first.bonds == {0: [(1, U16)]}
    second = run(
        n=2, stake_rao=[1_000_000_000, 0], weights={0: [(1, U16)]}, bonds=first.bonds, yuma3=False
    )
    assert second.bonds == {0: [(1, U16)]} and second.dividends == [U16, 0]


def test_bonds_to_a_neuron_registered_since_the_last_epoch_are_dropped() -> None:
    o = run(
        n=2,
        stake_rao=[1_000_000_000, 0],
        weights={0: [(1, U16)]},
        bonds={0: [(1, 30000)]},
        block_at_registration=[10, 495],  # registered after the bond cutoff (491)
        last_update=[498, 495],
    )
    assert o.bonds == {0: [(1, 6553)]}  # the old bond is dropped: 0.1 x 1, not 0.1 + 0.9 x old


def test_inactive_validator_loses_its_vote() -> None:
    o = run(
        n=2,
        stake_rao=[1_000_000_000, 0],
        weights={0: [(1, U16)]},
        last_update=[300, 300],  # 300 + 138 < 500
    )
    assert o.active == [False, False]
    assert o.incentive == [0, 0]  # inactive stake is masked, so no ranks
    assert o.combined_emission == [2000, 0]  # validators by (unmasked) stake


def test_reproduces_the_real_chain_many_miners_epoch() -> None:
    """Real, many_miners (parity CI, spec 497): weights stored as 65535/49151/32768/16384; per epoch
    4,100,022,880 rao to each slot. Real emissions: owner 4,100,022,880, m1 1,640,004,145,
    m2 1,229,996,853, m3 820,014,584, m4 410,007,292; incentives 0.4/0.3/0.2/0.1."""
    o = run(
        n=5,
        current_block=400,
        last_update=[380, 300, 300, 300, 300],
        block_at_registration=[200, 210, 220, 255, 290],
        stake_rao=[50_000_000_000, 1_600_000_000, 1_200_000_000, 800_000_000, 400_000_000],
        validator_permit=[True] * 5,
        weights={0: [(1, 65535), (2, 49151), (3, 32768), (4, 16384)]},
        bond_cutoff_block=391,
        mining_budget=4_100_022_880,
        dividend_budget=4_100_022_880,
    )
    assert o.combined_emission == [
        4_100_022_880,
        1_640_004_145,
        1_229_996_853,
        820_014_584,
        410_007_292,
    ]
    assert [round(x / U16, 4) for x in o.incentive] == [0.0, 0.4, 0.3, 0.2, 0.1]
    assert o.dividends[0] == U16
