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


def crv3(commit: int, reveal: int, due: int, exact: bool = True) -> str:
    """A probe report, its last line made by the probe's own `verdict`."""
    from .test_crv3 import _probe

    line = _probe().verdict(commit, reveal, due, 1, 10, [[1, 65535]], exact)
    return '{"set_weights": true}\n{"t": 0.0, "commits": 1}\n' + line + "\n"


CRV3 = crv3(114, 117, 117)  # Lite: committed 3 blocks before its epoch ended
CRV3_REAL = crv3(1262, 1270, 1270)  # Real: 8 blocks before


def artifact(tmp_path: Path, **reports: str) -> Path:
    for name, text in reports.items():  # crv3_lite -> parity-crv3-lite.txt
        path = tmp_path / f"parity-{name.replace('crv3_', 'crv3-').replace('why_', 'why-')}.txt"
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
        crv3_real=CRV3_REAL,
    )
    lines = ps.summary(art, scenarios(tmp_path))
    names = [ln.split("  ")[0].strip() for ln in lines]
    assert names == [
        "basic",
        "staking",
        "SDK calls used by real subnets",
        "commit-reveal probe, Lite",
        "commit-reveal probe, Real",
        "commit-reveal, Lite vs Real",
    ]
    assert lines[0].endswith("-> PARITY")
    assert lines[1].endswith("DIFFERENCES FOUND  (documented gap: LIMITATIONS.md B12)")
    assert lines[2].endswith("PARITY (2 of 2 checks match)")
    assert lines[3].endswith(
        "committed at block 114, revealed at block 117 (3 blocks later): due then, at the end"
        " of the commit's epoch (reveal period 1 epoch of 10 blocks)"
    )
    assert "committed at block 1262, revealed at block 1270 (8 blocks later): due then" in lines[4]
    assert "both on time" in lines[5] and "where in its epoch each commit landed" in lines[5]
    assert not any(" s" in ln.split("  ")[-1].replace("blocks", "") for ln in lines[3:])
    # the bug: no line may be a bare name
    assert all(ln[ps.WIDTH :].strip() for ln in lines)


@pytest.mark.parametrize(
    ("name", "text", "want"),
    [
        ("compat", COMPAT + "1 DIFFERENCES\n", "DIFFERENCES (1 of 3 checks differ)"),
        ("compat", COMPAT, ps.NO_RESULT),  # cut off before its verdict
        (
            "crv3_real",
            "NOT REVEALED within 300 s: committed at block 5, due at block 10\n",
            "FAILED: not revealed within 300 s: committed at block 5, due at block 10",
        ),
        ("crv3_lite", crv3(114, 120, 117), "3 blocks after its due block 117 (reveal period"),
        ("crv3_lite", crv3(114, 117, 117, exact=False), "revealed by block 117 (3 blocks later)"),
        ("crv3_lite", "REVEALED after 0 s: [(1, 65535)]\n", "this older report has no block"),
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


def test_a_late_reveal_is_named_in_the_comparison(tmp_path) -> None:
    art = tmp_path / "art"
    art.mkdir()
    artifact(art, crv3_lite=crv3(114, 120, 117), crv3_real=CRV3_REAL)
    *_, why = ps.summary(art, scenarios(tmp_path))
    assert why.endswith("same rule; Lite revealed after the due block, waiting for its drand pulse")


@pytest.mark.parametrize("n", [0, 3])
def test_the_pool_retries_used_are_in_the_line(tmp_path, n) -> None:
    """Phase 8C: the probe logs how many SetWeights retries the pool flake (U5) cost."""
    art = tmp_path / "art"
    art.mkdir()
    report = CRV3_REAL.replace('{"set_weights": true}', f'{{"set_weights": true, "retries": {n}}}')
    artifact(art, crv3_real=report)
    (line,) = ps.summary(art, scenarios(tmp_path))
    assert line.endswith(f"[pool retries: {n}]")
    assert ps.crv3_retries(report) == n and ps.crv3_retries(CRV3_REAL) is None


def test_the_probe_allows_ten_attempts() -> None:
    from .test_crv3 import _probe

    assert _probe().MAX_ATTEMPTS == 10


@pytest.mark.parametrize(
    ("text", "want"),
    [
        (2 * "  This replay matches what the chain stored (incentive 4/4, dividends 4/4).\n",
         "replay matches the chain (incentive 4/4, dividends 4/4)"),
        ("  This replay matches what the chain stored (incentive 4/4).\n"
         "  This replay DIFFERS from what the chain stored (incentive 3/4, dividends 4/4).\n",
         "DIFFERS: incentive 3/4, dividends 4/4"),
        ("Traceback (most recent call last):\n", ps.NO_RESULT),
    ],
)  # fmt: skip
def test_lnl_why_on_real(tmp_path, text, want) -> None:
    """Phase 8C: `lnl why --real` replays an epoch of the official localnet; the CI summary
    says whether the replay matched what the chain stored."""
    art = tmp_path / "art"
    art.mkdir()
    artifact(art, why_real=text)
    (line,) = ps.summary(art, scenarios(tmp_path))
    assert line.startswith("lnl why on Real, replayed") and line.endswith(want)


def test_cli(tmp_path, capsys) -> None:
    artifact(tmp_path, compat=COMPAT + "PARITY\n")
    assert ps.main([str(tmp_path)]) == 0
    assert "SDK calls used by real subnets" in capsys.readouterr().out
    assert ps.main([]) == 2
