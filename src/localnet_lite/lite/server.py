"""lnl-state: the Lite chain server (one process, asyncio, stdlib only).

    python -m localnet_lite.lite.server [--port 0] [--block-time S] [--state-dir .lnl]

Every request runs to completion on one event loop, so each op is atomic and concurrent
clients (miner, validator, ...) can't interleave half-applied writes (Spike 3). A clock
produces a block every `block_time` seconds; each transaction also gets its own block
(instant inclusion and finality, LITE_CHAIN_SPEC.md §6).

When listening, it writes <state-dir>/state.json ({pid, host, port, network, ...}) and prints
`LISTENING <port>`; on shutdown (op "shutdown", SIGTERM or Ctrl-C) it removes the file.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import signal
import sys
import time
from pathlib import Path

from . import wire
from .state import Chain, LiteError

LITE_NETWORK = "ws://lite.localnet-lite.invalid"  # a label, never "local" (spec §2)


class Server:
    def __init__(self, chain: Chain, block_time: float) -> None:
        self.chain = chain
        self.block_time = block_time
        self.new_block = asyncio.Condition()
        self.stop = asyncio.Event()
        self.writers: set[asyncio.StreamWriter] = set()
        self.started = time.time()
        # processes connected through connect()/LiteSubstrate (they say hello), per connection
        self.clients: dict[asyncio.StreamWriter, dict] = {}

    async def _notify(self) -> None:
        async with self.new_block:
            self.new_block.notify_all()

    async def produce_block(self) -> None:
        self.chain.produce_block()
        await self._notify()

    async def clock(self) -> None:
        while True:
            await asyncio.sleep(self.block_time)
            await self.produce_block()

    async def drand_worker(self, every: float = 0.25) -> None:
        """What the chain's drand pallet offchain worker does: fetch the quicknet pulses
        that pending commit-reveal commits wait for (lite/crv3.py). Idle, with no network
        use, while nothing is committed; the fetch runs on a thread so blocks keep coming."""
        said = None
        while True:
            await asyncio.sleep(every)
            for round_number in self.chain.drand_rounds_needed()[:8]:
                sig = await asyncio.to_thread(self.chain.drand.fetch, round_number)
                if sig is not None:
                    self.chain.add_pulse(round_number, sig)
            problem = self.chain.drand_problem()
            if problem != said:  # once per change, into lnl-state.log; lnl status shows it
                print(problem or "commit-reveal: the drand beacon answers again", flush=True)
                said = problem

    async def dispatch(self, op: str, args: dict):
        if op == "shutdown":
            self.stop.set()
            return None
        if op == "wait_block":  # long-poll: resolves once head > after
            after = int(args.get("after", self.chain.head))
            async with self.new_block:
                await self.new_block.wait_for(lambda: self.chain.head > after)
            return self.chain.header(self.chain.head)
        if op == "block_time":
            return self.block_time
        if op == "stats":
            from localnet_lite.lite.memstats import memory_mb

            return {
                "uptime_s": round(time.time() - self.started, 1),
                **self.chain.stats(),
                **memory_mb(),
                "block_time": self.block_time,
                "network": LITE_NETWORK,
            }
        fn = getattr(self.chain, f"op_{op}", None)
        if fn is None:
            raise ValueError(f"unknown op {op!r}")
        head = self.chain.head
        result = fn(**args)
        if self.chain.head != head:
            await self._notify()
        return result

    def connected(self) -> list[dict]:
        """One entry per connected client process (several connections may share a pid)."""
        by_pid: dict[int, dict] = {}
        for info in self.clients.values():
            entry = by_pid.setdefault(info["pid"], {**info, "connections": 0})
            entry["connections"] += 1
        return sorted(by_pid.values(), key=lambda c: c["pid"])

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.writers.add(writer)
        try:
            while line := await reader.readline():
                req = wire.decode(line)
                try:
                    op, args = req["op"], req.get("args", {})
                    if op == "hello":
                        self.clients[writer] = {
                            "pid": int(args["pid"]),
                            "name": str(args.get("name") or "python"),
                        }
                        result = None
                    elif op == "clients":
                        result = self.connected()
                    else:
                        result = await self.dispatch(op, args)
                    resp = {"ok": True, "result": result}
                except LiteError as e:
                    resp = {"ok": False, "error": str(e), "chain_error": e.name}
                except Exception as e:  # report, keep serving
                    resp = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                resp["id"] = req.get("id")
                writer.write(wire.encode(resp))
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self.writers.discard(writer)
            self.clients.pop(writer, None)
            writer.close()


def _write_ready(state_dir: Path, info: dict) -> Path:
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / "state.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(info, indent=2), encoding="utf-8")
    for attempt in range(50):
        try:
            os.replace(tmp, path)
            break
        except PermissionError:  # Windows: a reader (lnl up's poll) has it open right now
            if attempt == 49:
                raise
            time.sleep(0.02)
    return path


async def serve(port: int, block_time: float, state_dir: Path | None, chain: Chain) -> None:
    server = Server(chain, block_time)
    srv = await asyncio.start_server(server.handle, "127.0.0.1", port, limit=wire.MAX_LINE)
    real_port = srv.sockets[0].getsockname()[1]
    loop = asyncio.get_running_loop()
    for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None)):
        if sig is not None:
            with contextlib.suppress(NotImplementedError, RuntimeError):  # Windows: no handlers
                loop.add_signal_handler(sig, server.stop.set)
    ready = None
    if state_dir is not None:
        ready = _write_ready(
            state_dir,
            {
                "pid": os.getpid(),
                "host": "127.0.0.1",
                "port": real_port,
                "network": LITE_NETWORK,
                "block_time": block_time,
                "started_at": server.started,
            },
        )
    print(f"LISTENING {real_port}", flush=True)
    clock = asyncio.create_task(server.clock())
    drand = asyncio.create_task(server.drand_worker())
    try:
        await server.stop.wait()
    finally:
        clock.cancel()
        drand.cancel()
        srv.close()
        for w in list(server.writers):
            w.close()
        with contextlib.suppress(Exception):
            await srv.wait_closed()
        if ready is not None:
            with contextlib.suppress(FileNotFoundError):
                ready.unlink()


def main(argv: list[str] | None = None) -> int:
    from .defaults import load_defaults

    ap = argparse.ArgumentParser(prog="lnl-state")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--block-time", type=float, default=None, help="default: captured localnet")
    ap.add_argument("--state-dir", type=Path, default=None)
    ap.add_argument("--fork", type=Path, default=None, help="a capture to start from (lnl fork)")
    ap.add_argument("--fork-commit-reveal", choices=["mainnet", "on", "off"], default="mainnet")
    args = ap.parse_args(argv)
    defaults = load_defaults()
    block_time = args.block_time if args.block_time is not None else defaults.block_time
    chain = Chain(defaults)
    if args.fork is not None:
        import gzip

        from . import fork

        cr = {"mainnet": None, "on": True, "off": False}[args.fork_commit_reveal]
        fork.load(chain, json.loads(gzip.decompress(args.fork.read_bytes())), commit_reveal=cr)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(args.port, block_time, args.state_dir, chain))
    return 0


if __name__ == "__main__":
    sys.exit(main())
