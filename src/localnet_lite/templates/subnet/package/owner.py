"""Reference subnet owner: creates and activates the subnet the miner and validator use.

    LNL_MODE=lite python -m examples.reference_subnet.owner

1. RegisterSubnet (the owner's hotkey becomes uid 0).
2. StartCall: emissions don't start without it (captured from the official localnet).
3. Turn commit-reveal weights off. The localnet default is on, which routes SetWeights
   through drand timelock commits; Lite only supports plain weights (DECISIONS.md D8).
   On Lite this is a no-op; on the real chain it makes the two behave the same.

Prints the new netuid; export it as LNL_NETUID for miner.py and validator.py.
"""

from __future__ import annotations

import asyncio

import bittensor as bt

from .chain import connect_client, wallet_for


async def create_subnet(client: bt.Client, wallet) -> bt.ExtrinsicResult:
    result = await client.execute(bt.RegisterSubnet(), wallet)
    result.raise_for_failure()
    return result


async def activate_subnet(client: bt.Client, wallet, netuid: int) -> None:
    (await client.execute(bt.StartCall(netuid=netuid), wallet)).raise_for_failure()
    (
        await client.execute(
            bt.SetHyperparameter(netuid=netuid, name="commit_reveal_weights_enabled", value=False),
            wallet,
        )
    ).raise_for_failure()


async def main() -> None:
    wallet = wallet_for("charlie")
    async with connect_client() as client:
        result = await create_subnet(client, wallet)
        netuid = int(result.data["netuid"])
        await activate_subnet(client, wallet, netuid)
        print(f"subnet {netuid} created and activated; export LNL_NETUID={netuid}")


if __name__ == "__main__":
    asyncio.run(main())
