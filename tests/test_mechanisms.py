"""Several mechanisms on one subnet (Phase 8D, Part A): fork copies every mechanism, Lite's
epoch runs each on its share and folds them as the runtime does, and `lnl why` explains each
mechanism and the combined result. On the two-mechanism mainnet fixtures of both captures
(5 Dec 2026 on runtime 498, 25 Dec 2026 on runtime 602), on either side of the emission fold
change at runtime 499 (D27)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from localnet_lite import replay, why
from localnet_lite.lite import fork, mechanisms, yuma
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import DEV_COLDKEYS, Chain, LiteError, Unsupported

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mainnet"  # 5 Dec 2026, runtime 498
LATEST = FIXTURES.parent / "mainnet-2026-12-25"  # runtime 602
TWO = [
    p
    for folder in (FIXTURES, LATEST)
    for p in sorted(
        (p for p in folder.glob("sn*.json.gz")
         if json.loads(gzip.decompress(p.read_bytes()))["params"]["mechanisms"] == 2),
        key=lambda p: int(p.name[2:].split(".")[0]),
    )
]  # fmt: skip


def load(p: Path) -> dict:
    return json.loads(gzip.decompress(p.read_bytes()))


def _id(p: Path) -> str:
    return f"{p.parent.name}/{p.name.split('.')[0]}"


def test_there_are_two_mechanism_fixtures() -> None:
    assert sum(p.parent == FIXTURES for p in TWO) >= 5
    assert sum(p.parent == LATEST for p in TWO) >= 5


@pytest.mark.parametrize("path", TWO, ids=_id)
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
    fx = load(FIXTURES / "sn68.json.gz")
    c = Chain(load_defaults())
    fork.load(c, fx)
    text = why.render_mechanisms(c.op_why(fx["netuid"], 5))
    assert "This subnet runs 2 mechanisms" in text
    assert "mechanism 0 (71.4% of the emission)" in text  # split 46812 : 18723
    assert "mechanism 1 (28.6% of the emission)" in text
    assert "--mechanism M" in text


def test_warp_runs_every_mechanism_on_lite() -> None:
    fx = load(FIXTURES / "sn68.json.gz")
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
    fx = load(FIXTURES / "sn68.json.gz")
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


# The emission fold (D27): before runtime 499 each uid's subnet-level emission was the
# mechanisms' weighted by budget share (weighted_acc_alpha); from 499 on it's their plain sum
# (RaoFoundation/subtensor 5b97d152). The u16 values keep the weighted fold either way.


def test_which_runtimes_sum_the_emission() -> None:
    assert mechanisms.EMISSION_SUM_SPEC == 499
    assert not mechanisms.emission_summed(497) and not mechanisms.emission_summed(498)
    assert mechanisms.emission_summed(499) and mechanisms.emission_summed(602)
    assert mechanisms.emission_summed(None)  # Lite's own chain: the current runtime


def test_the_two_folds() -> None:
    values = [[1_000_000, 0, 7], [3_000_000, 5, 0]]
    total = 4_000_000_000
    weights = mechanisms.sub_weights(mechanisms.split_emissions(total, [49152, 16383], 2), total)
    assert mechanisms.fold_emission(values, weights, summed=True) == [4_000_000, 5, 7]
    weighted = mechanisms.fold_emission(values, weights, summed=False)
    assert weighted == mechanisms.fold(values, weights, None)
    # 0.7500114 x 1e6 + 0.2499886 x 3e6 (split 49152 : 16383), truncated at each step
    assert weighted == [1_499_976, 1, 5]


def _with_spec(fx: dict, spec: int) -> dict:
    return {**fx, "spec_version": spec}


@pytest.mark.parametrize(
    ("folder", "spec", "other"), [(FIXTURES, 498, 602), (LATEST, 602, 498)], ids=["498", "602"]
)
def test_sn70_on_each_side_of_the_switch(folder: Path, spec: int, other: int) -> None:
    """sn70 runs Yuma3 on two mechanisms in both captures. Each replays exactly with its own
    runtime's fold, and not with the other's: the fold is what changed."""
    fx = load(folder / "sn70.json.gz")
    assert fx["spec_version"] == spec and fx["params"]["mechanisms"] == 2
    assert fx["params"]["yuma3"] and fx["params"]["consensus"] == "Yuma"
    rep = replay.compare(fx)
    assert rep.exact and rep.complete and not rep.notes and rep.budget
    assert rep.fields["emission"].equal == rep.fields["emission"].compared > 0
    wrong = replay.compare(_with_spec(fx, other))
    assert not wrong.exact


def test_an_epoch_whose_fold_is_not_reproduced_is_not_exact() -> None:
    """No budget reproduces the stored emissions through the wrong fold: the subnet-level
    values can't be compared, and the epoch is not counted as exact (nothing is skipped
    silently)."""
    fx = _with_spec(load(LATEST / "sn68.json.gz"), 498)
    rep = replay.compare(fx)
    assert not rep.complete and not rep.exact
    assert "no budget reproduces every stored emission through the fold" in rep.notes
    assert all(f.exact for f in rep.fields.values())  # what was compared still matches


@pytest.mark.parametrize(("folder", "summed"), [(FIXTURES, False), (LATEST, True)])
def test_why_folds_a_captured_epoch_as_its_runtime_did(folder: Path, summed: bool) -> None:
    fx = load(folder / "sn70.json.gz")
    inps, weights, _ = replay.explain_all(fx)
    per = [yuma.epoch(i).combined_emission for i in inps]
    for uid in range(8):
        r = why.explain_mechanisms(
            inps, weights, uid, netuid=70, block=fx["epoch_block"], source="test",
            emission_summed=summed,
        )  # fmt: skip
        assert r["combined"]["emission_rao"] == fx["outputs"]["emission"][uid]
        assert (r["combined"]["emission_rao"] == per[0][uid] + per[1][uid]) is summed or (
            not per[0][uid] and not per[1][uid]
        )
        text = why.render_mechanisms(r)
        assert ("emission the mechanisms' added up" in text) is summed
        assert ("runtimes before spec 499 weighted" in text) is not summed


def test_lite_sums_the_emission_as_current_runtimes_do() -> None:
    """Lite's own epochs follow the localnet runtime it targets: each uid's emission is the
    mechanisms' sum, while the u16 values stay weighted."""
    fx = load(FIXTURES / "sn70.json.gz")  # forked from runtime 498: Lite's epochs still sum
    c = Chain(load_defaults())
    info = fork.load(c, fx)
    assert any("Lite's epochs sum it across mechanisms" in a for a in info["approximations"])
    net = fx["netuid"]
    c.op_warp(int(fx["params"]["tempo"]) + 1)
    _, inps, _, source, _ = c.subnets[net].epoch_log[-1]
    assert source.startswith("Lite's own epoch") and len(inps) == 2
    outs = [yuma.epoch(i) for i in inps]
    emission = [x.emission for x in c.subnets[net].neurons]
    assert emission == [a + b for a, b in zip(*(o.combined_emission for o in outs), strict=True)]
    assert any(emission)
    r = c.op_why(net, max(range(len(emission)), key=emission.__getitem__))
    assert r["combined"]["emission_rao"] == max(emission)
