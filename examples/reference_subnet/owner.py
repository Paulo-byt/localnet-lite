"""Reference subnet owner: creates the subnet the miner and validator use.

    LNL_MODE=lite python -m examples.reference_subnet.owner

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


async def main() -> None:
    wallet = wallet_for("charlie")
    async with connect_client() as client:
        result = await create_subnet(client, wallet)
        print("subnet created:", result.data or result.message)


if __name__ == "__main__":
    asyncio.run(main())
