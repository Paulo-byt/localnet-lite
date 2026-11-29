"""Throwaway Spike 3 prototype: a tiny shared chain-state server.

One asyncio process holds the state; any number of client processes talk to it
over localhost TCP with newline-delimited JSON:

    -> {"id": 1, "op": "register", "args": {"netuid": 1, "hotkey": "hk-0"}}
    <- {"id": 1, "ok": true, "result": {"uid": 0}}

Every op runs to completion on the single event loop, so each one is atomic:
concurrent clients can't interleave half-applied writes. A block clock advances
the head every `--block-time` seconds; `advance` moves it on demand.

Run: python server.py [--port 0] [--block-time 0.25]
Prints `LISTENING <port>` once ready. Stops on the `shutdown` op, Ctrl-C or SIGTERM.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
from dataclasses import dataclass, field

from memstats import memory_mb


@dataclass
class Subnet:
    owner: str
    tempo: int = 360
    neurons: dict[int, dict] = field(default_factory=dict)  # uid -> {hotkey, axon, registered_at}
    weights: dict[int, dict[int, float]] = field(default_factory=dict)  # src uid -> {dst uid: w}


class Chain:
    def __init__(self) -> None:
        self.block = 0
        self.subnets: dict[int, Subnet] = {}
        self.ops = 0

    # -- helpers --------------------------------------------------------------
    def _subnet(self, netuid: int) -> Subnet:
        if netuid not in self.subnets:
            raise KeyError(f"SubnetNotExists: {netuid}")
        return self.subnets[netuid]

    def _uid(self, sn: Subnet, hotkey: str) -> int:
        for uid, n in sn.neurons.items():
            if n["hotkey"] == hotkey:
                return uid
        raise KeyError(f"HotKeyNotRegisteredInSubNet: {hotkey}")

    # -- ops (all synchronous: each runs atomically on the loop) --------------
    def op_block(self) -> int:
        return self.block

    def op_advance(self, n: int = 1) -> int:
        self.block += int(n)
        return self.block

    def op_create_subnet(self, owner: str) -> dict:
        netuid = max(self.subnets, default=0) + 1
        self.subnets[netuid] = Subnet(owner=owner)
        return {"netuid": netuid}

    def op_register(self, netuid: int, hotkey: str) -> dict:
        sn = self._subnet(netuid)
        try:
            return {"uid": self._uid(sn, hotkey), "already": True}
        except KeyError:
            uid = len(sn.neurons)
            sn.neurons[uid] = {"hotkey": hotkey, "axon": None, "registered_at": self.block}
            return {"uid": uid, "already": False}

    def op_serve_axon(self, netuid: int, hotkey: str, ip: str, port: int) -> dict:
        sn = self._subnet(netuid)
        uid = self._uid(sn, hotkey)
        sn.neurons[uid]["axon"] = {"ip": ip, "port": int(port), "block": self.block}
        return {"uid": uid}

    def op_set_weights(self, netuid: int, hotkey: str, uids: list, weights: list) -> dict:
        sn = self._subnet(netuid)
        src = self._uid(sn, hotkey)
        if len(uids) != len(weights):
            raise ValueError("WeightVecLengthIsLow: uids and weights differ in length")
        unknown = [u for u in uids if u not in sn.neurons]
        if unknown:
            raise KeyError(f"UidVecContainInvalidOne: {unknown}")
        total = sum(weights) or 1.0
        sn.weights[src] = {int(u): w / total for u, w in zip(uids, weights, strict=True)}
        return {"uid": src, "n": len(uids)}

    def op_metagraph(self, netuid: int) -> dict:
        sn = self._subnet(netuid)
        return {
            "netuid": netuid,
            "block": self.block,
            "owner": sn.owner,
            "n": len(sn.neurons),
            "neurons": {str(u): n for u, n in sn.neurons.items()},
            "weights": {
                str(s): {str(d): w for d, w in row.items()} for s, row in sn.weights.items()
            },
        }

    def op_stats(self) -> dict:
        return {"ops": self.ops, "block": self.block, "subnets": len(self.subnets), **memory_mb()}


async def serve(port: int, block_time: float) -> None:
    chain = Chain()
    stop = asyncio.Event()
    writers: set[asyncio.StreamWriter] = set()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writers.add(writer)
        try:
            while line := await reader.readline():
                req = json.loads(line)
                op = req.get("op")
                try:
                    if op == "shutdown":
                        resp = {"ok": True, "result": None}
                        stop.set()
                    else:
                        fn = getattr(chain, f"op_{op}", None)
                        if fn is None:
                            raise ValueError(f"unknown op {op!r}")
                        resp = {"ok": True, "result": fn(**req.get("args", {}))}
                        chain.ops += 1
                except Exception as e:
                    resp = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                resp["id"] = req.get("id")
                writer.write(json.dumps(resp).encode() + b"\n")
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writers.discard(writer)
            writer.close()

    async def clock() -> None:
        while True:
            await asyncio.sleep(block_time)
            chain.block += 1

    server = await asyncio.start_server(handle, "127.0.0.1", port)
    clock_task = asyncio.create_task(clock())
    print(f"LISTENING {server.sockets[0].getsockname()[1]}", flush=True)
    try:
        await stop.wait()
    finally:
        clock_task.cancel()
        server.close()
        for w in list(writers):
            w.close()
        await server.wait_closed()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--block-time", type=float, default=0.25)
    args = ap.parse_args()
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(args.port, args.block_time))
    return 0


if __name__ == "__main__":
    sys.exit(main())
