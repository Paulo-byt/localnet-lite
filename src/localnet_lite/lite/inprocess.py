"""In-process mode: a Lite chain inside this Python process, with no `lnl up` and no socket.

    import localnet_lite
    async with localnet_lite.connect(in_process=True) as client:   # a fresh chain
        ...

    from localnet_lite.lite.inprocess import LiteChain
    with LiteChain() as chain:                    # one chain, several clients, helpers
        sub = chain.subtensor()                   # blocking bt.Subtensor (or `await` it)
        chain.warp(361)                           # as `lnl warp 361`
        print(chain.why(1))                       # as `lnl why 1`

The chain is the same code as `lnl up`'s server: `Server.dispatch` and `Server.answer` from
lite/server.py, run on an event loop of its own on one thread, with the block clock and the
drand worker. So requests are serialized exactly as in the server process, and the helpers
(warp, why) can be called from a plain test. Every request and result goes through the
wire codec, as over the socket, so a client sees the same Python types in both modes.
The pytest plugin (localnet_lite.pytest_plugin) builds its fixtures on this.

`close()` stops the clock, the drand worker and the thread (CLAUDE.md rule b).
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import Any

from . import wire
from .client import LiteSubstrate
from .server import LITE_NETWORK, Server
from .state import Chain


def _same_as_the_wire(value: Any) -> Any:
    """What the other end of the socket would see: bytes stay bytes, tuples become lists."""
    return wire.decode(wire.encode(value))


class Explanation(dict):
    """`lnl why`'s result (the --json dict); str() is the text `lnl why` prints."""

    def __str__(self) -> str:
        from .. import why

        return why.render_mechanisms(self) if "mechanisms" in self else why.render(self)

    def detail(self) -> str:
        """The text of `lnl why --detail`."""
        from .. import why

        return why.render_mechanisms(self) if "mechanisms" in self else why.render(self, True)


class LiteChain:
    """A Lite chain on its own thread. Thread-safe: every request runs on the chain's loop."""

    def __init__(
        self,
        *,
        block_time: float | None = 0,
        fork: str | Path | dict | None = None,
        commit_reveal: bool | None = None,
    ) -> None:
        """block_time: 0 (the default) makes blocks on demand (Server.on_demand), so a test
        is fast and gives the same result every run; a number runs a clock, as `lnl up`
        does; None takes the captured localnet's (0.25 s)."""
        from .defaults import load_defaults

        defaults = load_defaults()
        self.block_time = defaults.block_time if block_time is None else float(block_time)
        self.chain = Chain(defaults)
        self.fork_info: dict | None = None
        if fork is not None:
            from . import fork as fork_mod

            self.fork_info = fork_mod.load(
                self.chain, _fork_data(fork), commit_reveal=commit_reveal
            )
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._closed = False
        self._thread = threading.Thread(target=self._run, name="lnl-in-process", daemon=True)
        self._thread.start()
        self._ready.wait()

    # -- the chain's thread ------------------------------------------------------------------
    def _run(self) -> None:
        loop = self._loop
        asyncio.set_event_loop(loop)
        self.server = Server(self.chain, self.block_time)
        tasks = [loop.create_task(c) for c in (self.server.clock(), self.server.drand_worker())]
        loop.call_soon(self._ready.set)
        try:
            loop.run_forever()
        finally:
            for t in tasks:
                t.cancel()
            loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    # -- requests ----------------------------------------------------------------------------
    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("this in-process Lite chain is closed")

    async def answer(self, op: str, args: dict, who: object = None) -> dict:
        """The server's response to one request, from any event loop."""
        self._check_open()
        fut = asyncio.run_coroutine_threadsafe(
            self.server.answer(op, _same_as_the_wire(args), who), self._loop
        )
        return _same_as_the_wire(await asyncio.wrap_future(fut))

    def call(self, op: str, **args: Any) -> Any:
        """One op, blocking (as `service.call` is for `lnl up`); errors raise as the CLI's do."""
        self._check_open()
        if threading.current_thread() is self._thread:
            raise RuntimeError("LiteChain.call can't be used from the chain's own thread")
        fut = asyncio.run_coroutine_threadsafe(
            self.server.answer(op, _same_as_the_wire(args), None), self._loop
        )
        resp = _same_as_the_wire(fut.result())
        if resp.get("ok"):
            return resp.get("result")
        if resp.get("chain_error"):
            raise RuntimeError(f"{resp['chain_error']}: {resp.get('error', '')}")
        raise RuntimeError(str(resp.get("error")))

    # -- helpers -----------------------------------------------------------------------------
    @property
    def head(self) -> int:
        return int(self.call("info")["head"])

    def advance(self, blocks: int = 1) -> int:
        """Produce `blocks` blocks now (the head afterwards)."""
        return int(self.call("advance", n=blocks))

    def warp(self, blocks: int) -> dict:
        """`lnl warp`: fast-forward `blocks` blocks, every block run; the summary."""
        from .. import warp

        return warp.run(self.call, blocks)

    def why(
        self,
        uid: int,
        netuid: int | None = None,
        *,
        block: int | None = None,
        mechanism: int | None = None,
    ) -> Explanation:
        """`lnl why`: why a neuron got its incentive, dividends and emission in an epoch."""
        result = self.call("why", netuid=netuid, uid=uid, block=block, mechanism=mechanism)
        return Explanation(result)

    def substrate(self) -> InProcessSubstrate:
        return InProcessSubstrate(self)

    def client(self, **kw: Any):
        """An async `bt.Client` on this chain (`async with chain.client() as c:`)."""
        import bittensor as bt

        return bt.Client(LITE_NETWORK, substrate=self.substrate(), **kw)

    def subtensor(self, **kw: Any):
        """A `bt.Subtensor` on this chain: blocking, or awaited for async code."""
        import bittensor as bt

        return bt.Subtensor(LITE_NETWORK, substrate=self.substrate(), **kw)

    # -- lifecycle ---------------------------------------------------------------------------
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)

    def __enter__(self) -> LiteChain:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _fork_data(fork: str | Path | dict) -> dict:
    if isinstance(fork, dict):
        return fork
    import gzip

    raw = Path(fork).read_bytes()
    return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)


class InProcessSubstrate(LiteSubstrate):
    """LiteSubstrate with the socket replaced by direct requests to a LiteChain. When it
    made its own chain (`connect(in_process=True)`), closing it closes the chain too."""

    def __init__(self, lite: LiteChain | None = None, **chain_options: Any) -> None:
        from .._connect import _keep_sdk_cache_local

        # as in Lite mode: the SDK's caches go to the state dir ($LNL_HOME, else ./.lnl),
        # never ~/.bittensor (fresh-user.yml checks that nothing documented writes there)
        _keep_sdk_cache_local()
        super().__init__("in-process", 0)
        self.lite = lite
        self._owns = lite is None
        self._chain_options = chain_options  # for the chain it makes on connect

    async def _exchange(self, op: str, args: dict) -> dict:
        if self.lite is None:
            await self.connect()
        assert self.lite is not None
        return await self.lite.answer(op, args, self)

    async def connect(self) -> None:
        if self.lite is None:  # made on first use, so an unused client starts nothing
            self.lite = LiteChain(**self._chain_options)
        if self._spec_version is None:
            self._spec_version = int((await self._call("info"))["spec_version"])

    async def close(self) -> None:
        if self._owns and self.lite is not None:
            lite, self.lite, self._spec_version = self.lite, None, None
            await asyncio.to_thread(lite.close)

    async def blocks(self, *, finalized: bool = False):
        """An endless stream of new heads (finalized == head in Lite)."""
        last = await self.block_number()
        while True:
            header = await self._call("wait_block", after=last)
            last = int(header["number"])
            yield {"header": header}
