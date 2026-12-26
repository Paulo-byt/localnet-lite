"""`lnl warp N`: fast-forward the Lite chain N blocks, running each block as the clock would.

Every block goes through the chain's full block step (lite/state.py produce_block): price
decay, commit-reveal reveals, the coinbase, and each subnet's epoch when its tempo comes
round, with emission paid out. Immunity periods end on their own; a neuron is deregistered
only when a registration into a full subnet replaces it, exactly as on the chain.

The blocks are produced in short chunks (about 0.1 s of work each), each one request to
lnl-state, so miners and validators connected to the chain are answered between chunks and
keep working. Real mode can't warp: a real node makes blocks at its own pace.

What it doesn't change: wall-clock time. The drand beacon runs on real time, so a weight
commit made before a warp whose drand round isn't out yet can't be revealed in time and is
dropped at the end of its reveal epoch, as on a chain whose beacon was late; the summary
counts them.
"""

from __future__ import annotations

import time
from collections.abc import Callable

TARGET_SECONDS = 0.1  # each chunk's work, so other clients wait at most about this long
MIN_CHUNK, MAX_CHUNK = 10, 5000
REAL_REFUSAL = (
    "lnl warp works on Lite only: a real node makes blocks at its own pace, so Real mode "
    "can't be fast-forwarded. Run the same steps on Lite to skip ahead"
)


def run(
    call: Callable[..., object],
    blocks: int,
    progress: Callable[[int, int], None] | None = None,
    target: float = TARGET_SECONDS,
) -> dict:
    """Warp `blocks` blocks through `call(op, **args)` (service.call bound to the chain) and
    return the summary. `progress(done, total)` is called after each chunk."""
    if blocks <= 0:
        raise ValueError("lnl warp needs a positive number of blocks")
    mark = call("warp_mark")
    start = int(mark["block"])  # type: ignore[index]
    done, chunk = 0, 50
    while done < blocks:
        step = min(chunk, blocks - done)
        t0 = time.perf_counter()
        call("warp", n=step)
        dt = time.perf_counter() - t0
        done += step
        if progress:
            progress(done, blocks)
        # size the next chunk so it takes about `target` seconds
        rate = step / dt if dt > 0 else MAX_CHUNK / target
        chunk = max(MIN_CHUNK, min(MAX_CHUNK, int(rate * target)))
    summary = dict(call("warp_summary", mark=mark))  # type: ignore[arg-type]
    summary["warped"] = blocks
    summary["started_at"] = start
    return summary


def render(s: dict) -> str:
    """The summary, short enough to read on camera."""
    alpha = sum(x["alpha_emitted_rao"] for x in s["subnets"]) / 1e9
    epochs = sum(x["epochs"] for x in s["subnets"])
    lines = [
        f"Warped {s['warped']:,} blocks: block {s['from']:,} -> {s['to']:,}"
        + (
            f" ({s['blocks'] - s['warped']:,} more made by the clock meanwhile)"
            if s["blocks"] > s["warped"]
            else ""
        ),
        f"  {epochs:,} epoch{'s' if epochs != 1 else ''} run, {alpha:,.3f} alpha emitted "
        f"across {len(s['subnets'])} subnets",
    ]
    for x in s["subnets"]:
        if not (x["epochs"] or x["immunity_ended"]):
            continue
        ended = f", immunity ended for {len(x['immunity_ended'])}" if x["immunity_ended"] else ""
        lines.append(
            f"    subnet {x['netuid']:<3} {x['epochs']:>5} epoch{'s' if x['epochs'] != 1 else ''}, "
            f"{x['alpha_emitted_rao'] / 1e9:,.3f} alpha{ended}"
            + (
                " (uids " + ", ".join(str(e["uid"]) for e in x["immunity_ended"][:8]) + ")"
                if x["immunity_ended"]
                else ""
            )
        )
    gone = s["deregistered"]
    if gone:
        lines.append(f"  {len(gone)} deregistered (replaced by a registration into a full subnet):")
        for d in gone[:8]:
            lines.append(
                f"    subnet {d['netuid']} uid {d['uid']} at block {d['block']} "
                f"(registered at {d['registered_at']}), replaced by {d['replaced_by'][:12]}"
            )
    else:
        lines.append("  No deregistrations (one needs a registration into a full subnet).")
    if s["dropped_commits"]:
        lines.append(
            f"  {s['dropped_commits']} weight commits dropped: their drand round wasn't out "
            "before their reveal epoch ended (a warp moves blocks, not wall-clock time)."
        )
    if s.get("fork") is not None:
        lines.append(
            f"  Subnet {s['fork']} is a mainnet fork: its TAO share is Lite's and its pool keeps "
            "its depth\n  (no maturity discount, no pool liquidity tax); lnl fork lists every "
            "approximation."
        )
    return "\n".join(lines)
