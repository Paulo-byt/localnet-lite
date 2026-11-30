"""Neuron registration that works through a remote link (DECISIONS.md D13).

    result = await burned_register(client, wallet, netuid)

The SDK always submits `BurnedRegister` MEV-shielded (the intent sets
`mev_shield_required`). On the official localnet's 0.25 s blocks, a shielded submission
must reach the node within about two blocks of reading the shield key (`NextKey` rotates
every block), and within an 8-block era anchored at the finalized head, which trails the
best head by 4-6 blocks. A client that reaches the node through a link (Real mode's
codespace port forward) spends longer than that on the SDK's sequential round trips, so
the registration never lands (0 of 20 live; 0 of 4 in CI at ~100 ms or more of RTT).

On a private dev chain there is nothing to front-run, so in Real mode this registers in
the clear, through the SDK's public escape hatch `client.submit_call(...,
shielded=False)`: a normal 128-block era and no shield key (4 of 4 at 302 and 502 ms RTT
in CI). Lite mode keeps the SDK's default path. Same pallet call, same chain effect.
Nothing in the SDK is patched.
"""

from __future__ import annotations

import os

import bittensor as bt


def unshielded_registration(mode: str | None = None) -> bool:
    """True in Real mode (LNL_MODE=real, or `mode="real"`)."""
    mode = (mode if mode is not None else os.environ.get("LNL_MODE", "")).strip().lower()
    return mode == "real"


async def burned_register(
    client: bt.Client, wallet, netuid: int, *, mode: str | None = None
) -> bt.ExtrinsicResult:
    """Register `wallet`'s hotkey on `netuid`, in the clear in Real mode (see module doc)."""
    if unshielded_registration(mode):
        call = bt.calls.SubtensorModule.burned_register(
            netuid=netuid, hotkey=wallet.hotkey.ss58_address
        )
        return await client.submit_call(call, wallet, shielded=False)
    return await client.execute(bt.BurnedRegister(netuid=netuid), wallet)
