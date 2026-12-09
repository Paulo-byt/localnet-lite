"""Several mechanisms on one subnet (Phase 8D, Part A): fork copies every mechanism, Lite's
epoch runs each on its share and folds them as the runtime does, and `lnl why` explains each
mechanism and the combined result. On the two-mechanism mainnet fixtures."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from localnet_lite import why
from localnet_lite.lite import fork, mechanisms, yuma
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import DEV_COLDKEYS, Chain, LiteError, Unsupported

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mainnet"
TWO = sorted(
    (p for p in FIXTURES.glob("sn*.json.gz")
     if json.loads(gzip.decompress(p.read_bytes()))["params"]["mechanisms"] == 2),
    key=lambda p: int(p.name[2:].split(".")[0]),
)  # fmt: skip


def load(p: Path) -> dict:
    return json.loads(gzip.decompress(p.read_bytes()))


def test_there_are_two_mechanism_fixtures() -> None:
    assert len(TWO) >= 5


@pytest.mark.parametrize("path", TWO, ids=lambda p: p.name.split(".")[0])
def test_fork_copies_every_mechanism_and_why_matches_mainnet(path: Path) -> None:
    fx = load(path)
    c = Chain(load_defaults())
    info = fork.load(c, fx)
    assert info["replay_exact"]
    assert not any("only mechanism 0" in a for a in info["approximations"])
    sn = c.subnets[fx["netuid"]]
    assert sn.mechanism_count == 2 and 1 in sn.mechs
    m1 = fx["mechs"][1]
    assert sn.mechs[1].incentive == dict(
        enumerate(m1["outputs"]["incentive"][: fx["neurons"]["n"]])
    )
    # the combined view of mainnet's captured epoch is what mainnet stored, per uid
    stored = fx["outputs"]
    for uid in range(min(fx["neurons"]["n"], 16)):
        r = c.op_why(fx["netuid"], uid)
        assert len(r["mechanisms"]) == 2
        assert round(r["combined"]["dividends"] * 65535) == stored["dividends"][uid]
        if fx["params"]["consensus"] != "Null":
            assert r["combined"]["emission_rao"] == stored["emission"][uid]
        shares = [m["share"] for m in r["mechanisms"]]
        assert abs(sum(shares) - 1) < 1e-9
    # one mechanism in full: its incentive is the mechanism's stored incentive
    top = max(range(len(m1["outputs"]["incentive"])), key=m1["outputs"]["incentive"].__getitem__)
    r1 = c.op_why(fx["netuid"], top, mechanism=1)
    assert r1["mechanism"] == 1 and r1["incentive_u16"] == m1["outputs"]["incentive"][top]
    assert "Mechanism 1" in why.render(r1)


def test_the_combined_view_reads_on_one_screen() -> None:
    fx = load(next(p for p in TWO if p.name == "sn68.json.gz"))
    c = Chain(load_defaults())
    fork.load(c, fx)
    text = why.render_mechanisms(c.op_why(fx["netuid"], 5))
    assert "This subnet runs 2 mechanisms" in text
    assert "mechanism 0 (71.4% of the emission)" in text  # split 46812 : 18723
    assert "mechanism 1 (28.6% of the emission)" in text
    assert "--mechanism M" in text


def test_warp_runs_every_mechanism_on_lite() -> None:
    fx = load(next(p for p in TWO if p.name == "sn68.json.gz"))
    c = Chain(load_defaults())
    fork.load(c, fx)
    net = fx["netuid"]
    c.op_warp(int(fx["params"]["tempo"]) + 1)
    _, inps, _, source, weights = c.subnets[net].epoch_log[-1]
    assert source.startswith("Lite's own epoch") and len(inps) == 2 and weights
    assert sum(weights) <= 1 << 64 and weights[0] > weights[1] > 0
    # the folded subnet-level dividends are what the neurons hold
    per = [yuma.epoch(i).dividends for i in inps]
    folded = mechanisms.fold(per, weights, 65535)
    assert [x.dividends for x in c.subnets[net].neurons] == folded


def test_weights_on_mechanism_1_of_a_lite_subnet() -> None:
    c = Chain(load_defaults())
    alice = DEV_COLDKEYS["alice"]
    c.op_submit("SubtensorModule", "register_network", {"hotkey": "owner"}, alice)
    net = max(c.subnets)
    sn = c.subnets[net]
    sn.params.update({"WeightsSetRateLimit": 0, "MechanismCountCurrent": 2})
    c.op_submit("SubtensorModule", "start_call", {"netuid": net}, alice)
    for hk in ("m1", "m2"):
        c.op_submit("SubtensorModule", "burned_register", {"netuid": net, "hotkey": hk}, alice)

    def set_w(mecid: int, dests: list[int]) -> dict:
        return c.op_submit(
            "SubtensorModule", "set_mechanism_weights",
            {"netuid": net, "mecid": mecid, "dests": dests, "weights": [65535] * len(dests),
             "version_key": 0}, "owner",
        )  # fmt: skip

    assert set_w(0, [1])["success"] and set_w(1, [2])["success"]
    assert sn.weights[0] == [(1, 65535)] and sn.mechs[1].weights[0] == [(2, 65535)]
    # two epochs: in the first the owner (the only validator) has no stake yet, so consensus
    # is 0 (lnl why says "no stake counted"); the owner cut gives it stake for the second
    c.op_advance(2 * int(sn.params["Tempo"]) + 1)
    assert sn.neurons[1].incentive == 65535  # mechanism 0: m1 only
    assert sn.mechs[1].incentive[2] == 65535  # mechanism 1: m2 only
    r = c.op_why(net, 2)
    assert [m["incentive"] for m in r["mechanisms"]] == [0.0, 1.0]
    assert r["mechanisms"][0]["share"] == pytest.approx(0.5, abs=1e-6)  # an even split


def test_refusals() -> None:
    fx = load(next(p for p in TWO if p.name == "sn68.json.gz"))
    c = Chain(load_defaults())
    fork.load(c, fx)
    with pytest.raises(ValueError, match="has no mechanism 2"):
        c.op_why(fx["netuid"], 0, mechanism=2)
    sn = c.subnets[fx["netuid"]]
    sn.params["CommitRevealWeightsEnabled"] = True
    with pytest.raises((Unsupported, LiteError), match="mechanism 1 and up"):
        c._tx_SubtensorModule_commit_timelocked_mechanism_weights(
            sn.neurons[0].hotkey, fx["netuid"], 1, b"x", 1, 4
        )
