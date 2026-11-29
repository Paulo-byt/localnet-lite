"""Throwaway Spike 3 client: a blocking client for server.py, plus miner/validator roles.

Run as a role (each role is its own OS process):
    python client.py --port P --role miner     --netuid 1 --count 50
    python client.py --port P --role validator --netuid 1 --count 50

Prints one JSON line with what it did, latencies and its own RSS, then exits.
"""

from __future__ import annotations

import argparse
import json
import socket
import statistics
import sys
import time

from memstats import memory_mb


class ChainError(Exception):
    pass


class StateClient:
    def __init__(self, port: int, host: str = "127.0.0.1") -> None:
        self._sock = socket.create_connection((host, port), timeout=10)
        self._file = self._sock.makefile("rwb")
        self._next = 0
        self.latencies_ms: list[float] = []

    def call(self, op: str, **args):
        self._next += 1
        t = time.perf_counter()
        self._file.write(json.dumps({"id": self._next, "op": op, "args": args}).encode() + b"\n")
        self._file.flush()
        resp = json.loads(self._file.readline())
        self.latencies_ms.append((time.perf_counter() - t) * 1000)
        if resp.get("id") != self._next:
            raise ChainError(f"response id mismatch: {resp}")
        if not resp["ok"]:
            raise ChainError(resp["error"])
        return resp["result"]

    def close(self) -> None:
        self._file.close()
        self._sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def wait_for_subnet(c: StateClient, netuid: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            c.call("metagraph", netuid=netuid)
            return
        except ChainError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def run_miner(c: StateClient, netuid: int, count: int) -> dict:
    wait_for_subnet(c, netuid)
    uids = []
    for i in range(count):
        hk = f"miner-hk-{i}"
        uids.append(c.call("register", netuid=netuid, hotkey=hk)["uid"])
        c.call("serve_axon", netuid=netuid, hotkey=hk, ip="127.0.0.1", port=9000 + i)
    return {"registered": len(uids)}


def run_validator(c: StateClient, netuid: int, count: int) -> dict:
    wait_for_subnet(c, netuid)
    c.call("register", netuid=netuid, hotkey="validator-hk")
    sets, max_seen, seen_counts = 0, 0, set()
    for _ in range(count):
        mg = c.call("metagraph", netuid=netuid)
        miners = [int(u) for u, n in mg["neurons"].items() if n["hotkey"].startswith("miner-")]
        max_seen = max(max_seen, len(miners))
        seen_counts.add(len(miners))
        if miners:
            c.call(
                "set_weights",
                netuid=netuid,
                hotkey="validator-hk",
                uids=miners,
                weights=[1.0] * len(miners),
            )
            sets += 1
    # More than one distinct count = the validator read state while the miner process
    # was still writing it, i.e. the two processes genuinely interleaved.
    return {"weight_sets": sets, "max_miners_seen": max_seen, "distinct_counts": len(seen_counts)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--role", choices=["miner", "validator"], required=True)
    ap.add_argument("--netuid", type=int, default=1)
    ap.add_argument("--count", type=int, default=50)
    args = ap.parse_args()

    with StateClient(args.port) as c:
        start_block = c.call("block")
        t = time.perf_counter()
        did = (run_miner if args.role == "miner" else run_validator)(c, args.netuid, args.count)
        elapsed = time.perf_counter() - t
        lat = sorted(c.latencies_ms)
        report = {
            "role": args.role,
            **did,
            "calls": len(lat),
            "seconds": round(elapsed, 3),
            "p50_ms": round(statistics.median(lat), 3),
            "p99_ms": round(lat[int(len(lat) * 0.99) - 1], 3),
            "blocks_observed": c.call("block") - start_block,
            **memory_mb(),
        }
    print(json.dumps(report), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
