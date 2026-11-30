"""Real mode registers in the clear; Lite keeps the SDK default (DECISIONS.md D13)."""

from __future__ import annotations

import asyncio

import pytest

bt = pytest.importorskip("bittensor")

from localnet_lite.dev_keys import dev_wallet  # noqa: E402
from localnet_lite.registration import burned_register, unshielded_registration  # noqa: E402


class FakeClient:
    def __init__(self) -> None:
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


def test_real_mode_submits_burned_register_unshielded() -> None:
    client, bob = FakeClient(), dev_wallet("bob", allow_any_network=True)
    asyncio.run(burned_register(client, bob, 3, mode="real"))
    ((kind, call, kw),) = client.calls
    assert kind == "submit_call" and kw == {"shielded": False}
    assert call == bt.calls.SubtensorModule.burned_register(
        netuid=3, hotkey=bob.hotkey.ss58_address
    )


def test_lite_mode_keeps_the_sdk_default() -> None:
    client, bob = FakeClient(), dev_wallet("bob", allow_any_network=True)
    asyncio.run(burned_register(client, bob, 3, mode="lite"))
    ((kind, intent, kw),) = client.calls
    assert kind == "execute" and isinstance(intent, bt.BurnedRegister) and kw == {}
