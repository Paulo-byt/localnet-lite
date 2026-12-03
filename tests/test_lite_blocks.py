"""Calls a real subnet (Desearch, SN22) makes that Lite lacked (readiness A3): block_info
(chain_getBlock with its Timestamp.set inherent), Timestamp.Now, and the runtime API
SubnetInfoRuntimeApi.get_next_epoch_start_block; plus the memory bounds that keep Lite flat
however long it runs (A5)."""

from __future__ import annotations

import pytest

from localnet_lite.lite import state as st
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import Chain

from .test_lite_state import HOT_B, B, C, new_subnet, register


class Clock:
    def __init__(self, t: float = 1_800_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def chain(clock) -> Chain:
    return Chain(load_defaults(), clock=clock)


def advance(ch: Chain, clock: Clock, n: int, step_s: float = 0.25) -> None:
    for _ in range(n):
        clock.t += step_s
        ch.produce_block()


def test_block_has_the_header_the_sdk_reads_and_a_timestamp_inherent(chain, clock) -> None:
    advance(chain, clock, 5)
    b = chain.op_block(3)
    h = b["header"]
    assert h["number"] == 3 and h["hash"] == chain.block_hash(3)
    assert h["parentHash"] == chain.block_hash(2)
    assert set(h) == {"number", "parentHash", "stateRoot", "extrinsicsRoot", "digest", "hash"}
    (stamp,) = b["extrinsics"]
    assert stamp["call"]["call_module"] == "Timestamp" and stamp["call"]["call_function"] == "set"
    want = {"name": "now", "type": "Moment", "value": int((1_800_000_000.0 + 0.75) * 1000)}
    assert stamp["call"]["call_args"][0] == want


def test_block_by_hash_head_and_out_of_range(chain, clock) -> None:
    advance(chain, clock, 4)
    assert chain.op_block(block_hash=chain.block_hash(2))["header"]["number"] == 2
    assert chain.op_block()["header"]["number"] == 4
    assert chain.op_block(9) is None and chain.op_block(block_hash="0xnope") is None
    assert chain.op_block(0)["header"]["hash"] == chain.genesis


def test_a_transaction_block_lists_its_call(chain, clock) -> None:
    netuid = new_subnet(chain)
    r = register(chain, netuid, B, HOT_B)
    calls = [e["call"]["call_function"] for e in chain.op_block(r["block"])["extrinsics"]]
    assert calls == ["set", "burned_register"]


def test_timestamp_now_and_old_blocks_beyond_the_ring(chain, clock, monkeypatch) -> None:
    monkeypatch.setattr(st, "RECENT_BLOCKS", 8)
    ch = Chain(load_defaults(), clock=clock)
    advance(ch, clock, 20, step_s=1.0)
    assert ch.read("Timestamp", "Now", []) == ch.timestamp_ms(20) == int(clock.t * 1000)
    assert len(ch.stamps) == 8  # bounded
    # block 13 is the oldest kept; block 10 is estimated at the configured block time
    assert ch.timestamp_ms(13) == int((1_800_000_000.0 + 13) * 1000)
    assert ch.timestamp_ms(10) == ch.timestamp_ms(13) - int(3 * ch.d.block_time * 1000)


def test_next_epoch_start_block_is_last_epoch_plus_tempo(chain, clock) -> None:
    netuid = new_subnet(chain)
    sn = chain.subnets[netuid]
    tempo = int(sn.params["Tempo"])
    got = chain.op_runtime_call("SubnetInfoRuntimeApi", "get_next_epoch_start_block", [netuid])
    assert got == sn.last_epoch + tempo
    advance(chain, clock, tempo + 1)  # an epoch fired: LastEpochBlock moved
    assert sn.last_epoch > 0
    assert chain.next_epoch_start_block(netuid) == sn.last_epoch + tempo
    sn.params["Tempo"] = 0
    assert chain.next_epoch_start_block(netuid) is None  # the runtime's None for tempo 0
    # a subnet that doesn't exist reads storage defaults: LastEpochBlock 0 + default tempo
    assert chain.next_epoch_start_block(99) == int(chain.d.subnet["Tempo"])


def test_results_are_bounded(chain, monkeypatch) -> None:
    monkeypatch.setattr(st, "RECENT_RESULTS", 3)
    netuid = new_subnet(chain)
    for _ in range(6):
        chain.op_submit("SubtensorModule", "burned_register", {"netuid": netuid, "hotkey": "x"}, C)
    assert len(chain.results) == 3


def test_events_of_a_block_are_its_transactions_events(chain, clock) -> None:
    netuid = new_subnet(chain)
    r = register(chain, netuid, B, HOT_B)
    names = [e["event_id"] for e in chain.op_events(r["block_hash"])]
    assert "NeuronRegistered" in names and "ExtrinsicSuccess" in names
    advance(chain, clock, 1)
    assert chain.op_events() == []  # an empty block
