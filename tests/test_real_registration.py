"""Real mode registers neurons in the clear (D13) for ANY code using localnet_lite.connect():
`client.execute(bt.BurnedRegister(...))`, which the SDK would always MEV-shield, goes
through the SDK's public `submit_call(..., shielded=False)`. No network: the SDK calls that
would leave the process are replaced by recorders."""

from __future__ import annotations

import asyncio

import pytest

bt = pytest.importorskip("bittensor")

from localnet_lite import _connect  # noqa: E402
from localnet_lite.dev_keys import dev_wallet  # noqa: E402


@pytest.fixture
def real_client(monkeypatch):
    monkeypatch.setenv("LNL_MODE", "real")
    monkeypatch.setenv("LNL_REAL_ENDPOINT", "ws://127.0.0.1:1")  # never contacted
    calls: dict[str, list] = {"submit_call": [], "execute": []}

    async def submit_call(self, call, wallet, **kw):
        calls["submit_call"].append((call, wallet, kw))
        return "clear"

    async def execute(self, intent, wallet, **kw):
        calls["execute"].append((intent, wallet, kw))
        return "sdk"

    monkeypatch.setattr(bt.Client, "submit_call", submit_call)
    monkeypatch.setattr(bt.Client, "execute", execute)
    return _connect.connect(), calls


@pytest.fixture
def bob():
    return dev_wallet("bob", allow_any_network=True)


def run(coro):
    return asyncio.run(coro)


def test_burned_register_goes_in_the_clear(real_client, bob) -> None:
    client, calls = real_client
    assert run(client.execute(bt.BurnedRegister(netuid=2), bob)) == "clear"
    ((call, wallet, kw),) = calls["submit_call"]
    assert kw == {"shielded": False} and wallet is bob
    expected = bt.calls.SubtensorModule.burned_register(netuid=2, hotkey=bob.hotkey.ss58_address)
    assert repr(call) == repr(expected)
    assert calls["execute"] == []


def test_an_explicit_hotkey_and_wait_options_are_kept(real_client, bob) -> None:
    client, calls = real_client
    other = dev_wallet("dave", allow_any_network=True).hotkey.ss58_address
    run(client.execute(bt.BurnedRegister(netuid=3, hotkey_ss58=other), bob,
                       wait_for_finalization=False))  # fmt: skip
    call, _, kw = calls["submit_call"][0]
    assert repr(call) == repr(bt.calls.SubtensorModule.burned_register(netuid=3, hotkey=other))
    assert kw == {"shielded": False, "wait_for_finalization": False}


@pytest.mark.parametrize(
    "kw",
    [
        {"shielded": True},  # the caller asked for Shield
        {"proxy_for": "5F...x"},  # a proxy wrapper: leave it to the SDK
        {"policy": bt.Policy()},  # a policy that refuses raw calls
    ],
    ids=["shielded=True", "proxy", "policy"],
)
def test_kept_as_the_sdk_does_it(real_client, bob, kw) -> None:
    client, calls = real_client
    assert run(client.execute(bt.BurnedRegister(netuid=2), bob, **kw)) == "sdk"
    assert calls["submit_call"] == []


def test_other_intents_are_untouched(real_client, bob) -> None:
    client, calls = real_client
    run(client.execute(bt.SetWeights(netuid=2, uids=[1], weights=[1.0]), bob))
    assert len(calls["execute"]) == 1 and calls["submit_call"] == []


def test_lite_and_plain_clients_are_not_real_clients(monkeypatch) -> None:
    monkeypatch.delenv("LNL_MODE", raising=False)
    assert type(_connect.connect("ws://127.0.0.1:1")) is bt.Client


def test_connect_blocking_gets_the_same_behaviour(real_client, bob, monkeypatch) -> None:
    _, calls = real_client

    async def connected(self):
        return self

    async def closed(self):
        return None

    monkeypatch.setattr(bt.Client, "connect", connected)
    monkeypatch.setattr(bt.Client, "close", closed)
    sub = _connect.connect_blocking()
    try:
        assert isinstance(sub._client, _connect._real_client_cls())
        assert sub.execute(bt.BurnedRegister(netuid=2), bob) == "clear"
        assert len(calls["submit_call"]) == 1
    finally:
        sub.close()
