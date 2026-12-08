"""How far `demo.ps1 -Fork` can warp before a mainnet stand-in validator turns inactive.

    python scripts/fork_margin.py FORK_FILE WANTED_BLOCKS     # prints JSON

Stand-ins can't sign, so they never set new weights: each active validator turns inactive
once the chain passes its last update + the activity cutoff (factor x tempo / 1000 blocks;
5,000 for subnet 64). The demo keeps its warp inside the first of those, so every stand-in
validator is still active on camera. Reads the cutoff and last updates from the fork file
and the current block from the running Lite chain (LNL_HOME).

Output: {"cutoff": C, "left": L, "warp": W, "line": "..."}. L is the number of blocks until the
first stand-in validator turns inactive; W is the warp to run, WANTED_BLOCKS unless that would
leave fewer than SAFETY blocks; "line" is the one sentence the demo prints.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

SAFETY = 100  # blocks kept in hand for the clock while the next steps run


def margin(fx: dict, head: int, wanted: int) -> dict:
    p = fx["params"]
    cutoff = max(1, p["activity_cutoff_factor_milli"] * p["tempo"] // 1000)
    last = fx["mechs"][0]["last_update"]
    permit, active = fx["outputs"]["validator_permit"], fx["outputs"]["active"]
    ends = [last[u] + cutoff for u in range(fx["neurons"]["n"]) if permit[u] and active[u]]
    left = (min(ends) - head) if ends else cutoff
    warp = max(0, min(wanted, left - SAFETY))
    line = (
        f"Stand-ins never set new weights, so each validator turns inactive {cutoff:,} blocks "
        f"(the activity cutoff) after its last update; the first in {left:,} blocks, so this "
        f"warp of {warp:,} keeps them all active."
    )
    return {"cutoff": cutoff, "left": left, "warp": warp, "line": line}


def main(argv: list[str]) -> int:
    from localnet_lite._connect import state_dir
    from localnet_lite.lite import service

    fx = json.loads(gzip.decompress(Path(argv[0]).read_bytes()))
    s = service.status(state_dir())
    head = int(s["head"]) if s else int(fx["epoch_block"])
    print(json.dumps(margin(fx, head, int(argv[1]))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
