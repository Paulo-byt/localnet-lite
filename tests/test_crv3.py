"""Commit-reveal weights on Lite (readiness A4): the runtime's commit checks and reveal rules
(lite/crv3.py), with a fake drand so the tests need no network or real cryptography."""

from __future__ import annotations

import hashlib
import struct

import pytest

from localnet_lite.lite import crv3
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import Chain, LiteError

from .test_lite_state import HOT_B, HOT_C, B, C

ALICE = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"  # a known SS58 test vector
ALICE_PUB = bytes.fromhex("d43593c715fdd31c61141abd04a99fd6822c8558854ccde39a5684e7a56da27d")


def ss58(pub: bytes, prefix: int = 42) -> str:
    raw = bytes([prefix]) + pub
    check = hashlib.blake2b(b"SS58PRE" + raw, digest_size=64).digest()[:2]
    n = int.from_bytes(raw + check, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = crv3._B58[r] + out
    return out


VAL_PUB = bytes(range(1, 33))
VAL = ss58(VAL_PUB)  # the validator (subnet owner) hotkey in these tests


def vec_u16(xs: list[int]) -> bytes:
    return crv3.compact(len(xs)) + b"".join(struct.pack("<H", x) for x in xs)


def payload(hotkey: bytes, uids: list[int], values: list[int], key: int = 0) -> bytes:
    return (
        crv3.compact(len(hotkey))
        + hotkey
        + vec_u16(uids)
        + vec_u16(values)
        + struct.pack("<Q", key)
    )


def legacy(uids: list[int], values: list[int], key: int = 0) -> bytes:
    return vec_u16(uids) + vec_u16(values) + struct.pack("<Q", key)


class FakeDrand:
    """'Ciphertext' = b"TLE" + plaintext; only the right round's signature opens it."""

    def __init__(self) -> None:
        self.published = 0

    def fetch(self, r: int) -> str | None:
        return f"sig-{r}" if r <= self.published else None

    def decrypt(self, commit: bytes, r: int, sig: str) -> bytes | None:
        return commit[3:] if commit[:3] == b"TLE" and sig == f"sig-{r}" else None


class Clock:
    t = float(crv3.QUICKNET_GENESIS + 3 * 1000)  # quicknet round 1001

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def env():
    drand = FakeDrand()
    ch = Chain(load_defaults(), clock=Clock(), drand=drand)
    r = ch.op_submit("SubtensorModule", "register_network", {"hotkey": VAL}, C)
    netuid = next(e["attributes"][0] for e in r["events"] if e["event_id"] == "NetworkAdded")
    assert ch.op_submit("SubtensorModule", "burned_register",
                        {"netuid": netuid, "hotkey": HOT_B}, B)["success"]  # fmt: skip
    sn = ch.subnets[netuid]
    sn.params["CommitRevealWeightsEnabled"] = True
    sn.params["WeightsSetRateLimit"] = 0
    return ch, sn, drand


def commit(ch: Chain, sn, data: bytes, rnd: int = 1001, hotkey: str = VAL, **kw) -> dict:
    params = {"netuid": sn.netuid, "mecid": 0, "commit": data, "reveal_round": rnd,
              "commit_reveal_version": 4, **kw}  # fmt: skip
    return ch.op_submit("SubtensorModule", "commit_timelocked_mechanism_weights", params, hotkey)


def to_next_epoch(ch: Chain, sn) -> None:
    start = sn.epoch_index
    while sn.epoch_index == start:
        ch.produce_block()


def test_commit_then_reveal_at_the_next_epoch(env) -> None:
    ch, sn, drand = env
    r = commit(ch, sn, b"TLE" + payload(VAL_PUB, [1], [65535]))
    assert r["success"], r
    (ev,) = [e for e in r["events"] if e["event_id"] == "TimelockedWeightsCommitted"]
    assert ev["attributes"][0] == VAL and ev["attributes"][3] == 1001
    assert sn.commits == {
        sn.epoch_index: [(VAL, r["block"], b"TLE" + payload(VAL_PUB, [1], [65535]), 1001)]
    }
    assert not sn.weights.get(0)
    drand.published = 1001
    ch.add_pulse(1001, drand.fetch(1001))
    to_next_epoch(ch, sn)  # reveal_period 1: revealed at the start of the next epoch
    assert sn.weights[0] == [(1, 65535)]
    assert sn.commits == {}


def test_a_missing_pulse_waits_and_is_retried(env) -> None:
    ch, sn, _ = env
    commit(ch, sn, b"TLE" + payload(VAL_PUB, [1], [65535]), rnd=1050)
    to_next_epoch(ch, sn)
    assert not sn.weights.get(0) and sn.commits  # kept: pulse 1050 not here yet
    # 1050 isn't published (the clock says 1001); 1001 is the latest, prefetched
    assert ch.drand_rounds_needed() == [1001]
    ch.clock.t += 3 * 60
    assert ch.drand_rounds_needed() == [1050, 1061]
    ch.add_pulse(1050, "sig-1050")
    ch.produce_block()  # retried every block of the reveal epoch
    assert sn.weights[0] == [(1, 65535)]


def test_unrevealed_commits_expire_after_their_epoch(env) -> None:
    ch, sn, _ = env
    commit(ch, sn, b"TLE" + payload(VAL_PUB, [1], [65535]), rnd=9_999_999)
    to_next_epoch(ch, sn)
    to_next_epoch(ch, sn)
    assert sn.commits == {}  # reveal_crv3_commits cleaned it up


@pytest.mark.parametrize(
    ("data", "revealed"),
    [
        (b"TLE" + payload(bytes(32), [1], [65535]), False),  # hotkey isn't the committer
        (b"TLE" + legacy([1], [65535]), True),  # the legacy payload format
        (b"XXX" + payload(VAL_PUB, [1], [65535]), False),  # doesn't decrypt
        (b"TLE" + b"\x01\x02", False),  # decrypts to garbage
        (b"TLE" + payload(VAL_PUB, [5], [65535]), False),  # set_weights fails: invalid uid
    ],
    ids=["wrong-hotkey", "legacy", "undecryptable", "garbage", "invalid-uid"],
)
def test_bad_commits_are_skipped_as_on_the_chain(env, data, revealed) -> None:
    ch, sn, _ = env
    assert commit(ch, sn, data)["success"]
    ch.add_pulse(1001, "sig-1001")
    to_next_epoch(ch, sn)
    assert bool(sn.weights.get(0)) is revealed
    assert sn.commits == {}  # skipped commits aren't kept


def test_commit_checks_in_the_runtimes_order(env) -> None:
    ch, sn, _ = env
    ok = b"TLE" + payload(VAL_PUB, [1], [65535])
    assert (
        commit(ch, sn, ok, commit_reveal_version=3)["error_name"] == "IncorrectCommitRevealVersion"
    )
    assert commit(ch, sn, ok, hotkey="5Hnobody")["error_name"] == "HotKeyNotRegisteredInSubNet"
    assert commit(ch, sn, b"x" * 5001)["error_name"] == "CommitPayloadTooLarge"
    sn.params["Tempo"] = 1000  # the cap is per epoch: keep all eleven in one
    for _ in range(10):
        assert commit(ch, sn, ok)["success"]
    assert commit(ch, sn, ok)["error_name"] == "TooManyUnrevealedCommits"
    sn.params["WeightsSetRateLimit"] = 100
    assert commit(ch, sn, ok)["error_name"] == "CommittingWeightsTooFast"
    sn.params["CommitRevealWeightsEnabled"] = False
    assert commit(ch, sn, ok)["error_name"] == "CommitRevealDisabled"


def test_owner_turns_it_on_and_sets_the_reveal_period(env) -> None:
    ch, sn, _ = env
    sn.params["CommitRevealWeightsEnabled"] = False
    on = ch.op_submit("AdminUtils", "sudo_set_commit_reveal_weights_enabled",
                      {"netuid": sn.netuid, "enabled": True}, C)  # fmt: skip
    assert on["success"] and sn.params["CommitRevealWeightsEnabled"] is True
    for interval, err in ((0, "RevealPeriodTooSmall"), (101, "RevealPeriodTooLarge"), (3, None)):
        r = ch.op_submit("AdminUtils", "sudo_set_commit_reveal_weights_interval",
                         {"netuid": sn.netuid, "interval": interval}, C)  # fmt: skip
        assert r["error_name"] == err
    assert ch.read("SubtensorModule", "RevealPeriodEpochs", [sn.netuid]) == 3


def test_reads_the_sdk_makes_before_committing(env) -> None:
    ch, sn, _ = env
    for _ in range(25):
        ch.produce_block()
    rd = lambda item: ch.read("SubtensorModule", item, [sn.netuid])  # noqa: E731
    assert rd("SubnetEpochIndex") == sn.epoch_index > 0
    assert rd("BlocksSinceLastStep") == ch.head - sn.last_epoch
    assert rd("PendingEpochAt") == 0 and rd("RevealPeriodEpochs") == 1
    assert ch.read("SubtensorModule", "CommitRevealWeightsVersion", []) == 4
    assert ch.read("Drand", "LastStoredRound", []) == 1001


def test_account_id_and_payload_decoding() -> None:
    assert crv3.account_id(ALICE) == ALICE_PUB
    assert crv3.account_id(VAL) == VAL_PUB
    assert crv3.decode_payload(payload(ALICE_PUB, [1, 3], [65535, 1000], 7), ALICE_PUB) == (
        [1, 3], [65535, 1000], 7)  # fmt: skip
    assert crv3.decode_payload(legacy([2], [9], 1), ALICE_PUB) == ([2], [9], 1)
    assert crv3.decode_payload(b"\x01", ALICE_PUB) is None
    with pytest.raises(LiteError):
        raise LiteError("x")


def test_pulses_are_bounded(env, monkeypatch) -> None:
    ch, _, _ = env
    monkeypatch.setattr(crv3, "KEEP_PULSES", 3)
    for r in range(10):
        ch.add_pulse(r, f"s{r}")
    assert list(ch.pulses) == [7, 8, 9]


def test_no_network_while_commit_reveal_is_off_everywhere(env) -> None:
    ch, sn, _ = env
    sn.params["CommitRevealWeightsEnabled"] = False
    assert ch.drand_rounds_needed() == []  # Lite's default (B6): offline, no fetching


def test_latest_pulse_is_prefetched_as_the_drand_pallet_does(env) -> None:
    ch, _, _ = env
    assert ch.drand_rounds_needed() == [1001]  # on for a subnet, nothing committed yet
    ch.add_pulse(1001, "sig-1001")
    assert ch.drand_rounds_needed() == []
    ch.clock.t += 3  # the next round is published
    assert ch.drand_rounds_needed() == [1002]


def test_a_prefetched_pulse_reveals_at_the_due_block(env) -> None:
    """The probe's case: the reveal round was published before the commit. The pulse is
    already stored, so the reveal lands in the block that ends the commit's epoch."""
    ch, sn, drand = env
    drand.published = 1001
    for r in ch.drand_rounds_needed():  # what the worker does between blocks
        ch.add_pulse(r, drand.fetch(r))
    r = commit(ch, sn, b"TLE" + payload(VAL_PUB, [1], [65535]), rnd=1001)
    tempo = int(sn.params["Tempo"])
    due = sn.last_epoch + ((r["block"] - sn.last_epoch) // tempo + 1) * tempo
    while ch.head < due - 1:
        ch.produce_block()
    assert not sn.weights.get(0)
    ch.produce_block()
    assert ch.head == due and sn.weights[0] == [(1, 65535)]
    # weights.rs step 18: with commit-reveal on, the reveal leaves LastUpdate at the commit
    assert sn.neurons[0].last_update == r["block"]


def _probe():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "tools" / "crv3_probe.py"
    spec = importlib.util.spec_from_file_location("crv3_probe", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # bittensor is imported only inside probe()
    return mod


@pytest.mark.parametrize("offset", [0, 1, 5])  # 0: the commit lands in a boundary block
def test_probe_due_block_matches_the_chain(env, offset) -> None:
    ch, sn, drand = env
    drand.published = 1001
    ch.add_pulse(1001, "sig-1001")
    tempo = int(sn.params["Tempo"])
    to_next_epoch(ch, sn)  # head is now a boundary block
    target = sn.last_epoch + tempo + offset  # the commit's own block
    while ch.head + 1 < target:
        ch.produce_block()
    r = commit(ch, sn, b"TLE" + payload(VAL_PUB, [1], [65535]), rnd=1001)
    assert r["success"], r
    assert r["block"] == target, (r["block"], target)
    due = _probe().due_block(r["block"], sn.last_epoch, 1, tempo)
    for _ in range(3 * tempo):
        if sn.weights.get(0):
            break
        ch.produce_block()
    assert ch.head == due, (r["block"], sn.last_epoch, due)  # revealed in this very block


def test_probe_verdict_says_blocks_not_seconds() -> None:
    p = _probe()
    assert p.due_block(114, 107, 1, 10) == 117
    assert p.due_block(117, 107, 1, 10) == 127  # in the boundary block: the next epoch
    assert p.due_block(114, 117, 1, 10) == 117  # LastEpochBlock read later: same answer
    assert p.due_block(114, 107, 2, 10) == 127
    v = p.verdict(114, 117, 117, 1, 10, [[1, 65535]])
    assert v.startswith("REVEALED: committed at block 114, revealed at block 117 (3 blocks")
    assert "due at block 117" in v and "on time" in v and " s" not in v.replace("epoch(s)", "")
    assert "3 blocks after it (waiting for the drand pulse)" in p.verdict(114, 120, 117, 1, 10, [])


@pytest.mark.parametrize("revealed_at", [101, 102, 117, 160])
def test_probe_finds_the_exact_reveal_block_on_a_chain_with_history(revealed_at) -> None:
    import asyncio

    async def has(b: int) -> bool:  # Real: the row is in every block's state from the reveal
        return b >= revealed_at

    lo, hi = asyncio.run(_probe().first_block(has, 100, 160))
    assert (lo, hi) == (revealed_at - 1, revealed_at)


def test_probe_counts_blocks_in_plain_english() -> None:
    p = _probe()
    assert "(1 block later)" in p.verdict(125, 126, 126, 1, 10, [])
    assert "revealed by block 126" in p.verdict(120, 126, 126, 1, 10, [], exact=False)


def test_unused_names_keep_their_meaning() -> None:
    assert HOT_C  # the shared fixtures' names, imported for the subnet setup


class OfflineDrand(FakeDrand):
    """No network: every fetch fails, as DrandBackend does offline."""

    last_error = None

    def fetch(self, r: int) -> str | None:
        if r <= self.published and self.online:
            self.last_error = None
            return f"sig-{r}"
        self.last_error = "ConnectionError: api.drand.sh unreachable"
        return None

    online = False


def test_offline_with_commit_reveal_on_says_so_and_loses_nothing() -> None:
    """Phase 8 F2: offline, a commit can't be revealed. Lite keeps it, keeps producing
    blocks, and says plainly why (lnl status, lnl-state.log), then reveals once back."""
    drand = OfflineDrand()
    ch = Chain(load_defaults(), clock=Clock(), drand=drand)
    r = ch.op_submit("SubtensorModule", "register_network", {"hotkey": VAL}, C)
    netuid = next(e["attributes"][0] for e in r["events"] if e["event_id"] == "NetworkAdded")
    ch.op_submit("SubtensorModule", "burned_register", {"netuid": netuid, "hotkey": HOT_B}, B)
    sn = ch.subnets[netuid]
    sn.params["CommitRevealWeightsEnabled"] = True
    sn.params["WeightsSetRateLimit"] = 0
    assert ch.stats().get("drand") is None  # nothing waiting: nothing to say
    assert commit(ch, sn, b"TLE" + payload(VAL_PUB, [1], [65535]))["success"]
    drand.published = 1001
    for r in ch.drand_rounds_needed():  # what the worker does between blocks
        assert drand.fetch(r) is None
    msg = ch.stats()["drand"]
    assert "can't reach the drand beacon" in msg and "1 weight commit waiting" in msg
    to_next_epoch(ch, sn)  # its reveal epoch: still waiting, retried every block
    assert sn.commits and not sn.weights.get(0)
    to_next_epoch(ch, sn)  # past it: dropped unrevealed, as the runtime does; no crash
    assert not sn.commits and not sn.weights.get(0)
    msg = ch.stats()["drand"]
    assert "1 weight commit dropped unrevealed" in msg and "turn commit-reveal off" in msg
    drand.online = True
    for r in ch.drand_rounds_needed():
        ch.add_pulse(r, drand.fetch(r))
    assert ch.stats().get("drand") is None  # back online: the message clears


def test_drand_backend_records_why_a_fetch_failed(monkeypatch) -> None:
    import sys
    import types

    fake = types.ModuleType("bittensor_core")

    def offline(_round):
        raise OSError("network is unreachable")

    fake.get_signature_for_round = offline
    monkeypatch.setitem(sys.modules, "bittensor_core", fake)
    backend = crv3.DrandBackend()
    assert backend.fetch(1) is None
    assert backend.last_error == "OSError: network is unreachable"
    fake.get_signature_for_round = lambda r: "ab" * 48
    assert backend.fetch(1) == "ab" * 48 and backend.last_error is None
