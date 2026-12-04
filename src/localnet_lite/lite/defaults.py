"""Lite's defaults, read from the capture of the official localnet.

Source: src/localnet_lite/defaults/localnet_capture.json, written by the CI job
`.github/workflows/localnet-capture.yml` (image digest and date inside). Lite takes its
chain parameters from there; the few deliberate departures are listed in LITE_OVERRIDES
with their reasons (DECISIONS.md D8).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from typing import Any

RAO = 10**9

# Where Lite deliberately differs from the captured localnet, and why.
LITE_OVERRIDES: dict[str, tuple[Any, str]] = {
    "CommitRevealWeightsEnabled": (
        False,
        "the SDK timelock-encrypts commit-reveal weights to a drand round inside the intent; "
        "Lite can't decrypt them, so it supports plain weights only",
    ),
    "AdminFreezeWindow": (
        0,
        "with tempo 10 the localnet default (10) blocks every owner hyperparameter call; the "
        "capture and Real mode set it to 0 as root first, so Lite starts there",
    ),
    "dev_account_free_rao": (
        10_000 * RAO,
        "localnet pre-funds only Alice; Lite also funds Bob..Ferdie so a quickstart needs no "
        "transfers",
    ),
}

# Per-subnet Yuma settings the capture didn't read. Values from the runtime source at
# 24e1fc7b (D12) and, for Yuma3On, from the bonds the official localnet stores (parity
# CI: 0.1 then 0.19 of the weight, the Yuma3 EMA, not classic). `lnl parity` reads all
# three from Real and compares them.
UNCAPTURED_SUBNET_PARAMS: dict[str, Any] = {
    "Yuma3On": True,
    "LiquidAlphaOn": False,
    "BondsPenalty": 65535,
    # commit-reveal (D18), the runtime's defaults at 24e1fc7b: DefaultRevealPeriodEpochs,
    # DEFAULT_MAX_TIMELOCKED_COMMITS_PER_HOTKEY
    "RevealPeriodEpochs": 1,
    "MaxTimelockedCommitsPerHotkey": 10,
    # registration prices (B3): DefaultBurnHalfLife, DefaultBurnIncreaseMult (U64F64 bits)
    "BurnHalfLife": 360,
    "BurnIncreaseMult": 23242897532874035200,  # 1.26 in 64 fraction bits, as the runtime
}

# The localnet's genesis subnets (0 = root, 1) run at tempo 100, not the 10 a new subnet gets.
# The capture didn't read them; tools/compat_parity.py read them from the official localnet
# (real-mode CI run 47199880581: Tempo 100 on both, root's LastEpochBlock 0, subnet 1's on
# multiples of 100). Root never runs an epoch, on Lite as on the chain.
GENESIS_SUBNET_PARAMS: dict[int, dict[str, Any]] = {0: {"Tempo": 100}, 1: {"Tempo": 100}}
# Subnet 1's pool at genesis: SubnetTAO = SubnetAlphaIn = 10 TAO, price 1 (tools/pool_probe.py on
# the official localnet, real-mode CI run 47221123279). It sets the median price new pools use.
GENESIS_POOLS: dict[int, int] = {1: 10 * 10**9}


@dataclass(frozen=True)
class Defaults:
    source: dict[str, Any]
    block_time: float
    spec_version: int
    netuids_at_genesis: tuple[int, ...]
    alice_free_rao: int
    dev_free_rao: int
    network_lock_cost_rao: int
    existential_deposit_rao: int
    subnet: dict[str, Any]  # per-subnet storage defaults, by item name
    globals: dict[str, Any]  # global storage defaults, by item name
    constants: dict[str, Any]  # "Pallet.Name" -> value
    fees: dict[str, int] = field(default_factory=dict)  # "Module.function" -> rao
    # "Module.function" -> {ref_time, proof_size}: dispatch weights the real chain reported
    weights: dict[str, dict] = field(default_factory=dict)
    alpha_emission_per_block_rao: int = RAO
    token_symbols: dict[int, str] = field(default_factory=dict)
    metagraph_keys: tuple[str, ...] = ()
    metagraph_sample: dict[str, Any] = field(default_factory=dict)  # a real get_metagraph


def _capture() -> dict[str, Any]:
    path = resources.files("localnet_lite") / "defaults" / "localnet_capture.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _steps(cap: dict) -> dict[str, Any]:
    return {s["step"]: s for s in cap.get("steps", [])}


def _fee_table(cap: dict) -> dict[str, int]:
    """Fees seen on the real chain, by call (from results the capture recorded)."""
    fees: dict[str, int] = {}

    def visit(obj: Any) -> None:
        if isinstance(obj, dict):
            if "fee_rao" in obj and "call" in obj and obj["fee_rao"] is not None:
                fees.setdefault(obj["call"], int(obj["fee_rao"]))
            for v in obj.values():
                visit(v)
        elif isinstance(obj, list):
            for v in obj:
                visit(v)

    visit(cap)
    return fees


def _weight_table(cap: dict) -> dict[str, dict]:
    """Dispatch weights seen on the real chain, by call: the ExtrinsicSuccess event's
    dispatch_info of each result the capture recorded (Phase 8 B: estimate_weight)."""
    weights: dict[str, dict] = {}

    def visit(obj: Any) -> None:
        if isinstance(obj, dict):
            if "call" in obj and isinstance(obj.get("events"), list):
                for ev in obj["events"]:
                    if isinstance(ev, dict) and ev.get("event_id") == "ExtrinsicSuccess":
                        w = ((ev.get("attributes") or {}).get("dispatch_info") or {}).get("weight")
                        if isinstance(w, dict) and "ref_time" in w:
                            weights.setdefault(str(obj["call"]), {
                                "ref_time": int(w["ref_time"]),
                                "proof_size": int(w.get("proof_size") or 0),
                            })  # fmt: skip
            for v in obj.values():
                visit(v)
        elif isinstance(obj, list):
            for v in obj:
                visit(v)

    visit(cap)
    return weights


def _declared_weights() -> dict[str, dict]:
    """The dispatch weights the official localnet declares for every call Lite's users
    submit (defaults/weights.json, tools/capture_weights.py; Phase 8B). They win over the
    weights the trace happened to record."""
    path = resources.files("localnet_lite") / "defaults" / "weights.json"
    if not path.is_file():
        return {}
    return dict(json.loads(path.read_text(encoding="utf-8"))["weights"])


def _emission_per_block(cap: dict, tempo: int) -> int:
    """Approximate: alpha emitted per block, from the Q2 subnet after start_call."""
    q2 = (cap.get("questions") or {}).get("q2_start_call") or {}
    mg = q2.get("metagraph_after_start_call") or {}
    total = sum(int(n.get("emission_rao") or 0) for n in mg.get("neurons", []))
    return int(total / tempo) if total and tempo else RAO


# Captured values that are state, not defaults: Lite computes these.
DYNAMIC = {
    "TotalNetworks",
    "SubnetworkN",
    "LastUpdate",
    "FirstEmissionBlockNumber",
    "SubtokenEnabled",
    "NetworkRegisteredAt",
    "SubnetOwner",
    "SubnetOwnerHotkey",
    "ValidatorPermit",
    "TokenSymbol",
    "NetworkLastLockCost",
}


@lru_cache(maxsize=1)
def load_defaults() -> Defaults:
    cap = _capture()
    subnet = {k: v for k, v in (cap.get("subnet_params") or {}).items() if k not in DYNAMIC}
    globals_ = {k: v for k, v in (cap.get("global_params") or {}).items() if k not in DYNAMIC}
    for name, value in UNCAPTURED_SUBNET_PARAMS.items():
        subnet.setdefault(name, value)
    for name in ("CommitRevealWeightsEnabled",):
        subnet[name] = LITE_OVERRIDES[name][0]
    globals_["AdminFreezeWindow"] = LITE_OVERRIDES["AdminFreezeWindow"][0]
    consts = dict(cap.get("constants") or {})
    tempo = int(subnet.get("Tempo") or 10)
    symbols = {}
    for read in cap.get("golden_reads", []):
        if read["target"] == "SubtensorModule.TokenSymbol" and read["method"] == "query_map":
            for k, v in read["result"] or []:
                symbols[int(k)] = v if isinstance(v, str) else bytes(v).decode()
    mg_keys: tuple[str, ...] = ()
    mg_sample: dict[str, Any] = {}
    for read in cap.get("golden_reads", []):
        if read["target"] == "SubnetInfoRuntimeApi.get_metagraph" and isinstance(
            read["result"], dict
        ):
            mg_keys, mg_sample = tuple(read["result"].keys()), dict(read["result"])
            break
    return Defaults(
        source={
            "image": cap.get("image"),
            "captured_at": cap.get("captured_at"),
            "sdk": cap.get("sdk"),
        },
        block_time=float(cap["chain"]["block_time_s"]),
        spec_version=int(cap["chain"]["spec_version"]),
        netuids_at_genesis=tuple(cap["chain"]["netuids_at_start"]),
        alice_free_rao=int(cap["accounts"]["alice_free_rao_at_start"]),
        dev_free_rao=int(LITE_OVERRIDES["dev_account_free_rao"][0]),
        network_lock_cost_rao=int(globals_.get("NetworkMinLockCost") or 1000 * RAO),
        existential_deposit_rao=int(consts.get("Balances.ExistentialDeposit") or 500),
        subnet=subnet,
        globals=globals_,
        constants=consts,
        fees=_fee_table(cap),
        weights=_weight_table(cap) | _declared_weights(),
        alpha_emission_per_block_rao=_emission_per_block(cap, tempo),
        token_symbols=symbols,
        metagraph_keys=mg_keys,
        metagraph_sample=mg_sample,
    )
