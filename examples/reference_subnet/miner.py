"""Reference miner: registers, publishes ip:port (ServeAxon), serves POST /sort over plain HTTP.

    LNL_MODE=lite LNL_NETUID=2 python -m examples.reference_subnet.miner --port 8091

Only btauth/1-signed requests from hotkeys registered on the subnet are served
(401 for a bad or missing signature, 403 for a valid signature from an outsider).
The trust list is refreshed from the metagraph every block.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import bittensor as bt

from . import protocol
from .chain import connect_client, ensure_registered, netuid, publishable_host, wallet_for


class MinerServer:
    """The miner's HTTP endpoint. Thread-based; no chain access of its own."""

    def __init__(self, hotkey_ss58: str, host: str = "127.0.0.1", port: int = 0) -> None:
        self.hotkey = hotkey_ss58
        self._allowed: frozenset[str] = frozenset()
        self.served = 0
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # http.server calls do_<METHOD>
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try:
                    caller = bt.http_auth.verify(
                        dict(self.headers.items()),
                        body,
                        method="POST",
                        path=self.path,  # raw request target, as sent
                        self_hotkey_ss58=server.hotkey,
                    )
                except bt.http_auth.AuthError as e:
                    return self._reply(401, {"error": str(e)})
                if self.path != protocol.PATH:
                    return self._reply(404, {"error": "unknown path"})
                if caller.hotkey_ss58 not in server._allowed:
                    return self._reply(403, {"error": "not registered on this subnet"})
                values = json.loads(body)["values"]
                server.served += 1
                return self._reply(200, {"sorted": protocol.solve(values)})

            def _reply(self, code: int, obj: dict) -> None:
                data = protocol.encode(obj)
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:  # keep stdout quiet
                pass

        self._httpd = ThreadingHTTPServer((host, port), Handler)
        self.host, self.port = self._httpd.server_address[:2]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def trust(self, hotkeys: set[str]) -> None:
        """Serve these senders (all sr25519). Refresh from each new metagraph."""
        self._allowed = frozenset(hotkeys)
        bt.http_auth.configure_verifier(
            self.hotkey, trusted_sender_schemes={hk: bt.CRYPTO_SR25519 for hk in hotkeys}
        )

    def start(self) -> MinerServer:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


async def publish(client: bt.Client, wallet, subnet: int, ip: str, port: int) -> None:
    result = await client.execute(bt.ServeAxon(netuid=subnet, ip=ip, port=port), wallet)
    result.raise_for_failure()


async def setup(client: bt.Client, wallet, subnet: int, ip: str, port: int) -> int:
    """Register and publish (the traced workload's sequence)."""
    uid = await ensure_registered(client, wallet, subnet)
    await publish(client, wallet, subnet, ip, port)
    return uid


async def refresh(client: bt.Client, server: MinerServer, subnet: int) -> int:
    """Trust every hotkey registered on the subnet except our own; return how many."""
    mg = await client.subnets.metagraph(subnet)
    peers = {n.hotkey for n in mg.neurons if n.hotkey != server.hotkey} if mg else set()
    server.trust(peers)
    return len(peers)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", default=None, help="default: a publishable local address")
    ap.add_argument("--port", type=int, default=8091)
    args = ap.parse_args()

    wallet = wallet_for("bob")
    subnet = netuid()
    ip = args.ip or publishable_host()  # the chain rejects 127.0.0.1
    server = MinerServer(wallet.hotkey.ss58_address, ip, args.port).start()
    try:
        async with connect_client() as client:
            uid = await ensure_registered(client, wallet, subnet)
            # Trust the subnet's current peers BEFORE publishing the address: a validator
            # that sees the axon may query at once (on Real's slower links it did, and got
            # 403 before the first refresh).
            await refresh(client, server, subnet)
            await publish(client, wallet, subnet, ip, server.port)
            print(f"miner uid {uid} serving http://{ip}:{server.port}{protocol.PATH}", flush=True)
            while True:
                await refresh(client, server, subnet)
                await client.wait_for_block()
    finally:
        server.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:  # Ctrl+C: stop cleanly, no traceback
        print("miner stopped.")
