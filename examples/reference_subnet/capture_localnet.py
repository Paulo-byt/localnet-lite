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
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

import bittensor as bt

from localnet_lite.dev_keys import dev_wallet

from . import validator as validator_mod
from .chain import ensure_registered
from .recording import RecordingSubstrate, jsonable
from .workload import completed, run_workload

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
    "AdminFreezeWindow",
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
    owner, miner_w, validator_w = charlie, bob, charlie  # the owner validates (permit, capture 9)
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
        dave = dev_wallet("dave")
        for who, amount in ((charlie, 5000), (dave, 5000), (bob, 200)):
            d["accounts"][f"fund_{who.name}"] = await cap.step(
                f"fund {who.name}",
                _transfer(client, alice, who.coldkey.ss58_address, amount),
            )
        d["costs"] = {
            "network_registration_cost_1st": await cap.step(
                "network registration cost (1st)", _network_cost(client)
            ),
        }
        # Localnet configuration, not part of the owner role: with tempo 10 and the default
        # 10-block AdminFreezeWindow, owner hyperparameter calls are rejected in every block
        # but the epoch block (AdminActionProhibitedDuringWeightsWindow). Root (Alice, the
        # localnet sudo key) shrinks the window just before the owner activates the subnet.
        # It runs after the registrations: in captures 3, 5 and 6 (root call first) every
        # shielded registration failed; in capture 1 (no root call) they landed.
        d["setup"] = {
            "admin_freeze_window_before": jsonable(await client.query(S.AdminFreezeWindow))
        }

        async def open_admin_window(_netuid: int) -> None:
            was = rec.recording
            rec.recording = False
            try:
                d["setup"]["set_admin_freeze_window_0"] = await _sudo(
                    client, alice, bt.calls.AdminUtils.sudo_set_admin_freeze_window(0)
                )
            finally:
                rec.recording = was

        owner_before = await free_rao(client, owner.coldkey.ss58_address)
        miner_before = await free_rao(client, miner_w.coldkey.ss58_address)

        # --- 2. the reference workload (workload.py, the same function every run uses) ---
        rec.recording = True
        outcome = await cap.step(
            "reference workload",
            run_workload(
                client,
                owner=owner,
                miner_w=miner_w,
                validator_w=validator_w,
                recorder=rec,
                before_activate=open_admin_window,
            ),
        )
        rec.recording = False
        w = d["workload"] = {"outcome": outcome, "completed": completed(outcome or {})}
        w["trace"] = [
            {"method": m, "target": t, "role": r, "count": n}
            for (m, t, r), n in sorted(rec.log.items())
        ]
        w["sequence"] = [list(x) for x in rec.sequence]
        netuid = int((outcome or {}).get("netuid") or max(await netuids(client)))
        d["costs"]["owner_charged_rao_create_start_crv"] = owner_before - await free_rao(
            client, owner.coldkey.ss58_address
        )
        d["costs"]["miner_charged_rao_register_serve"] = miner_before - await free_rao(
            client, miner_w.coldkey.ss58_address
        )

        # --- 3. probes and parameters ----------------------------------------------------
        q = d["questions"] = {}
        q["q3_epoch_consensus"] = await cap.step(
            "Q3 SubnetEpochConsensus", client.query(S.SubnetEpochConsensus, [netuid])
        )
        d["subnet_params"] = await cap.step(
            "subnet params", read_items(client, SUBNET_ITEMS, [netuid])
        )
        d["global_params"] = await cap.step("global params", read_items(client, GLOBAL_ITEMS, None))
        d["constants"] = await cap.step("constants", read_constants(client))
        q["q2_start_call"] = await cap.step("Q2 start call", _probe_start_call(client, dave, d))
        q["q1_weights_and_stake"] = await cap.step(
            "Q1 weights and stake", _probe_weights(client, alice, netuid, outcome or {})
        )

    d["golden_reads"] = _dedupe(rec.samples)
    d["total_seconds"] = round(time.monotonic() - cap.t0, 1)
    return d


async def _network_cost(client) -> Any:
    return await client.runtime(
        bt.runtime_api.SubnetRegistrationRuntimeApi.get_network_registration_cost, []
    )


INTENT_CALLS = {
    "Transfer": "Balances.transfer_keep_alive",
    "AddStake": "SubtensorModule.add_stake",
    "StartCall": "SubtensorModule.start_call",
    "SetWeights": "SubtensorModule.set_mechanism_weights",
    "RegisterSubnet": "SubtensorModule.register_network",
}


async def _execute(client, intent, wallet) -> dict:
    r = result_summary(await client.execute(intent, wallet))
    r["call"] = INTENT_CALLS.get(type(intent).__name__, type(intent).__name__)
    r["block"] = await client.block()
    return r


async def _sudo(client, root_wallet, call) -> dict:
    inner = await client.compose(call)
    r = result_summary(await client.submit_call(bt.calls.Sudo.sudo(call=inner), root_wallet))
    r["block"] = await client.block()
    return r


async def _transfer(client, src, dest_ss58: str, amount_tao: float) -> dict:
    return await _execute(client, bt.Transfer(dest_ss58=dest_ss58, amount_tao=amount_tao), src)


async def _weights_row(client, netuid: int, uid) -> Any:
    if uid is None:
        return None
    return jsonable(await client.query(S.Weights, [netuid, uid]))


async def _probe_start_call(client, owner2, d: dict) -> dict:
    """Q2 on a second subnet: emissions before start_call, then after; plus the cost rise."""
    out: dict[str, Any] = {}
    before = await netuids(client)
    r = await client.execute(bt.RegisterSubnet(), owner2)
    out["register"] = {**result_summary(r), "call": "SubtensorModule.register_network"}
    sub2 = int((r.data or {}).get("netuid") or max((await netuids(client)) - before))
    out["netuid"] = sub2
    d["costs"]["network_registration_cost_2nd"] = jsonable(await _network_cost(client))
    out["registered_at"] = jsonable(await client.query(S.NetworkRegisteredAt, [sub2]))
    tempo = int(await client.query(S.Tempo, [sub2]) or 10)
    out["first_emission_block_before"] = jsonable(
        await client.query(S.FirstEmissionBlockNumber, [sub2])
    )
    await wait_blocks(client, 2 * tempo + 2)
    out["metagraph_without_start_call"] = await compact_metagraph(client, sub2)
    out["subtoken_enabled_before"] = jsonable(await client.query(S.SubtokenEnabled, [sub2]))
    out["start_call"] = await _execute(client, bt.StartCall(netuid=sub2), owner2)
    out["first_emission_block_after"] = jsonable(
        await client.query(S.FirstEmissionBlockNumber, [sub2])
    )
    out["subtoken_enabled_after"] = jsonable(await client.query(S.SubtokenEnabled, [sub2]))
    await wait_blocks(client, 2 * tempo + 2)
    out["metagraph_after_start_call"] = await compact_metagraph(client, sub2)
    return out


async def _probe_weights(client, outsider, netuid: int, outcome: dict) -> dict:
    """Q1 with a NON-owner validator (commit-reveal off): what does it take to set weights?

    1. register, wait out the rate limit, try SetWeights with no stake;
    2. AddStake 100 TAO with slippage protection off (on, it hit SlippageTooHigh: capture 9);
    3. wait two epochs (permits are assigned at epochs), try again; see if the miner earns.
    """
    out: dict[str, Any] = {
        "owner_workload_set_weights": (outcome.get("round") or {}).get("set_weights")
    }
    muid = outcome.get("miner_uid")
    tempo = int(await client.query(S.Tempo, [netuid]) or 10)
    out["weights_set_rate_limit"] = int(await client.query(S.WeightsSetRateLimit, [netuid]) or 0)
    out["stake_threshold"] = jsonable(await client.query(S.StakeThreshold))
    uid = await ensure_registered(client, outsider, netuid)
    out["outsider_uid"] = uid

    async def weights() -> dict:
        wait = await validator_mod.blocks_until_weights_allowed(client, netuid, uid)
        if wait:
            await wait_blocks(client, wait)
        return await _execute(
            client, bt.SetWeights(netuid=netuid, uids=[muid], weights=[1.0]), outsider
        )

    out["no_stake"] = await weights()
    out["add_stake_100_tao_no_slippage_protection"] = await _execute(
        client,
        bt.AddStake(
            hotkey_ss58=outsider.hotkey.ss58_address,
            netuid=netuid,
            amount_tao=100,
            slippage_protection=False,
        ),
        outsider,
    )
    await wait_blocks(client, 2 * tempo + 2)
    out["metagraph_after_stake"] = await compact_metagraph(client, netuid)
    out["after_stake"] = await weights()
    out["stored_row_after_stake"] = await _weights_row(client, netuid, uid)
    await wait_blocks(client, 2 * tempo + 2)
    out["metagraph_after_weights"] = await compact_metagraph(client, netuid)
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
