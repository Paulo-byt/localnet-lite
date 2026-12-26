"""Probe shielded registration against an official-localnet endpoint (Phase 6, A1).

    python tools/registration_probe.py --endpoint ws://127.0.0.1:19944 --label delay150 \
        --out probe.json [--hotkeys bob,dave,eve,ferdie] [--attempts 10]

1. Round-trip time: 30 sequential `chain_getHeader` calls over one keep-alive HTTP
   connection to the endpoint.
2. Finality lag: best head minus finalized head, sampled 20 times.
3. MEV Shield `NextKey`: read at consecutive blocks to see how often it changes (H3).
4. Registration: //Charlie creates a fresh subnet. Then each dev hotkey registers with up
   to `--attempts` attempts, one block apart (`--unshielded --call register_limit`: the
   capped call, unshielded, which SDK 11.3.17's submit_call refuses, sent one layer down).
   Every attempt's outcome, error name and duration is recorded; the metagraph is
   re-checked after a failure, in case it landed.

Dev keys only; run this against a local or Real-mode localnet, never a public network.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import http.client
import itertools
import json
import os
import statistics
import tempfile
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse


def rpc_conn(endpoint: str) -> http.client.HTTPConnection:
    u = urlparse(endpoint)
    return http.client.HTTPConnection(u.hostname or "127.0.0.1", u.port or 9944, timeout=10)


def rpc(conn: http.client.HTTPConnection, method: str, params: list | None = None):
    body = json.dumps({"id": 1, "jsonrpc": "2.0", "method": method, "params": params or []})
    conn.request("POST", "/", body, {"Content-Type": "application/json"})
    return json.loads(conn.getresponse().read())["result"]


def measure_rtt(endpoint: str, n: int = 30) -> dict:
    conn = rpc_conn(endpoint)
    rpc(conn, "chain_getHeader")  # connection set-up, not counted
    times = []
    for _ in range(n):
        t = time.perf_counter()
        rpc(conn, "chain_getHeader")
        times.append((time.perf_counter() - t) * 1000)
    conn.close()
    return {
        "n": n,
        "median_ms": round(statistics.median(times), 1),
        "p90_ms": round(sorted(times)[int(0.9 * n) - 1], 1),
        "min_ms": round(min(times), 1),
        "max_ms": round(max(times), 1),
    }


def measure_finality_lag(endpoint: str, n: int = 20) -> dict:
    conn = rpc_conn(endpoint)
    lags = []
    for _ in range(n):
        best = int(rpc(conn, "chain_getHeader")["number"], 16)
        fin = int(rpc(conn, "chain_getHeader", [rpc(conn, "chain_getFinalizedHead")])["number"], 16)
        lags.append(best - fin)
        time.sleep(0.25)
    conn.close()
    return {"n": n, "median": statistics.median(lags), "min": min(lags), "max": max(lags)}


async def next_key_changes(client, blocks: int = 12) -> dict:
    import bittensor as bt

    seen = []
    for _ in range(blocks):
        key = await client.query(bt.storage.MevShield.NextKey)
        raw = bytes(key) if isinstance(key, (bytes, bytearray, list)) else str(key).encode()
        seen.append((await client.block(), hashlib.sha256(raw).hexdigest()[:12]))
        await client.wait_for_block(seen[-1][0] + 1, timeout=60)
    changes = sum(1 for a, b in itertools.pairwise(seen) if a[1] != b[1])
    return {"blocks_sampled": len(seen), "changes": changes, "samples": seen}


async def register_all(
    client,
    hotkeys: list[str],
    attempts: int,
    shielded: bool | None = None,
    call_name: str = "burned_register",
) -> dict:
    import bittensor as bt

    from localnet_lite.dev_keys import dev_wallet

    owner = dev_wallet("charlie", allow_any_network=True)
    t = time.perf_counter()
    created = await client.execute(bt.RegisterSubnet(), owner)
    out: dict = {
        "register_subnet": {
            "success": created.success,
            "error": getattr(created.error, "name", None),
            "seconds": round(time.perf_counter() - t, 2),
        }
    }
    if not created.success:
        return out
    netuid = int(created.data["netuid"])
    out["netuid"] = netuid
    results = []
    for name in hotkeys:
        w = dev_wallet(name, allow_any_network=True)
        tries = []
        landed = False
        for i in range(1, attempts + 1):
            t = time.perf_counter()
            try:
                if shielded is False and call_name == "register_limit":
                    # SDK 11.3.17 refuses unshielded registration in submit_call (both
                    # burned_register and register_limit), so this asks the chain itself:
                    # the SDK's substrate layer signs and submits the call as is. The cap is
                    # the SDK's own: Burn x (1 + 0.05), as BurnedRegister derives it.
                    burn = int(await client._substrate.query("SubtensorModule", "Burn", [netuid]))
                    call = bt.calls.SubtensorModule.register_limit(
                        netuid=netuid,
                        hotkey=w.hotkey.ss58_address,
                        limit_price=int(burn * (1 + Decimal("0.05"))),
                    )
                    r = await client._substrate.submit(
                        await client._substrate.compose(call),
                        w.coldkey,
                        wait_for_inclusion=True,
                        wait_for_finalization=True,
                    )
                elif shielded is False:
                    # BurnedRegister sets mev_shield_required, so execute() always shields
                    # it; submit_call() is the SDK's public escape hatch that honours the
                    # documented `shielded=False` opt-out.
                    call = bt.calls.SubtensorModule.burned_register(
                        netuid=netuid, hotkey=w.hotkey.ss58_address
                    )
                    r = await client.submit_call(call, w, shielded=False)
                else:
                    r = await client.execute(bt.BurnedRegister(netuid=netuid), w)
                ok, err = r.success, (None if r.success else getattr(r.error, "name", None))
                msg = "" if r.success else (r.message or "")[:160]
            except bt.ChainError as e:
                ok, err, msg = False, e.name, str(e)[:160]
            tries.append(
                {
                    "attempt": i,
                    "ok": ok,
                    "error": err,
                    "message": msg,
                    "seconds": round(time.perf_counter() - t, 2),
                }
            )
            if not ok:
                mg = await client.subnets.metagraph(netuid)
                ok = bool(mg and mg.by_hotkey(w.hotkey.ss58_address))
                if ok:
                    tries[-1]["landed_anyway"] = True
            if ok:
                landed = True
                break
            await client.wait_for_block(await client.block() + 1, timeout=60)
        results.append({"hotkey": name, "landed": landed, "attempts": len(tries), "tries": tries})
    out["registrations"] = results
    errors: dict[str, int] = {}
    for r in results:
        for x in r["tries"]:
            if not x["ok"]:
                errors[x["error"] or "unknown"] = errors.get(x["error"] or "unknown", 0) + 1
    out["summary"] = {
        "landed": sum(r["landed"] for r in results),
        "of": len(results),
        "attempts_total": sum(r["attempts"] for r in results),
        "errors": errors,
    }
    return out


async def run(args) -> dict:
    import bittensor as bt

    rec: dict = {"label": args.label, "endpoint": args.endpoint}
    if not args.skip_link_measurements:
        rec["rtt"] = measure_rtt(args.endpoint)
        rec["finality_lag_blocks"] = measure_finality_lag(args.endpoint)
    client = bt.Client(args.endpoint, fallback_endpoints=[], archive_endpoints=[])
    async with client:
        if args.next_key:
            rec["next_key"] = await next_key_changes(client)
        shielded = False if args.unshielded else None  # None: the SDK default (Shield)
        rec["shielded"] = "no" if args.unshielded else "sdk default (yes)"
        rec["call"] = args.call if args.unshielded else "BurnedRegister (SDK intent)"
        rec.update(
            await register_all(client, args.hotkeys.split(","), args.attempts, shielded, args.call)
        )
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", default="ws://127.0.0.1:9944")
    ap.add_argument("--label", default="probe")
    ap.add_argument("--out", type=Path, default=Path("probe.json"))
    ap.add_argument("--hotkeys", default="bob,dave,eve,ferdie")
    ap.add_argument("--attempts", type=int, default=10)
    ap.add_argument("--next-key", action="store_true")
    ap.add_argument("--skip-link-measurements", action="store_true")
    ap.add_argument("--unshielded", action="store_true", help="submit_call(..., shielded=False)")
    ap.add_argument(
        "--call",
        choices=("burned_register", "register_limit"),
        default="burned_register",
        help="with --unshielded: register_limit goes through the SDK's substrate layer",
    )
    args = ap.parse_args()
    os.environ.setdefault(
        "BTCLI_TOKEN_SYMBOLS_CACHE", os.path.join(tempfile.mkdtemp(), "symbols.json")
    )
    os.environ.setdefault("BITTENSOR_RUNTIME_CACHE_DIR", tempfile.mkdtemp(prefix="lnl-rt-"))
    t = time.perf_counter()
    rec = asyncio.run(run(args))
    rec["total_seconds"] = round(time.perf_counter() - t, 1)
    args.out.write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
    print(
        json.dumps(
            {k: v for k, v in rec.items() if k not in ("registrations", "next_key")},
            indent=2,
            default=str,
        )
    )
    print("next_key:", {k: v for k, v in (rec.get("next_key") or {}).items() if k != "samples"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
