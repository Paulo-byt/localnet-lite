"""Capture golden defaults and answers from the official subtensor localnet (CI only).

    LNL_CAPTURE_ENDPOINT=ws://127.0.0.1:9944 LNL_CAPTURE_OUT=capture.json \
      python -m examples.reference_subnet.capture_localnet

Runs against a real node through the SDK's public `bt.RpcSubstrate`, wrapped in
RecordingSubstrate so every call is logged and every read keeps its decoded result. In order:

1. Fund the dev roles from //Alice (the only pre-funded account on localnet).
2. **Reference workload**, in exactly the order trace_surface.py uses (owner creates the
   subnet; miner registers and serves; validator registers; miner refreshes; validator
   runs one round; wait one block). This is the real-chain trace.
3. **Probes** for LITE_CHAIN_SPEC.md §9:
   Q1 can a validator set weights with no stake, and after staking?
   Q2 is `start_call` needed before emissions (and when is it allowed)?
   Q3 the decoded shape of `SubnetEpochConsensus`;
   Q4 registration and other default costs.
4. Default chain and subnet parameters, plus pallet constants.

Every step is wrapped: a failure is recorded, not fatal, so the capture always completes.
Dev keys are used; this only ever talks to a local chain.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import importlib.metadata as md
import json
import os
import random
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

import bittensor as bt

from localnet_lite.dev_keys import dev_wallet

from . import miner as miner_mod
from . import owner as owner_mod
from . import validator as validator_mod
from .chain import ensure_registered
from .recording import RecordingSubstrate, jsonable

S = bt.storage.SubtensorModule
SUBNET_ITEMS = [
    # the 14 items the reference workload reads (LITE_CHAIN_SPEC.md §4) ...
    "Burn",
    "CollateralLockShare",
    "CommitRevealWeightsEnabled",
    "LastUpdate",
    "MaxWeightsLimit",
    "MechanismCountCurrent",
    "MinAllowedWeights",
    "SubnetEpochConsensus",
    "SubnetworkN",
    "WeightsSetRateLimit",
    "TokenSymbol",
    # ... plus the defaults the spec's state model needs
    "Tempo",
    "ImmunityPeriod",
    "ActivityCutoff",
    "ServingRateLimit",
    "MaxAllowedUids",
    "MaxAllowedValidators",
    "NetworkRegistrationAllowed",
    "MinBurn",
    "MaxBurn",
    "Kappa",
    "Rho",
    "BondsMovingAverage",
    "AdjustmentInterval",
    "TargetRegistrationsPerInterval",
    "FirstEmissionBlockNumber",
    "SubtokenEnabled",
    "NetworkRegisteredAt",
    "SubnetOwner",
    "SubnetOwnerHotkey",
    "WeightsVersionKey",
    "Difficulty",
    "ValidatorPermit",
]
GLOBAL_ITEMS = [
    "TxRateLimit",
    "NetworkRateLimit",
    "StakeThreshold",
    "NetworkMinLockCost",
    "NetworkLastLockCost",
    "TotalNetworks",
]
CONSTANT_PALLETS = ["SubtensorModule", "Balances", "Aura", "MevShield", "Commitments"]


class Capture:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {"steps": []}
        self.t0 = time.monotonic()

    async def step(self, name: str, coro):
        t = time.monotonic()
        entry: dict[str, Any] = {"step": name}
        try:
            entry["value"] = jsonable(await coro)
            entry["ok"] = True
        except BaseException as e:  # record everything, never abort the capture
            entry["ok"] = False
            entry["error"] = f"{type(e).__name__}: {e}"[:800]
            entry["trace"] = traceback.format_exc(limit=6)[-1500:]
        entry["seconds"] = round(time.monotonic() - t, 2)
        self.data["steps"].append(entry)
        print(f"[{time.monotonic() - self.t0:7.1f}s] {name}: {'ok' if entry['ok'] else 'FAIL'}")
        return entry.get("value")


def result_summary(r: bt.ExtrinsicResult) -> dict:
    err = r.error
    return {
        "success": r.success,
        "message": r.message,
        "error_name": getattr(err, "name", None),
        "error_code": str(getattr(err, "code", None)) if err else None,
        "fee_rao": int(r.fee.rao) if getattr(r, "fee", None) is not None else None,
        "events": jsonable(r.events)[:20] if r.events else [],
        "data": jsonable(r.data),
    }


async def wait_blocks(client: bt.Client, n: int, timeout: float = 300) -> int:
    target = await client.block() + n
    await client.wait_for_block(target, timeout=timeout)
    return target


async def free_rao(client: bt.Client, ss58: str) -> int:
    return int((await client.balances.get(ss58)).rao)


async def read_items(client: bt.Client, names: list[str], params: list | None) -> dict:
    out = {}
    for name in names:
        try:
            out[name] = jsonable(await client.query(getattr(S, name), params))
        except Exception as e:
            out[name] = {"__error__": f"{type(e).__name__}: {e}"[:200]}
    return out


async def read_constants(client: bt.Client) -> dict:
    out: dict[str, Any] = {}
    for pallet in CONSTANT_PALLETS:
        cls = getattr(bt.constants, pallet, None)
        if cls is None:
            continue
        for name, item in vars(cls).items():
            if name.startswith("_") or not isinstance(item, tuple):
                continue
            try:
                out[f"{pallet}.{name}"] = jsonable(await client.constant(item))
            except Exception as e:
                out[f"{pallet}.{name}"] = {"__error__": f"{type(e).__name__}: {e}"[:200]}
    return out


def find_netuid(result: bt.ExtrinsicResult | None, before: set[int], after: set[int]) -> int:
    data = (result.data if result is not None else None) or {}
    for key in ("netuid", "net_uid"):
        if key in data:
            return int(data[key])
    new = sorted(after - before)
    if not new:
        raise RuntimeError(f"no new netuid (before={sorted(before)}, after={sorted(after)})")
    return new[0]


async def netuids(client: bt.Client) -> set[int]:
    rows = await client.query_map(S.NetworksAdded)
    return {int(k) for k, v in rows if v}


async def compact_metagraph(client: bt.Client, netuid: int) -> dict:
    mg = await client.subnets.metagraph(netuid)
    if mg is None:
        return {"exists": False}
    return {
        "block": mg.block,
        "tempo": mg.tempo,
        "last_step": mg.last_step,
        "blocks_since_last_step": mg.blocks_since_last_step,
        "num_uids": mg.num_uids,
        "max_uids": mg.max_uids,
        "price": mg.price,
        "neurons": [
            {
                "uid": n.uid,
                "hotkey": n.hotkey,
                "active": n.active,
                "validator_permit": n.validator_permit,
                "axon": n.axon,
                "incentive": n.incentive,
                "dividends": n.dividends,
                "rank": n.rank,
                "trust": n.trust,
                "consensus": n.consensus,
                "emission_rao": int(n.emission.rao),
                "alpha_stake_rao": int(n.alpha_stake.rao),
                "tao_stake_rao": int(n.tao_stake.rao),
                "last_update": n.last_update,
                "block_at_registration": n.block_at_registration,
            }
            for n in mg.neurons
        ],
    }


async def capture(endpoint: str, cap: Capture) -> dict:
    os.environ["LNL_MODE"] = "lite"  # dev keys: local chain only
    os.environ["BTCLI_TOKEN_SYMBOLS_CACHE"] = os.path.join(
        tempfile.mkdtemp(prefix="lnl-capture-"), "token_symbols.json"
    )
    rpc = bt.RpcSubstrate(endpoint, fallback_endpoints=[], archive_endpoints=[])
    rec = RecordingSubstrate(rpc, keep_results=True)
    client = bt.Client(endpoint, substrate=rec)
    alice, bob, charlie = dev_wallet("alice"), dev_wallet("bob"), dev_wallet("charlie")
    owner, miner_w, validator_w = charlie, bob, alice
    d = cap.data
    d["captured_at"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    d["sdk"] = {
        "bittensor": md.version("bittensor"),
        "bittensor_core": md.version("bittensor-core"),
    }
    d["image"] = {
        "name": os.environ.get("LNL_CAPTURE_IMAGE"),
        "digest": os.environ.get("LNL_CAPTURE_DIGEST"),
    }

    async with client:
        rec.recording = False  # setup isn't part of the workload trace
        chain = d["chain"] = {}
        chain["head_at_start"] = await cap.step("head", client.block())
        chain["spec_version"] = await cap.step("spec_version", client.spec_version())
        chain["block_time_s"] = await cap.step("block_time", rpc.block_time())
        chain["genesis_hash"] = await cap.step("genesis", rpc.block_hash(0))
        chain["netuids_at_start"] = sorted(await cap.step("netuids", netuids(client)) or [])
        d["accounts"] = {
            "alice_free_rao_at_start": await cap.step(
                "alice balance", free_rao(client, alice.coldkey.ss58_address)
            )
        }
        for who, amount in ((charlie, 5000), (bob, 200)):
            d["accounts"][f"fund_{who.name}"] = await cap.step(
                f"fund {who.name}",
                _transfer(client, alice, who.coldkey.ss58_address, amount),
            )
        d["costs"] = {
            "network_registration_cost": await cap.step(
                "network registration cost",
                client.runtime(
                    bt.runtime_api.SubnetRegistrationRuntimeApi.get_network_registration_cost, []
                ),
            ),
        }
        before = await netuids(client)
        owner_before = await free_rao(client, owner.coldkey.ss58_address)

        # --- 2. the reference workload, in trace_surface.py's order ---------------------
        rec.recording = True
        w = d["workload"] = {}
        rec.role = "owner"
        created: dict[str, bt.ExtrinsicResult] = {}

        async def create() -> dict:
            created["r"] = await owner_mod.create_subnet(client, owner)
            return result_summary(created["r"])

        w["create_subnet"] = await cap.step("owner: create subnet", create())
        rec.recording = False
        after = await netuids(client)
        netuid = find_netuid(created.get("r"), before, after)
        w["netuid"] = netuid
        d["costs"]["register_network_charged_rao"] = owner_before - await free_rao(
            client, owner.coldkey.ss58_address
        )
        burn = await client.query(S.Burn, [netuid])
        miner_before = await free_rao(client, miner_w.coldkey.ss58_address)
        rec.recording = True

        rec.role = "miner"
        server = miner_mod.MinerServer(miner_w.hotkey.ss58_address).start()
        try:
            w["miner_uid"] = await cap.step(
                "miner: register + serve",
                miner_mod.setup(client, miner_w, netuid, "127.0.0.1", server.port),
            )
            rec.recording = False
            d["costs"]["burn_rao"] = jsonable(burn)
            d["costs"]["burned_register_charged_rao"] = miner_before - await free_rao(
                client, miner_w.coldkey.ss58_address
            )
            rec.recording = True
            rec.role = "validator"
            w["validator_uid"] = await cap.step(
                "validator: register", ensure_registered(client, validator_w, netuid)
            )
            rec.role = "miner"
            w["miner_trusts"] = await cap.step(
                "miner: refresh", miner_mod.refresh(client, server, netuid)
            )
            rec.role = "validator"
            w["round"] = await cap.step(
                "validator: round",
                validator_mod.run_round(client, validator_w, netuid, random.Random(0)),
            )
            w["miner_served"] = server.served
            await cap.step("validator: wait_for_block", wait_blocks(client, 1, timeout=60))
            rec.recording = False
            w["trace"] = [
                {"method": m, "target": t, "role": r, "count": n}
                for (m, t, r), n in sorted(rec.log.items())
            ]
            w["sequence"] = [list(x) for x in rec.sequence]

            # --- 3. probes -----------------------------------------------------------------
            q = d["questions"] = {}
            q["q3_epoch_consensus"] = await cap.step(
                "Q3 SubnetEpochConsensus", client.query(S.SubnetEpochConsensus, [netuid])
            )
            d["subnet_params"] = await cap.step(
                "subnet params", read_items(client, SUBNET_ITEMS, [netuid])
            )
            d["global_params"] = await cap.step(
                "global params", read_items(client, GLOBAL_ITEMS, None)
            )
            d["constants"] = await cap.step("constants", read_constants(client))
            q["q1_set_weights"] = await cap.step(
                "Q1 set weights",
                _probe_weights(client, validator_w, netuid, w.get("miner_uid")),
            )
            q["q2_start_call"] = await cap.step(
                "Q2 start call", _probe_start_call(client, owner, netuid)
            )
            d["metagraph_after_emissions"] = await cap.step(
                "metagraph after start call + 2 tempos", compact_metagraph(client, netuid)
            )
        finally:
            server.stop()

    d["golden_reads"] = _dedupe(rec.samples)
    d["total_seconds"] = round(time.monotonic() - cap.t0, 1)
    return d


async def _execute(client, intent, wallet) -> dict:
    return result_summary(await client.execute(intent, wallet))


async def _transfer(client, src, dest_ss58: str, amount_tao: float) -> dict:
    return await _execute(client, bt.Transfer(dest_ss58=dest_ss58, amount_tao=amount_tao), src)


async def _probe_weights(client, validator_w, netuid: int, miner_uid) -> dict:
    """Q1: weights with no stake, then after AddStake (waiting out the rate limit)."""
    out: dict[str, Any] = {}
    hot = validator_w.hotkey.ss58_address
    uids = [miner_uid] if miner_uid is not None else [0]
    limit = int(await client.query(S.WeightsSetRateLimit, [netuid]) or 0)
    out["weights_set_rate_limit"] = limit
    await wait_blocks(client, limit + 1)
    out["no_stake"] = await _execute(
        client, bt.SetWeights(netuid=netuid, uids=uids, weights=[1.0]), validator_w
    )
    out["add_stake_10_tao"] = await _execute(
        client, bt.AddStake(hotkey_ss58=hot, netuid=netuid, amount_tao=10), validator_w
    )
    await wait_blocks(client, limit + 1)
    out["after_stake"] = await _execute(
        client, bt.SetWeights(netuid=netuid, uids=uids, weights=[1.0]), validator_w
    )
    out["metagraph"] = await compact_metagraph(client, netuid)
    return out


async def _probe_start_call(client, owner, netuid: int) -> dict:
    """Q2: emissions before start_call; when start_call is allowed; emissions after."""
    out: dict[str, Any] = {}
    tempo = int(await client.query(S.Tempo, [netuid]) or 0)
    out["tempo"] = tempo
    out["first_emission_block_before"] = jsonable(
        await client.query(S.FirstEmissionBlockNumber, [netuid])
    )
    await wait_blocks(client, tempo + 2, timeout=900)
    out["metagraph_before_start_call"] = await compact_metagraph(client, netuid)
    attempts = []
    for _ in range(40):
        r = await _execute(client, bt.StartCall(netuid=netuid), owner)
        r["block"] = await client.block()
        attempts.append(r)
        if r["success"]:
            break
        await wait_blocks(client, 10)
    out["start_call_attempts"] = attempts
    out["registered_at"] = jsonable(await client.query(S.NetworkRegisteredAt, [netuid]))
    out["first_emission_block_after"] = jsonable(
        await client.query(S.FirstEmissionBlockNumber, [netuid])
    )
    await wait_blocks(client, 2 * tempo + 2, timeout=1200)
    return out


def _dedupe(samples: list[dict]) -> list[dict]:
    seen, out = set(), []
    for s in samples:
        key = (s["method"], s["target"], json.dumps(s["params"], sort_keys=True))
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def main() -> int:
    endpoint = os.environ.get("LNL_CAPTURE_ENDPOINT", "ws://127.0.0.1:9944")
    out = Path(os.environ.get("LNL_CAPTURE_OUT", "localnet_capture.json"))
    cap = Capture()
    try:
        asyncio.run(capture(endpoint, cap))
    except BaseException as e:  # still write what we have
        cap.data["fatal"] = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=8)}"
        raise
    finally:
        data = cap.data
        out.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        failed = [s["step"] for s in data["steps"] if not s["ok"]]
        print(f"wrote {out}; {len(data['steps'])} steps, failed: {failed or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
