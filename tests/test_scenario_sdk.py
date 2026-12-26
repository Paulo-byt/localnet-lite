"""The shipped scenarios run on Lite through the real SDK; `lnl scenario run` works.

Needs the `sdk` extra (skipped without it). Each run starts its own private lnl-state and
must stop it again (rule b).
"""

from __future__ import annotations

from pathlib import Path

import psutil
import pytest
from typer.testing import CliRunner

pytest.importorskip("bittensor")

from localnet_lite import parity
from localnet_lite.cli import app
from localnet_lite.scenario import load

ROOT = Path(__file__).resolve().parents[1]
FAST = 0.02  # seconds per block: the 100-block weights rate limit takes ~2 s
runner = CliRunner()


def lnl_state_pids() -> set[int]:
    pids = set()
    for p in psutil.process_iter(["cmdline"]):
        try:
            if "localnet_lite.lite.server" in " ".join(p.info["cmdline"] or []):
                pids.add(p.pid)
        except psutil.Error:
            pass
    return pids


@pytest.fixture(autouse=True)
def no_leaks(tmp_path, monkeypatch):
    monkeypatch.setenv("BTCLI_TOKEN_SYMBOLS_CACHE", str(tmp_path / "symbols.json"))
    before = lnl_state_pids()
    yield
    leaked = {p for p in lnl_state_pids() - before if psutil.Process(p).status() != "zombie"}
    assert not leaked, f"lnl-state left running: {leaked}"


def run(name: str) -> dict:
    return parity.run_lite(load(ROOT / "scenarios" / f"{name}.yaml"), block_time=FAST)


def test_basic_runs_like_the_reference_workload() -> None:
    r = run("basic")
    assert r["passed"], r
    assert r["netuid"] == 2  # a fresh chain has 0 and 1
    weights = next(s for s in r["steps"] if s["action"] == "set_weights")
    assert weights["waited_blocks"] > 0  # the rate limit runs from registration
    obs = r["observed"]
    assert obs["num_uids"] == 2 and obs["commit_reveal_weights_enabled"] is False
    assert obs["neurons"]["owner"]["uid"] == 0 and obs["neurons"]["owner"]["validator_permit"]
    assert obs["neurons"]["miner"]["axon"].endswith(":8091")
    assert obs["weights"] == {"owner": {"miner": 65535}}


def test_many_miners_weights_and_emissions() -> None:
    r = run("many_miners")
    assert r["passed"], r
    obs = r["observed"]
    assert obs["num_uids"] == 5
    row = obs["weights"]["owner"]
    assert row["m1"] == 65535 and row["m1"] > row["m2"] > row["m3"] > row["m4"] > 0
    inc = [obs["neurons"][m]["incentive"] for m in ("m1", "m2", "m3", "m4")]
    assert inc == sorted(inc, reverse=True) and inc[-1] > 0  # approximate, but ordered


def test_no_permit_validator_is_refused() -> None:
    r = run("no_permit_validator")
    assert r["passed"], r
    refused = next(
        s for s in r["steps"] if s["role"] == "validator" and s["action"] == "set_weights"
    )
    assert not refused["success"] and refused["error"] == "BadRequest"
    assert refused["block"] is None  # refused by the pool: never included
    assert r["observed"]["weights"] == {"owner": {"miner": 65535}}


def test_a_wrong_expectation_stops_the_run(tmp_path) -> None:
    f = tmp_path / "wrong.yaml"
    f.write_text(
        "name: wrong\nroles: {owner: charlie, miner: bob}\nsteps:\n"
        "  - {action: register_subnet, as: owner}\n"
        "  - {action: register, as: miner, expect: {error: HotKeyAlreadyRegisteredInSubNet}}\n"
        "  - {action: start_call, as: owner}\n",
        encoding="utf-8",
    )
    r = parity.run_lite(load(f), block_time=FAST)
    assert not r["passed"] and r["stopped_at"] == 2 and len(r["steps"]) == 2


def test_lite_against_itself_is_parity() -> None:
    a, b = run("basic"), run("basic")
    rep = parity.compare(a, b)
    assert rep.ok, parity.render(rep)


def test_cli_scenario_run() -> None:
    path = str(ROOT / "scenarios" / "no_permit_validator.yaml")
    r = runner.invoke(
        app, ["scenario", "run", path, "--block-time", str(FAST)], env={"COLUMNS": "200"}
    )
    assert r.exit_code == 0, r.output
    assert "BadRequest" in r.output and "passed on Lite" in r.output


def test_staking_earns_a_validator_permit() -> None:
    r = run("staking")
    assert r["passed"], r
    steps = {(s["index"], s["action"], s["role"]): s for s in r["steps"]}
    assert steps[(7, "set_weights", "validator")]["error"] == "BadRequest"
    assert steps[(10, "set_weights", "validator")]["success"]
    v = r["observed"]["neurons"]["validator"]
    assert v["validator_permit"] and v["alpha_stake_rao"] > 0 and v["dividends"] > 0


def test_replay_lands_each_step_at_the_given_block_offset() -> None:
    """lnl parity (D21): Real runs first; Lite then lands every extrinsic at Real's block
    offset from the subnet's registration, so block-timing effects can't differ."""
    # feasible offsets; the validator's refused set_weights has no block (refused by the pool)
    offsets = [0, 6, 11, 17, 23, 29, None, 118, None, 135, 137, None]
    real = {
        "base_block": 500,
        "steps": [{"block": None if o is None else 500 + o} for o in offsets],
    }
    r = parity.run_lite(load(ROOT / "scenarios" / "staking.yaml"), block_time=0.1, align=real)
    assert r["passed"] and r["aligned"], r
    assert r["align_misses"] == []
    got = [None if s["block"] is None else s["block"] - r["base_block"] for s in r["steps"]]
    assert [g for g, o in zip(got, offsets, strict=True) if o is not None] == [
        o for o in offsets if o is not None
    ]
    assert r["observed"]["pool"]["tao_in"] > 1000 * 10**9  # the coinbase bought alpha


def test_multi_subnet_shares_each_blocks_emission_between_three_pools() -> None:
    """Phase 8B: three subnets emit at once; every pool buys alpha with its share."""
    r = run("multi_subnet")
    assert r["passed"], r
    assert set(r["other_netuids"]) == {"rival", "third"}
    obs = r["observed"]
    grew = [p["tao_in"] for p in (obs["pool"], *obs["other_pools"].values())]
    locks = [1000, 2000, 4000]  # each registration doubles the lock (D20)
    assert all(t > lock * 10**9 for t, lock in zip(sorted(grew), locks, strict=True))
