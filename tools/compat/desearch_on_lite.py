"""Run Desearch's subnet-22 validator code on Lite (readiness A3).

    python tools/compat/desearch_on_lite.py PATH_TO_SUBNET_22_CHECKOUT [--json out.json]

Desearch (github.com/Desearch-ai/subnet-22) is a mainnet subnet written against SDK v11.
Its miners never touch the chain (they only sign requests with their Keypair); its
validator does. This runs the validator's own chain code on a private Lite chain:

- ONE line of theirs is changed, in a temporary copy: `bt.Subtensor(network)` in
  neurons/validators/validator.py becomes `localnet_lite.connect_blocking(network)`
  (printed as a diff). Nothing else of theirs is edited or stubbed.
- Their Validator() is built from its own argparse config, with a throwaway wallet
  generated here in a temporary folder (no password, deleted afterwards), registered as
  the subnet owner, plus two miners.
- Then their own methods run: initialize(), check_registered(), blocks_until_next_epoch(),
  seed_for(block), and their set_weights() with weights from their weights_from_shares().
- Every LiteSubstrate operation their code triggers is recorded, and so is any call Lite
  refuses. The parts that need Desearch's own backends (task API, embedding API,
  ScrapingDog, wandb) aren't chain calls and aren't run.

Prints a report; exits 1 if any step failed. Leaves nothing running.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import difflib
import importlib
import json
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

ORIGINAL = "self.subtensor = await bt.Subtensor(network)"
CHANGED = "self.subtensor = await __import__('localnet_lite').connect_blocking(network)"


def patched_copy(src: Path, dest: Path) -> str:
    shutil.copytree(
        src, dest, ignore=shutil.ignore_patterns(".git", "ui", "crates", "node_modules")
    )
    path = dest / "neurons" / "validators" / "validator.py"
    old = path.read_text(encoding="utf-8")
    if old.count(ORIGINAL) != 1:
        raise SystemExit(f"expected exactly one `{ORIGINAL}` in {path}")
    new = old.replace(ORIGINAL, CHANGED)
    path.write_text(new, encoding="utf-8")
    diff = difflib.unified_diff(
        old.splitlines(), new.splitlines(), "a/neurons/validators/validator.py",
        "b/neurons/validators/validator.py", lineterm="", n=0,
    )  # fmt: skip
    return "\n".join(diff)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("checkout", type=Path)
    ap.add_argument("--json", type=Path, default=None)
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="lnl-desearch-"))
    os.environ.update(LNL_MODE="lite", LNL_HOME=str(work / "lnl"))
    from localnet_lite.lite import client as lite_client
    from localnet_lite.lite import service

    ops: collections.Counter[str] = collections.Counter()
    refused: list[str] = []
    real_call = lite_client.LiteSubstrate._call
    real_unsupported = lite_client.LiteSubstrate._unsupported

    async def recording_call(self, op, **kw):
        if op == "query":
            op = f"query {kw.get('module')}.{kw.get('item')}"
        elif op == "runtime_call":
            op = f"runtime_call {kw.get('api')}.{kw.get('method')}"
        ops[op] += 1
        return await real_call(self, op.split(" ")[0], **kw)

    def recording_unsupported(self, name, instead=None):
        refused.append(name)
        return real_unsupported(self, name, instead)

    lite_client.LiteSubstrate._call = recording_call
    lite_client.LiteSubstrate._unsupported = recording_unsupported

    report: dict = {"steps": [], "lite_ops": {}, "refused": refused}
    run, _ = service.up(work / "lnl", block_time=0.05)
    try:
        report["diff"] = patched_copy(a.checkout, work / "subnet-22")
        sys.path.insert(0, str(work / "subnet-22"))
        asyncio.run(drive(work, run, service, report))
    except SystemExit as e:  # their check_registered() exits when unregistered
        report["steps"].append({"step": "exit", "ok": False, "detail": f"SystemExit({e.code})"})
    except Exception as e:
        detail = "".join(traceback.format_exception(e))[-2000:]
        report["steps"].append({"step": "crash", "ok": False, "detail": detail})
    finally:
        service.down(work / "lnl")
        report["lite_ops"] = dict(sorted(ops.items()))
        shutil.rmtree(work, ignore_errors=True)  # the throwaway wallet goes with it
    print(render(report))
    if a.json:
        a.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if all(s["ok"] for s in report["steps"]) and not refused else 1


async def drive(work: Path, run, service, report: dict) -> None:
    import bittensor as bt
    from bittensor.wallets import Wallet

    import localnet_lite
    from localnet_lite.dev_keys import dev_wallet
    from localnet_lite.registration import burned_register

    def step(name: str, ok: bool, detail: str = "") -> None:
        report["steps"].append({"step": name, "ok": ok, "detail": detail})
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)

    # A throwaway validator wallet, as a Desearch operator would have on disk.
    wpath = work / "wallets"
    wallet = Wallet(name="desearch-val", hotkey="default", path=str(wpath))
    wallet.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
    wallet.create_new_hotkey(use_password=False, overwrite=True, suppress=True)
    service.call(run, "fund", address=wallet.coldkeypub.ss58_address, rao=10_000 * 10**9)

    async with localnet_lite.connect() as client:
        r = await client.execute(bt.RegisterSubnet(hotkey_ss58=wallet.hotkey.ss58_address), wallet)
        netuid = int(r.data["netuid"])
        await client.execute(bt.StartCall(netuid=netuid), wallet)
        miners = [dev_wallet("bob"), dev_wallet("dave")]
        for m in miners:
            assert (await burned_register(client, m, netuid)).success
        await client.wait_for_block(await client.block() + 110, timeout=120)  # weights rate limit
    step("setup (ours)", True, f"subnet {netuid}: their validator is the owner; 2 miners")

    sys.argv = ["validator", "--netuid", str(netuid), "--wallet.name", "desearch-val",
                "--wallet.hotkey", "default", "--wallet.path", str(wpath), "--wandb.off",
                "--logging.logging_dir", str(work / "logs")]  # fmt: skip
    validator_mod = importlib.import_module("neurons.validators.validator")
    weights_mod = importlib.import_module("neurons.validators.weights")
    v = validator_mod.Validator()
    try:
        await v.initialize()
        step("their initialize()", True, f"uid {v.uid}, metagraph of {len(v.metagraph.hotkeys)}")
        await v.check_registered()
        step("their check_registered()", True, "registered")
        left = await v.blocks_until_next_epoch()
        step("their blocks_until_next_epoch()", left is not None and left >= 0, f"{left} blocks")
        head = await v.subtensor.block()
        seed = await v.seed_for(head - 1)
        step("their seed_for(block)", bool(seed), f"block {head - 1} -> seed {str(seed)[:16]}...")
        hotkeys = list(v.metagraph.hotkeys)
        shares = {"crawl": {miners[0].hotkey.ss58_address: 3.0, miners[1].hotkey.ss58_address: 1.0}}
        weights = weights_mod.weights_from_shares(hotkeys, shares)
        ok = await weights_mod.set_weights(v, weights)
        row = await v.subtensor.query(bt.storage.SubtensorModule.Weights, [netuid, v.uid])
        step("their set_weights()", bool(ok) and bool(row), f"stored row for uid {v.uid}: {row}")
    finally:
        await v.subtensor.close()
        if getattr(v, "http", None):
            await v.http.close()


def render(report: dict) -> str:
    lines = ["Desearch subnet-22 validator on Lite", "", "Their code, changed (one line):"]
    lines += ["  " + ln for ln in (report.get("diff") or "(not applied)").splitlines()]
    lines += ["", "Steps:"]
    lines += [
        f"  {'ok  ' if s['ok'] else 'FAIL'} {s['step']}: {s['detail']}" for s in report["steps"]
    ]
    lines += ["", "Lite operations their code triggered (count):"]
    lines += [f"  {n:4d}  {op}" for op, n in report["lite_ops"].items()]
    lines += ["", "SDK calls Lite refused: " + (", ".join(report["refused"]) or "none")]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
