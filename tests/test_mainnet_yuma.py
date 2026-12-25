"""Mainnet accuracy (Phase 8C, C4): every stored mainnet epoch replays through Lite's Yuma and
matches what mainnet stored, value for value. Offline: the fixtures were captured read-only by
.github/workflows/mainnet-capture.yml, on 5 Dec 2026 (runtime 498, tests/fixtures/mainnet) and
on 25 Dec 2026 (runtime 602, tests/fixtures/mainnet-2026-12-25); each capture.json says when."""

from __future__ import annotations

import collections
import gzip
import importlib.util
import json
from pathlib import Path

import pytest

from localnet_lite import replay

_spec = importlib.util.spec_from_file_location(
    "mainnet_replay", Path(__file__).resolve().parents[1] / "tools" / "mainnet_replay.py"
)
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mainnet"
CAPTURES = [FIXTURES, FIXTURES.parent / "mainnet-2026-12-25"]


def _paths(folder: Path) -> list[Path]:
    return sorted(folder.glob("sn*.json.gz"), key=lambda p: int(p.name[2:].split(".")[0]))


PATHS = [p for c in CAPTURES for p in _paths(c)]


def _id(p: Path) -> str:
    return f"{p.parent.name}/{p.name.split('.')[0]}"


def load(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes()))


@pytest.mark.parametrize("path", PATHS, ids=_id)
def test_the_epoch_replays_exactly(path: Path) -> None:
    fx = load(path)
    rep = replay.compare(fx)
    wrong = {k: (f.equal, f.compared, f.diffs) for k, f in rep.fields.items() if not f.exact}
    assert not wrong, f"subnet {rep.netuid} at block {rep.epoch_block}: {wrong} {rep.notes}"
    assert rep.fields and all(f.compared for f in rep.fields.values())
    # every emission reproduced by one recovered budget (0 when the epoch paid nothing)
    assert rep.budget is not None and (rep.budget > 0 or not any(fx["outputs"]["emission"]))


@pytest.mark.parametrize("folder", CAPTURES, ids=lambda f: f.name)
def test_the_capture_covers_mainnet(folder: Path) -> None:
    """At least 30 subnets (the brief's minimum; the capture took every one), every
    consensus variant mainnet runs, compact, and dated with block and runtime version."""
    meta = json.loads((folder / "capture.json").read_text(encoding="utf-8"))
    paths = _paths(folder)
    assert len(paths) >= 30 and len(paths) == meta["captured"] and not meta["failed"]
    total = sum(p.stat().st_size for p in folder.iterdir())
    assert total < 20 * 1024 * 1024, total
    variants = collections.Counter()
    for p in paths:
        fx = load(p)
        assert fx["format"] == 1 and fx["spec_version"] == meta["spec_version"]
        assert fx["captured_at"] and fx["epoch_block"] > 0
        variants[replay.variant(fx)] += 1
        variants["several mechanisms"] += fx["params"]["mechanisms"] > 1
        variants["commit-reveal on"] += fx["params"]["commit_reveal"]
    for v in ("Yuma (classic bonds)", "Yuma3", "Yuma3 + liquid alpha", "Null"):
        assert variants[v] > 0, v
    assert variants["several mechanisms"] > 0 and variants["commit-reveal on"] > 0


def test_a_changed_value_is_caught() -> None:
    """The comparison is not vacuous: one stored value off by one is reported."""
    fx = load(PATHS[0])
    fx["outputs"]["dividends"] = list(fx["outputs"]["dividends"])
    u = max(range(len(fx["outputs"]["dividends"])), key=lambda i: fx["outputs"]["dividends"][i])
    fx["outputs"]["dividends"][u] += 1
    rep = replay.compare(fx)
    assert not rep.exact and rep.fields["dividends"].equal == rep.fields["dividends"].compared - 1


def _sample() -> list[Path]:
    """Every variant, a two-mechanism subnet, and every tenth fixture."""
    chosen, seen = [], set()
    for i, p in enumerate(PATHS):
        fx = load(p)
        key = (replay.variant(fx), fx["params"]["mechanisms"] > 1)
        if key not in seen or i % 10 == 0:
            seen.add(key)
            chosen.append(p)
    return chosen


@pytest.mark.parametrize("path", _sample(), ids=_id)
def test_the_independent_values_do_not_depend_on_the_budget(path: Path) -> None:
    """The budget is recovered from the chain's stored emissions, so a reviewer may ask if
    the comparison is circular. Most of it can't be: run the same epoch with a budget of 1
    rao and of a million alpha, and every value classed independent comes out the same; only
    emission changes."""
    from localnet_lite.lite import yuma

    fx = load(path)
    for m in range(fx["params"]["mechanisms"]):
        a = yuma.epoch(replay.epoch_input(fx, m, rao=1, mining=1, dividend=0))
        b = yuma.epoch(
            replay.epoch_input(fx, m, rao=10**15, mining=4 * 10**14, dividend=6 * 10**14)
        )
        for name in ("incentive", "consensus", "dividends", "validator_trust", "active",
                     "new_validator_permit", "stake_weight", "bonds"):  # fmt: skip
            assert getattr(a, name) == getattr(b, name), name
        assert a.combined_emission != b.combined_emission or not any(b.combined_emission)


def test_what_each_value_depends_on() -> None:
    assert tool.dependence("incentive", 1) == tool.INDEPENDENT
    assert tool.dependence("mech 1 bonds", 2) == tool.INDEPENDENT
    assert tool.dependence("dividends", 1) == tool.INDEPENDENT
    assert tool.dependence("dividends", 2) == tool.BUDGET  # folded by budget shares
    assert tool.dependence("emission", 1) == tool.BUDGET
    assert tool.dependence("miner emission (event)", 1) == tool.EVENT_TOTAL
