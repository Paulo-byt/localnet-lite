"""The per-block emission split: v602's largest-remainder apportionment (subtensor #3490)."""

from localnet_lite.lite import state
from localnet_lite.lite.state import EMISSION_SPLIT, apportion_largest_remainder


def test_one_block_pays_every_rao():
    split = apportion_largest_remainder(EMISSION_SPLIT, state.DEFAULT_BLOCK_EMISSION)
    assert split == [0, 0, 179_995_422, 410_002_289, 410_002_289, 0]
    assert sum(split) == state.DEFAULT_BLOCK_EMISSION


def test_a_tempo_of_ten_matches_real_on_v602():
    # Parity run 51950221317 (localnet v602, tempo 10): Real paid the miner and the owner's
    # validator slot 4,100,022,890 rao an epoch; the U96F32 split Lite used before paid 10 less.
    _, _, _, validator, miner, _ = apportion_largest_remainder(EMISSION_SPLIT, 10**9)
    assert 10 * miner == 10 * validator == 4_100_022_890


def test_ties_go_to_the_larger_share_then_the_lower_index():
    assert apportion_largest_remainder([1, 3, 2], 3) == [0, 2, 1]
    assert apportion_largest_remainder([1, 1, 1], 2) == [1, 1, 0]
    assert apportion_largest_remainder([1, 2], 2) == [1, 1]


def test_zero_shares_and_zero_budget_get_nothing():
    assert apportion_largest_remainder([0, 5, 0], 7) == [0, 7, 0]
    assert apportion_largest_remainder([0, 0], 7) == [0, 0]
    assert apportion_largest_remainder([1, 2], 0) == [0, 0]


def test_the_split_always_sums_to_the_budget():
    for budget in (1, 2, 3, 999, 10**9, 2**64 - 1):
        assert sum(apportion_largest_remainder(EMISSION_SPLIT, budget)) == budget
