"""tools/delay_proxy.py: bytes pass through unchanged and in order, each way delayed."""

from __future__ import annotations

import asyncio
import importlib.util
import time
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "delay_proxy", Path(__file__).resolve().parents[1] / "tools" / "delay_proxy.py"
)
delay_proxy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(delay_proxy)


def test_round_trip_is_delayed_both_ways_and_bytes_are_intact() -> None:
    async def body() -> float:
        async def echo(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            while data := await r.read(1024):
                w.write(data)
                await w.drain()
            w.close()

        upstream = await asyncio.start_server(echo, "127.0.0.1", 0)
        proxy = await delay_proxy.start(0, upstream.sockets[0].getsockname()[:2], 0.1)
        port = proxy.sockets[0].getsockname()[1]
        try:
            r, w = await asyncio.open_connection("127.0.0.1", port)
            msgs = [b"one\n", b"two\n", b"three\n" * 1000]
            t0 = time.monotonic()
            for m in msgs:
                w.write(m)
                await w.drain()
            want = b"".join(msgs)
            got = b""
            while len(got) < len(want):
                got += await asyncio.wait_for(r.read(65536), 5)
            elapsed = time.monotonic() - t0
            assert got == want  # intact and in order
            w.close()
            return elapsed
        finally:
            proxy.close()
            upstream.close()
            await proxy.wait_closed()
            await upstream.wait_closed()

    elapsed = asyncio.run(body())
    assert 0.19 <= elapsed < 2.0  # 100 ms each way
