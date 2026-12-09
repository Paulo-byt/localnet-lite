"""Localnet Lite's pytest plugin: a Lite chain inside the test process (docs/PYTEST.md).

Installed with the package (entry point `pytest11`), so a project that depends on
`localnet-lite[sdk]` gets these fixtures with no conftest:

- `lite_chain`: a fresh in-process Lite chain (lite/inprocess.py LiteChain), with
  `lite_chain.warp(n)`, `lite_chain.why(uid)`, `lite_chain.advance(n)`, `lite_chain.head`,
  `lite_chain.client()` (async bt.Client) and `lite_chain.subtensor()`. Its scope is the
  ini option `lite_chain_scope` (default function: a new chain per test).
- `lite_client`: a `bt.Subtensor` on `lite_chain`. Blocking in a plain test; `await` it (or
  `async with`) in an async one.
- `dev_wallet`: `dev_wallet("bob")` gives the dev account //Bob (in memory, public keys
  every localnet knows; never use them anywhere else).

Blocks come on demand by default (each transaction makes one, each wait makes the ones it
waits for), so tests are fast and give the same result every run. `lite_block_time` (ini)
or `@pytest.mark.lite_chain(block_time=...)` runs a clock instead; the marker also takes
`fork=` (a `lnl fork` capture) and `commit_reveal=`.

This module imports nothing heavy: bittensor loads only when a fixture is used.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

SCOPES = ("function", "class", "module", "package", "session")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addini(
        "lite_chain_scope",
        "Localnet Lite: scope of the lite_chain fixture (function, class, module, package, "
        "session); default function",
        default="function",
    )
    parser.addini(
        "lite_block_time",
        "Localnet Lite: seconds per block for lite_chain; 0 (default) makes blocks on demand",
        default="0",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "lite_chain(block_time=0, fork=None, commit_reveal=None): options for the lite_chain "
        "fixture (Localnet Lite)",
    )


def _scope(fixture_name: str, config: pytest.Config) -> str:
    scope = str(config.getini("lite_chain_scope") or "function").strip()
    if scope not in SCOPES:
        raise pytest.UsageError(f"lite_chain_scope = {scope!r}: use one of {', '.join(SCOPES)}")
    return scope


@pytest.fixture(scope=_scope)
def lite_chain(request: pytest.FixtureRequest) -> Iterator[Any]:
    """A Lite chain in this process, stopped when the fixture's scope ends."""
    pytest.importorskip("bittensor", reason="the lite_chain fixture needs localnet-lite[sdk]")
    from localnet_lite.lite.inprocess import LiteChain

    options: dict[str, Any] = {"block_time": float(request.config.getini("lite_block_time"))}
    marker = request.node.get_closest_marker("lite_chain")
    if marker is not None:
        options.update(marker.kwargs)
    with LiteChain(**options) as chain:
        yield chain


@pytest.fixture
def lite_client(lite_chain: Any) -> Iterator[Any]:
    """A bt.Subtensor on lite_chain: blocking, or awaited in an async test."""
    sub = lite_chain.subtensor()
    yield sub
    import contextlib

    import bittensor as bt

    with contextlib.suppress(bt.BittensorError):
        sub.close()  # blocking mode; an awaited one closes with its own client


@pytest.fixture
def dev_wallet() -> Callable[..., Any]:
    """dev_wallet(name="alice"): a dev account's wallet, for the in-process chain."""
    pytest.importorskip("bittensor", reason="the dev_wallet fixture needs localnet-lite[sdk]")
    from localnet_lite.dev_keys import dev_wallet as make

    def wallet(name: str = "alice") -> Any:
        # allowed on any network: these fixtures only ever reach the in-process chain
        return make(name, allow_any_network=True)

    return wallet
