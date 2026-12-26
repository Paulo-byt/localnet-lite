"""`lnl fork` (Phase 8C, C2/C3): a stored mainnet epoch loaded into Lite, offline.

Stand-ins at their uids with their stake, weights, bonds and outputs; the chain at mainnet's
block; `lnl why` answering at once from the captured epoch; a registration replacing the
lowest-emission stand-in whose immunity ended; the approximations listed; no SDK import."""

from __future__ import annotations

import gzip
import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from localnet_lite import warp, why
from localnet_lite.cli import app
from localnet_lite.lite import fork, service
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import DEV_COLDKEYS, Chain

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mainnet"


def busiest() -> Path:
    """A Yuma fixture with many validators (sn64 when it's there)."""
    preferred = FIXTURES / "sn64.json.gz"
    if preferred.exists():
        return preferred
    return max(
        (p for p in FIXTURES.glob("sn*.json.gz")),
        key=lambda p: sum(load(p)["outputs"].get("validator_permit") or []),
    )


def load(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes()))


@pytest.fixture(scope="module")
def fx() -> dict:
    return load(busiest())


def forked(fx: dict, **kw) -> tuple[Chain, dict]:
    c = Chain(load_defaults())
    return c, fork.load(c, fx, **kw)


def test_stand_ins_and_the_chain_line_up_with_mainnet(fx) -> None:
    c, info = forked(fx)
    net, n = fx["netuid"], fx["neurons"]["n"]
    sn = c.subnets[net]
    assert c.head == fx["epoch_block"] == info["block"] and info["neurons"] == n
    assert [x.hotkey for x in sn.neurons] == fx["neurons"]["hotkeys"]
    assert [x.registered_at for x in sn.neurons] == fx["neurons"]["block_at_registration"]
    assert [x.incentive for x in sn.neurons] == fx["mechs"][0]["outputs"]["incentive"][:n]
    assert all(not x.axon["ip"] for x in sn.neurons)  # nothing points at mainnet machines
    assert sn.last_epoch == fx["epoch_block"] and sn.epoch_index == fx["epoch_index"]
    assert info["replay_exact"] and info["variant"] in ("Yuma (classic bonds)", "Yuma3")
    short, full = " ".join(info["approximations"]), " ".join(info["approximations_long"])
    for phrase in ("can't sign", "child keys", "no root dividends", "axons cleared",
                   "no maturity discount", "pool liquidity tax isn't applied"):  # fmt: skip
        assert phrase in short, phrase
    for phrase in ("can't sign", "child and parent keys", "root dividends", "Axons are cleared",
                   "maturity discount (FlowPriceMaturityLambda)",
                   "no pool liquidity tax", "keeps its depth through lnl warp"):  # fmt: skip
        assert phrase in full, phrase
    assert (
        "runtime 498 vs Lite's 602: identical epoch code except the mechanism fold (D27)" in short
    )
    assert (
        "runtime 498 vs Lite's 602: identical epoch code except the two-mechanism emission "
        "fold, which Lite selects by the capture's spec (D27)" in full
    )
    assert all(len(x) <= 80 for x in info["approximations"])  # one line each, on camera


def test_why_answers_from_the_captured_epoch_at_once(fx) -> None:
    c, _ = forked(fx)
    net = fx["netuid"]
    incentive = fx["mechs"][0]["outputs"]["incentive"]
    top = max(range(len(incentive)), key=incentive.__getitem__)
    r = c.op_why(net, top)
    assert r["epoch_block"] == fx["epoch_block"] and r["incentive_u16"] == incentive[top]
    assert r["source"].startswith(f"mainnet's epoch at block {fx['epoch_block']}")
    assert "the replay matches what mainnet stored" in r["source"]
    assert r["as_miner"]["weighted_by"]
    assert "Why uid" in why.render(r)


def test_warp_runs_lites_epochs_on_the_forked_state(fx) -> None:
    c, _ = forked(fx)
    net = fx["netuid"]
    tempo = int(fx["params"]["tempo"])
    s = warp.run(lambda op, **kw: getattr(c, f"op_{op}")(**kw), tempo + 1)
    (sub,) = [x for x in s["subnets"] if x["netuid"] == net]
    assert sub["epochs"] == 1 and sub["alpha_emitted_rao"] > 0
    # the summary says the fork's pool and TAO share follow Lite from here
    assert s["fork"] == net
    text = warp.render(s)
    assert f"Subnet {net} is a mainnet fork" in text and "no pool liquidity tax" in text
    assert "mainnet fork" not in warp.render({**s, "fork": None})
    blocks = c.op_epochs(net)
    assert blocks[0] == fx["epoch_block"] and len(blocks) == 2
    assert c.op_why(net, 0)["source"].startswith("Lite's own epoch")
    total = sum(x.incentive for x in c.subnets[net].neurons)
    assert 65535 - 300 <= total <= 65535  # u16 truncation per uid


def test_a_registration_replaces_the_lowest_emission_stand_in(fx) -> None:
    c, _ = forked(fx)
    net = fx["netuid"]
    sn = c.subnets[net]
    immunity = int(sn.params["ImmunityPeriod"])
    prunable = [
        x
        for x in sn.neurons
        if c.head - x.registered_at >= immunity and x.hotkey != sn.owner_hotkey
    ]
    want = min(prunable, key=lambda x: (x.emission, x.registered_at, x.uid))
    r = c.op_submit(
        "SubtensorModule", "burned_register", {"netuid": net, "hotkey": "my-miner"},
        DEV_COLDKEYS["bob"],
    )  # fmt: skip
    assert r["success"], r
    (gone,) = c.deregistered
    assert gone["uid"] == want.uid and gone["hotkey"] == want.hotkey
    assert sn.neurons[want.uid].hotkey == "my-miner"


def test_commit_reveal_can_be_turned_off_for_offline_work(fx) -> None:
    on = forked(fx, commit_reveal=True)[0].subnets[fx["netuid"]].params
    off = forked(fx, commit_reveal=False)[0].subnets[fx["netuid"]].params
    assert on["CommitRevealWeightsEnabled"] is True and off["CommitRevealWeightsEnabled"] is False


def test_loading_a_fork_needs_no_sdk() -> None:
    """Rule a: Lite (and so a fork, once copied) never imports the bittensor SDK."""
    code = (
        "import gzip, json, sys\n"
        "from localnet_lite.lite import fork\n"
        "from localnet_lite.lite.defaults import load_defaults\n"
        "from localnet_lite.lite.state import Chain\n"
        f"fx = json.loads(gzip.decompress(open({str(busiest())!r}, 'rb').read()))\n"
        "c = Chain(load_defaults()); fork.load(c, fx); c.op_warp(5)\n"
        "print('bittensor' in sys.modules)\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"


def test_cli_fork_load_why_save_down(tmp_path, monkeypatch) -> None:
    """The real service: lnl fork load, lnl why, lnl status, lnl fork save, lnl down."""
    home = tmp_path / ".lnl"
    monkeypatch.setenv("LNL_HOME", str(home))
    runner = CliRunner()
    try:
        r = runner.invoke(app, ["fork", "load", str(busiest())], env={"COLUMNS": "200"})
        assert r.exit_code == 0, r.output
        assert "Forked mainnet subnet" in r.output and "replays exactly" in r.output
        assert "can't sign" in r.output
        w = runner.invoke(app, ["why", "1", "--netuid", str(load(busiest())["netuid"])])
        assert w.exit_code == 0 and "mainnet's epoch at block" in w.output
        s = runner.invoke(app, ["status"])
        assert "fork of mainnet subnet" in s.output
        out = tmp_path / "shared.json.gz"
        saved = runner.invoke(app, ["fork", "save", str(out)])
        assert saved.exit_code == 0 and load(out)["netuid"] == load(busiest())["netuid"]
    finally:
        assert runner.invoke(app, ["down"]).exit_code == 0
    assert service.read_state(home) is None


def test_cli_fork_load_rejects_other_files(tmp_path) -> None:
    bad = tmp_path / "x.json.gz"
    bad.write_bytes(gzip.compress(b'{"hello": 1}'))
    r = CliRunner().invoke(app, ["fork", "load", str(bad)], env={"COLUMNS": "300"})
    assert r.exit_code == 2 and "is not a fork file" in " ".join(r.output.split())


def test_cli_fork_save_without_a_fork(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LNL_HOME", str(tmp_path / ".lnl"))
    r = CliRunner().invoke(
        app, ["fork", "save", str(tmp_path / "x.json.gz")], env={"COLUMNS": "300"}
    )
    assert r.exit_code == 1 and "no fork here yet" in " ".join(r.output.split())


def test_cli_fork_netuid_captures_then_starts(tmp_path, monkeypatch) -> None:
    """`lnl fork --netuid N` reads mainnet (mocked here: no network in tests), writes the
    capture next to the chain's state and starts from it."""
    pytest.importorskip("bittensor")
    from localnet_lite import capture

    fx_ = load(busiest())

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    async def fake_capture(c, netuid, block=None, pause=0.0):
        assert netuid == fx_["netuid"] and pause > 0  # polite to the public endpoint
        return fx_

    monkeypatch.setattr(capture, "connect_mainnet", Client)
    monkeypatch.setattr(capture, "capture_epoch", fake_capture)
    started = {}
    monkeypatch.setattr("localnet_lite.cli._start_fork", lambda p, cr, bt: started.update(p=p))
    monkeypatch.setenv("LNL_HOME", str(tmp_path / ".lnl"))
    r = CliRunner().invoke(app, ["fork", "--netuid", str(fx_["netuid"])])
    assert r.exit_code == 0, r.output
    assert load(started["p"])["epoch_block"] == fx_["epoch_block"]


def test_the_sample_fork_ships_in_the_package(tmp_path, monkeypatch) -> None:
    """Phase 8D 0.9: `lnl fork load --sample` needs nothing from a repository checkout."""
    from importlib import resources

    sample = resources.files("localnet_lite") / "defaults" / "forks" / "sample-sn64.json.gz"
    assert sample.is_file() and len(sample.read_bytes()) < 64 * 1024
    assert json.loads(gzip.decompress(sample.read_bytes()))["netuid"] == 64
    monkeypatch.setenv("LNL_HOME", str(tmp_path / ".lnl"))
    runner = CliRunner()
    try:
        r = runner.invoke(app, ["fork", "load", "--sample", "--commit-reveal", "off"],
                          env={"COLUMNS": "200"})  # fmt: skip
        assert r.exit_code == 0 and "Forked mainnet subnet 64" in r.output, r.output
        assert "replays exactly" in r.output
    finally:
        runner.invoke(app, ["down"])
    both = runner.invoke(app, ["fork", "load"], env={"COLUMNS": "200"})
    assert both.exit_code == 2 and "give a fork file or --sample" in both.output


@pytest.mark.parametrize(
    ("spec", "mechs", "says", "never"),
    [
        (602, 1, "the same runtime as Lite's chain", "except"),
        (498, 1, "identical epoch code except the two-mechanism emission fold", "several"),
        (498, 2, "Lite's own later epochs sum it, as runtimes from 499 on do", "only this"),
        (603, 1, "only this epoch's replay (above) compares the two", "identical"),
    ],
)
def test_the_runtime_note_never_calls_a_498_epoch_identical(spec, mechs, says, never) -> None:
    from localnet_lite.lite.fork import _runtime_note

    note = _runtime_note(spec, 602, mechs)
    assert says in note and never not in note
    if spec == 498:  # the fold differs from 499 on, so "identical" always says except what
        assert "identical epoch code except" in note
