"""Fork a stored mainnet subnet offline, run the reference miner and validator on it, ask why.

    python tools/fork_check.py [FIXTURE] [--block-time 0.05] [--json out.json]

Phase 8C, C5 (CI on every push, ci.yml): no network after the copy, which here is a fixture
in tests/fixtures/mainnet/ (default: the one with the most validators).

1. `lnl fork load FIXTURE --commit-reveal off` in a temporary LNL_HOME;
2. register the dev miner (//Bob) and validator (//Charlie) keys on the forked subnet (each
   replaces the lowest-emission stand-in whose immunity has ended, as on mainnet), and stake
   the validator past the subnet's StakeThreshold so the next epoch gives it a permit;
3. `lnl warp` one tempo: the epoch runs on the forked state and the permit lands;
4. the reference miner serves and the reference validator scores it and sets weights;
5. `lnl warp` one tempo again, then `lnl why` on the miner and on the validator;
6. stop everything and check that nothing is left running.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import gzip
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures" / "mainnet"
STAKE_TAO = 50_000  # far past mainnet's StakeThreshold (1000 alpha), into the top 64


def pick_fixture() -> Path:
    """The fixture with the most validator permits (the busiest epoch to fork)."""
    best, most = None, -1
    for p in sorted(FIXTURES.glob("sn*.json.gz")):
        fx = json.loads(gzip.decompress(p.read_bytes()))
        permits = sum(fx["outputs"].get("validator_permit") or [])
        if fx["params"]["consensus"] == "Yuma" and permits > most:
            best, most = p, permits
    if best is None:
        raise SystemExit(f"no fixture in {FIXTURES}")
    return best


def _env(lnl_home: Path, home: Path, netuid: int) -> dict:
    return {
        **os.environ,
        "LNL_MODE": "lite",
        "LNL_HOME": str(lnl_home),
        "LNL_NETUID": str(netuid),
        "PYTHONPATH": str(REPO) + os.pathsep + os.environ.get("PYTHONPATH", ""),
        "HOME": str(home),
        "USERPROFILE": str(home),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
    }


async def prepare(netuid: int) -> dict:
    """Register the dev miner and validator; stake the validator."""
    import bittensor as bt

    import localnet_lite
    from localnet_lite.dev_keys import dev_wallet
    from localnet_lite.registration import burned_register

    out = {}
    async with localnet_lite.connect() as c:
        for role, name in (("miner", "bob"), ("validator", "charlie")):
            w = dev_wallet(name)
            r = await burned_register(c, w, netuid)
            out[f"{role}_registered"] = r.message
            r.raise_for_failure()
        v = dev_wallet("charlie")
        r = await c.execute(
            bt.AddStake(
                hotkey_ss58=v.hotkey.ss58_address,
                netuid=netuid,
                amount_tao=STAKE_TAO,
                slippage_protection=False,
            ),
            v,
        )
        out["validator_staked"] = r.message
        r.raise_for_failure()
        mg = await c.subnets.metagraph(netuid)
        uid = {n.hotkey: n.uid for n in mg.neurons}
        out["miner_uid"] = uid[dev_wallet("bob").hotkey.ss58_address]
        out["validator_uid"] = uid[v.hotkey.ss58_address]
    return out


def run(fixture: Path, block_time: float = 0.05, timeout: float = 300) -> dict:
    from localnet_lite import warp, why
    from localnet_lite.lite import service

    tmp = Path(tempfile.mkdtemp(prefix="lnl-fork-"))
    home, lnl_home = tmp / "home", tmp / "lnl"
    home.mkdir()
    procs: list[subprocess.Popen] = []
    out: dict = {"fixture": fixture.name}
    t0 = time.perf_counter()
    try:
        run_, up_s = service.up(lnl_home, block_time, fork=fixture, fork_commit_reveal="off")
        out["fork_up_seconds"] = round(up_s, 2)
        info = service.call(run_, "fork_info")
        netuid = info["netuid"]
        out["fork"] = {
            k: info[k] for k in ("netuid", "block", "neurons", "variant", "replay_exact")
        }
        os.environ.update({"LNL_MODE": "lite", "LNL_HOME": str(lnl_home)})
        from localnet_lite.dev_keys import dev_wallet

        charlie = dev_wallet("charlie").coldkeypub.ss58_address
        service.call(run_, "fund", address=charlie, rao=(STAKE_TAO + 100) * 10**9)  # dev funds
        out.update(asyncio.run(prepare(netuid)))

        def call(op, **kw):
            return service.call(run_, op, timeout=120, **kw)

        tempo = int(json.loads(gzip.decompress(fixture.read_bytes()))["params"]["tempo"])
        out["warp_1"] = warp.render(warp.run(call, tempo + 1))
        v_uid = out["validator_uid"]
        permits = call("query", module="SubtensorModule", item="ValidatorPermit", params=[netuid])
        out["validator_permit"] = bool(permits[v_uid])

        py = [sys.executable, "-m"]
        env = _env(lnl_home, home, netuid)
        miner = subprocess.Popen(
            [*py, "examples.reference_subnet.miner", "--port", "0"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=REPO,
        )  # fmt: skip
        procs.append(miner)
        lines: queue.Queue[str] = queue.Queue()
        threading.Thread(target=lambda: [lines.put(x) for x in miner.stdout], daemon=True).start()
        seen: list[str] = []
        deadline = time.monotonic() + timeout
        while not any("serving" in x for x in seen):
            if time.monotonic() > deadline or miner.poll() is not None:
                raise RuntimeError("miner did not start: " + "".join(seen)[-800:])
            with contextlib.suppress(queue.Empty):
                seen.append(lines.get(timeout=0.5))
        out["miner"] = seen[-1].strip()
        validator = subprocess.run(
            [*py, "examples.reference_subnet.validator", "--rounds", "2",
             "--blocks-per-round", "2", "--wait-for-miners", "60"],
            env=env, capture_output=True, text=True, cwd=REPO, timeout=timeout,
        )  # fmt: skip
        out["validator"] = (validator.stdout + validator.stderr).strip()[-1500:]
        out["validator_exit"] = validator.returncode
        out["rounds_with_weights_set"] = validator.stdout.count("weights set")

        out["warp_2"] = warp.render(warp.run(call, tempo + 1))
        out["why_miner"] = why.render(call("why", netuid=netuid, uid=out["miner_uid"]))
        out["why_validator"] = why.render(call("why", netuid=netuid, uid=v_uid))
        miner_why = call("why", netuid=netuid, uid=out["miner_uid"])
        out["miner_weighted_by_validator"] = any(
            w["validator"] == v_uid for w in miner_why["as_miner"]["weighted_by"]
        )
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()
        service.down(lnl_home)
        out["seconds"] = round(time.perf_counter() - t0, 1)
    time.sleep(0.3)
    out["leftover_processes"] = [
        p.pid
        for p in procs
        if psutil.pid_exists(p.pid) and psutil.Process(p.pid).status() != psutil.STATUS_ZOMBIE
    ] + [
        p.pid
        for p in psutil.process_iter(["cmdline"])
        if "localnet_lite.lite.server" in " ".join(p.info.get("cmdline") or [])
        and str(lnl_home) in " ".join(p.info.get("cmdline") or [])
    ]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("fixture", nargs="?", type=Path)
    ap.add_argument("--block-time", type=float, default=0.05)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    out = run(a.fixture or pick_fixture(), a.block_time)
    for key in ("warp_1", "miner", "warp_2", "why_miner", "why_validator"):
        print(f"--- {key}\n{out.get(key, '')}")
    brief = {k: v for k, v in out.items() if not k.startswith(("warp_", "why_", "validator"))}
    print(json.dumps(brief | {"validator_exit": out.get("validator_exit")}, indent=1))
    if a.json:
        a.json.write_text(json.dumps(out, indent=1), encoding="utf-8")
    ok = (
        out["fork"]["replay_exact"]
        and out.get("validator_permit")
        and out.get("rounds_with_weights_set", 0) >= 1
        and out.get("miner_weighted_by_validator")
        and not out["leftover_processes"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
