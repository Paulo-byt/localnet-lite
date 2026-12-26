"""The Commitments pallet on Lite (lite/commitments.py; pallets/commitments at 24e1fc7b)."""

from __future__ import annotations

import pytest

from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import Chain

from .test_crv3 import Clock, FakeDrand
from .test_lite_state import HOT_B, HOT_C, B, C


@pytest.fixture
def env():
    drand = FakeDrand()
    ch = Chain(load_defaults(), clock=Clock(), drand=drand)
    r = ch.op_submit("SubtensorModule", "register_network", {"hotkey": HOT_C}, C)
    netuid = next(e["attributes"][0] for e in r["events"] if e["event_id"] == "NetworkAdded")
    assert ch.op_submit("SubtensorModule", "burned_register",
                        {"netuid": netuid, "hotkey": HOT_B}, B)["success"]  # fmt: skip
    return ch, netuid, drand


def commit(ch, netuid, fields, who=HOT_B):
    return ch.op_submit("Commitments", "set_commitment",
                        {"netuid": netuid, "info": {"fields": fields}}, who)  # fmt: skip


def channel(ch, netuid, fields, coldkey=B, hotkey=HOT_B, mecid=0, ch_no=0):
    params = {"netuid": netuid, "mecid": mecid, "channel": ch_no, "hotkey": hotkey,
              "info": {"fields": fields}, "max_burn": 0}  # fmt: skip
    return ch.op_submit("Commitments", "set_commitment_to", params, coldkey)


def ids(r):
    return [e["event_id"] for e in r["events"]]


def err(r):
    return None if r["success"] else r["error_name"]


def test_a_registered_hotkey_commits_and_it_reads_as_the_chain_shapes_it(env) -> None:
    ch, n, _ = env
    r = commit(ch, n, [{"Raw5": b"hello"}])
    assert r["success"], r
    rec = ch.read("Commitments", "CommitmentOf", [n, HOT_B])
    assert rec == {"info": {"fields": [{"Raw5": "0x68656c6c6f"}]}, "block": ch.head, "deposit": 0}
    assert ch.read_map("Commitments", "CommitmentOf", [n]) == [[HOT_B, rec]]
    assert ch.read("Commitments", "LastCommitment", [n, HOT_B]) == ch.head
    assert "Commitment" in ids(r)
    commit(ch, n, [{"Sha256": "0x" + "ab" * 32}])  # last write wins
    assert ch.read("Commitments", "CommitmentOf", [n, HOT_B])["info"]["fields"] == [
        {"Sha256": "0x" + "ab" * 32}
    ]


def test_checks_in_the_pallets_order(env) -> None:
    ch, n, _ = env
    assert err(commit(ch, n, [{"Raw1": b"x"}], who="hot-nobody")) == "AccountNotAllowedCommit"
    assert err(commit(ch, 99, [{"Raw1": b"x"}])) == "AccountNotAllowedCommit"
    assert err(commit(ch, n, [{"Raw1": b"x"}] * 4)) == "TooManyFieldsInCommitmentInfo"
    failed = {"TimelockRevealFailed": {"encrypted": b"x", "reveal_round": 1}}
    assert err(commit(ch, n, [failed])) == "TimelockRevealFailedNotAllowed"


def test_space_is_3100_bytes_an_epoch_each_commit_counting_at_least_100(env) -> None:
    ch, n, _ = env
    ch.subnets[n].params["Tempo"] = 1000  # every commit gets its own block: stay in one epoch
    for _ in range(31):
        assert commit(ch, n, [{"Raw1": b"x"}])["success"]  # 31 x 100 = 3100
    assert err(commit(ch, n, [{"Raw1": b"x"}])) == "SpaceLimitExceeded"
    sn = ch.subnets[n]
    sn.params["Tempo"] = 10
    start = sn.epoch_index
    while sn.epoch_index == start:  # the allowance resets each epoch (SubnetEpochIndex)
        ch.produce_block()
    assert commit(ch, n, [{"Raw1": b"x"}])["success"]


def test_a_timelocked_commitment_is_revealed_once_its_pulse_is_in(env) -> None:
    ch, n, drand = env
    sealed = {"TimelockEncrypted": {"encrypted": b"TLE" + b"\x14secret", "reveal_round": 1001}}
    r = commit(ch, n, [sealed])
    assert "TimelockCommitment" in ids(r)
    assert 1001 in ch.drand_rounds_needed()
    ch.produce_block()  # no pulse yet: still pending
    assert ch.read("Commitments", "CommitmentOf", [n, HOT_B]) is not None
    drand.published = 1001
    ch.add_pulse(1001, drand.fetch(1001))
    ch.produce_block()
    assert ch.read("Commitments", "CommitmentOf", [n, HOT_B]) is None  # its only field left
    (entry,) = ch.read("Commitments", "RevealedCommitments", [n, HOT_B])
    assert entry == ["0x" + b"\x14secret".hex(), ch.head]
    assert ch.read_map("Commitments", "RevealedCommitments", [n]) == [[HOT_B, [entry]]]


def test_a_reveal_that_fails_leaves_a_failed_field(env) -> None:
    ch, n, drand = env
    commit(ch, n, [{"TimelockEncrypted": {"encrypted": b"garbage", "reveal_round": 1001}}])
    drand.published = 1001
    ch.add_pulse(1001, drand.fetch(1001))
    ch.produce_block()
    (field,) = ch.read("Commitments", "CommitmentOf", [n, HOT_B])["info"]["fields"]
    assert "TimelockRevealFailed" in field
    assert ch.read("Commitments", "RevealedCommitments", [n, HOT_B]) is None


def test_channel_commitments_are_signed_by_the_coldkey_and_kept_per_channel(env) -> None:
    ch, n, _ = env
    assert err(channel(ch, n, [{"Raw2": b"hi"}], coldkey=C)) == "AccountNotAuthorized"
    assert err(channel(ch, n, [{"Raw2": b"hi"}], mecid=1)) == "MechanismDoesNotExist"
    assert err(channel(ch, n, [{"Raw2": b"hi"}], hotkey="hot-nobody")) == (
        "AccountNotAllowedCommit"
    )
    assert err(channel(ch, n, ["ResetBondsFlag"])) == "AccountNotAllowedCommit"
    r = channel(ch, n, [{"Raw2": b"hi"}], ch_no=7)
    assert r["success"], r
    assert "CommitmentBurned" in ids(r)
    rec = ch.op_runtime_call("SubnetRegistrationRuntimeApi", "get_channel_commitment",
                             [n, 0, 7, HOT_B])  # fmt: skip
    assert rec["info"]["fields"] == [{"Raw2": "0x6869"}]
    assert ch.read("Commitments", "ChannelCommitmentOf", [n, HOT_B, 7]) == rec
    assert ch.read("Commitments", "ChannelCommitmentOf", [n, HOT_B, 0]) is None
    assert ch.read("Commitments", "CommitmentOf", [n, HOT_B]) is None  # separate from legacy
    assert ch.op_runtime_call("SubnetRegistrationRuntimeApi", "get_commit_burn", [n, 0, 7]) is None


def test_reset_bonds_flag_clears_bonds_to_the_hotkey_when_enabled(env) -> None:
    ch, n, _ = env
    sn = ch.subnets[n]
    uid = sn.uid_of(HOT_B)
    sn.bonds = {0: [(uid, 100), (0, 5)]}
    assert commit(ch, n, ["ResetBondsFlag"])["success"]
    assert sn.bonds[0] == [(uid, 100), (0, 5)]  # BondsResetOn is off by default
    sn.params["BondsResetOn"] = True
    assert commit(ch, n, ["ResetBondsFlag"])["success"]
    assert sn.bonds[0] == [(0, 5)]
    assert ch.read("Commitments", "LastBondsReset", [n, HOT_B]) == ch.head


def test_reset_bonds_covers_every_mechanism_and_removes_emptied_rows(env) -> None:
    """v602 reset_bonds_for_subnet: every mechanism, and a row left empty is removed (it was
    mechanism 0 only, keeping empty rows, at 24e1fc7b)."""
    ch, n, _ = env
    sn = ch.subnets[n]
    uid = sn.uid_of(HOT_B)
    sn.params.update({"BondsResetOn": True, "MechanismCountCurrent": 2})
    sn.bonds = {0: [(uid, 100), (0, 5)], 1: [(uid, 7)]}
    sn.mechanism(1).bonds = {0: [(uid, 9)], 1: [(0, 3), (uid, 4)]}
    assert commit(ch, n, ["ResetBondsFlag"])["success"]
    assert sn.bonds == {0: [(0, 5)]}
    assert sn.mechs[1].bonds == {1: [(0, 3)]}
    assert ch.read("SubtensorModule", "Bonds", [n, 1]) == []


def test_reset_bonds_needs_the_flag_in_this_commitment(env) -> None:
    """A later commitment without the flag doesn't reset again."""
    ch, n, _ = env
    sn = ch.subnets[n]
    uid = sn.uid_of(HOT_B)
    sn.params["BondsResetOn"] = True
    assert commit(ch, n, ["ResetBondsFlag"])["success"]
    sn.bonds = {0: [(uid, 100), (0, 5)]}
    ch.op_advance(1)
    assert commit(ch, n, [{"Raw2": "0x6869"}])["success"]
    assert sn.bonds[0] == [(uid, 100), (0, 5)]


def test_reset_bonds_skips_null_consensus(env) -> None:
    ch, n, _ = env
    sn = ch.subnets[n]
    uid = sn.uid_of(HOT_B)
    sn.params.update({"BondsResetOn": True, "SubnetEpochConsensus": "Null"})
    sn.bonds = {0: [(uid, 100)]}
    assert commit(ch, n, ["ResetBondsFlag"])["success"]
    assert sn.bonds == {0: [(uid, 100)]}
