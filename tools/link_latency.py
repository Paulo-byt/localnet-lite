"""Time-to-first-byte through a forwarded RPC port, per request kind; one JSON line each.

    python tools/link_latency.py ws://127.0.0.1:9944 [ws://127.0.0.1:19944 ...] --repeat 3 --sdk

For each endpoint, `--repeat` times, on a fresh TCP connection each:
- http:        a JSON-RPC POST (Content-Length body), until the first response byte;
- upgrade:     a WebSocket upgrade GET (exactly what the websockets client sends), until
               the first byte of the 101 response;
- upgrade+frame: the same GET followed at once by one masked WebSocket frame;
- sdk (--sdk): `bt.Client(endpoint)` connect and one storage read, with the SDK's own 10 s
               handshake timeout.
Used for docs/evidence/real_forwarder_investigation.md.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import socket
import sys
import time
from urllib.parse import urlsplit

BODY = json.dumps({"id": 1, "jsonrpc": "2.0", "method": "chain_getHeader", "params": []}).encode()


def requests(host: str, port: int) -> dict[str, bytes]:
    key = base64.b64encode(os.urandom(16)).decode()
    upgrade = (
        f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
        "Sec-WebSocket-Extensions: permessage-deflate; client_max_window_bits\r\n"
        "User-Agent: Python/3.13 websockets/16.1.1\r\n\r\n"
    ).encode()
    mask = os.urandom(4)
    frame = bytes([0x81, 0x80 | len(BODY)]) + mask if len(BODY) < 126 else None
    if frame is None:
        frame = bytes([0x81, 0x80 | 126]) + len(BODY).to_bytes(2, "big") + mask
    frame += bytes(b ^ mask[i % 4] for i, b in enumerate(BODY))
    post = (
        f"POST / HTTP/1.1\r\nHost: {host}:{port}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(BODY)}\r\n\r\n"
    ).encode() + BODY
    return {"http": post, "upgrade": upgrade, "upgrade+frame": upgrade + frame}


def ttfb(host: str, port: int, payload: bytes, limit: float = 30.0) -> dict:
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=limit) as s:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            t_conn = time.monotonic()
            s.sendall(payload)
            first = s.recv(1)
            t1 = time.monotonic()
            return {
                "ok": bool(first),
                "connect_s": round(t_conn - t0, 3),
                "first_byte_s": round(t1 - t_conn, 3),
            }
    except OSError as e:
        return {"ok": False, "s": round(time.monotonic() - t0, 3), "error": repr(e)}


async def sdk(endpoint: str) -> dict:
    import bittensor as bt

    t0 = time.monotonic()
    try:
        async with bt.Client(endpoint, fallback_endpoints=[], archive_endpoints=[]) as c:
            t1 = time.monotonic()
            await c.query(bt.storage.System.Number)
        return {
            "ok": True,
            "connect_s": round(t1 - t0, 2),
            "total_s": round(time.monotonic() - t0, 2),
        }
    except Exception as e:
        return {
            "ok": False,
            "s": round(time.monotonic() - t0, 2),
            "error": f"{type(e).__name__}: {e}",
        }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("endpoints", nargs="+")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--sdk", action="store_true")
    a = ap.parse_args()
    for ep in a.endpoints:
        u = urlsplit(ep)
        for i in range(a.repeat):
            for kind, payload in requests(u.hostname, u.port).items():
                print(json.dumps({"endpoint": ep, "try": i + 1, "kind": kind,
                                  **ttfb(u.hostname, u.port, payload)}), flush=True)  # fmt: skip
            if a.sdk:
                print(json.dumps({"endpoint": ep, "try": i + 1, "kind": "sdk",
                                  **asyncio.run(sdk(ep))}), flush=True)  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
