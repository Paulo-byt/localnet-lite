"""demo.ps1 step 6: every line of the CI parity summary has a result, in plain words."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("ps", ROOT / "scripts" / "parity_summary.py")
ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ps)

SCENARIO = "Scenario basic\nResult: 41 matching, 0 differing, 1 expected differences -> PARITY\n"
STAKING = "Result: 53 matching, 4 differing, 3 expected differences -> DIFFERENCES FOUND\n"
COMPAT = "ok   subnet 0: Tempo: real 100 | lite 100\nok   subnet 1: Tempo: real 100 | lite 100\n"
CRV3 = '{"set_weights": true}\n{"t": 1.0, "commits": 0}\nREVEALED after 1 s: [[1, 65535]]\n'


def artifact(tmp_path: Path, **reports: str) -> Path:
    for name, text in reports.items():  # crv3_lite -> parity-crv3-lite.txt
        path = tmp_path / f"parity-{name.replace('crv3_', 'crv3-')}.txt"
        path.write_text(text, encoding="utf-8")
    return tmp_path


def scenarios(tmp_path: Path) -> Path:
    d = tmp_path / "scenarios"
    d.mkdir()
    (d / "basic.yaml").write_text("name: basic\n", encoding="utf-8")
    (d / "staking.yaml").write_text("name: staking\nparity_known_gap: B12\n", encoding="utf-8")
    return d


def test_the_ci_artifact_as_it_is_now(tmp_path) -> None:
    art = tmp_path / "art"
    art.mkdir()
    artifact(
        art,
        basic=SCENARIO,
        staking=STAKING,
        compat=COMPAT + "PARITY\n",
        crv3_lite=CRV3,
        crv3_real=CRV3.replace("1 s", "0 s"),
    )
    lines = ps.summary(art, scenarios(tmp_path))
    names = [ln.split("  ")[0].strip() for ln in lines]
    assert names == [
        "basic",
        "staking",
        "SDK calls used by real subnets",
        "commit-reveal probe, Lite",
        "commit-reveal probe, Real",
    ]
    assert lines[0].endswith("-> PARITY")
    assert lines[1].endswith("DIFFERENCES FOUND  (documented gap: LIMITATIONS.md B12)")
    assert lines[2].endswith("PARITY (2 of 2 checks match)")
    assert lines[3].endswith("weights committed, then revealed after 1 s")
    assert lines[4].endswith("weights committed, then revealed after 0 s")
    # the bug: no line may be a bare name
    assert all(ln[ps.WIDTH :].strip() for ln in lines)


@pytest.mark.parametrize(
    ("name", "text", "want"),
    [
        ("compat", COMPAT + "1 DIFFERENCES\n", "DIFFERENCES (1 of 3 checks differ)"),
        ("compat", COMPAT, ps.NO_RESULT),  # cut off before its verdict
        ("crv3_real", '{"set_weights": true}\nNOT REVEALED within 300 s\n', "FAILED: not revealed"),
        ("crv3_lite", "", ps.NO_RESULT),
        ("basic", "Scenario basic\nTraceback (most recent call last):\n", ps.NO_RESULT),
    ],
)
def test_failures_and_truncated_reports_still_say_something(tmp_path, name, text, want) -> None:
    art = tmp_path / "art"
    art.mkdir()
    artifact(art, **{name: text})
    (line,) = ps.summary(art, scenarios(tmp_path))
    assert want in line


def test_differences_without_a_documented_gap_are_not_excused(tmp_path) -> None:
    art = tmp_path / "art"
    art.mkdir()
    artifact(art, basic=STAKING)
    (line,) = ps.summary(art, scenarios(tmp_path))
    assert line.endswith("DIFFERENCES FOUND")


def test_cli(tmp_path, capsys) -> None:
    artifact(tmp_path, compat=COMPAT + "PARITY\n")
    assert ps.main([str(tmp_path)]) == 0
    assert "SDK calls used by real subnets" in capsys.readouterr().out
    assert ps.main([]) == 2
