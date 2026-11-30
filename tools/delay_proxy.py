"""A TCP proxy that adds a fixed one-way delay to every chunk, in both directions.

    python tools/delay_proxy.py --listen 19944 --target 127.0.0.1:9944 --delay-ms 150

Simulates a remote link (such as `gh codespace ports forward`) in front of a local node:
every request and every response arrives `delay` later, in order, with no bandwidth cap.
So a round trip costs 2 x delay extra. Stdlib only; used by CI's remote-link test
(Phase 6, A1). Prints `LISTENING <port>` once ready, and stops on Ctrl-C or SIGTERM.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import time


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, delay: float) -> None:
    """Copy reader -> writer, holding each chunk until `delay` after it arrived."""
    queue: asyncio.Queue[tuple[float, bytes]] = asyncio.Queue()

    async def pump() -> None:
        while True:
            due, data = await queue.get()
            if not data:
                break
            wait = due - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            writer.write(data)
            await writer.drain()

    sender = asyncio.create_task(pump())
    try:
        while data := await reader.read(65536):
            queue.put_nowait((time.monotonic() + delay, data))
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        queue.put_nowait((0.0, b""))
        with contextlib.suppress(Exception):
            await sender
        with contextlib.suppress(Exception):
            writer.close()


async def start(listen: int, target: tuple[str, int], delay: float) -> asyncio.Server:
    """Start the proxy; the caller owns the returned server."""

    async def handle(c_reader: asyncio.StreamReader, c_writer: asyncio.StreamWriter) -> None:
        try:
            u_reader, u_writer = await asyncio.open_connection(*target)
        except OSError:
            c_writer.close()
            return
        await asyncio.gather(
            _pipe(c_reader, u_writer, delay),
            _pipe(u_reader, c_writer, delay),
            return_exceptions=True,
        )

    return await asyncio.start_server(handle, "127.0.0.1", listen)


async def serve(listen: int, target: tuple[str, int], delay: float) -> None:
    server = await start(listen, target, delay)
    print(f"LISTENING {server.sockets[0].getsockname()[1]}", flush=True)
    async with server:
        await server.serve_forever()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="delay_proxy")
    ap.add_argument("--listen", type=int, default=0)
    ap.add_argument("--target", default="127.0.0.1:9944")
    ap.add_argument("--delay-ms", type=float, default=0.0, help="one-way delay per chunk")
    args = ap.parse_args(argv)
    host, _, port = args.target.rpartition(":")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(args.listen, (host or "127.0.0.1", int(port)), args.delay_ms / 1000))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
