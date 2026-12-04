"""Run Numinous's validator chain code on Lite (Phase 8 C).

    python tools/compat/numinous_on_lite.py PATH_TO_NUMINOUS_CHECKOUT [--json out.json]

Numinous (github.com/numinouslabs/numinous, MIT) is a mainnet forecasting subnet written
against SDK v11 (it pins bittensor==11.0.2). Its validator talks to the chain through
`bittensor.Subtensor(network)` in three places (main, SyncMinersMetadata, SetWeights).

None of its files are changed. This harness rebinds `bittensor.Subtensor` in-process, before
their modules are imported, to `localnet_lite.connect()` (printed in the report). Then their
own code runs, unedited:

- their DatabaseClient migrates a fresh SQLite database (their alembic migrations);
- their SyncMinersMetadata task reads the metagraph into their database;
- their scores for two miners go in through their own DkgDatabaseOperations.save_scores;
- their SetWeights task turns the scores into weights (their ranking, their
  process_weights against the chain's MinAllowedWeights / MaxWeightLimit) and submits them
  with the SDK's SetWeights intent.

The validator is a throwaway wallet generated here in a temporary folder (deleted
afterwards), registered as the subnet owner; two dev-key miners register. Their DKG backend
(rounds, forecasts, posting scores) is Numinous's own service, not the chain, and isn't run.
Prints a report; exits 1 if a step failed or Lite refused a call. Leaves nothing running.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import importlib
import json
import os
import shutil
import sys
import tempfile
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path

REBIND = "bittensor.Subtensor = lambda network=None, **kw: localnet_lite.connect()"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("checkout", type=Path)
    ap.add_argument("--json", type=Path, default=None)
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="lnl-numinous-"))
    os.environ.update(LNL_MODE="lite", LNL_HOME=str(work / "lnl"))
    from localnet_lite.lite import client as lite_client
    from localnet_lite.lite import service

    ops: collections.Counter[str] = collections.Counter()
    refused: list[str] = []
    real_call = lite_client.LiteSubstrate._call
    real_unsupported = lite_client.LiteSubstrate._unsupported

    async def recording_call(self, op, **kw):
        label = op
        if op == "query":
            label = f"query {kw.get('module')}.{kw.get('item')}"
        elif op == "runtime_call":
            label = f"runtime_call {kw.get('api')}.{kw.get('method')}"
        ops[label] += 1
        return await real_call(self, op, **kw)

    def recording_unsupported(self, name, instead=None):
        refused.append(name)
        return real_unsupported(self, name, instead)

    lite_client.LiteSubstrate._call = recording_call
    lite_client.LiteSubstrate._unsupported = recording_unsupported

    report: dict = {"steps": [], "lite_ops": {}, "refused": refused, "rebind": REBIND}
    run, _ = service.up(work / "lnl", block_time=0.05)
    try:
        shutil.copytree(a.checkout, work / "numinous", ignore=shutil.ignore_patterns(".git"))
        sys.path.insert(0, str(work / "numinous"))
        asyncio.run(drive(work, run, service, report))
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
    import bittensor
    import bittensor as bt
    from bittensor.wallets import Wallet

    import localnet_lite
    from localnet_lite.dev_keys import dev_wallet
    from localnet_lite.registration import burned_register

    def step(name: str, ok: bool, detail: str = "") -> None:
        report["steps"].append({"step": name, "ok": ok, "detail": detail})
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)

    wpath = work / "wallets"  # a throwaway validator wallet, as an operator has on disk
    wallet = Wallet(name="numinous-val", hotkey="default", path=str(wpath))
    wallet.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
    wallet.create_new_hotkey(use_password=False, overwrite=True, suppress=True)
    service.call(run, "fund", address=wallet.coldkeypub.ss58_address, rao=10_000 * 10**9)
    miners = [dev_wallet("bob"), dev_wallet("dave")]
    async with localnet_lite.connect() as client:
        r = await client.execute(bt.RegisterSubnet(hotkey_ss58=wallet.hotkey.ss58_address), wallet)
        netuid = int(r.data["netuid"])
        await client.execute(bt.StartCall(netuid=netuid), wallet)
        for m in miners:
            assert (await burned_register(client, m, netuid)).success
        await client.wait_for_block(await client.block() + 110, timeout=120)  # weights limit
    step("setup (ours)", True, f"subnet {netuid}: their validator is the owner; 2 miners")

    bittensor.Subtensor = lambda network=None, **kw: localnet_lite.connect()  # REBIND
    logger_mod = importlib.import_module("neurons.validator.utils.logger.logger")
    db_mod = importlib.import_module("neurons.validator.db.client")
    ops_mod = importlib.import_module("neurons.validator.db.dkg_operations")
    models = importlib.import_module("neurons.validator.models.dkg")
    sync_mod = importlib.import_module("neurons.validator.tasks.sync_miners_metadata")
    weights_mod = importlib.import_module("neurons.validator.tasks.set_weights")
    logger = logger_mod.logger

    db = db_mod.DatabaseClient(db_path=str(work / "validator.db"), logger=logger)
    await db.migrate()
    dkg = ops_mod.DkgDatabaseOperations(db_client=db)
    step("their DatabaseClient.migrate()", True, "fresh SQLite schema")

    sync = sync_mod.SyncMinersMetadata(
        interval_seconds=300.0, dkg_operations=dkg, netuid=netuid, network="lite", logger=logger
    )
    await sync.run()
    count = await dkg.get_miners_count()
    step("their SyncMinersMetadata.run()", count == 3, f"{count} neurons in their database")

    scored_at = datetime.now(UTC) - timedelta(hours=2)  # in effect after an hour
    await dkg.save_scores([
        models.DkgScoreModel(miner_uid=i + 1, miner_hotkey=m.hotkey.ss58_address,
                             scored_at=scored_at, score=s, spec_version=1)
        for i, (m, s) in enumerate(zip(miners, (0.9, 0.3), strict=True))
    ])  # fmt: skip
    step("their DkgDatabaseOperations.save_scores()", True, "uid 1: 0.9, uid 2: 0.3")

    task = weights_mod.SetWeights(
        interval_seconds=379.0, dkg_operations=dkg, logger=logger, netuid=netuid,
        network="lite", wallet=wallet,
    )  # fmt: skip
    task.last_set_weights_at = 0  # their wall-clock rate limit: as if the last try was long ago
    await task.run()
    async with localnet_lite.connect() as client:
        row = await client.query(bt.storage.SubtensorModule.Weights, [netuid, 0])
    step("their SetWeights.run()", bool(row), f"stored row for uid 0: {row}")


def render(report: dict) -> str:
    lines = ["Numinous validator on Lite", "", "Their code: unchanged. The harness, in-process:"]
    lines += ["  " + report["rebind"], "", "Steps:"]
    lines += [
        f"  {'ok  ' if s['ok'] else 'FAIL'} {s['step']}: {s['detail']}" for s in report["steps"]
    ]
    lines += ["", "Lite operations their code triggered (count):"]
    lines += [f"  {n:4d}  {op}" for op, n in report["lite_ops"].items()]
    lines += ["", "SDK calls Lite refused: " + (", ".join(report["refused"]) or "none")]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
