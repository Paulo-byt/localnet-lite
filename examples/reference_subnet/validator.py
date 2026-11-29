"""Reference validator: discovers miners from the metagraph, queries them, sets weights.

    LNL_MODE=lite LNL_NETUID=1 python -m examples.reference_subnet.validator --rounds 3

Each round: read the metagraph, send every miner with a published ip:port a signed
(btauth/1) POST /sort, score correctness and latency, submit SetWeights, then wait
`--blocks-per-round` blocks.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import time
import urllib.error
import urllib.request

import bittensor as bt

from . import protocol
from .chain import connect_client, ensure_registered, netuid, wallet_for


def query(wallet, axon: str, receiver_ss58: str, values: list[int]) -> tuple[list | None, float]:
    """One signed request to a miner; returns (answer or None, latency seconds)."""
    body = protocol.encode({"values": values})
    headers = bt.http_auth.sign(
        wallet, method="POST", path=protocol.PATH, body=body, receiver_ss58=receiver_ss58
    )
    req = urllib.request.Request(
        f"http://{axon}{protocol.PATH}",
        data=body,
        method="POST",
        headers={**headers, "Content-Type": "application/json"},
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=protocol.TIMEOUT_S) as resp:
            answer = json.loads(resp.read())["sorted"]
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        answer = None
    return answer, time.perf_counter() - start


async def score_miners(wallet, mg: bt.Metagraph, rng: random.Random) -> dict[int, float]:
    me = wallet.hotkey.ss58_address
    miners = [n for n in mg.neurons if n.axon and n.hotkey != me]

    async def one(n: bt.MetagraphNeuron) -> tuple[int, float]:
        challenge = protocol.make_challenge(rng)
        answer, latency = await asyncio.to_thread(query, wallet, n.axon, n.hotkey, challenge)
        return n.uid, protocol.score(challenge, answer, latency)

    return dict(await asyncio.gather(*(one(n) for n in miners)))


async def run_round(client: bt.Client, wallet, subnet: int, rng: random.Random) -> dict:
    mg = await client.subnets.metagraph(subnet)
    scores = await score_miners(wallet, mg, rng) if mg else {}
    result = None
    if any(scores.values()):
        uids = sorted(scores)
        result = await client.execute(
            bt.SetWeights(netuid=subnet, uids=uids, weights=[scores[u] for u in uids]), wallet
        )
    return {"scores": scores, "set_weights": None if result is None else result.success}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=0, help="0 = run forever")
    ap.add_argument("--blocks-per-round", type=int, default=5)
    args = ap.parse_args()

    wallet = wallet_for("alice")
    subnet = netuid()
    rng = random.Random()
    async with connect_client() as client:
        uid = await ensure_registered(client, wallet, subnet)
        print(f"validator uid {uid}")
        done = 0
        while args.rounds == 0 or done < args.rounds:
            print(await run_round(client, wallet, subnet, rng))
            done += 1
            target = await client.block() + args.blocks_per_round
            await client.wait_for_block(target)


if __name__ == "__main__":
    asyncio.run(main())
