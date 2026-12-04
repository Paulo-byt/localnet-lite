"""Run Desearch's subnet-22 miner on Lite (Phase 8 C).

    python tools/compat/desearch_miner_on_lite.py PATH_TO_SUBNET_22_CHECKOUT [--json out.json]

Desearch's miner has no chain code (a static scan of its files finds no chain call). Its
only chain-facing step is identity: it claims work from Desearch's task API with requests
signed by its hotkey (desearch/client.py: X-Hotkey, X-Timestamp, X-Nonce, X-Signature over
method, path, sha256(body), timestamp and nonce), and the service admits registered miners.

So this runs their actual `Miner` (neurons/miners/miner.py), unedited, against a local
stand-in for that task API. The stand-in checks what the real service must check, against
Lite: the signature, with the SDK's Keypair, and that the hotkey is registered on the
subnet, from Lite's metagraph. It answers a registered miner with "QUEUE_EMPTY" and anyone
else with 403. Their miner runs with IDLE_EXIT=2, so it stops on its own after two empty
polls. A second, unregistered miner shows the refusal.

Not run: the crawling and uploading, which need Desearch's real tasks and storage.
Prints a report; exits 1 if a step failed. Leaves nothing running.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("checkout", type=Path)
    ap.add_argument("--json", type=Path, default=None)
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="lnl-desearch-miner-"))
    os.environ.update(LNL_MODE="lite", LNL_HOME=str(work / "lnl"))
    from localnet_lite.lite import service

    report: dict = {"steps": [], "claims": []}
    run, _ = service.up(work / "lnl", block_time=0.05)
    try:
        shutil.copytree(
            a.checkout, work / "subnet-22",
            ignore=shutil.ignore_patterns(".git", "ui", "crates", "node_modules"),
        )  # fmt: skip
        sys.path.insert(0, str(work / "subnet-22"))
        asyncio.run(drive(work, run, service, report))
    except Exception as e:
        detail = "".join(traceback.format_exception(e))[-2000:]
        report["steps"].append({"step": "crash", "ok": False, "detail": detail})
    finally:
        service.down(work / "lnl")
        shutil.rmtree(work, ignore_errors=True)  # the throwaway wallets go with it
    print(render(report))
    if a.json:
        a.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if all(s["ok"] for s in report["steps"]) else 1


async def drive(work: Path, run, service, report: dict) -> None:
    import bittensor as bt
    from aiohttp import web
    from bittensor.wallets import Keypair, Wallet

    import localnet_lite
    from localnet_lite.dev_keys import dev_wallet

    def step(name: str, ok: bool, detail: str = "") -> None:
        report["steps"].append({"step": name, "ok": ok, "detail": detail})
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)

    def wallet(name: str) -> Wallet:  # throwaway miner wallets, as an operator has on disk
        w = Wallet(name=name, hotkey="default", path=str(work / "wallets"))
        w.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
        w.create_new_hotkey(use_password=False, overwrite=True, suppress=True)
        service.call(run, "fund", address=w.coldkeypub.ss58_address, rao=100 * 10**9)
        return w

    registered, stranger = wallet("desearch-miner"), wallet("desearch-unregistered")
    async with localnet_lite.connect() as client:
        r = await client.execute(bt.RegisterSubnet(), dev_wallet("charlie"))
        netuid = int(r.data["netuid"])
        await client.execute(bt.StartCall(netuid=netuid), dev_wallet("charlie"))
        assert (await client.execute(bt.BurnedRegister(netuid=netuid), registered)).success
    step("setup (ours)", True, f"subnet {netuid}: one miner registered, one not")

    async def claim(request: web.Request) -> web.Response:
        """The stand-in for Desearch's task API: signature, then registration on Lite."""
        body = await request.read()
        h = request.headers
        payload = "\n".join([request.method, request.path, hashlib.sha256(body).hexdigest(),
                             h["X-Timestamp"], h["X-Nonce"]]).encode()  # fmt: skip
        signed = Keypair(ss58_address=h["X-Hotkey"]).verify(
            payload, bytes.fromhex(h["X-Signature"])
        )
        async with localnet_lite.connect() as client:
            mg = await client.subnets.metagraph(netuid)
        neuron = mg.by_hotkey(h["X-Hotkey"]) if signed else None
        report["claims"].append({"hotkey": h["X-Hotkey"], "signature_valid": signed,
                                 "uid": None if neuron is None else neuron.uid})  # fmt: skip
        if neuron is None:
            return web.json_response({"detail": "not a registered miner"}, status=403)
        return web.json_response({"tasks": [], "refusal": {"code": "QUEUE_EMPTY"}})

    app = web.Application()
    app.router.add_post("/v1/tasks/claim", claim)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        from neurons.miners.config import Settings
        from neurons.miners.miner import Miner

        for w, expect in ((registered, True), (stranger, False)):
            settings = Settings(
                task_api_url=f"http://127.0.0.1:{port}", wallet_name=w.name,
                wallet_hotkey="default", wallet_path=str(work / "wallets"), idle_exit=2,
            )  # fmt: skip
            miner = Miner(settings)
            if expect:
                await asyncio.wait_for(miner.run(), timeout=120)  # exits after 2 empty polls
            else:
                delay = await miner.poll()  # their claim, refused: one poll is enough
                await miner.aclose()
            mine = [c for c in report["claims"] if c["hotkey"] == w.hotkey.ss58_address]
            if expect:
                ok = len(mine) >= 2 and all(c["signature_valid"] and c["uid"] for c in mine)
                step("their Miner.run(), registered on Lite", ok,
                     f"{len(mine)} signed claims verified, uid {mine[-1]['uid'] if mine else '-'}; "
                     "QUEUE_EMPTY twice, so it exited on its own")  # fmt: skip
            else:
                ok = bool(mine) and mine[-1]["signature_valid"] and mine[-1]["uid"] is None
                step("their Miner.poll(), not registered", ok,
                     f"signature valid, refused (403); it backs off {delay} s")  # fmt: skip
    finally:
        await runner.cleanup()


def render(report: dict) -> str:
    lines = ["Desearch subnet-22 miner on Lite", "", "Their code: unchanged.", "", "Steps:"]
    lines += [
        f"  {'ok  ' if s['ok'] else 'FAIL'} {s['step']}: {s['detail']}" for s in report["steps"]
    ]
    lines += ["", f"Claims the stand-in task API received: {len(report['claims'])}"]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
