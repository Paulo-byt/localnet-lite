"""A call Lite doesn't support: one clear error naming it and suggesting Real mode (A4)."""

from __future__ import annotations

import subprocess
import sys
import textwrap

import pytest

from localnet_lite import LiteUnsupportedError
from localnet_lite.errors import REAL_HINT, install_unsupported_hook


def test_message_names_the_method_and_suggests_real_mode() -> None:
    e = LiteUnsupportedError("Lite does not support runtime API X.get_y yet")
    assert str(e) == f"Lite doesn't support runtime API X.get_y yet. {REAL_HINT}"
    assert "LNL_MODE=real" in str(e) and e.what == "runtime API X.get_y"
    assert isinstance(e, NotImplementedError)  # existing `except NotImplementedError` still works


def test_uncaught_error_prints_one_line_and_no_traceback(monkeypatch, capsys) -> None:
    import localnet_lite.errors as errors

    calls = []
    monkeypatch.setattr(errors, "_installed", False)
    monkeypatch.setattr(sys, "excepthook", lambda *a: calls.append(a))
    install_unsupported_hook()
    sys.excepthook(LiteUnsupportedError, LiteUnsupportedError("the SDK method get_block"), None)
    err = capsys.readouterr().err
    assert err.strip().splitlines() == [
        f"localnet-lite: Lite doesn't support the SDK method get_block yet. {REAL_HINT}"
    ]
    assert calls == []  # not handed to the default hook (no traceback)
    boom = ValueError("other")
    sys.excepthook(ValueError, boom, None)
    assert calls and calls[0][1] is boom  # everything else is untouched


def test_through_the_sdk_on_lite(tmp_path) -> None:
    pytest.importorskip("bittensor")
    script = textwrap.dedent(
        """
        import asyncio, os
        os.environ["LNL_MODE"] = "lite"
        import bittensor as bt
        import localnet_lite
        from localnet_lite import LiteUnsupportedError
        from localnet_lite.lite import service
        from pathlib import Path
        home = Path(os.environ["LNL_HOME"])
        service.up(home, 0.05)
        async def main():
            async with localnet_lite.connect() as c:
                try:
                    await c.runtime(bt.runtime_api.DelegateInfoRuntimeApi.get_delegates, [])
                except LiteUnsupportedError as e:
                    print("CAUGHT", e)
                await c.runtime(bt.runtime_api.DelegateInfoRuntimeApi.get_delegates, [])
        try:
            asyncio.run(main())
        finally:
            service.down(home)
        """
    )
    p = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        env={
            **__import__("os").environ,
            "LNL_HOME": str(tmp_path),
            "BTCLI_TOKEN_SYMBOLS_CACHE": str(tmp_path / "s.json"),
        },
    )
    assert (
        "CAUGHT Lite doesn't support runtime API DelegateInfoRuntimeApi.get_delegates" in p.stdout
    )
    assert p.returncode == 1
    assert "Traceback" not in p.stderr, p.stderr
    assert p.stderr.strip().startswith("localnet-lite: Lite doesn't support runtime API")
    assert "LNL_MODE=real" in p.stderr
