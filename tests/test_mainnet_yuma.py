"""Mainnet accuracy (Phase 8C, C4): every stored mainnet epoch replays through Lite's Yuma and
matches what mainnet stored, value for value. Offline: the fixtures were captured read-only by
.github/workflows/mainnet-capture.yml (tests/fixtures/mainnet/capture.json says when)."""

from __future__ import annotations

import collections
import gzip
import json
from pathlib import Path

import pytest

from localnet_lite import replay

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mainnet"
PATHS = sorted(FIXTURES.glob("sn*.json.gz"), key=lambda p: int(p.name[2:].split(".")[0]))


def load(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes()))


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.name.split(".")[0])
def test_the_epoch_replays_exactly(path: Path) -> None:
    fx = load(path)
    rep = replay.compare(fx)
    wrong = {k: (f.equal, f.compared, f.diffs) for k, f in rep.fields.items() if not f.exact}
    assert not wrong, f"subnet {rep.netuid} at block {rep.epoch_block}: {wrong} {rep.notes}"
    assert rep.fields and all(f.compared for f in rep.fields.values())
    # every emission reproduced by one recovered budget (0 when the epoch paid nothing)
    assert rep.budget is not None and (rep.budget > 0 or not any(fx["outputs"]["emission"]))


def test_the_capture_covers_mainnet() -> None:
    """At least 30 subnets (the brief's minimum; the capture took every one), every
    consensus variant mainnet runs, compact, and dated with block and runtime version."""
    meta = json.loads((FIXTURES / "capture.json").read_text(encoding="utf-8"))
    assert len(PATHS) >= 30 and len(PATHS) == meta["captured"] and not meta["failed"]
    total = sum(p.stat().st_size for p in FIXTURES.iterdir())
    assert total < 20 * 1024 * 1024, total
    variants = collections.Counter()
    for p in PATHS:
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
