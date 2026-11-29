"""The reference workload as one function, so every run follows the same call sequence.

Used by trace_surface.py (upstream's FakeSubstrate), capture_localnet.py (the official
localnet) and the Lite end-to-end and trace-parity tests (LiteSubstrate). Order:

  owner:     RegisterSubnet
  miner:     BurnedRegister
  validator: BurnedRegister
  owner:     StartCall -> commit-reveal off
  miner:     ServeAxon (publishable local address) -> HTTP server up -> refresh trust list
  validator: one round (metagraph -> signed POST /sort -> score -> SetWeights)
  validator: wait for the next block
"""

from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from typing import Any

import bittensor as bt

from . import miner as miner_mod
from . import owner as owner_mod
from . import validator as validator_mod
from .chain import ensure_registered, publishable_host


async def run_workload(
    client: bt.Client,
    *,
    owner,
    miner_w,
    validator_w,
    recorder: Any = None,
    netuid_if_unknown: int | None = None,
    host: str | None = None,
    before_activate: Callable[[int], Awaitable[Any]] | None = None,
) -> dict:
    """Run the workload once; returns the outcome. `recorder.role` is set per step."""

    def role(name: str) -> None:
        if recorder is not None:
            recorder.role = name

    out: dict[str, Any] = {}
    role("owner")
    created = await owner_mod.create_subnet(client, owner)
    netuid = int((created.data or {}).get("netuid", netuid_if_unknown or 0))
    if not netuid:
        raise RuntimeError(f"no netuid in the RegisterSubnet result: {created.data!r}")
    out["netuid"] = netuid

    # Register both neurons before the owner activates the subnet: on the official localnet,
    # shielded registrations made before start_call landed (capture 1) and the ones made
    # after it didn't (captures 3 and 5).
    role("miner")
    out["miner_uid"] = await ensure_registered(client, miner_w, netuid)
    role("validator")
    out["validator_uid"] = await ensure_registered(client, validator_w, netuid)
    if before_activate is not None:  # e.g. localnet setup that must not be traced
        await before_activate(netuid)
    role("owner")
    await owner_mod.activate_subnet(client, owner, netuid)

    role("miner")
    host = host or publishable_host()
    server = miner_mod.MinerServer(miner_w.hotkey.ss58_address, host).start()
    try:
        await miner_mod.setup(client, miner_w, netuid, host, server.port)
        role("miner")
        out["miner_trusts"] = await miner_mod.refresh(client, server, netuid)
        role("validator")
        out["round"] = await validator_mod.run_round(client, validator_w, netuid, random.Random(0))
        out["miner_served"] = server.served
        target = await client.block() + 1
        await client.wait_for_block(target, timeout=60)
    finally:
        server.stop()
    out["endpoint"] = host
    return out


def completed(outcome: dict) -> bool:
    """The workload's success criterion: the miner was served and weights were set."""
    return (
        outcome.get("miner_served", 0) >= 1
        and (outcome.get("round") or {}).get("set_weights") is True
    )
