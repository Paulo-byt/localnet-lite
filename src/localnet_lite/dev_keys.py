"""In-memory development keys (//Alice, //Bob, ...): a quickstart needs no wallet files.

    from localnet_lite.dev_keys import dev_wallet
    alice = dev_wallet("alice")      # coldkey //Alice, hotkey //Alice//hot (sr25519)
    await client.execute(intent, alice)

`DevWallet` satisfies the SDK's `KeyedWallet` protocol (coldkey, coldkeypub, hotkey), which
every SDK `wallet=` parameter accepts. Nothing is read from or written to disk.

These are the well-known Substrate development accounts: their secrets are public, so anyone
can sign with them. `dev_wallet()` therefore refuses unless LNL_MODE is "lite" or "real"
(a local or Codespace chain). Pass `allow_any_network=True` only if you know why.

Requires the `sdk` extra (`uv sync --extra sdk`); bittensor is imported on first use only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

DEV_NAMES: tuple[str, ...] = ("alice", "bob", "charlie", "dave", "eve", "ferdie")
DEV_MODES = frozenset({"lite", "real"})
HOTKEY_SUFFIX = "//hot"


class DevKeysNotAllowed(RuntimeError):
    """Raised when dev keys are requested outside Lite or Real mode."""


@dataclass(frozen=True)
class DevWallet:
    """A wallet-shaped object holding in-memory dev keypairs (SDK `KeyedWallet`)."""

    name: str
    coldkey: Any
    hotkey: Any

    @property
    def coldkeypub(self) -> Any:
        return self.coldkey

    def __repr__(self) -> str:  # never print key material
        return (
            f"DevWallet({self.name!r}, coldkey={self.coldkey.ss58_address}, "
            f"hotkey={self.hotkey.ss58_address})"
        )


def dev_uri(name: str) -> str:
    """'alice' -> '//Alice'. Only the standard Substrate dev names are accepted."""
    key = name.strip().lower()
    if key not in DEV_NAMES:
        raise ValueError(f"unknown dev account {name!r}; choose one of {', '.join(DEV_NAMES)}")
    return "//" + key.capitalize()


def check_mode(allow_any_network: bool = False) -> None:
    mode = os.environ.get("LNL_MODE", "").strip().lower()
    if mode not in DEV_MODES and not allow_any_network:
        raise DevKeysNotAllowed(
            "dev keys (//Alice, ...) have public secrets and are only allowed with "
            f"LNL_MODE=lite or LNL_MODE=real (got {mode or 'unset'!r})"
        )


def dev_wallet(name: str = "alice", *, allow_any_network: bool = False) -> DevWallet:
    """Coldkey //Name and hotkey //Name//hot, both sr25519, built in memory."""
    uri = dev_uri(name)
    check_mode(allow_any_network)
    from bittensor import CRYPTO_SR25519
    from bittensor.sp_core import Keypair

    return DevWallet(
        name=name.strip().lower(),
        coldkey=Keypair.create_from_uri(uri, CRYPTO_SR25519),
        hotkey=Keypair.create_from_uri(uri + HOTKEY_SUFFIX, CRYPTO_SR25519),
    )
