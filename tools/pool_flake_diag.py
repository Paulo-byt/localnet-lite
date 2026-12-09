"""Diagnose the official localnet's pool flake (docs/evidence/pool_flake.md): many weight
commits, each with everything H1-H4 need logged.

    python tools/pool_flake_diag.py ws://127.0.0.1:9944 --commits 150 --out diag.jsonl

On a subnet with commit-reveal on (as tools/crv3_probe.py sets up), the owner commits its
weights over and over (the weights rate limit set to 0 by root, //Alice, the localnet's
sudo key). Each commit is built by the SDK's own builder (the one SetWeights uses) and
submitted hotkey-signed, in the clear, exactly as SetWeights does. One JSON line per commit:

- the nonce before and after (H1), the head when submitted and when the result came (H2);
- the reveal round the SDK chose, Drand.LastStoredRound at submission and at the result,
  and the block's place in its epoch (H3);
- the seconds since the container started (H4, from CONTAINER_STARTED in the environment);
- the result: success, the SDK's message, the chain error's name.

Dev keys on a local chain only; it refuses any endpoint that isn't a localnet.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time


async def nonce(c, bt, address: str) -> int:
    account = await c.query(bt.storage.System.Account, [address])
    return int((account or {}).get("nonce") or 0)


async def wait_for_new_pulse(c, D, max_blocks: int = 40) -> int:
    """Wait until Drand.LastStoredRound moves, so a commit submitted now has almost a whole
    drand round (3 s, about 12 fast blocks) before the next pulse can invalidate it."""
    start = int(await c.query(D.LastStoredRound) or 0)
    head = await c.block()
    for _ in range(max_blocks):
        head = await c.wait_for_block(head + 1, timeout=30) or head + 1
        now = int(await c.query(D.LastStoredRound) or 0)
        if now > start:
            return now
    return start


async def main(endpoint: str, commits: int, out: str, after_pulse: bool = False) -> int:
    if not endpoint.startswith(("ws://127.0.0.1", "ws://localhost")):
        raise SystemExit("pool_flake_diag runs against a local chain only")
    os.environ["LNL_MODE"], os.environ["LNL_REAL_ENDPOINT"] = "real", endpoint
    import bittensor as bt
    from bittensor.intents import weights as w

    import localnet_lite
    from localnet_lite.dev_keys import dev_wallet
    from localnet_lite.registration import burned_register

    S, D = bt.storage.SubtensorModule, bt.storage.Drand
    started = float(os.environ.get("CONTAINER_STARTED") or time.time())
    owner, miner, alice = dev_wallet("charlie"), dev_wallet("bob"), dev_wallet("alice")
    async with localnet_lite.connect() as c:
        r = await c.execute(bt.RegisterSubnet(), owner)
        netuid = int(r.data["netuid"])
        (await c.execute(bt.StartCall(netuid=netuid), owner)).raise_for_failure()
        (await burned_register(c, miner, netuid)).raise_for_failure()
        on = bt.SetHyperparameter(netuid=netuid, name="commit_reveal_weights_enabled", value=True)
        (await c.execute(on, owner)).raise_for_failure()
        inner = await c.compose(bt.calls.AdminUtils.sudo_set_weights_set_rate_limit(netuid, 0))
        (await c.submit_call(bt.calls.Sudo.sudo(call=inner), alice)).raise_for_failure()
        version = int(await c.query(S.CommitRevealWeightsVersion) or 4)
        hk = owner.hotkey
        tempo = int(await c.query(S.Tempo, [netuid]))
        sub = c._substrate  # the SDK's own connection, for its commit builder
        with open(out, "w", encoding="utf-8") as f:
            for i in range(commits):
                if after_pulse:  # the fix under test: commit just after a pulse is stored
                    await wait_for_new_pulse(c, D)
                head = await c.block()
                last_epoch = int(await c.query(S.LastEpochBlock, [netuid]) or 0)
                round_before = int(await c.query(D.LastStoredRound) or 0)
                nonce_before = await nonce(c, bt, hk.ss58_address)
                built = await w._build_timelocked(
                    sub, hk.public_key, netuid, 0, [1], [65535], 0, version
                )
                t0 = time.time()
                r = await c.submit_call(built.call, owner, signer="hotkey", shielded=False)
                head_after = await c.block()
                row = {
                    "i": i,
                    "since_container_s": round(t0 - started, 1),
                    "head": head,
                    "epoch_pos": head - last_epoch,
                    "tempo": tempo,
                    "nonce_before": nonce_before,
                    "nonce_after": await nonce(c, bt, hk.ss58_address),
                    "reveal_round": built.extras.get("reveal_round"),
                    "round_at_submit": round_before,
                    "round_at_result": int(await c.query(D.LastStoredRound) or 0),
                    "success": r.success,
                    "message": r.message,
                    "error": getattr(r.error, "name", None) if r.error else None,
                    "head_after": head_after,
                    "blocks_to_result": head_after - head,
                    "seconds": round(time.time() - t0, 2),
                }
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(json.dumps(row), flush=True)
                await c.wait_for_block(head_after + 2, timeout=60)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("endpoint")
    ap.add_argument("--commits", type=int, default=150)
    ap.add_argument("--out", default="pool-flake.jsonl")
    ap.add_argument("--after-pulse", action="store_true", help="commit right after a new pulse")
    a = ap.parse_args()
    sys.exit(asyncio.run(main(a.endpoint, a.commits, a.out, a.after_pulse)))
