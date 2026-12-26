"""After `lnl fork` and `lnl warp`, a subnet keeps its own epoch (0.4.0 fork/warp check).

One subnet per epoch branch in the 25 Dec 2026 capture (Null, classic Yuma, Yuma3, Yuma3 with
liquid alpha; one and several mechanisms): forked, warped past one epoch, then checked that
Lite's own epoch ran the same branch as mainnet's, and that `lnl why` explains it as such.
Before this, a forked Null subnet stored no consensus type, so a warp ran Yuma on it."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from localnet_lite import replay, warp, why
from localnet_lite.lite import fork
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import Chain

CAPTURE = Path(__file__).resolve().parent / "fixtures" / "mainnet-2026-12-25"


def load(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes()))


def branches() -> list[tuple[str, Path]]:
    """The lowest netuid of each (variant, several mechanisms) branch in the capture."""
    first: dict[tuple[str, bool], tuple[int, Path]] = {}
    for p in CAPTURE.glob("sn*.json.gz"):
        fx = load(p)
        key = (replay.variant(fx), fx["params"]["mechanisms"] > 1)
        net = int(fx["netuid"])
        if key not in first or net < first[key][0]:
            first[key] = (net, p)
    return [
        (f"{v}{', mechanisms' if multi else ''} (sn{net})", p)
        for (v, multi), (net, p) in sorted(first.items())
    ]


BRANCHES = branches()


def test_the_capture_has_every_branch() -> None:
    names = " ".join(n for n, _ in BRANCHES)
    for v in ("Null", "Yuma (classic bonds)", "Yuma3", "Yuma3 + liquid alpha"):
        assert v in names, v
    assert "mechanisms" in names


@pytest.mark.parametrize("path", [p for _, p in BRANCHES], ids=[n for n, _ in BRANCHES])
def test_warp_keeps_the_subnets_own_epoch(path: Path) -> None:
    fx = load(path)
    p, net = fx["params"], int(fx["netuid"])
    null = p["consensus"] == "Null"
    c = Chain(load_defaults())
    fork.load(c, fx)
    sn = c.subnets[net]
    assert sn.params["SubnetEpochConsensus"] == p["consensus"]

    warp.run(lambda op, **kw: getattr(c, f"op_{op}")(**kw), int(p["tempo"]) + 1)
    at, inps, *_ = sn.epoch_log[-1]
    assert at > fx["epoch_block"]  # Lite's own epoch, not the captured one
    for inp in inps:
        assert inp.null == null
        assert inp.yuma3 == bool(p["yuma3"])
        assert (inp.liquid_alpha is not None) == bool(p["yuma3"] and p["liquid_alpha"])

    mech = 0 if p["mechanisms"] > 1 else None
    r = c.op_why(net, 0, mechanism=mech)
    assert r["source"].startswith("Lite's own epoch")
    expected = "Null" if null else ("Yuma3" if p["yuma3"] else "Yuma")
    assert r["consensus_type"] == expected
    text = why.render(r)
    assert ("Null consensus: uid" in text) == null
    if null:  # one elected validator: the highest stake, and the only permit
        permits = [x.uid for x in sn.neurons if x.validator_permit]
        assert permits == [r["null_winner"]]
