"""demo.ps1 -Fork keeps its warp inside the activity cutoff, so every mainnet stand-in
validator is still active on camera (scripts/fork_margin.py)."""

from __future__ import annotations

import gzip
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("fm", ROOT / "scripts" / "fork_margin.py")
fm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fm)
FX = json.loads(gzip.decompress((ROOT / "tests/fixtures/mainnet/sn64.json.gz").read_bytes()))


def test_the_demo_warp_stays_inside_the_cutoff() -> None:
    b = FX["epoch_block"]
    m = fm.margin(FX, b, 361)
    assert m["cutoff"] == 5000  # 13,889 x 360 / 1000
    # the earliest-updated active stand-in validator last set weights 242 blocks before B
    assert m["left"] == 4758 and m["warp"] == 361
    assert "turns inactive 5,000 blocks (the activity cutoff) after its last update" in m["line"]
    assert "keeps them all active" in m["line"]


def test_a_warp_is_shortened_near_the_cutoff() -> None:
    b = FX["epoch_block"]
    assert fm.margin(FX, b + 4300, 361)["warp"] == 4758 - 4300 - fm.SAFETY
    assert fm.margin(FX, b + 4700, 361)["warp"] == 0


def test_after_the_warp_every_stand_in_validator_is_still_active() -> None:
    """The demo's warp, replayed in-process: the validators active in mainnet's epoch are
    still active in Lite's next epoch."""
    from localnet_lite.lite import fork
    from localnet_lite.lite.defaults import load_defaults
    from localnet_lite.lite.state import Chain

    c = Chain(load_defaults())
    fork.load(c, FX)
    before = {u for u, a in enumerate(FX["outputs"]["active"]) if a}
    c.op_warp(fm.margin(FX, c.head, 361)["warp"])
    sn = c.subnets[FX["netuid"]]
    permitted = {u for u in before if FX["outputs"]["validator_permit"][u]}
    assert permitted and all(sn.neurons[u].active for u in permitted)
