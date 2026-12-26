"""Scenario files: the shipped ones validate, bad ones fail with a readable message (no SDK)."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from localnet_lite.cli import app
from localnet_lite.scenario import (
    RegisterSubnet,
    Scenario,
    ScenarioError,
    SetWeights,
    load,
)

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = sorted((ROOT / "scenarios").glob("*.yaml"))
runner = CliRunner()


def test_the_three_scenarios_ship() -> None:
    assert {p.stem for p in SHIPPED} >= {"basic", "many_miners", "no_permit_validator"}


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.stem)
def test_shipped_scenarios_validate(path: Path) -> None:
    sc = load(path)
    assert sc.name == path.stem
    assert isinstance(sc.steps[0], RegisterSubnet)


def test_basic_follows_the_reference_workload() -> None:
    sc = load(ROOT / "scenarios" / "basic.yaml")
    assert [s.action for s in sc.steps] == [
        "register_subnet",
        "register",
        "start_call",
        "set_hyperparameter",
        "serve_axon",
        "set_weights",
        "wait_blocks",
        "wait_epochs",
    ]
    assert sc.owner == "owner" and sc.roles == {"owner": "charlie", "miner": "bob"}


def test_no_permit_expects_the_captured_error() -> None:
    sc = load(ROOT / "scenarios" / "no_permit_validator.yaml")
    refused = [s for s in sc.steps if isinstance(s, SetWeights) and s.as_ == "validator"]
    assert refused[0].expect.error == "BadRequest"  # v602 pool code for no permit
    assert not refused[0].expect.success


BASE = {
    "name": "t",
    "roles": {"owner": "charlie", "miner": "bob"},
    "steps": [{"action": "register_subnet", "as": "owner"}],
}


def _with(**changes) -> dict:
    return {**BASE, **changes}


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (_with(steps=[{"action": "register", "as": "miner"}]), "first step must be"),
        (
            _with(steps=[*BASE["steps"], {"action": "register", "as": "nobody"}]),
            "unknown role 'nobody'",
        ),
        (
            _with(
                steps=[
                    *BASE["steps"],
                    {"action": "set_weights", "as": "owner", "weights": {"ghost": 1}},
                ]
            ),
            "unknown role 'ghost'",
        ),
        (_with(roles={"owner": "charlie", "other": "charlie"}), "own dev account"),
        (_with(roles={"owner": "mallory"}), "roles.owner"),
        (_with(steps=[*BASE["steps"], {"action": "fly", "as": "owner"}]), "steps.1"),
        (_with(steps=[*BASE["steps"], *BASE["steps"]]), "only one `register_subnet`"),
        (_with(surprise=1), "surprise"),
        (
            _with(
                steps=[
                    *BASE["steps"],
                    {"action": "start_call", "as": "owner", "expect": {"error": "not a name"}},
                ]
            ),
            "expect.error",
        ),
        (
            _with(steps=[*BASE["steps"], {"action": "serve_axon", "as": "miner", "port": 0}]),
            "port",
        ),
        (
            _with(
                steps=[
                    *BASE["steps"],
                    {
                        "action": "set_hyperparameter",
                        "as": "owner",
                        "name": "tempo",
                        "value": False,
                    },
                ]
            ),
            "name",
        ),
    ],
)
def test_invalid_scenarios_are_refused_readably(tmp_path, data, message) -> None:
    import yaml

    f = tmp_path / "bad.yaml"
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ScenarioError) as e:
        load(f)
    assert message in str(e.value) and str(f) in str(e.value)


def test_not_yaml_and_missing_file(tmp_path) -> None:
    f = tmp_path / "x.yaml"
    f.write_text("steps: [unclosed", encoding="utf-8")
    with pytest.raises(ScenarioError, match="not valid YAML"):
        load(f)
    f.write_text("- just a list", encoding="utf-8")
    with pytest.raises(ScenarioError, match="expected a mapping"):
        load(f)
    with pytest.raises(ScenarioError):
        load(tmp_path / "missing.yaml")


def test_model_accepts_the_python_name_too() -> None:
    sc = Scenario.model_validate({**BASE, "steps": [{"action": "register_subnet", "as_": "owner"}]})
    assert sc.owner == "owner"


def test_cli_scenario_check(tmp_path) -> None:
    r = runner.invoke(app, ["scenario", "check", str(ROOT / "scenarios" / "basic.yaml")])
    assert r.exit_code == 0 and "valid" in r.output
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\nroles: {}\nsteps: []\n", encoding="utf-8")
    r = runner.invoke(app, ["scenario", "check", str(bad)])
    assert r.exit_code == 2 and "invalid scenario" in r.output


def test_epoch_target_counts_from_the_weights_block() -> None:
    from localnet_lite.scenario import epoch_target

    # epochs at ..., 100, 110, 120, ...; weights landed at 103 -> next epochs 110, 120
    assert epoch_target(100, 10, 103, 1) == 110
    assert epoch_target(100, 10, 103, 2) == 120
    # weights in an epoch block count from the next epoch (the epoch runs first)
    assert epoch_target(100, 10, 110, 1) == 120
    # the chain may already be past several epochs since `last` was read
    assert epoch_target(80, 10, 103, 2) == 120


def test_add_subnet_needs_a_role_other_than_the_owner() -> None:
    base = {"name": "x", "roles": {"owner": "charlie", "rival": "eve"}}
    ok = Scenario.model_validate(base | {"steps": [
        {"action": "register_subnet", "as": "owner"}, {"action": "add_subnet", "as": "rival"},
        {"action": "start_call", "as": "rival"}]})  # fmt: skip
    assert ok.subnet_owners == ["rival"]
    with pytest.raises(ValueError, match="other than the owner"):
        Scenario.model_validate(base | {"steps": [
            {"action": "register_subnet", "as": "owner"},
            {"action": "add_subnet", "as": "owner"}]})  # fmt: skip
