"""`lnl why` (Phase 8C, Part A): hand-checked explanations on an in-process Lite chain and on
hand-built epochs: zero incentive, a clipped weight, a validator without a permit,
commit-reveal, several subnets at once; plus the CLI."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from localnet_lite import why
from localnet_lite.cli import app
from localnet_lite.lite import yuma
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import DEV_COLDKEYS, Chain

ALICE = DEV_COLDKEYS["alice"]
RAO = 10**9


def subnet(c: Chain, owner_hotkey: str, neurons: list[str], **params) -> int:
    """A started subnet with the owner (uid 0) and `neurons` (uids 1..), weights unthrottled."""
    c.op_submit("SubtensorModule", "register_network", {"hotkey": owner_hotkey}, ALICE)
    net = max(c.subnets)
    sn = c.subnets[net]
    sn.params.update({"WeightsSetRateLimit": 0, **params})
    c.op_submit("SubtensorModule", "start_call", {"netuid": net}, ALICE)
    for hk in neurons:
        r = c.op_submit("SubtensorModule", "burned_register", {"netuid": net, "hotkey": hk}, ALICE)
        assert r["success"], r
    return net


def weights(c: Chain, net: int, hotkey: str, dests: list[int], values: list[int]) -> None:
    r = c.op_submit(
        "SubtensorModule",
        "set_mechanism_weights",
        {"netuid": net, "mecid": 0, "dests": dests, "weights": values, "version_key": 0},
        hotkey,
    )
    assert r["success"], r


def epochs(c: Chain, net: int, k: int = 1) -> None:
    c.op_advance(int(c.subnets[net].params["Tempo"]) * k + 1)


@pytest.fixture
def two_validators():
    """Owner v0 (uid 0, 60 TAO-worth of alpha) and v1 (uid 1, 40): v0 weights miner m2 only,
    v1 weights m2 and m3 equally. Consensus for m3 is 0 (v0, 60% > kappa 50%, gave it 0), so
    v1's weight on m3 is clipped to 0 and m2 takes all the incentive."""
    c = Chain(load_defaults())
    net = subnet(c, "v0", ["v1", "m2", "m3"])
    sn = c.subnets[net]
    c._add_alpha(sn, "v0", ALICE, 60 * RAO)
    c._add_alpha(sn, "v1", ALICE, 40 * RAO)
    epochs(c, net)  # v1 earns its permit (top stake)
    assert sn.neurons[1].validator_permit
    weights(c, net, "v0", [2], [65535])
    weights(c, net, "v1", [2, 3], [65535, 65535])
    epochs(c, net)
    return c, net


def test_a_clipped_weight_and_zero_incentive(two_validators) -> None:
    c, net = two_validators
    m3 = c.op_why(net, 3)
    assert m3["incentive_u16"] == 0
    (w,) = m3["as_miner"]["weighted_by"]
    assert w["validator"] == 1 and w["weight"] == pytest.approx(0.5, abs=1e-6)
    assert w["clipped_to"] == 0.0 and m3["as_miner"]["clipped"] == 1
    assert m3["zero"]["incentive"].startswith("consensus for it is 0")
    text = why.render(m3)
    assert (
        "consensus cut it to 0.0000" in text
        and "Incentive is 0 because consensus for it is 0" in text
    )

    m2 = c.op_why(net, 2)
    assert m2["incentive_u16"] == 65535  # m3's rank is 0, so all of it is m2's
    by = {r["validator"]: r for r in m2["as_miner"]["weighted_by"]}
    assert set(by) == {0, 1} and by[0]["clipped_to"] is None
    assert sum(r["share_of_ranks"] for r in by.values()) == pytest.approx(1.0)
    # v0 holds more of the active stake than v1 (60 : 40, plus the owner cut it earned)
    assert by[0]["stake_share"] > 0.6 > by[1]["stake_share"]
    assert by[0]["stake_share"] + by[1]["stake_share"] == pytest.approx(1.0)


def test_a_validators_dividends_come_from_its_bonds(two_validators) -> None:
    c, net = two_validators
    v1 = c.op_why(net, 1)
    assert v1["as_validator"]["permit"] and v1["as_validator"]["active"]
    assert v1["dividends_u16"] > 0
    miners = {b["miner"] for b in v1["as_validator"]["bonds"]}
    assert 2 in miners  # its bond on m2, which has all the incentive, pays it
    assert "Dividends come from its bonds" in why.render(v1)


def test_a_validator_without_a_permit() -> None:
    """MaxAllowedValidators 1. v1 (40) wins the one permit and weights m2; then the owner
    stakes 60, takes the permit at the next epoch, and from the epoch after that v1's stored
    weights are dropped for want of a permit, and so are its dividends. (The chain refuses
    weights from a neuron without a permit, so this is how a permit drop happens.)"""
    c = Chain(load_defaults())
    net = subnet(c, "v0", ["v1", "m2"], MaxAllowedValidators=1)
    sn = c.subnets[net]
    c._add_alpha(sn, "v1", ALICE, 40 * RAO)
    epochs(c, net)
    assert sn.neurons[1].validator_permit
    weights(c, net, "v1", [2], [65535])
    c._add_alpha(sn, "v0", ALICE, 600 * RAO)
    epochs(c, net)
    assert not sn.neurons[1].validator_permit
    epochs(c, net)
    m2 = c.op_why(net, 2)
    assert m2["as_miner"]["dropped"] == [{"validator": 1, "hotkey": "v1", "reason": "permit"}]
    assert m2["zero"]["incentive"].startswith("every weight it was given was dropped")
    assert "from validators without a permit: uid 1" in why.render(m2)
    v1 = c.op_why(net, 1)
    assert v1["zero"]["dividends"] == "it has no validator permit, so it holds no bonds"


def test_commit_reveal_masked_weights_are_named() -> None:
    """A validator committed at block 7; miner uid 2 registered at block 8: the epoch masks
    that weight (run_epoch.rs commit-reveal column mask), and why says so."""
    inp = yuma.EpochInput(
        n=3,
        current_block=12,
        activity_cutoff=1000,
        last_update=[10, 0, 0],
        block_at_registration=[0, 5, 8],
        stake_rao=[1, 0, 0],
        stake_threshold=0,
        owner_uid=None,
        validator_permit=[True, False, False],
        max_allowed_validators=64,
        weights={0: [(1, 65535), (2, 65535)]},
        bonds={},
        kappa=32767,
        bonds_penalty=65535,
        bonds_moving_average=900_000,
        bond_cutoff_block=0,
        mining_budget=100,
        dividend_budget=100,
        commit_blocks=[7, None, None],
    )
    r = why.explain(inp, 2, netuid=5, block=12, source="test")
    assert r["as_miner"]["dropped"] == [{"validator": 0, "hotkey": "", "reason": "commit"}]
    assert "committed before it last registered" in r["zero"]["incentive"]
    assert why.explain(inp, 1, netuid=5, block=12, source="test")["incentive_u16"] == 65535


def test_several_subnets_at_once() -> None:
    c = Chain(load_defaults())
    a = subnet(c, "a0", ["a1", "a2"])
    b = subnet(c, "b0", ["b1"])
    weights(c, a, "a0", [1, 2], [65535, 32768])
    weights(c, b, "b0", [1], [65535])
    epochs(c, a)
    epochs(c, b)
    ra, rb = c.op_why(a, 1), c.op_why(b, 1)
    assert ra["netuid"] == a and rb["netuid"] == b and ra["hotkey"] == "a1" and rb["hotkey"] == "b1"
    assert rb["incentive_u16"] == 65535  # alone on its subnet
    assert 0 < ra["incentive_u16"] < 65535  # shares with a2
    assert c.op_why(None, 1)["netuid"] == max(a, b)  # default: the newest subnet
    # each subnet keeps its own last 4 epochs; an older block can be asked for
    blocks = c.op_epochs(a)
    assert len(blocks) <= 4 and c.op_why(a, 1, blocks[0])["epoch_block"] == blocks[0]
    with pytest.raises(ValueError, match="keeps the last 4"):
        c.op_why(a, 1, 1)
    with pytest.raises(ValueError, match="is not on subnet"):
        c.op_why(a, 99)


def test_no_epoch_yet() -> None:
    c = Chain(load_defaults())
    with pytest.raises(ValueError, match="no subnet has run an epoch yet"):
        c.op_why(None, 0)


def test_cli_renders_and_json(monkeypatch, two_validators) -> None:
    from localnet_lite.lite import service

    c, net = two_validators

    class Run:
        pass

    monkeypatch.setattr(service, "read_state", lambda d: Run())
    monkeypatch.setattr(service, "alive", lambda r: True)
    monkeypatch.setattr(service, "call", lambda r, op, timeout=5, **kw: c.op_why(**kw))
    runner = CliRunner()
    r = runner.invoke(app, ["why", "3", "--netuid", str(net)], env={"COLUMNS": "200"})
    assert r.exit_code == 0, r.output
    assert "Why uid 3" in r.output and "Incentive is 0" in r.output
    j = runner.invoke(app, ["why", "2", "--netuid", str(net), "--json"])
    assert json.loads(j.output)["incentive_u16"] == 65535
    d = runner.invoke(app, ["why", "1", "--netuid", str(net), "--detail"])
    assert "Detail: kappa" in d.output


def test_cli_without_a_chain(monkeypatch) -> None:
    from localnet_lite.lite import service

    monkeypatch.setattr(service, "read_state", lambda d: None)
    r = CliRunner().invoke(app, ["why", "1"])
    assert r.exit_code == 1 and "Lite chain is not running" in r.output
