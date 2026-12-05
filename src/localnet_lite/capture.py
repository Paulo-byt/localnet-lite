"""Read one subnet's epoch off a chain, read-only: what the epoch saw and what it stored.

Used by `lnl why` in Real mode, `lnl fork` (a mainnet subnet on Lite) and the mainnet
accuracy job (tools/mainnet_capture.py). Every read is a storage query or runtime API call
at a past block; nothing here signs or submits anything, so it is safe against mainnet.

An epoch fires in block B's `on_initialize` (run_coinbase -> drain_pending -> the epoch), so
its inputs are the state at the end of block B-1, with two exceptions the runtime's order
makes: weights revealed by commit-reveal in block B (block_step reveals them before the
coinbase), so with commit-reveal on, weights are read at B; and the commit queue the epoch
masks with (after those reveals), read at B. Its outputs are the state at B. A neuron
(re)registered by an extrinsic in block B itself is listed in `registered_in_epoch_block`:
its outputs at B are a fresh neuron's, not the epoch's.

Stake is the metagraph runtime API's per-uid alpha and TAO stake at B-1: the inherited
stake (child and parent keys applied) that `get_stake_weights_for_network` uses, except on a
subnet being dissolved, whose settled hotkeys the API hides (noted as `dissolving`).

The SDK is imported lazily (CLAUDE.md: nothing heavy on the CLI's startup path).
"""

from __future__ import annotations

import asyncio
import datetime as dt
from typing import Any

FORMAT = 1
GLOBAL_MAX_SUBNET_COUNT = 4096  # mechanism storage index = mecid x 4096 + netuid
MAINNET = "finney"
MAINNET_ARCHIVE = "wss://archive.chain.opentensor.ai:443"
MINER_EVENT = "IncentiveAlphaEmittedToMiners"


def _ints(v: Any) -> list[int]:
    return [int(x) for x in (v or [])]


def _rows(pairs: list) -> dict[str, list[list[int]]]:
    """A double map's rows (uid -> [(uid, u16)]) as JSON-friendly lists."""
    return {str(int(k)): [[int(j), int(w)] for j, w in (row or [])] for k, row in pairs if row}


async def _q(c, item, params: list, block: int, default=None):
    v = await c.query(item, params, block=block)
    return default if v is None else v


async def capture_epoch(
    c, netuid: int, epoch_block: int | None = None, *, pause: float = 0.0
) -> dict:
    """The epoch subnet `netuid` ran at `epoch_block` (default: its latest), as a fixture.

    `pause` seconds between reads keeps a public endpoint's load polite."""
    import bittensor as bt

    S = bt.storage.SubtensorModule

    async def q(item, params, block, default=None):
        if pause:
            await asyncio.sleep(pause)
        return await _q(c, item, params, block, default)

    async def qmap(item, params, block):
        if pause:
            await asyncio.sleep(pause)
        return await c.query_map(item, params, block=block) or []

    head = await c.block()
    B = int(epoch_block if epoch_block is not None else await q(S.LastEpochBlock, [netuid], head))
    pre = B - 1
    ran = await q(S.LastMechansimStepBlock, [netuid], B, 0)
    yuma_step = await q(S.LastYumaStepBlock, [netuid], B, None)
    if int(ran) != B and (yuma_step is None or int(yuma_step) != B):
        raise ValueError(f"subnet {netuid}: no epoch ran at block {B} (it was skipped or deferred)")

    tempo = int(await q(S.Tempo, [netuid], pre))
    mech_count = int(await q(S.MechanismCountCurrent, [netuid], pre, 1) or 1)
    commit_reveal = bool(await q(S.CommitRevealWeightsEnabled, [netuid], pre, False))
    params = {
        "tempo": tempo,
        "kappa": int(await q(S.Kappa, [netuid], pre)),
        "bonds_penalty": int(await q(S.BondsPenalty, [netuid], pre, 65535)),
        "bonds_moving_average": int(await q(S.BondsMovingAverage, [netuid], pre)),
        "activity_cutoff_factor_milli": int(await q(S.ActivityCutoffFactorMilli, [netuid], pre)),
        "max_allowed_validators": int(await q(S.MaxAllowedValidators, [netuid], pre)),
        "max_allowed_uids": int(await q(S.MaxAllowedUids, [netuid], pre)),
        "immunity_period": int(await q(S.ImmunityPeriod, [netuid], pre)),
        "yuma3": bool(await q(S.Yuma3On, [netuid], pre, False)),
        "liquid_alpha": bool(await q(S.LiquidAlphaOn, [netuid], pre, False)),
        "alpha_values": _ints(await q(S.AlphaValues, [netuid], pre, (0, 0))),
        "alpha_sigmoid_steepness": int(await q(S.AlphaSigmoidSteepness, [netuid], pre, 0)),
        "liquid_alpha_consensus_mode": str(
            await q(S.LiquidAlphaConsensusMode, [netuid], pre, "Auto")
        ),
        "commit_reveal": commit_reveal,
        "reveal_period": int(await q(S.RevealPeriodEpochs, [netuid], pre, 1)),
        "stake_threshold": int(await q(S.StakeThreshold, [], pre, 0)),
        "tao_weight": int(await q(S.TaoWeight, [], pre, 0)),  # U96F32 bits (x 2^32)
        "consensus": str(await q(S.SubnetEpochConsensus, [netuid], pre, "Yuma")),
        "mechanisms": mech_count,
        "mechanism_split": await q(S.MechanismEmissionSplit, [netuid], pre, None),
    }
    if params["mechanism_split"] is not None:
        params["mechanism_split"] = _ints(params["mechanism_split"])

    mg = await c.runtime(bt.runtime_api.SubnetInfoRuntimeApi.get_metagraph, [netuid], block=pre)
    if pause:
        await asyncio.sleep(pause)
    n = int(mg["num_uids"])
    bar_pre = dict(await qmap(S.BlockAtRegistration, [netuid], pre))
    bar_at_b = dict(await qmap(S.BlockAtRegistration, [netuid], B))
    owner_hotkey = str(await q(S.SubnetOwnerHotkey, [netuid], B, ""))
    hotkeys = [str(h) for h in mg["hotkeys"]]
    neurons = {
        "n": n,
        "hotkeys": hotkeys,
        "coldkeys": [str(k) for k in mg["coldkeys"]],
        "block_at_registration": [int(bar_pre.get(u, 0)) for u in range(n)],
        "validator_permit": [bool(x) for x in await q(S.ValidatorPermit, [netuid], pre, [])][:n],
        "alpha_stake": _ints(mg.get("alpha_stake"))[:n],
        "tao_stake": _ints(mg.get("tao_stake"))[:n],
        "axons": [_axon(a) for a in (mg.get("axons") or [])][:n],
    }
    registered_at_b = sorted(u for u in range(n) if int(bar_at_b.get(u, 0)) == B)

    epoch_index = int(await q(S.SubnetEpochIndex, [netuid], B, 0))  # after drain_pending's +1
    mechs = []
    for m in range(mech_count):
        idx = m * GLOBAL_MAX_SUBNET_COUNT + netuid
        commits = None
        if commit_reveal:
            commits = await _commit_blocks(c, S, idx, B, epoch_index, params, hotkeys, qmap)
        mechs.append(
            {
                "index": idx,
                "last_update": _ints(await q(S.LastUpdate, [idx], pre, []))[:n],
                "weights": _rows(await qmap(S.Weights, [idx], B if commit_reveal else pre)),
                "bonds": _rows(await qmap(S.Bonds, [idx], pre)),
                "commit_blocks": commits,
                "previous_consensus": _ints(await q(S.ConsensusByMechanism, [idx], pre, [])),
                "outputs": {
                    "incentive": _ints(await q(S.Incentive, [idx], B, []))[:n],
                    "consensus": _ints(await q(S.ConsensusByMechanism, [idx], B, []))[:n],
                    "bonds": _rows(await qmap(S.Bonds, [idx], B)),
                },
            }
        )

    events = await q(bt.storage.System.Events, [], B, [])
    server_by_index = _miner_emission_events(events)
    for mech in mechs:
        mech["outputs"]["server_emission"] = server_by_index.get(mech["index"])

    outputs = {
        name: [v if isinstance(v, bool) else int(v) for v in (await q(item, [netuid], B, []))][:n]
        for name, item in (
            ("consensus", S.Consensus),
            ("dividends", S.Dividends),
            ("validator_trust", S.ValidatorTrust),
            ("emission", S.Emission),
            ("active", S.Active),
            ("validator_permit", S.ValidatorPermit),
            ("stake_weight", S.StakeWeight),
        )
    }
    yuma_pre = await q(S.LastYumaStepBlock, [netuid], pre, None)
    last_step = await q(S.LastMechansimStepBlock, [netuid], pre, 0)
    return {
        "format": FORMAT,
        "netuid": netuid,
        "epoch_block": B,
        "spec_version": int(await c.spec_version()),
        "captured_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "head_at_capture": head,
        "params": params,
        "neurons": neurons,
        "owner_hotkey": owner_hotkey,
        "owner_coldkey": str(mg.get("owner_coldkey") or ""),
        "owner_uid": hotkeys.index(owner_hotkey) if owner_hotkey in hotkeys else None,
        "bond_cutoff_block": _bond_cutoff(yuma_pre, last_step, B, tempo),
        "epoch_index": epoch_index,
        "mechs": mechs,
        "budgets": {
            "pending_server": int(await q(S.PendingServerEmission, [netuid], pre, 0)),
            "pending_validator": int(await q(S.PendingValidatorEmission, [netuid], pre, 0)),
            "pending_root": int(await q(S.PendingRootAlphaDivs, [netuid], pre, 0)),
            "pending_owner": int(await q(S.PendingOwnerCut, [netuid], pre, 0)),
            "alpha_out_this_block": int(await q(S.SubnetAlphaOutEmission, [netuid], B, 0)),
        },
        "pool": {
            "tao_in": int(mg.get("tao_in") or 0),
            "alpha_in": int(mg.get("alpha_in") or 0),
            "alpha_out": int(mg.get("alpha_out") or 0),
            "moving_price": str(mg.get("moving_price") or ""),
        },
        "outputs": outputs,
        "registered_in_epoch_block": registered_at_b,
        "dissolving": bool(mg.get("dissolving") or False),
        "name": str(mg.get("name") or ""),
        "symbol": str(mg.get("symbol") or ""),
    }


def _bond_cutoff(last_yuma: int | None, last_step: int, current_block: int, tempo: int) -> int:
    """run_epoch.rs bond_cutoff_block, from the state before the epoch."""
    if last_yuma is not None:
        return int(last_yuma) + 1
    return current_block - tempo if int(last_step) == 0 else int(last_step) + 1


def _axon(a: Any) -> dict:
    if not isinstance(a, dict):
        return {}
    return {k: a.get(k) for k in ("ip", "port", "ip_type", "protocol", "version") if k in a}


async def _commit_blocks(c, S, idx: int, B: int, epoch_index: int, params: dict, hotkeys, qmap):
    """Each uid's earliest unexpired commit block, as the epoch's commit-reveal mask sees it:
    v2 WeightCommits and v4 TimelockedWeightCommits at block B (after that block's reveals)."""
    period = params["reveal_period"]
    uid_of = {h: u for u, h in enumerate(hotkeys)}
    out: list[int | None] = [None] * len(hotkeys)

    def expired(commit_epoch: int) -> bool:
        return epoch_index > commit_epoch + period

    def note(hotkey: str, block: int) -> None:
        u = uid_of.get(str(hotkey))
        if u is not None:
            out[u] = block if out[u] is None else min(out[u], block)

    for who, queue in await qmap(S.WeightCommits, [idx], B):
        for entry in queue or []:
            _, commit_epoch, commit_block, *_ = entry
            if not expired(int(commit_epoch)):
                note(who, int(commit_block))
                break
    for commit_epoch, queue in await qmap(S.TimelockedWeightCommits, [idx], B):
        if expired(int(commit_epoch)):
            continue
        for entry in queue or []:
            who, commit_block, *_ = entry
            note(who, int(commit_block))
    return out


def _miner_emission_events(events: list) -> dict[int, list[int]]:
    """IncentiveAlphaEmittedToMiners per mechanism storage index: each miner's paid units."""
    out: dict[int, list[int]] = {}
    for e in events or []:
        if (
            e.get("module_id") != "SubtensorModule"
            or e.get("event_id") != "IncentiveAlphaEmittedToMiners"
        ):
            continue
        attrs = e.get("attributes") or {}
        if isinstance(attrs, dict):
            idx, emissions = attrs.get("netuid"), attrs.get("emissions")
        else:
            idx, emissions = attrs[0], attrs[1]
        out[int(idx)] = [int(x) for x in emissions or []]
    return out


def connect_mainnet():
    """A read-only SDK client for mainnet, with the public archive node for past state."""
    import bittensor as bt

    return bt.Client(MAINNET, archive_endpoints=[MAINNET_ARCHIVE])
