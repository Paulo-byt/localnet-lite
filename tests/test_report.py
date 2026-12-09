"""`lnl scenario report` (Phase 8D, Part C): the GitHub Action's per-neuron report, its
`lnl why` explanations and the incentive diff against a base report."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from localnet_lite import report

ROOT = Path(__file__).resolve().parents[1]
SC = ROOT / "scenarios"
runner = CliRunner()


def fake(name: str, **incentives: float) -> dict:
    return {
        "version": 1,
        "localnet_lite": "0.0.0",
        "fork": None,
        "passed": True,
        "scenarios": [
            {
                "name": name, "file": f"{name}.yaml", "passed": True, "netuid": 2, "block": 121,
                "failed_step": None, "fatal": None,
                "neurons": {
                    r: {"uid": i, "incentive": v, "dividends": 0.0, "emission_rao": 0}
                    for i, (r, v) in enumerate(incentives.items())
                },
            }
        ],
    }  # fmt: skip


def test_diff_lists_changed_new_and_gone_neurons() -> None:
    base = fake("s", owner=0.0, m1=0.5, m2=0.5, old=0.1)
    now = fake("s", owner=0.0, m1=0.7, m2=0.3, new=0.0)
    assert report.diff(now, base) == {
        "s": {
            "m1": {"base": 0.5, "now": 0.7},
            "m2": {"base": 0.5, "now": 0.3},
            "new": {"base": None, "now": 0.0},
            "old": {"base": 0.1, "now": None},
        }
    }
    assert report.diff(base, base) == {}
    text = report.markdown(now, base, "main")
    assert "### Incentive changes against main" in text
    assert "| s | m1 | 0.5000 | 0.7000 | +0.2000 |" in text and text.isascii()
    assert "| s | new | - | 0.0000 | new |" in text and "| s | old | 0.1000 | - | gone |" in text
    assert "No neuron's incentive changed." in report.markdown(base, base)
    assert "Incentive changes" not in report.markdown(base)  # no base: no diff section


@pytest.fixture
def sdk(tmp_path, monkeypatch):
    pytest.importorskip("bittensor")
    monkeypatch.setenv("BTCLI_TOKEN_SYMBOLS_CACHE", str(tmp_path / "symbols.json"))
    return tmp_path


def test_a_report_explains_every_zero(sdk) -> None:
    r = report.build([SC / "many_miners.yaml", SC / "no_permit_validator.yaml"])
    assert r["passed"] and [s["name"] for s in r["scenarios"]] == [
        "many_miners",
        "no_permit_validator",
    ]
    mm = r["scenarios"][0]["neurons"]
    shares = [mm[m]["incentive"] for m in ("m1", "m2", "m3", "m4")]
    assert shares == pytest.approx([0.5, 0.3, 0.15, 0.05], abs=1e-4)  # u16 fractions
    assert sum(x["emission_rao"] for x in mm.values()) > 0
    for s in r["scenarios"]:
        for role, x in s["neurons"].items():
            assert ("why" in x) == (x["incentive"] == 0), role
    v = r["scenarios"][1]["neurons"]["validator"]
    assert "Why uid 2" in v["why"]
    # printable on any console (Windows' cp1252 included): the whys and the diff are ASCII
    assert report.markdown(r, fake("many_miners", m1=0.5)).isascii()
    # the same every run (blocks on demand)
    again = report.build([SC / "many_miners.yaml"])
    assert again["scenarios"][0]["neurons"] == r["scenarios"][0]["neurons"]


def test_the_cli_writes_the_report_and_fails_on_a_failed_scenario(sdk) -> None:
    from localnet_lite.cli import app

    bad = sdk / "bad.yaml"
    text = (SC / "no_permit_validator.yaml").read_text(encoding="utf-8")
    bad.write_text(
        text.replace("name: no_permit_validator", "name: bad").replace(
            "expect: {error: NeuronNoValidatorPermit}", "expect: {error: NotTheRightError}"
        ),
        encoding="utf-8",
    )
    base = sdk / "base.json"
    base.write_text(json.dumps(fake("basic", owner=0.0, miner=0.5)), encoding="utf-8")
    out, md = sdk / "r.json", sdk / "r.md"
    args = ["scenario", "report", str(SC / "basic.yaml"), str(bad), "--json", str(out),
            "--markdown", str(md), "--base", str(base), "--base-label", "main"]  # fmt: skip
    r = runner.invoke(app, args, env={"COLUMNS": "200", "NO_COLOR": "1"})
    assert r.exit_code == 1, r.output
    data = json.loads(out.read_text(encoding="utf-8"))
    assert not data["passed"] and data["scenarios"][0]["passed"]
    assert "NotTheRightError" in data["scenarios"][1]["failed_step"]
    summary = md.read_text(encoding="utf-8")
    assert "### bad: **FAILED**" in summary
    assert "| basic | miner | 0.5000 | 1.0000 | +0.5000 |" in summary
    assert "scenario bad FAILED" in r.output


def test_a_bad_base_report_is_refused(sdk, tmp_path) -> None:
    from localnet_lite.cli import app

    base = tmp_path / "base.json"
    base.write_text('{"version": 99}', encoding="utf-8")
    r = runner.invoke(app, ["scenario", "report", str(SC / "basic.yaml"), "--base", str(base)])
    assert r.exit_code == 2 and "not a localnet-lite report" in " ".join(r.output.split())
