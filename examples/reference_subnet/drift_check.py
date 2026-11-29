"""Does the installed (latest) bittensor SDK make the same chain calls as our pinned one?

    LNL_CAPTURE_ENDPOINT=ws://127.0.0.1:9944 python -m examples.reference_subnet.drift_check

Runs the reference workload (workload.py) against an official localnet node, through the
SDK's public RpcSubstrate wrapped in RecordingSubstrate, with the same localnet setup the
capture uses (funding from //Alice; root opens the admin window before activation). It then
compares the *call set* with the trace stored in src/localnet_lite/defaults/localnet_capture.json,
which was recorded with the pinned SDK against the same image digest:

  methods        Substrate methods called
  storage reads  query / query_map targets
  runtime APIs   runtime_call targets
  transactions   composed calls

Counts and order are ignored (they depend on timing). Exit 1 with a diff if anything was
added, removed or renamed; also if the workload didn't complete.
"""

from __future__ import annotations

import asyncio
import importlib.metadata as md
import json
import os
import sys
import tempfile
from importlib import resources
from pathlib import Path

import bittensor as bt

from localnet_lite.dev_keys import dev_wallet

from .capture_localnet import _sudo, _transfer
from .recording import RecordingSubstrate
from .workload import completed, run_workload

CATEGORIES = {
    "methods": lambda m, t: m,
    "storage reads": lambda m, t: t if m in {"query", "query_map"} else None,
    "runtime APIs": lambda m, t: t if m == "runtime_call" else None,
    "transactions": lambda m, t: t if m == "compose" else None,
}
IGNORE_METHODS = {"close"}  # recorded or not depending on when recording stops


def call_sets(sequence) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {k: set() for k in CATEGORIES}
    for method, target, _role in sequence:
        if method in IGNORE_METHODS:
            continue
        for name, pick in CATEGORIES.items():
            if (v := pick(method, target)) is not None:
                out[name].add(v)
    return out


def stored() -> dict:
    path = resources.files("localnet_lite") / "defaults" / "localnet_capture.json"
    return json.loads(path.read_text(encoding="utf-8"))


def diff(reference: dict[str, set[str]], latest: dict[str, set[str]]) -> list[str]:
    lines = []
    for name in CATEGORIES:
        added, removed = latest[name] - reference[name], reference[name] - latest[name]
        for v in sorted(added):
            lines.append(f"+ {name}: {v}")
        for v in sorted(removed):
            lines.append(f"- {name}: {v}")
    return lines


async def record(endpoint: str) -> tuple[dict, list]:
    os.environ["LNL_MODE"] = "lite"  # dev keys: local chain only
    os.environ["BTCLI_TOKEN_SYMBOLS_CACHE"] = os.path.join(
        tempfile.mkdtemp(prefix="lnl-drift-"), "token_symbols.json"
    )
    rpc = bt.RpcSubstrate(endpoint, fallback_endpoints=[], archive_endpoints=[])
    rec = RecordingSubstrate(rpc)
    client = bt.Client(endpoint, substrate=rec)
    alice, bob, charlie = dev_wallet("alice"), dev_wallet("bob"), dev_wallet("charlie")
    async with client:
        rec.recording = False
        for who, amount in ((charlie, 5000), (bob, 200)):
            await _transfer(client, alice, who.coldkey.ss58_address, amount)

        async def open_admin_window(_netuid: int) -> None:
            rec.recording = False
            try:
                await _sudo(client, alice, bt.calls.AdminUtils.sudo_set_admin_freeze_window(0))
            finally:
                rec.recording = True

        rec.recording = True
        outcome = await run_workload(
            client,
            owner=charlie,
            miner_w=bob,
            validator_w=charlie,
            recorder=rec,
            before_activate=open_admin_window,
        )
        rec.recording = False
    return outcome, [tuple(x) for x in rec.sequence]


def main() -> int:
    endpoint = os.environ.get("LNL_CAPTURE_ENDPOINT", "ws://127.0.0.1:9944")
    ref = stored()
    pinned, latest_v = ref["sdk"]["bittensor"], md.version("bittensor")
    print(
        f"pinned SDK (stored trace): bittensor {pinned}; installed: bittensor {latest_v} "
        f"(bittensor-core {md.version('bittensor-core')})"
    )
    print(f"stored trace image: {ref['image']['digest']}")
    outcome, seq = asyncio.run(record(endpoint))
    reference, latest = call_sets(ref["workload"]["sequence"]), call_sets(seq)
    lines = diff(reference, latest)
    report = {
        "pinned": pinned,
        "latest": latest_v,
        "workload_completed": completed(outcome),
        "outcome": outcome,
        "differences": lines,
        "counts": {k: [len(reference[k]), len(latest[k])] for k in CATEGORIES},
    }
    if p := os.environ.get("LNL_DRIFT_JSON"):
        Path(p).write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print("\n| Category | stored (pinned) | latest |\n|---|---|---|")
    for k in CATEGORIES:
        print(f"| {k} | {len(reference[k])} | {len(latest[k])} |")
    if not completed(outcome):
        print(f"\nFAIL: the workload did not complete with bittensor {latest_v}: {outcome}")
        return 1
    if lines:
        print(
            f"\nFAIL: bittensor {latest_v} changes the reference workload's chain calls "
            f"(vs the stored trace from {pinned}):\n" + "\n".join(lines)
        )
        return 1
    print(f"\nOK: bittensor {latest_v} makes the same chain calls as the stored trace ({pinned}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
