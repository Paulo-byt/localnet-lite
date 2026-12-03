"""CI check (A1): a developer's OWN code registers on Real through a remote link.

    LNL_MODE=real LNL_REAL_ENDPOINT=ws://127.0.0.1:19944 \
        python tools/own_code_registration.py NETUID

Minimal "own code": it calls the SDK's registration directly on the client that
`localnet_lite.connect()` returns, as a developer would (no localnet_lite helper):

    async with localnet_lite.connect() as client:
        await client.execute(bt.BurnedRegister(netuid=netuid), wallet)

and the same through `connect_blocking()`. Run against the official localnet behind the
delay proxy (150 ms each way). Checks each registration landed, the neuron is in the
metagraph, and no MevShield event was emitted (the call went in the clear, D13). Prints one
line per check; exits 1 on the first failure.
"""

from __future__ import annotations

import asyncio
import sys
import time

import bittensor as bt

import localnet_lite
from localnet_lite.dev_keys import dev_wallet


def shielded(result) -> bool:
    return any("MevShield" in str(e) for e in result.events)


async def async_register(netuid: int, who: str) -> str:
    wallet = dev_wallet(who)
    t0 = time.monotonic()
    async with localnet_lite.connect() as client:
        r = await client.execute(bt.BurnedRegister(netuid=netuid), wallet)
        took = time.monotonic() - t0
        if not r.success:
            raise SystemExit(f"FAILED: connect() + execute(BurnedRegister) as {who}: {r.message}")
        mg = await client.subnets.metagraph(netuid)
        uid = mg.by_hotkey(wallet.hotkey.ss58_address)
    if uid is None:
        raise SystemExit(f"FAILED: {who}'s hotkey isn't in subnet {netuid}'s metagraph")
    if shielded(r):
        raise SystemExit(f"FAILED: {who}'s registration went through MEV Shield: {r.events}")
    return f"uid {uid.uid}, in the clear, landed in {took:.1f} s (extrinsic {r.extrinsic_id})"


def blocking_register(netuid: int, who: str) -> str:
    wallet = dev_wallet(who)
    sub = localnet_lite.connect_blocking()
    try:
        t0 = time.monotonic()
        r = sub.execute(bt.BurnedRegister(netuid=netuid), wallet)
        took = time.monotonic() - t0
    finally:
        sub.close()
    if not r.success:
        raise SystemExit(f"FAILED: connect_blocking() + execute(BurnedRegister): {r.message}")
    if shielded(r):
        raise SystemExit(f"FAILED: {who}'s blocking registration went through MEV Shield")
    return f"in the clear, landed in {took:.1f} s (extrinsic {r.extrinsic_id})"


def main() -> int:
    netuid = int(sys.argv[1])
    print(f"1. connect() + client.execute(bt.BurnedRegister) as dave: "
          f"{asyncio.run(async_register(netuid, 'dave'))}", flush=True)  # fmt: skip
    print(f"2. connect_blocking() + execute(bt.BurnedRegister) as eve: "
          f"{blocking_register(netuid, 'eve')}", flush=True)  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
