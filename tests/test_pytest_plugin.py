"""The pytest plugin (Phase 8D, Part B): lite_chain, lite_client and dev_wallet in a
project's own tests, found through the `pytest11` entry point with no conftest."""

from __future__ import annotations

import subprocess
import sys

import pytest

pytest_plugins = ["pytester"]

USE = """
import asyncio
import bittensor as bt


def test_a_subnet_that_pays_its_miner(lite_chain, lite_client, dev_wallet):
    owner, miner = dev_wallet("charlie"), dev_wallet("bob")
    net = int(lite_client.execute(bt.RegisterSubnet(), owner).data["netuid"])
    lite_client.execute(bt.StartCall(netuid=net), owner).raise_for_failure()
    lite_client.execute(bt.BurnedRegister(netuid=net), miner).raise_for_failure()
    limit = lite_client.query(bt.storage.SubtensorModule.WeightsSetRateLimit, [net])
    lite_chain.advance(int(limit) + 1)
    weights = bt.SetWeights(netuid=net, uids=[1], weights=[1.0])
    assert lite_client.execute(weights, owner).success
    tempo = int(lite_client.query(bt.storage.SubtensorModule.Tempo, [net]))
    lite_chain.warp(2 * tempo)
    assert lite_client.subnets.metagraph(net).neurons[1].incentive == 1.0
    why = lite_chain.why(1, net)
    assert why["incentive"] == 1.0 and "uid 1" in str(why)


def test_an_async_test_awaits_the_client(lite_chain, lite_client, dev_wallet):
    async def main():
        client = await lite_client
        r = await client.execute(bt.RegisterSubnet(), dev_wallet())
        await client.close()
        return r.success

    assert asyncio.run(main())
"""

SCOPED = """
import pytest

heads = []


@pytest.mark.parametrize("n", [1, 2])
def test_same_chain(lite_chain, n):
    lite_chain.advance(5)
    heads.append(lite_chain.head)
    assert lite_chain.head == 5 * n
"""


def run(pytester: pytest.Pytester, *args: str) -> pytest.RunResult:
    return pytester.runpytest_subprocess("-p", "no:cacheprovider", *args, timeout=300)


@pytest.fixture(autouse=True)
def local_symbols(tmp_path, monkeypatch):
    monkeypatch.setenv("BTCLI_TOKEN_SYMBOLS_CACHE", str(tmp_path / "symbols.json"))
    monkeypatch.delenv("LNL_MODE", raising=False)  # the fixtures need no mode


def test_the_fixtures_in_a_project_test(pytester: pytest.Pytester) -> None:
    pytest.importorskip("bittensor")
    pytester.makepyfile(test_subnet=USE)
    run(pytester).assert_outcomes(passed=2)


def test_the_chain_scope_is_configurable(pytester: pytest.Pytester) -> None:
    pytest.importorskip("bittensor")
    pytester.makepyfile(test_scoped=SCOPED)
    pytester.makeini("[pytest]\nlite_chain_scope = module\n")
    run(pytester).assert_outcomes(passed=2)
    pytester.makeini("[pytest]\nlite_chain_scope = function\n")
    run(pytester).assert_outcomes(passed=1, failed=1)  # a new chain: head 5 again


def test_a_bad_scope_is_a_usage_error(pytester: pytest.Pytester) -> None:
    pytest.importorskip("bittensor")
    pytester.makepyfile(test_scoped=SCOPED)
    pytester.makeini("[pytest]\nlite_chain_scope = forever\n")
    result = run(pytester)
    assert "lite_chain_scope = 'forever'" in result.stdout.str() + result.stderr.str()


def test_the_marker_runs_a_clock(pytester: pytest.Pytester) -> None:
    pytest.importorskip("bittensor")
    pytester.makepyfile(
        test_clock="""
import time
import pytest

@pytest.mark.lite_chain(block_time=0.01)
def test_blocks_come_by_themselves(lite_chain):
    time.sleep(0.3)
    assert lite_chain.head > 5

def test_on_demand_by_default(lite_chain):
    time.sleep(0.1)
    assert lite_chain.head == 0
"""
    )
    run(pytester).assert_outcomes(passed=2)


def test_the_plugin_is_registered_and_light() -> None:
    from importlib.metadata import entry_points

    names = {e.value for e in entry_points(group="pytest11")}
    assert "localnet_lite.pytest_plugin" in names
    code = (
        "import sys, localnet_lite.pytest_plugin; sys.exit(1 if 'bittensor' in sys.modules else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_the_example_in_pytest_md_passes(pytester: pytest.Pytester) -> None:
    """docs/PYTEST.md's first example, exactly as written, is a passing test."""
    pytest.importorskip("bittensor")
    from pathlib import Path

    doc = (Path(__file__).resolve().parents[1] / "docs" / "PYTEST.md").read_text("utf-8")
    example = doc.split("```python\n", 1)[1].split("```", 1)[0]
    pytester.makepyfile(test_example=example)
    run(pytester, "-s").assert_outcomes(passed=1)
