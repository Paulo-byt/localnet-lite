"""End to end: the reference subnet on Lite mode, as separate OS processes (needs the SDK).

lnl up -> owner creates and activates the subnet -> the miner registers, publishes its
address and serves -> the validator finds the miner, scores it and sets weights -> lnl down.
Also enforces the Lite budgets and rule b (nothing left running), and that nothing is
written to the home directory (e.g. ~/.bittensor).
"""

from __future__ import annotations

import pytest

pytest.importorskip("bittensor")

from examples.reference_subnet.run_lite import run

LITE_BUDGET_MB = 1536  # chain + 1 miner + 1 validator (README / ARCHITECTURE target)


def test_reference_subnet_end_to_end_on_lite() -> None:
    out = run(rounds=2, block_time=0.02)
    assert out["netuid"] == 2, out  # as on the official localnet (0 and 1 exist at genesis)
    assert "serving http://" in out["miner"], out
    assert out["validator_exit"] == 0, out["validator"]
    assert out["rounds_with_weights_set"] == 2, out["validator"]
    assert out["lnl_up_seconds"] < 10, out
    assert out["leftover_processes"] == [], out
    assert out["home_writes"] == [], out
    assert out["peak_concurrent_mb"] < LITE_BUDGET_MB, out["peak_rss_mb"]
    print({k: out[k] for k in ("peak_rss_mb", "peak_sum_mb", "peak_concurrent_mb")})
