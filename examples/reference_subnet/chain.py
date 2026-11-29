"""Chain connection and wallets for the reference subnet.

`connect_client()` is the single line that will become `localnet_lite.connect()` once the
Lite chain exists (docs/LITE_CHAIN_SPEC.md, "The one-line plug-in"). Until then it is the
plain SDK client for the network in LNL_NETWORK (default "local").

Wallets: with LNL_MODE=lite or real, in-memory dev keys (//Alice, //Bob, ...); otherwise
an ordinary keyfile wallet named by BT_WALLET / BT_WALLET_HOTKEY.
"""

from __future__ import annotations

import os

import bittensor as bt

from localnet_lite.dev_keys import DEV_MODES, dev_wallet


def connect_client() -> bt.Client:
    return bt.Client(os.environ.get("LNL_NETWORK", "local"))  # -> localnet_lite.connect()


def wallet_for(dev_name: str):
    if os.environ.get("LNL_MODE", "").lower() in DEV_MODES:
        return dev_wallet(dev_name)
    return bt.Wallet(
        name=os.environ.get("BT_WALLET", "default"),
        hotkey=os.environ.get("BT_WALLET_HOTKEY", "default"),
    )


def netuid() -> int:
    return int(os.environ.get("LNL_NETUID", "1"))


async def ensure_registered(client: bt.Client, wallet, uid_netuid: int) -> int:
    """Register the wallet's hotkey on the subnet if needed; return its uid."""
    hotkey = wallet.hotkey.ss58_address
    mg = await client.subnets.metagraph(uid_netuid)
    if mg is None:
        raise SystemExit(f"subnet {uid_netuid} does not exist (run owner.py first)")
    neuron = mg.by_hotkey(hotkey)
    if neuron is None:
        result = await client.execute(bt.BurnedRegister(netuid=uid_netuid), wallet)
        result.raise_for_failure()
        mg = await client.subnets.metagraph(uid_netuid)
        neuron = mg.by_hotkey(hotkey) if mg else None
        if neuron is None:
            raise SystemExit(f"registered {hotkey} but it is not in the metagraph")
    return neuron.uid
