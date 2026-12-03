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


# -- B2: a long-running command survives a link stall (D19) --------------------------------


@pytest.fixture
def managed(monkeypatch):
    """A Real client on the `lnl up --real` link (no LNL_REAL_ENDPOINT), never connected."""
    monkeypatch.setenv("LNL_MODE", "real")
    monkeypatch.delenv("LNL_REAL_ENDPOINT", raising=False)
    monkeypatch.setattr(_connect, "check_real_link", lambda: None)
    client = _connect.connect()
    assert client._lnl_managed
    return client


def test_a_managed_client_reconnects_for_ever(managed) -> None:
    import inspect

    sig = inspect.signature(bt.Client.__init__)
    assert "retry_forever" in sig.parameters  # the SDK's public option we rely on
    assert _connect._real_client_cls()("ws://x", lnl_managed=False)._lnl_managed is False


def test_block_waits_resubscribe_after_a_reconnect(managed, monkeypatch) -> None:
    calls = []

    async def flaky(self, block=None, *, timeout=None):
        calls.append(block)
        if len(calls) == 1:
            raise bt.ChainError("block subscription ended before the target block")
        if len(calls) == 2:
            raise ConnectionResetError("reset")
        return f"header {block}"

    async def head(self):
        return 41

    monkeypatch.setattr(bt.Client, "wait_for_block", flaky)
    monkeypatch.setattr(bt.Client, "block", head)
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    assert asyncio.run(managed.wait_for_block()) == "header 42"
    assert calls == [42, 42, 42]  # the same target each time, not "the next block" again


def test_a_real_bug_is_not_swallowed(managed, monkeypatch) -> None:
    async def broken(self, block=None, *, timeout=None):
        raise KeyError("mine")

    monkeypatch.setattr(bt.Client, "wait_for_block", broken)
    with pytest.raises(KeyError):
        asyncio.run(managed.wait_for_block(5))


async def _no_sleep(_s):
    return None


def test_the_keeper_restores_a_stalled_link(managed, monkeypatch, capsys) -> None:
    from localnet_lite import real

    answers = iter([True, False])
    restored = []
    monkeypatch.setattr(real, "rpc_ready", lambda *a, **k: next(answers))
    monkeypatch.setattr(_connect, "check_real_link", lambda: restored.append(1))
    sleeps = {"n": 0}

    async def sleep(_s):
        sleeps["n"] += 1
        if sleeps["n"] > 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(managed._keep_link())
    assert restored == [1]
    err = capsys.readouterr().err
    assert "the link stopped answering; restoring it" in err and "link restored" in err


def test_the_keeper_ends_the_command_when_the_link_is_gone(managed, monkeypatch) -> None:
    from localnet_lite import real

    monkeypatch.setattr(real, "rpc_ready", lambda *a, **k: False)

    def gone():
        raise real.RealLinkLost("Lost the link to the codespace: ... Run: lnl up --real")

    closed = []

    async def close(self):
        closed.append(1)

    monkeypatch.setattr(_connect, "check_real_link", gone)
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(bt.Client, "close", close)
    asyncio.run(managed._keep_link())
    assert isinstance(managed._lnl_lost, real.RealLinkLost) and closed == [1]
