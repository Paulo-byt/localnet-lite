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
import sys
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


async def blocks_until_weights_allowed(client: bt.Client, subnet: int, uid: int) -> int:
    """Blocks to wait before SetWeights passes the rate limit (0 = now).

    The chain sets LastUpdate[uid] at registration, so even a new validator waits
    WeightsSetRateLimit blocks before its first SetWeights (captured from the official
    localnet; pallet check_rate_limit).
    """
    S = bt.storage.SubtensorModule
    limit = int(await client.query(S.WeightsSetRateLimit, [subnet]) or 0)
    last = list(await client.query(S.LastUpdate, [subnet]) or [])
    last_update = int(last[uid]) if uid < len(last) else 0
    if last_update == 0:
        return 0
    return max(0, last_update + limit - await client.block())


async def run_round(client: bt.Client, wallet, subnet: int, rng: random.Random) -> dict:
    mg = await client.subnets.metagraph(subnet)
    scores = await score_miners(wallet, mg, rng) if mg else {}
    result = None
    if any(scores.values()):
        me = mg.by_hotkey(wallet.hotkey.ss58_address)
        if me is not None and (wait := await blocks_until_weights_allowed(client, subnet, me.uid)):
            await client.wait_for_block(await client.block() + wait, timeout=wait * 30 + 60)
        uids = sorted(scores)
        result = await client.execute(
            bt.SetWeights(netuid=subnet, uids=uids, weights=[scores[u] for u in uids]), wallet
        )
    return {"scores": scores, "set_weights": None if result is None else result.success}


def describe_round(result: dict, encoding: str | None = None) -> str:
    """One readable line per round, e.g. "validator scored miner uid 1: 0.998 · weights set ✓".
    Plain ASCII marks when the console can't show the others."""
    encoding = encoding or getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        "·✓✗".encode(encoding)
        dot, yes, no = "·", "✓", "✗"
    except (UnicodeEncodeError, LookupError):
        dot, yes, no = "-", "(ok)", "(FAILED)"
    scores = {u: s for u, s in sorted(result["scores"].items()) if s}
    if not scores:
        return f"validator found no miner to score {dot} weights not set"
    who = "miner" if len(scores) == 1 else "miners"
    scored = ", ".join(f"uid {u}: {s:.3f}" for u, s in scores.items())
    weights = "weights set " + yes if result["set_weights"] else "weights NOT set " + no
    return f"validator scored {who} {scored} {dot} {weights}"


async def wait_for_miners(client: bt.Client, wallet, subnet: int, timeout_s: float) -> int:
    """Wait until at least one other neuron has published an ip:port (the miner may still be
    registering); returns how many there are, 0 if none appeared in time."""
    me = wallet.hotkey.ss58_address
    deadline = time.monotonic() + timeout_s
    while True:
        mg = await client.subnets.metagraph(subnet)
        served = [n for n in (mg.neurons if mg else []) if n.axon and n.hotkey != me]
        if served or time.monotonic() > deadline:
            return len(served)
        await client.wait_for_block(await client.block() + 1, timeout=60)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=0, help="0 = run forever")
    ap.add_argument("--blocks-per-round", type=int, default=5)
    ap.add_argument(
        "--wait-for-miners",
        type=float,
        default=120,
        help="seconds to wait for a served miner before the first round",
    )
    args = ap.parse_args()

    # The subnet owner validates: on a new subnet only the owner's uid holds a validator
    # permit. Others are refused at submission with BadRequest (the localnet v602 image's
    # pool code for NeuronNoValidatorPermit, which older runtimes returned).
    wallet = wallet_for("charlie")
    subnet = netuid()
    rng = random.Random()
    async with connect_client() as client:
        uid = await ensure_registered(client, wallet, subnet)
        print(f"validator uid {uid}")
        if not await wait_for_miners(client, wallet, subnet, args.wait_for_miners):
            print(f"no miner has published an ip:port after {args.wait_for_miners:.0f} s")
        done, weights_set = 0, 0
        while args.rounds == 0 or done < args.rounds:
            result = await run_round(client, wallet, subnet, rng)
            print(describe_round(result), flush=True)
            weights_set += bool(result["set_weights"])
            done += 1
            target = await client.block() + args.blocks_per_round
            await client.wait_for_block(target)
        if args.rounds and not weights_set:
            raise SystemExit("no round set weights: did a miner register and serve?")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:  # Ctrl+C: stop cleanly, no traceback
        print("validator stopped.")
