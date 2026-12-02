"""`localnet_lite.connect()`: one line that picks the chain from LNL_MODE.

    client = localnet_lite.connect()            # async bt.Client
    sub = localnet_lite.connect_blocking()      # blocking bt.Subtensor

| LNL_MODE       | returns                                                                |
|----------------|------------------------------------------------------------------------|
| unset / empty  | the plain SDK client, built exactly as the caller asked: unchanged     |
| lite           | a client on LiteSubstrate (lnl-state from `lnl up`), Lite network label |
| real           | a client on the Real-mode endpoint (real_endpoint()), no public fallbacks |
| anything else  | ValueError: never fall through to finney by accident                    |

Only public SDK constructor parameters are used (network, substrate, fallback_endpoints,
archive_endpoints); nothing in the SDK is patched (docs/LITE_CHAIN_SPEC.md §2).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

MODES = ("lite", "real")
REAL_DEFAULT_ENDPOINT = "ws://127.0.0.1:9944"


def state_dir() -> Path:
    """Where `lnl up` keeps its state: $LNL_HOME, else ./.lnl."""
    return Path(os.environ.get("LNL_HOME") or ".lnl")


def lite_address() -> tuple[str, int]:
    """(host, port) of the running lnl-state: $LNL_LITE_ADDR or <state dir>/state.json."""
    if addr := os.environ.get("LNL_LITE_ADDR"):
        host, _, port = addr.rpartition(":")
        return host or "127.0.0.1", int(port)
    path = state_dir() / "state.json"
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RuntimeError(
            f"Lite chain not running (no {path}): start it with `lnl up`, or set LNL_LITE_ADDR"
        ) from None
    return info["host"], int(info["port"])


def real_endpoint() -> str:
    """$LNL_REAL_ENDPOINT, else the port `lnl up --real` forwarded (<state dir>/real.json),
    else ws://127.0.0.1:9944 (the official localnet's own port, e.g. on any Docker host)."""
    if endpoint := os.environ.get("LNL_REAL_ENDPOINT"):
        return endpoint
    try:
        info = json.loads((state_dir() / "real.json").read_text(encoding="utf-8"))
        return str(info["endpoint"])
    except (OSError, ValueError, KeyError, TypeError):
        return REAL_DEFAULT_ENDPOINT


def check_real_link() -> None:
    """Before a Real-mode client is handed out: if `lnl up --real` forwarded the endpoint,
    check it answers, and restart a dead or stalled forwarder (real.ensure_link). Endpoints
    set with LNL_REAL_ENDPOINT, or a node on this machine, aren't ours to manage."""
    if os.environ.get("LNL_REAL_ENDPOINT"):
        return
    import sys

    from . import real

    real.ensure_link(state_dir(), say=lambda m: print(m, file=sys.stderr, flush=True))


def _mode() -> str:
    mode = os.environ.get("LNL_MODE", "").strip().lower()
    if mode and mode not in MODES:
        raise ValueError(
            f"unknown LNL_MODE={os.environ['LNL_MODE']!r}: use 'lite' or 'real', or unset it "
            "for the normal SDK client"
        )
    return mode


def _keep_sdk_cache_local() -> None:
    """The SDK caches token symbols per network in ~/.bittensor on connect. In Lite mode,
    point that cache (the SDK's own BTCLI_TOKEN_SYMBOLS_CACHE setting) into the state dir."""
    if "BTCLI_TOKEN_SYMBOLS_CACHE" not in os.environ:
        d = state_dir()
        d.mkdir(parents=True, exist_ok=True)
        os.environ["BTCLI_TOKEN_SYMBOLS_CACHE"] = str((d / "token_symbols.json").resolve())
    # Real mode's RPC backend caches runtime metadata in ~/.bittensor/runtime-cache (live
    # run, 30 Nov); BITTENSOR_RUNTIME_CACHE_DIR is the SDK's own setting for it.
    if "BITTENSOR_RUNTIME_CACHE_DIR" not in os.environ:
        os.environ["BITTENSOR_RUNTIME_CACHE_DIR"] = str((state_dir() / "runtime-cache").resolve())


def _kwargs(mode: str, network: str | None, kw: dict[str, Any]) -> tuple[tuple, dict]:
    if mode == "lite":
        from .errors import install_error_hook
        from .lite.client import LiteSubstrate
        from .lite.server import LITE_NETWORK

        _keep_sdk_cache_local()
        install_error_hook()
        return (LITE_NETWORK,), {**kw, "substrate": LiteSubstrate(*lite_address())}
    if mode == "real":
        from .errors import install_error_hook

        _keep_sdk_cache_local()
        install_error_hook()
        check_real_link()
        return (real_endpoint(),), {"fallback_endpoints": [], "archive_endpoints": [], **kw}
    return ((network,) if network is not None else ()), kw


CONNECT_ATTEMPTS = 3


def real_client_class():
    """bt.Client whose connect() survives a stall on the codespace link: on a connection
    failure it closes, checks the link (restarting a dead or stalled forwarder), and tries
    again, up to CONNECT_ATTEMPTS times. Only public SDK methods (connect, close) are used;
    the relay behind `gh` stalls now and then for 10-45 s, longer than the SDK's fixed 10 s
    WebSocket handshake timeout (docs/evidence/real_forwarder_investigation.md)."""
    import asyncio
    import contextlib
    import sys

    import bittensor as bt

    from .errors import is_connection_error

    class RealClient(bt.Client):
        async def connect(self):
            for attempt in range(1, CONNECT_ATTEMPTS + 1):
                try:
                    return await super().connect()
                except Exception as e:
                    if attempt == CONNECT_ATTEMPTS or not is_connection_error(e):
                        raise
                    first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
                    print(
                        f"Real mode: connecting failed ({first}); checking the link and "
                        f"retrying ({attempt}/{CONNECT_ATTEMPTS - 1})",
                        file=sys.stderr,
                        flush=True,
                    )
                    with contextlib.suppress(Exception):  # already failed; we reconnect next
                        await self.close()
                    await asyncio.to_thread(check_real_link)
            raise AssertionError("unreachable")

    return RealClient


def connect(network: str | None = None, **kw: Any):
    """An async `bt.Client`; LNL_MODE picks the backend (see the module docstring)."""
    mode = _mode()
    import bittensor as bt

    args, kwargs = _kwargs(mode, network, kw)
    if mode == "real":
        return real_client_class()(*args, **kwargs)
    return bt.Client(*args, **kwargs)


def connect_blocking(network: str | None = None, **kw: Any):
    """A blocking `bt.Subtensor`; LNL_MODE picks the backend (see the module docstring)."""
    mode = _mode()
    import bittensor as bt

    args, kwargs = _kwargs(mode, network, kw)
    return bt.Subtensor(*args, **kwargs)
