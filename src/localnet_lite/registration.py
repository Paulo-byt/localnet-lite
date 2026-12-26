"""Neuron registration that works through a remote link (DECISIONS.md D13).

    result = await burned_register(client, wallet, netuid)

The SDK always submits burned registration MEV-shielded. On the official localnet's 0.25 s
blocks, a shielded submission must reach the node within about two blocks of reading the
shield key, and within an era anchored behind the best head. A client that reaches the node
through a link (Real mode's codespace port forward) spends longer than that on the SDK's
sequential round trips, so the registration never lands: on v602 with SDK 11.3.17, 0 of 4 at
every delay from 50 ms each way (CI run 51890580662), as on earlier SDKs (0 of 20 live).

On a private dev chain there is nothing to front-run, so in Real mode this registers in
the clear: `register_limit`, capped at the SDK's own limit (Burn x 1.05), with a normal era
and no shield key (4 of 4 at 150 and 250 ms each way, CI run 51903634243). SDK 11.3.17's
`submit_call` refuses unshielded registration, so the call goes through the SDK's private
substrate layer, `client._substrate` (`compose`, `query`, `submit`). `check_private_layer`
says plainly when an SDK release changes that layer, and a test pins it
(tests/test_registration.py), which Upstream watch runs nightly against the newest SDK.
Lite mode keeps the SDK's default path. Same pallet call, same chain effect. Nothing in the
SDK is patched.
"""

from __future__ import annotations

import inspect
import os
from decimal import Decimal

import bittensor as bt

# The SDK's own default cap for BurnedRegister: the current Burn x (1 + 5%).
RATE_TOLERANCE = 0.05
PRIVATE_LAYER = "client._substrate (compose, query, submit)"


def unshielded_registration(mode: str | None = None) -> bool:
    """True in Real mode (LNL_MODE=real, or `mode="real"`)."""
    mode = (mode if mode is not None else os.environ.get("LNL_MODE", "")).strip().lower()
    return mode == "real"


def limit_price(burn_rao: int, tolerance: float = RATE_TOLERANCE) -> int:
    """The SDK's cap for a burned registration: `int(burn x (1 + tolerance))`, in rao."""
    return int(burn_rao * (1 + Decimal(str(tolerance))))


def check_private_layer(client) -> object:
    """Return `client._substrate` if it still has the shape this module uses, else raise."""
    sub = getattr(client, "_substrate", None)
    problems = []
    if sub is None:
        problems.append("no client._substrate")
    else:
        for name, params in (
            ("compose", ("call",)),
            ("query", ("module", "storage_function", "params")),
            ("submit", ("call", "keypair", "period", "wait_for_inclusion",
                        "wait_for_finalization")),
        ):  # fmt: skip
            fn = getattr(sub, name, None)
            if fn is None or not inspect.iscoroutinefunction(fn):
                problems.append(f"no async {name}()")
                continue
            have = inspect.signature(fn).parameters
            missing = [p for p in params if p not in have]
            if missing:
                problems.append(f"{name}() has no {', '.join(missing)}")
    if problems:
        raise RuntimeError(
            "localnet-lite: Real-mode registration sends register_limit through the SDK's "
            f"private substrate layer, {PRIVATE_LAYER}, and bittensor {bt.__version__} "
            f"changed it ({'; '.join(problems)}). See DECISIONS.md D13"
        )
    return sub


async def register_limit_in_the_clear(
    client,
    wallet,
    netuid: int,
    hotkey: str | None = None,
    *,
    max_burn_rao: int | None = None,
    tolerance: float = RATE_TOLERANCE,
    **submit,
) -> bt.ExtrinsicResult:
    """`register_limit` signed by `wallet`'s coldkey, not MEV-shielded (see module doc).

    The cap is `max_burn_rao` when given, else Burn x (1 + `tolerance`), as the SDK derives
    it (1.05 by default). `submit` passes `period`, `wait_for_inclusion` and
    `wait_for_finalization` through."""
    sub = check_private_layer(client)
    if max_burn_rao is None:
        burn = int(await sub.query("SubtensorModule", "Burn", [netuid]))
        max_burn_rao = limit_price(burn, tolerance)
    call = bt.calls.SubtensorModule.register_limit(
        netuid=netuid,
        hotkey=hotkey or wallet.hotkey.ss58_address,
        limit_price=int(max_burn_rao),
    )
    return await sub.submit(await sub.compose(call), wallet.coldkey, **submit)


async def burned_register(
    client: bt.Client, wallet, netuid: int, *, mode: str | None = None
) -> bt.ExtrinsicResult:
    """Register `wallet`'s hotkey on `netuid`, in the clear in Real mode (see module doc)."""
    if unshielded_registration(mode):
        return await register_limit_in_the_clear(client, wallet, netuid)
    return await client.execute(bt.BurnedRegister(netuid=netuid), wallet)
