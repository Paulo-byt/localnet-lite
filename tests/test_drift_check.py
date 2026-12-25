"""The chain-call trace comparison (Upstream watch's trace job, which replaced the weekly
latest-SDK drift job): it must catch added, removed and renamed calls.

Needs the SDK (drift_check imports it); runs in CI's sdk jobs on every OS.
"""

from __future__ import annotations

import pytest

pytest.importorskip("bittensor")

from examples.reference_subnet.drift_check import call_sets, diff, stored


def test_stored_trace_call_set() -> None:
    sets = call_sets(stored()["workload"]["sequence"])
    assert {k: len(v) for k, v in sets.items()} == {
        "methods": 18,
        "storage reads": 15,
        "runtime APIs": 1,
        "transactions": 7,
    }
    assert "SubtensorModule.SubnetLocked" in sets["storage reads"]
    assert "decode_scale" in sets["methods"]


def test_identical_call_sets_have_no_diff() -> None:
    seq = stored()["workload"]["sequence"]
    assert diff(call_sets(seq), call_sets(list(reversed(seq)) + seq)) == []  # order, counts


def test_added_removed_and_renamed_are_reported() -> None:
    seq = [tuple(x) for x in stored()["workload"]["sequence"]]
    changed = [x for x in seq if x[1] != "SubtensorModule.Burn"]  # a read disappears
    changed.append(("query", "SubtensorModule.BurnV2", "miner"))  # ... renamed
    changed.append(("get_block", "", "validator"))  # a new method
    changed = [
        ("compose", "SubtensorModule.set_weights_v2", r)
        if t == "SubtensorModule.set_mechanism_weights"
        else (m, t, r)
        for m, t, r in changed
    ]
    lines = diff(call_sets(seq), call_sets(changed))
    assert "+ methods: get_block" in lines
    assert "+ storage reads: SubtensorModule.BurnV2" in lines
    assert "- storage reads: SubtensorModule.Burn" in lines
    assert "+ transactions: SubtensorModule.set_weights_v2" in lines
    assert "- transactions: SubtensorModule.set_mechanism_weights" in lines
    assert len(lines) == 5


def test_close_is_ignored() -> None:
    seq = [tuple(x) for x in stored()["workload"]["sequence"]]
    assert diff(call_sets(seq), call_sets([*seq, ("close", "", "validator")])) == []
