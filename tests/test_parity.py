"""`lnl parity`'s comparison and report, on synthetic run results (no SDK, no chain)."""

from __future__ import annotations

import copy
from pathlib import Path

from typer.testing import CliRunner

from localnet_lite import parity
from localnet_lite.cli import app

runner = CliRunner()
ROOT = Path(__file__).resolve().parents[1]


def step(i, action, role, success=True, error=None, expected=None, attempts=1) -> dict:
    return {
        "index": i,
        "action": action,
        "role": role,
        "call": f"SubtensorModule.{action}",
        "expected_error": expected,
        "success": success,
        "error": error,
        "message": "",
        "attempts": attempts,
        "waited_blocks": 0,
        "seconds": 0.1,
    }


def neuron(uid, hotkey, *, permit, incentive=0.0, emission=0) -> dict:
    return {
        "uid": uid,
        "hotkey": hotkey,
        "axon": None if uid == 0 else "127.0.0.2:8091",
        "validator_permit": permit,
        "active": True,
        "incentive": incentive,
        "dividends": 0.0,
        "rank": incentive,
        "trust": incentive,
        "consensus": incentive,
        "emission_rao": emission,
        "alpha_stake_rao": emission,
        "last_update": 100 + uid,
        "block_at_registration": 3 + uid,
    }


def run(backend: str) -> dict:
    return {
        "scenario": "basic",
        "backend": backend,
        "endpoint": f"{backend}-endpoint",
        "steps": [
            step(1, "register_subnet", "owner"),
            step(2, "register", "miner"),
            step(
                3,
                "set_weights",
                "miner",
                False,
                "NeuronNoValidatorPermit",
                "NeuronNoValidatorPermit",
            ),
        ],
        "setup": [],
        "netuid": 2,
        "observed": {
            "num_uids": 2,
            "tempo": 10,
            "commit_reveal_weights_enabled": False,
            "neurons": {
                "owner": neuron(0, "5Owner", permit=True),
                "miner": neuron(1, "5Miner", permit=False, incentive=1.0, emission=10),
            },
            "weights": {"owner": {"miner": 65535}},
        },
        "fatal": None,
        "stopped_at": None,
        "passed": True,
    }


def test_identical_runs_are_parity() -> None:
    rep = parity.compare(run("lite"), run("real"))
    assert rep.ok and not rep.differences and not rep.expected
    assert any(f.what.startswith("step 3 set_weights") for f in rep.matches)
    assert any(f.what == "weights of owner (u16)" for f in rep.matches)
    # the Yuma outputs are compared exactly (D12)
    assert {f.what for f in rep.matches} >= {
        "miner.incentive",
        "miner.consensus",
        "owner.dividends",
        "miner.emission_rao",
    }
    text = parity.render(rep)
    assert "PARITY" in text and "Differences (0)" in text


def test_differences_are_reported() -> None:
    lite, real = run("lite"), run("real")
    real["steps"][2] = step(3, "set_weights", "miner", True, None, "NeuronNoValidatorPermit")
    real["observed"]["neurons"]["miner"]["validator_permit"] = True
    real["observed"]["weights"]["miner"] = {"owner": 65535}
    rep = parity.compare(lite, real)
    assert not rep.ok
    whats = {f.what for f in rep.differences}
    assert "step 3 set_weights as miner (SubtensorModule.set_weights)" in whats
    assert "miner.validator_permit" in whats
    assert "weights of miner (u16)" in whats
    text = parity.render(rep)
    assert "DIFFERENCES FOUND" in text and "DIFFERS" in text


def test_yuma_outputs_and_bonds_are_compared_exactly() -> None:
    """No tolerance: one rao of emission or one u16 step of incentive is a difference."""
    lite, real = run("lite"), run("real")
    real["observed"]["neurons"]["miner"].update(incentive=0.5, emission_rao=11)
    real["observed"]["bonds"] = {"owner": {"miner": 65534}}
    lite["observed"]["bonds"] = {"owner": {"miner": 65535}}
    rep = parity.compare(lite, real)
    assert not rep.ok
    whats = {f.what for f in rep.differences}
    assert {"miner.incentive", "miner.emission_rao", "bonds of owner (u16)"} <= whats


def test_emission_rounding_only_within_one_fixed_point_unit_with_stake_drift() -> None:
    """budget = 10 + 10 = 20 rao here, so one I32F32 unit of it rounds up to 1 rao."""
    lite, real = run("lite"), run("real")
    lite["observed"]["neurons"]["miner"]["emission_rao"] = 10
    lite["observed"]["neurons"]["owner"]["emission_rao"] = 10
    real["observed"]["neurons"]["owner"]["emission_rao"] = 10
    real["observed"]["neurons"]["miner"]["emission_rao"] = 11  # 1 rao off
    rep = parity.compare(lite, real)
    assert any(f.what == "miner.emission_rao" for f in rep.differences)  # same stake: exact
    real["observed"]["neurons"]["miner"]["alpha_stake_rao"] = 12345  # stake drifted by timing
    rep = parity.compare(lite, real)
    exp = next(f for f in rep.expected if f.what == "miner.emission_rao")
    assert "fixed-point rounding" in exp.note and "(here 1 rao)" in exp.note
    real["observed"]["neurons"]["miner"]["emission_rao"] = 12  # 2 rao: beyond the bound
    rep = parity.compare(lite, real)
    assert any(f.what == "miner.emission_rao" for f in rep.differences)


def aligned_pair(same_netuid: bool = True):
    lite, real = run("lite"), run("real")
    lite["aligned"] = True
    real["netuid"] = lite["netuid"] if same_netuid else lite["netuid"] + 3
    for side in (lite, real):
        side["observed"]["pool"] = {"tao_in": 1100, "alpha_in": 900, "moving_price_bits": 357}
    return lite, real


def test_aligned_on_a_fresh_chain_stake_is_compared_exactly() -> None:
    """Phase 8B: with the dividend take split ported (H8), every scenario's stake matched to
    the rao on a fresh chain, so no allowance remains: 1 rao is a difference."""
    lite, real = aligned_pair()
    stake = lite["observed"]["neurons"]["miner"]["alpha_stake_rao"]
    real["observed"]["neurons"]["miner"]["alpha_stake_rao"] = stake - 1
    rep = parity.compare(lite, real)
    assert any(f.what == "miner.alpha_stake_rao" for f in rep.differences)


def test_aligned_on_a_fresh_chain_the_pool_is_compared_exactly() -> None:
    lite, real = aligned_pair()
    real["observed"]["pool"]["tao_in"] = 1101
    rep = parity.compare(lite, real)
    assert any(f.what == "pool: tao_in" for f in rep.differences)
    assert any(f.what == "pool: alpha_in" for f in rep.matches)


def test_on_a_busy_real_chain_pool_and_stake_name_the_chain_history() -> None:
    lite, real = aligned_pair(same_netuid=False)
    real["observed"]["pool"]["tao_in"] = 5000
    real["observed"]["neurons"]["miner"]["alpha_stake_rao"] = 777
    rep = parity.compare(lite, real)
    for what in ("pool: tao_in", "miner.alpha_stake_rao"):
        note = next(f.note for f in rep.expected if f.what == what)
        assert "chain history" in note
    assert rep.ok


def test_stake_and_activity_depend_on_timing_so_they_are_expected() -> None:
    lite, real = run("lite"), run("real")
    real["observed"]["neurons"]["miner"].update(active=False, last_update=237)
    real["observed"]["neurons"]["owner"]["alpha_stake_rao"] = 999
    rep = parity.compare(lite, real)
    assert rep.ok
    act = next(f for f in rep.expected if f.what == "miner.active")
    assert act.lite == "True (last_update 101)" and act.real == "False (last_update 237)"
    assert "block timing" in act.note
    stake = next(f for f in rep.expected if f.what == "owner.alpha_stake_rao")
    assert "since start_call" in stake.note
    assert any(f.what == "owner.active" for f in rep.matches)  # equal values still match
    text = parity.render(rep)
    head = text.split("Steps (one chain call each)")[0]
    assert "Expected differences, by cause" in head  # one line per cause, at the top
    assert "1 field: depends on block timing: inactive" in head
    assert "1 field: depends on block timing: stake accumulates" in head


def test_retry_errors_are_counted_by_kind() -> None:
    errors = [
        "None: shielded inner expiration is not yet finalized",
        "AncientBirthBlock: Transaction has an ancient birth block",
        "BadProof: The signature does not match the extrinsic payload.",
        "None: The pool marked the extrinsic invalid after submission",
        "Mystery: something new",
    ]
    assert parity.retry_kinds(errors) == {
        "shield flake": 2,
        "AncientBirthBlock": 1,
        "BadProof": 1,
        "other": 1,
    }
    lite, real = run("lite"), run("real")
    real["steps"][1].update(attempts=3, retry_errors=errors[:2])
    rep = parity.compare(lite, real)
    note = next(n for n in rep.notes if "3 attempts" in n)
    assert "shield flake x1" in note and "AncientBirthBlock x1" in note


def test_environment_noise_becomes_notes() -> None:
    lite, real = run("lite"), copy.deepcopy(run("real"))
    real["netuid"] = 7
    real["steps"][1]["attempts"] = 3
    real["setup"] = [{"what": "fund owner (charlie) with 1100 TAO from //Alice", "ok": True}]
    for n in real["observed"]["neurons"].values():
        n["last_update"] += 500
    rep = parity.compare(lite, real)
    assert rep.ok
    notes = " ".join(rep.notes)
    assert "netuid: Lite 2, Real 7" in notes
    assert "3 attempts" in notes and "Real-only setup" in notes


def test_a_side_that_stopped_early() -> None:
    lite, real = run("lite"), run("real")
    real["steps"] = real["steps"][:1]
    real["fatal"] = "TimeoutError: no block"
    real["observed"] = {}
    rep = parity.compare(lite, real)
    assert not rep.ok
    row = next(s for s in rep.steps if s["index"] == 2)
    assert row["real"] == "not run" and not row["match"]
    assert any("Real stopped with an error" in n for n in rep.notes)


def test_both_sides_stopping_at_the_same_step_is_not_parity() -> None:
    """Upstream watch, 25 Dec 2026: on the newest SDK both sides stopped at step 2 for
    different reasons, nothing differed, and the report said PARITY. A run that didn't
    finish is never parity."""
    lite, real = run("lite"), run("real")
    for side, err in ((lite, "AttributeError: no reserve_nonce_pair"), (real, "ValueError: x")):
        side["steps"] = side["steps"][:1]
        side["fatal"] = err
        side["observed"] = {}
    rep = parity.compare(lite, real)
    assert not rep.differences and not rep.ok and rep.stopped == ["Lite", "Real"]
    text = parity.render(rep)
    assert "PARITY" not in text.splitlines()[-1]
    assert text.splitlines()[-1].endswith("NOT RUN IN FULL (Lite and Real stopped)")
    assert rep.to_dict()["ok"] is False


def test_a_failed_setup_is_not_parity() -> None:
    lite, real = run("lite"), run("real")
    real["setup"] = [{"what": "fund owner", "ok": False, "error": "no block"}]
    rep = parity.compare(lite, real)
    assert not rep.ok and rep.stopped == ["Real"]


def test_report_round_trips_to_json(tmp_path) -> None:
    rep = parity.compare(run("lite"), run("real"))
    out = tmp_path / "parity.json"
    parity.save(rep, run("lite"), run("real"), out)
    import json

    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["report"]["ok"] is True and "expected_differences" in d["report"]


def test_cli_parity_refuses_without_a_real_node(monkeypatch, tmp_path) -> None:
    import localnet_lite.cli as cli

    monkeypatch.setattr(cli, "_require_sdk", lambda: None)
    monkeypatch.setattr("localnet_lite.real.rpc_ready", lambda *_a, **_k: False)
    monkeypatch.setenv("LNL_HOME", str(tmp_path))
    r = runner.invoke(
        app,
        ["parity", str(ROOT / "scenarios" / "basic.yaml"), "--real-endpoint", "ws://127.0.0.1:1"],
        env={"COLUMNS": "200"},
    )
    assert r.exit_code == 2 and "No Real-mode node answers" in r.output


def test_added_subnets_pools_are_compared_too() -> None:
    lite, real = aligned_pair()
    for side, tao in ((lite, 2032), (real, 2033)):
        side["observed"]["other_pools"] = {"rival": {"tao_in": tao, "alpha_in": 1968}}
    rep = parity.compare(lite, real)
    assert any(f.what == "pool of rival's subnet: tao_in" for f in rep.differences)
    assert any(f.what == "pool of rival's subnet: alpha_in" for f in rep.matches)
