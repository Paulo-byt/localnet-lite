"""Lite chain rules (lite/state.py): no SDK, no network; runs on every OS.

Each transaction is tested on its success path and on every error in the pallet's order.
"""

from __future__ import annotations

import pytest

from localnet_lite.lite import pool, prices
from localnet_lite.lite.defaults import LITE_OVERRIDES, RAO, load_defaults
from localnet_lite.lite.state import (
    DEV_COLDKEYS,
    SUDO,
    U16_MAX,
    Chain,
    LiteError,
    Unsupported,
    is_valid_ip_address,
    max_limited,
    max_upscale,
)

A, B, C, D = (DEV_COLDKEYS[n] for n in ("alice", "bob", "charlie", "dave"))
HOT_C, HOT_B, HOT_D = "hot-charlie", "hot-bob", "hot-dave"
LOOP2 = 0x7F000002  # 127.0.0.2


@pytest.fixture
def chain() -> Chain:
    return Chain(load_defaults())


def submit(ch: Chain, module: str, fn: str, signer: str, **params) -> dict:
    return ch.op_submit(module, fn, params, signer)


def new_subnet(ch: Chain, owner=C, hot=HOT_C) -> int:
    r = submit(ch, "SubtensorModule", "register_network", owner, hotkey=hot)
    assert r["success"], r
    return next(e["attributes"][0] for e in r["events"] if e["event_id"] == "NetworkAdded")


def register(ch: Chain, netuid: int, cold=B, hot=HOT_B) -> dict:
    return submit(ch, "SubtensorModule", "burned_register", cold, netuid=netuid, hotkey=hot)


def serve(ch: Chain, netuid: int, hot=HOT_B, ip=LOOP2, port=8091, ip_type=4) -> dict:
    return submit(
        ch,
        "SubtensorModule",
        "serve_axon",
        hot,
        netuid=netuid,
        version=1,
        ip=ip,
        port=port,
        ip_type=ip_type,
        protocol=4,
    )


def weights(ch: Chain, netuid: int, hot, dests, ws, mecid=0, version_key=0) -> dict:
    return submit(
        ch,
        "SubtensorModule",
        "set_mechanism_weights",
        hot,
        netuid=netuid,
        mecid=mecid,
        dests=dests,
        weights=ws,
        version_key=version_key,
    )


def err(r: dict) -> str | None:
    return None if r["success"] else r["error_name"]


# --- genesis and defaults -------------------------------------------------------------


def test_genesis_matches_capture(chain) -> None:
    d = load_defaults()
    assert sorted(chain.subnets) == list(d.netuids_at_genesis) == [0, 1]
    assert chain.free[A] == d.alice_free_rao == 1_000_000 * RAO  # localnet's Alice
    for name, addr in DEV_COLDKEYS.items():
        if name != "alice":
            assert chain.free[addr] == LITE_OVERRIDES["dev_account_free_rao"][0]
    assert d.block_time == 0.25 and d.spec_version == 602


def test_overrides_applied(chain) -> None:
    assert load_defaults().subnet["CommitRevealWeightsEnabled"] is False
    assert chain.globals["AdminFreezeWindow"] == 0
    assert "TotalNetworks" not in chain.globals  # state, not a default


# --- clock, hashes, instant finality --------------------------------------------------


def test_each_extrinsic_gets_its_own_finalized_block(chain) -> None:
    h0 = chain.head
    r = new_subnet(chain)
    assert chain.head == h0 + 1 and r == 2
    info = chain.op_info()
    assert info["finalized"] == info["head"]
    assert chain.block_hash(chain.head + 1) is None  # future blocks don't exist yet
    assert chain.block_hash(0) == chain.genesis and chain.block_hash(1) != chain.genesis


def test_nonce_and_extrinsic_lookup(chain) -> None:
    r = submit(chain, "SubtensorModule", "register_network", C, hotkey=HOT_C)
    assert chain.op_nonce(C) == 1
    assert r["extrinsic_id"] == f"{r['block']}-2"
    assert chain.op_find_extrinsic(r["extrinsic_hash"], r["block_hash"]) == r
    assert chain.op_find_extrinsic(r["extrinsic_hash"], "0xother") is None


# --- register_network -------------------------------------------------------------------


def test_register_network_owner_is_uid0_and_lock_charged(chain) -> None:
    before = chain.free[C]
    netuid = new_subnet(chain)
    sn = chain.subnets[netuid]
    assert sn.neurons[0].hotkey == HOT_C and sn.owner_uid == 0
    lock = load_defaults().network_lock_cost_rao
    fee = load_defaults().fees["SubtensorModule.register_network"]
    assert before - chain.free[C] == lock + fee
    assert chain.read("SubtensorModule", "SubnetLocked", [netuid]) == lock


def test_register_network_errors(chain) -> None:
    chain.free[D] = 10
    assert (
        err(submit(chain, "SubtensorModule", "register_network", D, hotkey=HOT_D))
        == "CannotAffordLockCost"
    )
    new_subnet(chain)  # HOT_C now belongs to C
    chain.free[D] = 10_000 * RAO
    r = submit(chain, "SubtensorModule", "register_network", D, hotkey=HOT_C)
    assert err(r) == "NonAssociatedColdKey"
    r = submit(chain, "SubtensorModule", "register_network", D, hotkey=HOT_D, mechid=2)
    assert err(r) == "MechanismDoesNotExist"


# --- burned_register (registration.rs check_registration_inner order) ----------------------


def test_burned_register_appends_and_burns(chain) -> None:
    n = new_subnet(chain)
    p = chain.subnets[n].params
    before, burn_before = chain.free[B], int(p["Burn"])
    r = register(chain, n)
    assert r["success"] and chain.subnets[n].uid_of(HOT_B) == 1
    # charged the burn as decayed at the registration's own block, then bumped (B3)
    charged = prices.decayed_burn(burn_before, p["MinBurn"], p["MaxBurn"], 360, r["block"])
    assert before - chain.free[B] == charged
    assert p["Burn"] == prices.bumped_burn(
        charged, p["MinBurn"], p["MaxBurn"], p["BurnIncreaseMult"]
    )
    # the chain sets LastUpdate at registration (captured: rate limit counts from here)
    assert chain.read("SubtensorModule", "LastUpdate", [n])[1] == chain.head


def test_burned_register_error_order(chain) -> None:
    n = new_subnet(chain)
    assert err(register(chain, 0)) == "RegistrationNotPermittedOnRootSubnet"
    assert err(register(chain, 99)) == "SubnetNotExists"
    chain.subnets[n].params["NetworkRegistrationAllowed"] = False
    assert err(register(chain, n)) == "SubNetRegistrationDisabled"
    chain.subnets[n].params["NetworkRegistrationAllowed"] = True
    assert register(chain, n)["success"]
    assert err(register(chain, n)) == "HotKeyAlreadyRegisteredInSubNet"
    chain.free[D] = chain.subnets[n].params["Burn"] // 2  # keep-alive: free - ED must cover it
    assert err(register(chain, n, cold=D, hot=HOT_D)) == "NotEnoughBalanceToStake"
    chain.free[D] = 100 * RAO
    assert err(register(chain, n, cold=D, hot=HOT_B + "x")) is None
    assert err(register(chain, 1, cold=D, hot=HOT_B)) == "NonAssociatedColdKey"


def test_full_subnet_prunes_lowest_emission_non_immune(chain) -> None:
    n = new_subnet(chain)
    sn = chain.subnets[n]
    sn.params["MaxAllowedUids"] = 2
    assert register(chain, n)["success"]
    assert err(register(chain, n, cold=D, hot=HOT_D)) == "NoNeuronIdAvailable"  # all immune
    sn.params["ImmunityPeriod"] = 0
    assert register(chain, n, cold=D, hot=HOT_D)["success"]
    assert sn.uid_of(HOT_D) == 1 and sn.uid_of(HOT_B) is None  # owner (uid 0) never pruned


# --- serve_axon (serving.rs validate_serve_axon order) ------------------------------------


def test_serve_axon_and_rate_limit(chain) -> None:
    n = new_subnet(chain)
    register(chain, n)
    assert serve(chain, n)["success"]
    axon = chain.read("SubtensorModule", "Axons", [n, HOT_B])
    assert axon["ip"] == LOOP2 and axon["port"] == 8091 and axon["block"] == chain.head
    assert err(serve(chain, n)) == "ServingRateLimitExceeded"
    chain.op_advance(chain.subnets[n].params["ServingRateLimit"])
    assert serve(chain, n, port=9000)["success"]


def test_serve_axon_error_order(chain) -> None:
    n = new_subnet(chain)
    assert err(serve(chain, 99)) == "SubnetNotExists"
    assert err(serve(chain, n)) == "HotKeyNotRegisteredInNetwork"
    register(chain, n)
    assert err(serve(chain, n, ip_type=5)) == "InvalidIpType"
    assert err(serve(chain, n, ip=0x7F000001)) == "InvalidIpAddress"  # exactly 127.0.0.1
    assert err(serve(chain, n, port=0)) == "InvalidPort"


@pytest.mark.parametrize(
    ("ip_type", "addr", "allow_zero", "ok"),
    [
        (4, 0x7F000001, True, False),
        (4, 0x7F000002, True, True),
        (4, 0, True, True),
        (4, 0, False, False),
        (4, 0xFFFFFFFF, True, False),
        (6, 1, True, False),
        (6, (1 << 128) - 1, True, False),
        (6, 2, True, True),
    ],
)
def test_is_valid_ip_address(ip_type, addr, allow_zero, ok) -> None:
    assert is_valid_ip_address(ip_type, addr, allow_zero) is ok


# --- set_mechanism_weights (weights.rs internal_set_weights order) -------------------------


def _subnet_with_miner(chain) -> int:
    n = new_subnet(chain)
    register(chain, n)
    return n


def test_owner_sets_weights_after_rate_limit(chain) -> None:
    n = _subnet_with_miner(chain)
    assert err(weights(chain, n, HOT_C, [1], [1])) == "SettingWeightsTooFast"
    chain.op_advance(chain.subnets[n].params["WeightsSetRateLimit"])
    r = weights(chain, n, HOT_C, [0, 1], [1, 3])
    assert r["success"]
    assert chain.read("SubtensorModule", "Weights", [n, 0]) == [[0, 21845], [1, U16_MAX]]


def test_set_weights_error_order(chain) -> None:
    n = _subnet_with_miner(chain)
    chain.op_advance(200)
    assert err(weights(chain, 0, HOT_C, [0], [1])) == "CanNotSetRootNetworkWeights"
    assert err(weights(chain, n, HOT_C, [0, 1], [1])) == "WeightVecNotEqualSize"
    assert err(weights(chain, n, HOT_C, [0], [1], mecid=1)) == "MechanismDoesNotExist"
    assert err(weights(chain, n, HOT_C, [0, 1, 2], [1, 1, 1])) == "UidsLengthExceedUidsInSubNet"
    assert err(weights(chain, n, HOT_D, [0], [1])) == "HotKeyNotRegisteredInSubNet"
    chain.subnets[n].params["WeightsVersionKey"] = 5
    assert err(weights(chain, n, HOT_C, [1], [1], version_key=4)) == "IncorrectWeightVersionKey"
    chain.subnets[n].params["WeightsVersionKey"] = 0
    # a non-owner without a permit (captured: NeuronNoValidatorPermit on localnet)
    assert err(weights(chain, n, HOT_B, [0], [1])) == "NeuronNoValidatorPermit"
    assert weights(chain, n, HOT_B, [1], [1])["success"]  # self-weight passes
    assert err(weights(chain, n, HOT_C, [1, 1], [1, 1])) == "DuplicateUids"
    assert err(weights(chain, n, HOT_C, [7], [1])) == "UidVecContainInvalidOne"
    chain.subnets[n].params["MinAllowedWeights"] = 2
    assert err(weights(chain, n, HOT_C, [1], [1])) == "WeightVecLengthIsLow"
    chain.subnets[n].params["MinAllowedWeights"] = 1
    chain.subnets[n].params["MaxWeightsLimit"] = 30000
    assert err(weights(chain, n, HOT_C, [1], [1])) == "MaxWeightExceeded"


def test_weights_need_stake_threshold_for_non_owner(chain) -> None:
    n = _subnet_with_miner(chain)
    chain.op_advance(200)
    chain.globals["StakeThreshold"] = 1
    assert err(weights(chain, n, HOT_B, [0], [1])) == "NotEnoughStakeToSetWeights"
    assert weights(chain, n, HOT_C, [1], [1])["success"]  # the owner is exempt


def test_upscale_and_max_limit_helpers() -> None:
    assert max_upscale([1, 2, 4]) == [16383, 32767, 65535]
    assert max_upscale([0, 0]) == [0, 0]
    assert max_limited([U16_MAX, U16_MAX], 32768)
    assert not max_limited([U16_MAX, 1], 32768)


# --- start_call, commit-reveal toggle, emissions ------------------------------------------


def test_start_call_order_and_effect(chain) -> None:
    n = new_subnet(chain)
    assert err(submit(chain, "SubtensorModule", "start_call", C, netuid=99)) == "SubnetNotExists"
    assert err(submit(chain, "SubtensorModule", "start_call", D, netuid=n)) == "NotSubnetOwner"
    r = submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    assert r["success"]
    assert chain.read("SubtensorModule", "FirstEmissionBlockNumber", [n]) == chain.head + 1
    assert chain.read("SubtensorModule", "SubtokenEnabled", [n]) is True
    r = submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    assert err(r) == "FirstEmissionBlockNumberAlreadySet"


def test_commit_reveal_toggle(chain) -> None:
    n = new_subnet(chain)
    call = ("AdminUtils", "sudo_set_commit_reveal_weights_enabled")
    assert err(submit(chain, *call, D, netuid=n, enabled=False)) == "NotSubnetOwner"
    assert submit(chain, *call, C, netuid=n, enabled=False)["success"]
    assert submit(chain, *call, SUDO, netuid=n, enabled=False)["success"]  # root may too
    assert err(submit(chain, *call, C, netuid=99, enabled=False)) == "SubnetDoesNotExist"
    assert submit(chain, *call, C, netuid=n, enabled=True)["success"]  # supported since A4
    assert chain.subnets[n].params["CommitRevealWeightsEnabled"] is True
    chain.globals["AdminFreezeWindow"] = 10  # the localnet default: blocked except at epochs
    r = submit(chain, *call, C, netuid=n, enabled=False)
    assert err(r) == "AdminActionProhibitedDuringWeightsWindow"


def test_no_emissions_before_start_call(chain) -> None:
    n = _subnet_with_miner(chain)
    chain.op_advance(50)
    assert all(x.emission == 0 and x.alpha_stake == 0 for x in chain.subnets[n].neurons)


def test_yuma_emissions_match_the_real_chain_per_epoch(chain) -> None:
    """Per epoch at tempo 10 the runtime pays 10 x 410,002,289 rao to the validator slot
    and the same to the miner slot: v602 splits each block's 1 alpha by largest remainder
    (DECISIONS.md D12; Real: owner and miner emission 4,100,022,890 in parity run
    51950221317). The owner cut (10 x 179,995,422) goes to the owner hotkey."""
    n = _subnet_with_miner(chain)
    submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    chain.op_advance(chain.subnets[n].params["WeightsSetRateLimit"])
    assert weights(chain, n, HOT_C, [1], [1])["success"]
    chain.op_advance(2 * chain.subnets[n].params["Tempo"] + 1)
    owner, miner = chain.subnets[n].neurons
    assert (
        owner.validator_permit and owner.dividends == U16_MAX and owner.validator_trust == U16_MAX
    )
    assert miner.incentive == U16_MAX and miner.consensus == U16_MAX
    assert owner.emission == miner.emission == 4_100_022_890
    before = (owner.alpha_stake, miner.alpha_stake)
    sn = chain.subnets[n]
    chain.op_advance(sn.last_epoch + int(sn.params["Tempo"]) - chain.head)  # one more epoch
    assert miner.alpha_stake - before[1] == 4_100_022_890
    # v602 (#3490): the nominators get total - take, so no rao is lost (before: 1, H8)
    assert owner.alpha_stake - before[0] == 4_100_022_890 + 10 * 179_995_422


def test_activity_cutoff_is_tempo_relative_and_set_at_epochs(chain) -> None:
    """Found by `lnl parity` on the official localnet: the epoch marks a neuron inactive
    once last_update + factor x tempo / 1000 (138 blocks at tempo 10) < current block;
    the stored ActivityCutoff (5000) is ignored. Setting weights doesn't flip it back
    until the next epoch."""
    n = _subnet_with_miner(chain)
    sn = chain.subnets[n]
    assert Chain.activity_cutoff(sn) == 138 and sn.params["ActivityCutoff"] == 5000
    submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    owner, miner = sn.neurons
    assert owner.active and miner.active  # new neurons start active
    chain.op_advance(owner.last_update + 138 - chain.head)  # the window's last block
    assert owner.active
    chain.op_advance(int(sn.params["Tempo"]) + 1)  # at least one epoch after the window
    assert sn.last_epoch - owner.last_update > 138
    assert not owner.active and not miner.active
    assert chain.metagraph(sn)["active"] == [False, False]
    assert weights(chain, n, HOT_C, [1], [1])["success"]
    assert not owner.active  # unchanged until the next epoch
    chain.op_advance(int(sn.params["Tempo"]))
    assert owner.active and not miner.active


# --- reads, maps, runtime APIs, metagraph -------------------------------------------------


TRACED_READS = [
    "Burn",
    "CollateralLockShare",
    "CommitRevealWeightsEnabled",
    "LastUpdate",
    "MaxWeightsLimit",
    "MechanismCountCurrent",
    "MinAllowedWeights",
    "SubnetEpochConsensus",
    "SubnetworkN",
    "WeightsSetRateLimit",
    "SubnetLocked",
]


@pytest.mark.parametrize("item", TRACED_READS)
def test_traced_reads(chain, item) -> None:
    n = _subnet_with_miner(chain)
    assert chain.op_query("SubtensorModule", item, [n]) is not None


def test_read_values_match_capture(chain) -> None:
    n = new_subnet(chain)
    cap = load_defaults().subnet
    for item in ("Tempo", "ImmunityPeriod", "MaxAllowedUids", "WeightsSetRateLimit"):
        assert chain.read("SubtensorModule", item, [n]) == cap[item]
    assert chain.read("SubtensorModule", "SubnetEpochConsensus", [n]) == "Yuma"  # Q3


def test_maps(chain) -> None:
    n = _subnet_with_miner(chain)
    symbols = dict(chain.op_query_map("SubtensorModule", "TokenSymbol"))
    tau, alpha, beta = (
        "\N{GREEK CAPITAL LETTER TAU}",
        "\N{GREEK SMALL LETTER ALPHA}",
        "\N{GREEK SMALL LETTER BETA}",
    )
    assert symbols[0] == tau and symbols[1] == alpha and symbols[n] == beta
    assert chain.op_query_map("Commitments", "CommitmentOf", [n]) == []
    assert chain.op_query_map("Commitments", "RevealedCommitments", [n]) == []


def test_runtime_calls(chain) -> None:
    lock = chain.op_runtime_call("SubnetRegistrationRuntimeApi", "get_network_registration_cost")
    assert lock == load_defaults().network_lock_cost_rao
    assert chain.op_runtime_call("SubnetInfoRuntimeApi", "get_metagraph", [99]) is None


def test_metagraph_has_exactly_the_runtime_keys(chain) -> None:
    n = _subnet_with_miner(chain)
    serve(chain, n)
    mg = chain.op_runtime_call("SubnetInfoRuntimeApi", "get_metagraph", [n])
    captured = set(load_defaults().metagraph_keys)
    assert captured, "capture has no get_metagraph sample"
    assert list(mg) == list(load_defaults().metagraph_keys)  # same keys, same order
    assert mg["max_difficulty"] == load_defaults().metagraph_sample["max_difficulty"]
    assert mg["hotkeys"] == [HOT_C, HOT_B]
    assert mg["axons"][0]["ip"] == 0  # unserved: an all-zero axon, as on chain
    assert mg["axons"][1]["ip"] == LOOP2


def test_unsupported_is_explicit(chain) -> None:
    with pytest.raises(Unsupported):
        chain.op_query("SubtensorModule", "NoSuchItem", [1])
    with pytest.raises(Unsupported):
        chain.op_runtime_call("NoApi", "x", [])
    r = submit(chain, "SubtensorModule", "swap_stake", C)
    assert err(r) == "LiteUnsupported" and "swap_stake" in r["message"]
    assert isinstance(Unsupported("x"), LiteError)


# --- MEV Shield ---------------------------------------------------------------------------


def test_shielded_registration_applies_the_recorded_inner_call(chain) -> None:
    n = new_subnet(chain)
    inner = {
        "module": "SubtensorModule",
        "function": "burned_register",
        "params": {"netuid": n, "hotkey": HOT_B},
        "signer": B,
    }
    carrier = chain.op_submit_shielded(B, inner, inner_hash="0xinner")
    assert carrier["success"]
    found = chain.op_find_extrinsic("0xinner", carrier["block_hash"])
    assert found["success"] and chain.subnets[n].uid_of(HOT_B) == 1
    assert chain.op_nonce(B) == 2  # carrier + inner, as on chain


def test_mev_key_is_format_valid(chain) -> None:
    from localnet_lite.lite.mlkem import EK_BYTES, is_format_valid

    key = chain.op_mev_key()
    assert len(key) == EK_BYTES and is_format_valid(key)


# --- staking (A3) ------------------------------------------------------------------------

TAO = 1_000_000_000


def stake(ch: Chain, netuid: int, amount_tao: float, cold=D, hot=HOT_D, limit=None) -> dict:
    if limit is None:
        return submit(
            ch,
            "SubtensorModule",
            "add_stake",
            cold,
            hotkey=hot,
            netuid=netuid,
            amount_staked=int(amount_tao * TAO),
        )
    return submit(
        ch,
        "SubtensorModule",
        "add_stake_limit",
        cold,
        hotkey=hot,
        netuid=netuid,
        amount_staked=int(amount_tao * TAO),
        limit_price=limit,
        allow_partial=False,
    )


def test_staking_needs_start_call_and_a_known_hotkey(chain) -> None:
    n = new_subnet(chain)
    register(chain, n, cold=D, hot=HOT_D)
    assert err(stake(chain, n, 1)) == "SubtokenDisabled"
    submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    assert err(stake(chain, n, 0.001)) == "AmountTooLow"  # below 0.002 TAO + fee
    assert err(stake(chain, n, 1, hot="hot-nobody")) == "HotKeyAccountNotExists"
    assert err(stake(chain, n, 10**9)) == "NotEnoughBalanceToStake"


def test_registration_burn_buys_alpha_through_the_pool(chain) -> None:
    """collateral.rs pay_registration_with_result: the burn (less the swap fee) enters the
    pool and buys alpha, which is recycled; it isn't simply destroyed (D21, H5)."""
    n = new_subnet(chain)
    sn = chain.subnets[n]
    assert (sn.tao_in, sn.alpha_in) == (1000 * TAO, 1000 * TAO)  # the lock, as captured
    sn.params["BurnHalfLife"] = 0  # no per-block decay: the burn paid is exactly this
    burn = int(sn.params["Burn"])
    register(chain, n, cold=D, hot=HOT_D)
    net = burn - pool.fee_amount(burn, 33)
    assert sn.tao_in == 1000 * TAO + net
    assert sn.alpha_in == 1000 * TAO - pool.buy_alpha(1000 * TAO, 1000 * TAO, net)
    assert not sn.stakes  # the bought alpha is recycled, not staked


def test_stake_swaps_through_the_pool_with_the_fee(chain) -> None:
    n = new_subnet(chain)
    register(chain, n, cold=D, hot=HOT_D)
    submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    sn = chain.subnets[n]
    tao, alpha = sn.tao_in, sn.alpha_in
    free_before = chain.free[D]
    assert stake(chain, n, 10)["success"]
    net = 10 * TAO - pool.fee_amount(10 * TAO, 33)  # 0.05% fee
    expected_alpha = pool.buy_alpha(alpha, tao, net)
    assert abs(expected_alpha - alpha * net // (tao + net)) <= 1  # constant product, to a rao
    assert sn.stakes[(HOT_D, D)] == expected_alpha
    assert sn.neurons[sn.uid_of(HOT_D)].alpha_stake == expected_alpha
    # the amount plus the transaction fee the official localnet charged for add_stake
    fee = chain.d.fees["SubtensorModule.add_stake"]
    assert fee > 0 and chain.free[D] == free_before - 10 * TAO - fee
    assert (sn.tao_in, sn.alpha_in) == (tao + net, alpha - expected_alpha)


def test_slippage_limit(chain) -> None:
    """The capture's Q1 probe: 100 TAO with the SDK's default 5% limit failed on a new
    subnet with SlippageTooHigh. Constant product on a 1000 TAO pool: +21% for 100 TAO."""
    n = new_subnet(chain)
    register(chain, n, cold=D, hot=HOT_D)
    submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    limit = int(TAO * 1.05)  # current price is 1 TAO per alpha
    assert err(stake(chain, n, 100, limit=limit)) == "SlippageTooHigh"
    assert stake(chain, n, 20, limit=limit)["success"]  # +4%: inside the limit


def test_unstake_returns_tao_and_checks_the_position(chain) -> None:
    n = new_subnet(chain)
    register(chain, n, cold=D, hot=HOT_D)
    submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    stake(chain, n, 10)
    sn = chain.subnets[n]
    held = sn.stakes[(HOT_D, D)]

    def unstake(alpha):
        return submit(
            chain,
            "SubtensorModule",
            "remove_stake",
            D,
            hotkey=HOT_D,
            netuid=n,
            amount_unstaked=alpha,
        )

    assert err(unstake(held + 1)) == "NotEnoughStakeToWithdraw"
    assert err(unstake(0)) == "AmountTooLow"
    free_before = chain.free[D]
    assert unstake(held)["success"]
    assert sn.stakes[(HOT_D, D)] == 0 and chain.free[D] > free_before
    assert (
        chain.op_runtime_call(
            "StakeInfoRuntimeApi", "get_stake_info_for_hotkey_coldkey_netuid", [HOT_D, D, n]
        )
        is None
    )


def commit(ch: Chain, netuid: int, hot=HOT_C, data=b"\x01" * 32, version=None) -> dict:
    version = ch.globals.get("CommitRevealWeightsVersion") if version is None else version
    return submit(
        ch,
        "SubtensorModule",
        "commit_timelocked_weights",
        hot,
        netuid=netuid,
        commit=data,
        reveal_round=1,
        commit_reveal_version=version,
    )


def test_the_pool_refuses_weights_without_a_permit_before_inclusion(chain) -> None:
    """v602 runs the weights guard in the transaction extension's validate: a refused call
    gets no block, fee, nonce or events (captured Q1: BadRequest, fee null, no events)."""
    n = _subnet_with_miner(chain)
    chain.op_advance(200)
    nonce, free, head = chain.nonces.get(HOT_B, 0), chain.free.get(HOT_B, 0), chain.head
    r = weights(chain, n, HOT_B, [0], [1])
    assert chain.head == head  # nothing is included, so no block is produced
    assert r["pool_rejected"] and r["error_name"] == "NeuronNoValidatorPermit"
    assert r["custom_code"] == 255  # BadRequest: no CustomTransactionError of its own
    assert (r["block"], r["block_hash"], r["fee_rao"], r["events"]) == (None, None, None, [])
    assert (chain.nonces.get(HOT_B, 0), chain.free.get(HOT_B, 0)) == (nonce, free)


def test_the_pool_checks_the_permit_before_the_rate_limit(chain) -> None:
    n = _subnet_with_miner(chain)  # the miner just registered: inside its rate limit
    assert err(weights(chain, n, HOT_B, [0], [1])) == "NeuronNoValidatorPermit"
    r = weights(chain, n, HOT_C, [1], [1])  # the owner has the permit; the limit applies
    assert (r["error_name"], r["custom_code"]) == ("SettingWeightsTooFast", 6)


def test_the_pool_names_each_guard_error_by_its_custom_code(chain) -> None:
    n = _subnet_with_miner(chain)
    chain.op_advance(200)
    r = weights(chain, n, HOT_D, [0], [1])
    assert (r["error_name"], r["custom_code"]) == ("HotKeyNotRegisteredInSubNet", 19)
    chain.globals["StakeThreshold"] = 1
    r = weights(chain, n, HOT_B, [1], [1])
    assert (r["error_name"], r["custom_code"]) == ("NotEnoughStakeToSetWeights", 1)
    chain.globals["StakeThreshold"] = 0
    r = weights(chain, n, HOT_C, [0, 1], [1])
    assert (r["error_name"], r["custom_code"]) == ("WeightVecNotEqualSize", 255)


def test_a_null_subnet_needs_a_permit_even_for_the_owner(chain, monkeypatch) -> None:
    n = _subnet_with_miner(chain)
    register(chain, n, cold=D, hot=HOT_D)
    chain.op_advance(200)
    sn = chain.subnets[n]
    sn.params["SubnetEpochConsensus"] = "Null"
    sn.neurons[sn.owner_uid].validator_permit = False
    assert err(weights(chain, n, HOT_C, [1], [1])) == "NeuronNoValidatorPermit"
    sn.neurons[sn.owner_uid].validator_permit = True
    monkeypatch.setattr("localnet_lite.lite.state.NULL_UID_BUDGET", 2)
    r = weights(chain, n, HOT_C, [0, 1, 2], [1, 1, 1])
    assert (r["error_name"], r["custom_code"]) == ("TooManyWeightsForNullMechanism", 255)


def test_the_pool_guards_direct_sets_and_commits_by_commit_reveal(chain) -> None:
    n = _subnet_with_miner(chain)
    chain.op_advance(200)
    sn = chain.subnets[n]
    sn.params["CommitRevealWeightsEnabled"] = False
    assert err(commit(chain, n)) == "CommitRevealDisabled"
    sn.params["CommitRevealWeightsEnabled"] = True
    r = weights(chain, n, HOT_C, [1], [1])
    assert (r["error_name"], r["custom_code"]) == ("CommitRevealEnabled", 255)
    assert err(commit(chain, n, version=99)) == "IncorrectCommitRevealVersion"
    assert err(commit(chain, n, data=b"\x01" * 5001)) == "CommitPayloadTooLarge"
    assert commit(chain, n)["success"]
    r = commit(chain, n)
    assert (r["error_name"], r["custom_code"]) == ("CommittingWeightsTooFast", 6)


def test_a_validator_earns_its_permit_by_staking(chain) -> None:
    """Permits: top MaxAllowedValidators by stake > 0, plus the owner, at each epoch."""
    n = _subnet_with_miner(chain)
    register(chain, n, cold=D, hot=HOT_D)
    submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    sn = chain.subnets[n]
    chain.op_advance(sn.params["WeightsSetRateLimit"])
    assert err(weights(chain, n, HOT_D, [1], [1])) == "NeuronNoValidatorPermit"
    assert stake(chain, n, 20)["success"]
    chain.op_advance(int(sn.params["Tempo"]) + 1)  # an epoch recomputes permits
    assert sn.neurons[sn.uid_of(HOT_D)].validator_permit
    assert weights(chain, n, HOT_D, [1], [1])["success"]
    info = chain.op_runtime_call("StakeInfoRuntimeApi", "get_stake_info_for_coldkey", [D])
    assert info and info[0]["hotkey"] == HOT_D and info[0]["is_registered"]
    price = chain.op_runtime_call("SwapRuntimeApi", "current_alpha_price", [n])
    assert price > TAO  # staking TAO in pushed the alpha price up


def test_two_validators_share_the_whole_validator_budget(chain) -> None:
    """v602 apportions the validator slot across validators by largest remainder (#3490):
    every rao of it is paid, where truncating each share lost up to 1 rao a validator."""
    n = _subnet_with_miner(chain)
    register(chain, n, cold=D, hot=HOT_D)
    submit(chain, "SubtensorModule", "start_call", C, netuid=n)
    sn = chain.subnets[n]
    chain.op_advance(sn.params["WeightsSetRateLimit"])
    assert stake(chain, n, 20)["success"]
    chain.op_advance(int(sn.params["Tempo"]) + 1)
    for hot in (HOT_C, HOT_D):
        assert weights(chain, n, hot, [1], [1])["success"]
    owner, validator = sn.neurons[sn.owner_uid], sn.neurons[sn.uid_of(HOT_D)]
    for _ in range(3):
        chain.op_advance(sn.last_epoch + int(sn.params["Tempo"]) - chain.head)  # to the epoch
        before = owner.alpha_stake + validator.alpha_stake
        chain.op_advance(int(sn.params["Tempo"]))  # one more epoch: 10 blocks of emission
        assert owner.dividends and validator.dividends  # both earn
        paid = owner.alpha_stake + validator.alpha_stake - before
        assert paid == 4_100_022_890 + 10 * 179_995_422  # the whole slot, plus the owner cut


def test_dividend_ties_break_in_account_id_order() -> None:
    """The runtime keeps dividend recipients in a BTreeMap keyed by AccountId: SS58 names
    sort by their public-key bytes, as the SDK decodes them."""
    from localnet_lite.lite.state import _account_order

    class N:
        def __init__(self, hotkey: str) -> None:
            self.hotkey = hotkey

    keys = sorted(DEV_COLDKEYS.values(), key=lambda k: _account_order(N(k)))
    raw = [_account_order(N(k))[1] for k in keys]
    assert raw == sorted(raw) and all(len(r) == 32 for r in raw)
    assert _account_order(N("hot-bob"))[0] == 1  # not SS58: after every account, by name
