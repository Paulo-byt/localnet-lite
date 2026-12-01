"""Chain connection and wallets for the reference subnet.

`connect_client()` is the one-line plug-in, `localnet_lite.connect()`
(docs/LITE_CHAIN_SPEC.md §2): LNL_MODE picks Lite, Real or the plain SDK client.

Wallets: with LNL_MODE=lite or real, in-memory dev keys (//Alice, //Bob, ...); otherwise
an ordinary keyfile wallet named by BT_WALLET / BT_WALLET_HOTKEY.
"""

from __future__ import annotations

import contextlib
import os
import socket

import bittensor as bt

import localnet_lite
from localnet_lite.dev_keys import DEV_MODES, dev_wallet
from localnet_lite.registration import burned_register

# Captures 3-8: roughly a third of shielded registration attempts on the official
# localnet's 0.25 s blocks landed; 10 attempts with a one-block pause between them.
REGISTER_ATTEMPTS = 10
# Shielded-registration failures seen on the official localnet that a retry can clear.
TRANSIENT_SHIELD_ERRORS = (
    "shielded inner expiration is not yet finalized",  # capture 3
    "The pool marked the extrinsic invalid after submission",  # capture 5
    "AncientBirthBlock",  # parity CI run 46405369378: a retry after a dropped attempt
    # parity CI runs 46411341691, 46414050051: a later re-signed attempt; the SDK's own
    # remedy for it is to re-sign and retry, which each attempt does (root cause open, D10)
    "BadProof",
)


def connect_client() -> bt.Client:
    # The one line: LNL_MODE=lite -> the Lite chain, real -> the forwarded localnet, unset ->
    # the plain SDK client for LNL_NETWORK (default "local").
    return localnet_lite.connect(os.environ.get("LNL_NETWORK", "local"))


def wallet_for(dev_name: str):
    if os.environ.get("LNL_MODE", "").lower() in DEV_MODES:
        return dev_wallet(dev_name)
    return bt.Wallet(
        name=os.environ.get("BT_WALLET", "default"),
        hotkey=os.environ.get("BT_WALLET_HOTKEY", "default"),
    )


def netuid() -> int:
    return int(os.environ.get("LNL_NETUID", "2"))  # a fresh localnet already has 0 and 1


def publishable_host() -> str:
    """A local address a miner may publish with ServeAxon.

    The chain rejects exactly 127.0.0.1 (pallets/subtensor/src/subnets/serving.rs
    `is_valid_ip_address`), and so does Lite. 127.0.0.2 is valid and routes to loopback
    on Linux and Windows. macOS configures only 127.0.0.1, so there we use the machine's
    primary IPv4 address (found without sending any packet).
    """
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.2", 0))
        return "127.0.0.2"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))  # TEST-NET-1: UDP connect only picks a route
        return s.getsockname()[0]


async def ensure_registered(client: bt.Client, wallet, uid_netuid: int) -> int:
    """Register the wallet's hotkey on the subnet if needed; return its uid."""
    hotkey = wallet.hotkey.ss58_address
    mg = await client.subnets.metagraph(uid_netuid)
    if mg is None:
        raise SystemExit(f"subnet {uid_netuid} does not exist (run owner.py first)")
    neuron = mg.by_hotkey(hotkey)
    for attempt in range(1, REGISTER_ATTEMPTS + 1):
        if neuron is not None:
            return neuron.uid
        try:
            # Real mode registers in the clear: Shield can't land through a remote link
            # on 0.25 s blocks (localnet_lite.registration, DECISIONS.md D13).
            result = await burned_register(client, wallet, uid_netuid)
            result.raise_for_failure()
        except bt.ChainError as e:
            # Shielded registration on the official localnet's 0.25 s blocks occasionally
            # never lands ("shielded inner expiration is not yet finalized", capture 3).
            # Re-read and retry: the metagraph check above makes this idempotent.
            text = f"{getattr(e, 'name', None) or ''} {e}"  # the error name and its message
            transient = any(m in text for m in TRANSIENT_SHIELD_ERRORS)
            if not transient or attempt == REGISTER_ATTEMPTS:
                raise
            # one line per retry, so a run's retries can be counted by error type
            print(f"registration attempt {attempt} failed, retrying: {text.strip()[:200]}")
            await client.wait_for_block(await client.block() + 1, timeout=60)
        mg = await client.subnets.metagraph(uid_netuid)
        neuron = mg.by_hotkey(hotkey) if mg else None
    raise SystemExit(f"registered {hotkey} but it is not in the metagraph")
