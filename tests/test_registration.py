"""Real mode registers in the clear; Lite keeps the SDK default (DECISIONS.md D13).

Real mode sends `register_limit` unshielded through the SDK's private substrate layer
(`client._substrate`). The tests marked "tripwire" check that layer, and the SDK behaviour
D13 relies on, against the installed SDK: they fail loudly when an SDK release changes it.
Upstream watch runs them nightly against the newest SDK."""

from __future__ import annotations

import asyncio

import pytest

bt = pytest.importorskip("bittensor")

from localnet_lite import registration  # noqa: E402
from localnet_lite.dev_keys import dev_wallet  # noqa: E402
from localnet_lite.registration import (  # noqa: E402
    burned_register,
    check_private_layer,
    limit_price,
    unshielded_registration,
)

BURN = 1_000_000_123


class FakeSubstrate:
    """The shape of the SDK's RpcSubstrate that registration.py uses, recording calls."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def compose(self, call):
        self.calls.append(("compose", call))
        return ("composed", call)

    async def query(self, module, storage_function, params=None, block_hash=None):
        self.calls.append(("query", module, storage_function, params))
        return BURN

    async def submit(
        self, call, keypair, *, period=128, wait_for_inclusion=True, wait_for_finalization=True
    ):
        self.calls.append(("submit", call, keypair, period, wait_for_finalization))
        return bt.ExtrinsicResult(success=True)


class FakeClient:
    def __init__(self) -> None:
        self._substrate = FakeSubstrate()
        self.calls: list[tuple] = []

    async def submit_call(self, call, wallet, **kw):
        self.calls.append(("submit_call", call, kw))
        return bt.ExtrinsicResult(success=True)

    async def execute(self, intent, wallet, **kw):
        self.calls.append(("execute", intent, kw))
        return bt.ExtrinsicResult(success=True)


def test_mode_selection(monkeypatch) -> None:
    monkeypatch.setenv("LNL_MODE", "real")
    assert unshielded_registration()
    monkeypatch.setenv("LNL_MODE", "lite")
    assert not unshielded_registration()
    assert unshielded_registration("real") and not unshielded_registration("lite")


def test_real_mode_sends_register_limit_unshielded_with_the_sdks_cap() -> None:
    client, bob = FakeClient(), dev_wallet("bob", allow_any_network=True)
    asyncio.run(burned_register(client, bob, 3, mode="real"))
    assert client.calls == []  # neither submit_call nor the shielded execute
    query, compose, submit = client._substrate.calls
    assert query == ("query", "SubtensorModule", "Burn", [3])
    expected = bt.calls.SubtensorModule.register_limit(
        netuid=3, hotkey=bob.hotkey.ss58_address, limit_price=int(BURN * 1.05)
    )
    assert repr(compose[1]) == repr(expected)
    assert submit[1] == ("composed", compose[1]) and submit[2] is bob.coldkey


def test_lite_mode_keeps_the_sdk_default() -> None:
    client, bob = FakeClient(), dev_wallet("bob", allow_any_network=True)
    asyncio.run(burned_register(client, bob, 3, mode="lite"))
    ((kind, intent, kw),) = client.calls
    assert kind == "execute" and isinstance(intent, bt.BurnedRegister) and kw == {}
    assert client._substrate.calls == []


@pytest.mark.parametrize("change", ["missing", "sync", "renamed"])
def test_a_changed_private_layer_is_said_plainly(change) -> None:
    client = FakeClient()
    if change == "missing":
        del client._substrate
    elif change == "sync":
        client._substrate.submit = lambda call, keypair, **kw: None
    else:

        async def submit(extrinsic, signer, *, period=128):
            return None

        client._substrate.submit = submit
    with pytest.raises(RuntimeError, match="private substrate layer") as e:
        check_private_layer(client)
    assert "DECISIONS.md D13" in str(e.value) and bt.__version__ in str(e.value)


# -- tripwires: the installed SDK still has what D13 relies on ----------------------------


def test_tripwire_the_sdks_private_substrate_layer_has_the_shape_we_use() -> None:
    client = bt.Client("ws://127.0.0.1:1", fallback_endpoints=[], archive_endpoints=[])
    assert check_private_layer(client) is client._substrate


def test_tripwire_burned_register_is_still_the_capped_register_limit_call() -> None:
    import inspect

    assert bt.BurnedRegister.wraps == (("SubtensorModule", "register_limit"),)
    params = inspect.signature(bt.calls.SubtensorModule.register_limit).parameters
    assert list(params) == ["netuid", "hotkey", "limit_price"]


@pytest.mark.parametrize("burn", [0, 1, 999, 1_000_000_123, 10**15 + 7])
@pytest.mark.parametrize("tolerance", [0.05, 0.1, 0.0001])
def test_tripwire_our_cap_is_the_sdks_own(burn, tolerance) -> None:
    from bittensor.intents.registration import _limit_at_price

    assert limit_price(burn, tolerance) == _limit_at_price(burn, tolerance)
    assert bt.BurnedRegister(netuid=1).rate_tolerance == registration.RATE_TOLERANCE


def test_tripwire_the_sdk_still_refuses_unshielded_registration() -> None:
    """If a release lets submit_call(..., shielded=False) register again, Real mode can go
    back to the SDK's public opt-out (D13): this fails so that someone looks."""
    from bittensor.shielding import burned_registration_requires_shield

    assert burned_registration_requires_shield  # the guard submit_call applies
    from bittensor import executor

    src = __import__("inspect").getsource(executor.Executor.submit_call)
    assert 'raise ValueError("burned registration must be submitted MEV-shielded")' in src
