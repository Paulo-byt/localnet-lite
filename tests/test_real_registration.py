"""Real mode registers neurons in the clear (D13) for ANY code using localnet_lite.connect():
`client.execute(bt.BurnedRegister(...))`, which the SDK would always MEV-shield, is sent as
the same `register_limit` call, unshielded, through the SDK's substrate layer. No network:
the SDK calls that would leave the process are replaced by recorders."""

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
    calls: dict[str, list] = {"submit": [], "execute": [], "submit_call": []}

    async def submit_call(self, call, wallet, **kw):
        calls["submit_call"].append((call, wallet, kw))
        return "public"

    async def execute(self, intent, wallet, **kw):
        calls["execute"].append((intent, wallet, kw))
        return "sdk"

    async def query(self, module, storage_function, params=None, block_hash=None):
        return BURN

    async def compose(self, call):
        return call

    async def submit(
        self, call, keypair, *, period=128, wait_for_inclusion=True, wait_for_finalization=True
    ):
        calls["submit"].append((call, keypair, wait_for_finalization))
        return "clear"

    monkeypatch.setattr(bt.Client, "submit_call", submit_call)
    monkeypatch.setattr(bt.Client, "execute", execute)
    client = _connect.connect()
    for name, fn in (("query", query), ("compose", compose), ("submit", submit)):
        monkeypatch.setattr(type(client._substrate), name, fn)
    return client, calls


BURN = 500_000_000


@pytest.fixture
def bob():
    return dev_wallet("bob", allow_any_network=True)


def run(coro):
    return asyncio.run(coro)


def test_burned_register_goes_in_the_clear(real_client, bob) -> None:
    client, calls = real_client
    assert run(client.execute(bt.BurnedRegister(netuid=2), bob)) == "clear"
    ((call, keypair, _),) = calls["submit"]
    assert keypair is bob.coldkey
    expected = bt.calls.SubtensorModule.register_limit(
        netuid=2, hotkey=bob.hotkey.ss58_address, limit_price=int(BURN * 1.05)
    )
    assert repr(call) == repr(expected)
    assert calls["execute"] == [] and calls["submit_call"] == []


def test_the_intents_own_cap_hotkey_and_wait_options_are_kept(real_client, bob) -> None:
    client, calls = real_client
    other = dev_wallet("dave", allow_any_network=True).hotkey.ss58_address
    intent = bt.BurnedRegister(netuid=3, hotkey_ss58=other, max_burn_tao=0.7)
    run(client.execute(intent, bob, wait_for_finalization=False))
    call, _, wait_final = calls["submit"][0]
    cap = bt.Balance.from_tao(0.7).rao
    assert repr(call) == repr(
        bt.calls.SubtensorModule.register_limit(netuid=3, hotkey=other, limit_price=cap)
    )
    assert wait_final is False
    run(client.execute(bt.BurnedRegister(netuid=3, rate_tolerance=0.1), bob))
    assert f"'limit_price': {int(BURN * 1.1)}" in repr(calls["submit"][1][0])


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
    assert calls["submit"] == []


def test_other_intents_are_untouched(real_client, bob) -> None:
    client, calls = real_client
    run(client.execute(bt.SetWeights(netuid=2, uids=[1], weights=[1.0]), bob))
    assert len(calls["execute"]) == 1 and calls["submit"] == []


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
        assert len(calls["submit"]) == 1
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
