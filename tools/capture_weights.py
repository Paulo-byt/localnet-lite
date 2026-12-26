"""The dispatch weights the official localnet declares for the calls Lite users make (Phase 8B).

    python tools/capture_weights.py ws://127.0.0.1:9944 --out weights.json [--check FILE]

`estimate_weight` on Lite answers from src/localnet_lite/defaults/weights.json. This asks
the official localnet (the image at the capture's digest) for each call's declared weight
through the SDK's own `estimate_weight` (payment_queryInfo): every call the reference
subnet, `lnl new subnet` projects and the compat subnets (Desearch, Numinous) submit.
A weight can depend on a call's size (set_weights with more uids weighs more); each call
here has the shape those users send, and the file says so.

With --check FILE, it also compares with the committed table and exits 1 on any change.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ALICE_HOT = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
SHAPES = {
    "SubtensorModule.set_mechanism_weights": "3 uids (a validator weighting two miners and itself)",
    "SubtensorModule.set_weights": "3 uids",
    "SubtensorModule.commit_timelocked_mechanism_weights": "a 512-byte commit",
    "SubtensorModule.commit_timelocked_weights": "a 512-byte commit",
    "Commitments.set_commitment": "one 64-byte Raw field",
    "Commitments.set_commitment_to": "one 64-byte Raw field",
    "MevShield.submit_encrypted": "a 1200-byte ciphertext (a shielded registration)",
}


def calls(bt) -> dict:
    c = bt.calls
    st, admin = c.SubtensorModule, c.AdminUtils
    tl_commit = st.commit_timelocked_mechanism_weights(1, 0, b"\x00" * 512, 1, 4)
    cr_toggle = admin.sudo_set_commit_reveal_weights_enabled(1, False)
    info = {"fields": [{"Raw64": b"x" * 64}]}
    return {
        "SubtensorModule.register_network": c.SubtensorModule.register_network(ALICE_HOT),
        "SubtensorModule.burned_register": c.SubtensorModule.burned_register(1, ALICE_HOT),
        "SubtensorModule.register_limit": c.SubtensorModule.register_limit(1, ALICE_HOT, 10**12),
        "SubtensorModule.start_call": c.SubtensorModule.start_call(1),
        "SubtensorModule.serve_axon": c.SubtensorModule.serve_axon(
            1, 0, 2130706434, 8091, 4, 0, 0, 0
        ),
        "SubtensorModule.set_mechanism_weights": c.SubtensorModule.set_mechanism_weights(
            1, 0, [0, 1, 2], [65535, 32768, 1], 0
        ),
        "SubtensorModule.set_weights": c.SubtensorModule.set_weights(
            1, [0, 1, 2], [65535, 32768, 1], 0
        ),
        "SubtensorModule.commit_timelocked_mechanism_weights": tl_commit,
        "SubtensorModule.commit_timelocked_weights": c.SubtensorModule.commit_timelocked_weights(
            1, b"\x00" * 512, 1, 4
        ),
        "SubtensorModule.add_stake": c.SubtensorModule.add_stake(ALICE_HOT, 1, 10**9),
        "SubtensorModule.add_stake_limit": c.SubtensorModule.add_stake_limit(
            ALICE_HOT, 1, 10**9, 10**9, False
        ),
        "SubtensorModule.remove_stake": c.SubtensorModule.remove_stake(ALICE_HOT, 1, 10**9),
        "SubtensorModule.remove_stake_limit": c.SubtensorModule.remove_stake_limit(
            ALICE_HOT, 1, 10**9, 10**9, False
        ),
        "AdminUtils.sudo_set_commit_reveal_weights_enabled": cr_toggle,
        "Balances.transfer_keep_alive": c.Balances.transfer_keep_alive({"Id": ALICE_HOT}, 10**9),
        "Commitments.set_commitment": c.Commitments.set_commitment(1, info),
        "Commitments.set_commitment_to": c.Commitments.set_commitment_to(
            1, 0, 0, ALICE_HOT, info, 0
        ),
        "MevShield.submit_encrypted": c.MevShield.submit_encrypted(b"\x00" * 1200),
    }


async def capture(endpoint: str) -> dict:
    import bittensor as bt

    out: dict = {}
    async with bt.Client(endpoint, fallback_endpoints=[], archive_endpoints=[]) as client:
        for name, call in calls(bt).items():
            composed = await client.compose(call)  # estimate_weight takes a composed call
            w = await client.estimate_weight(composed, address=ALICE_HOT)
            out[name] = {"ref_time": int(w["ref_time"]), "proof_size": int(w["proof_size"])}
            print(f"{name}: {out[name]}", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("endpoint")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--check", type=Path, default=None)
    a = ap.parse_args()
    weights = asyncio.run(capture(a.endpoint))
    doc = {
        "about": "Dispatch weights the official localnet declares (tools/capture_weights.py), "
        "at the image digest in localnet_capture.json.",
        "shapes": SHAPES,
        "weights": weights,
    }
    a.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    if a.check:
        old = json.loads(a.check.read_text(encoding="utf-8"))["weights"]
        changed = sorted(k for k in set(old) | set(weights) if old.get(k) != weights.get(k))
        if changed:
            print(f"changed since the committed table: {', '.join(changed)}")
            return 1
        print("the committed table matches the official localnet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
