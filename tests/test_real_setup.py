"""python -m localnet_lite.real_setup: uses //Alice, so it runs only with LNL_MODE=real;
open_admin_window does nothing when the window is already 0 and reports a failed sudo."""

from __future__ import annotations

import asyncio
import importlib.util
from types import SimpleNamespace

import pytest

from localnet_lite import real_setup


@pytest.mark.parametrize("mode", [None, "", "lite", "LITE "])
def test_refuses_outside_real_mode(mode, monkeypatch, capsys) -> None:
    if mode is None:
        monkeypatch.delenv("LNL_MODE", raising=False)
    else:
        monkeypatch.setenv("LNL_MODE", mode)
    monkeypatch.setattr(real_setup, "_main", lambda: pytest.fail("must not connect"))
    assert real_setup.main() == 2
    assert "only runs with LNL_MODE=real" in capsys.readouterr().out


needs_sdk = pytest.mark.skipif(
    importlib.util.find_spec("bittensor") is None, reason="needs the sdk extra"
)


class FakeClient:
    def __init__(self, window: int, success: bool = True) -> None:
        self.window, self.success, self.submitted = window, success, []

    async def query(self, _item):
        return self.window

    async def compose(self, call):
        return call

    async def submit_call(self, call, wallet):
        self.submitted.append((call, wallet))
        err = None if self.success else SimpleNamespace(name="BadOrigin")
        return SimpleNamespace(success=self.success, error=err, message="nope")


@needs_sdk
def test_already_open_submits_nothing() -> None:
    c = FakeClient(0)
    out = asyncio.run(real_setup.open_admin_window(c))
    assert out == {"what": "AdminFreezeWindow is already 0", "ok": True}
    assert c.submitted == []


@needs_sdk
def test_sets_window_to_zero_as_root(monkeypatch) -> None:
    monkeypatch.setattr(real_setup, "dev_wallet", lambda name, **kw: f"wallet:{name}")
    c = FakeClient(10)
    out = asyncio.run(real_setup.open_admin_window(c))
    assert out == {"what": "root (//Alice): AdminFreezeWindow 10 -> 0", "ok": True}
    assert c.submitted[0][1] == "wallet:alice"


@needs_sdk
def test_failed_sudo_is_reported(monkeypatch) -> None:
    monkeypatch.setattr(real_setup, "dev_wallet", lambda name, **kw: name)
    out = asyncio.run(real_setup.open_admin_window(FakeClient(10, success=False)))
    assert out["ok"] is False and out["error"] == "BadOrigin"
