"""In-process mode (Phase 8D, Part B): a Lite chain inside the test process.

The proof that matters: every shipped scenario gives exactly the same result in-process as
on `lnl up`'s server (a separate lnl-state process over a socket). Both run with blocks on
demand, so neither depends on timing and the results can be compared field by field.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import pytest

pytest.importorskip("bittensor")

import bittensor as bt

import localnet_lite
from localnet_lite import parity
from localnet_lite.dev_keys import dev_wallet
from localnet_lite.lite.inprocess import Explanation, LiteChain
from localnet_lite.scenario import load

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = sorted((ROOT / "scenarios").glob("*.yaml"))


@pytest.fixture(autouse=True)
def local_symbols(tmp_path, monkeypatch):
    monkeypatch.setenv("BTCLI_TOKEN_SYMBOLS_CACHE", str(tmp_path / "symbols.json"))


def chain_threads() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name == "lnl-in-process"]


def comparable(run: dict) -> dict:
    """A finished run without what only says how long it took or where it ran."""
    r = json.loads(json.dumps(run))
    r.pop("seconds", None)
    r.pop("endpoint", None)
    for s in r.get("steps") or []:
        s.pop("seconds", None)
    return r


def test_there_are_scenarios() -> None:
    assert len(SCENARIOS) >= 6


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_in_process_equals_server_mode(path: Path) -> None:
    sc = load(path)
    server = parity.run_lite(sc, block_time=0)
    inproc = parity.run_lite(sc, block_time=0, in_process=True)
    assert server["passed"], server
    assert "(in-process)" in inproc["endpoint"] and "lnl-state" in server["endpoint"]
    assert comparable(inproc) == comparable(server)
    assert not chain_threads()


def test_on_demand_runs_are_the_same_every_time() -> None:
    sc = load(ROOT / "scenarios" / "many_miners.yaml")
    a = parity.run_lite(sc, block_time=0, in_process=True)
    b = parity.run_lite(sc, block_time=0, in_process=True)
    assert comparable(a) == comparable(b)


def test_connect_in_process_makes_and_stops_its_own_chain() -> None:
    alice = dev_wallet("alice", allow_any_network=True)

    async def main() -> tuple[int, int]:
        async with localnet_lite.connect(in_process=True) as c:
            assert chain_threads() == ["lnl-in-process"]
            r = await c.execute(bt.RegisterSubnet(), alice)
            await c.wait_for_block(await c.block() + 50, timeout=10)  # on demand: instant
            return int(r.data["netuid"]), await c.block()

    netuid, head = asyncio.run(main())
    assert netuid == 2 and head >= 51
    assert not chain_threads()


def test_an_unused_client_starts_nothing() -> None:
    localnet_lite.connect(in_process=True)
    localnet_lite.connect_blocking(in_process=True)
    assert not chain_threads()


def test_chain_options_need_in_process() -> None:
    with pytest.raises(TypeError, match="in_process=True"):
        localnet_lite.connect(block_time=0)


def test_several_clients_share_one_chain_and_the_helpers() -> None:
    owner = dev_wallet("charlie", allow_any_network=True)
    miner = dev_wallet("bob", allow_any_network=True)
    with LiteChain() as chain:
        sub = chain.subtensor()  # blocking
        net = int(sub.execute(bt.RegisterSubnet(), owner).data["netuid"])
        sub.execute(bt.StartCall(netuid=net), owner).raise_for_failure()
        sub.execute(bt.BurnedRegister(netuid=net), miner).raise_for_failure()

        async def weights() -> bool:  # an async client on the same chain
            async with chain.client() as c:
                limit = int(await c.query(bt.storage.SubtensorModule.WeightsSetRateLimit, [net]))
                await c.wait_for_block(await c.block() + limit + 1, timeout=10)
                r = await c.execute(bt.SetWeights(netuid=net, uids=[1], weights=[1.0]), owner)
                return r.success

        assert asyncio.run(weights())
        tempo = int(chain.call("query", module="SubtensorModule", item="Tempo", params=[net]))
        summary = chain.warp(3 * tempo)  # the owner gets stake in the first epoch
        assert summary["warped"] == 3 * tempo and summary["to"] == chain.head
        # Lite keeps the last 4 epochs; in one of them the owner's weights paid the miner
        epochs = chain.call("epochs", netuid=net)
        whys = [chain.why(1, net, block=b) for b in epochs]
        assert all(isinstance(w, Explanation) for w in whys)
        paid = [w for w in whys if w["incentive"] == 1.0]
        assert paid, [w["epoch_block"] for w in whys]
        assert "uid 1" in str(paid[0]) and len(paid[0].detail()) >= len(str(paid[0]))
        sub.close()
    assert not chain_threads()


def test_a_clock_when_asked_for() -> None:
    with LiteChain(block_time=0.01) as chain:
        start = chain.head

        async def later() -> int:
            async with chain.client() as c:
                await asyncio.sleep(0.3)
                return await c.block()

        assert asyncio.run(later()) > start + 5


def test_errors_and_closed_chains() -> None:
    chain = LiteChain()
    with pytest.raises(RuntimeError, match="unknown op"):
        chain.call("no_such_op")
    chain.close()
    chain.close()  # twice is fine
    with pytest.raises(RuntimeError, match="closed"):
        chain.call("info")
    assert not chain_threads()


def test_fork_in_process() -> None:
    sample = ROOT / "src" / "localnet_lite" / "defaults" / "forks" / "sample-sn64.json.gz"
    with LiteChain(fork=sample, commit_reveal=False) as chain:
        assert chain.fork_info["replay_exact"]
        assert "the replay matches what mainnet stored" in str(chain.why(21, 64))


def test_the_sdk_cache_stays_out_of_the_home_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("BTCLI_TOKEN_SYMBOLS_CACHE", raising=False)
    monkeypatch.delenv("BITTENSOR_RUNTIME_CACHE_DIR", raising=False)
    monkeypatch.setenv("LNL_HOME", str(tmp_path / "lnl"))
    localnet_lite.connect(in_process=True)
    import os

    assert os.environ["BTCLI_TOKEN_SYMBOLS_CACHE"].startswith(str(tmp_path / "lnl"))
