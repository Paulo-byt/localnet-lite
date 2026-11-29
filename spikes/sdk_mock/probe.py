"""Spike 2: what can the bittensor v11 SDK do without a chain? (run on Ubuntu CI)

1. Measures RSS: interpreter baseline, after `import bittensor`, after creating a
   (cold) `Subtensor("local")`, after creating + connecting a `Client` on a fake.
2. Probes the v10 mock entry points (`MockSubtensor`, `SubtensorApi`,
   `Subtensor(mock=True)`).
3. Uses the v11 equivalent, `Client(substrate=FakeSubstrate())`, where
   FakeSubstrate is upstream's own test harness (fetched by CI at a pinned commit
   and sha256; path in $LNL_FAKE_SUBSTRATE), and tries: create subnet, register
   neuron, serve axon, set weights, read metagraph, advance block.
   Each op is classified as works / partially / missing, with notes.

Writes Markdown to stdout and JSON to $LNL_PROBE_JSON (if set).
Throwaway keys live in a temp dir that is deleted on exit (CLAUDE.md rule e).
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import os
import resource
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil

PROC = psutil.Process()
OP_TIMEOUT_S = 20


def rss_mb() -> float:
    return PROC.memory_info().rss / 2**20


def peak_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux: KiB


MEM: dict[str, float] = {"baseline (python + psutil)": rss_mb()}

t0 = time.perf_counter()
import bittensor as bt  # noqa: E402

IMPORT_S = time.perf_counter() - t0
MEM["after import bittensor"] = rss_mb()

_cold = bt.Subtensor("local")  # construction is cold: no thread, loop or socket
MEM["after Subtensor('local') (cold, not connected)"] = rss_mb()


@dataclass
class Row:
    capability: str
    status: str  # works | partially | missing
    notes: str
    detail: dict = field(default_factory=dict)


ROWS: list[Row] = []
ENTRY_POINTS: list[tuple[str, str]] = []


def probe_entry_points() -> None:
    for name in ("MockSubtensor", "SubtensorApi"):
        try:
            getattr(bt, name)
            ENTRY_POINTS.append((f"bt.{name}", "exists"))
        except AttributeError as e:
            ENTRY_POINTS.append((f"bt.{name}", f"AttributeError: {e}"))
    try:
        bt.Subtensor("local", mock=True)  # type: ignore[call-arg]
        ENTRY_POINTS.append(("bt.Subtensor(mock=True)", "accepted"))
    except TypeError as e:
        ENTRY_POINTS.append(("bt.Subtensor(mock=True)", f"TypeError: {e}"))


def load_fake():
    path = os.environ.get("LNL_FAKE_SUBSTRATE")
    if not path:
        raise SystemExit("set LNL_FAKE_SUBSTRATE to upstream's tests/harness/fake_substrate.py")
    spec = importlib.util.spec_from_file_location("fake_substrate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


async def head(client) -> int:
    """Chain head as the SDK sees it (Client.block may be a value or an awaitable)."""
    value = client.block
    if callable(value):  # on the async Client, block is a method
        value = value()
    if asyncio.iscoroutine(value) or hasattr(value, "__await__"):
        value = await value
    return int(value)


def storage_snapshot(fake) -> str:
    return repr(sorted((k, sorted(v.items(), key=repr)) for k, v in fake._storage.items()))


async def run_op(fake, client, wallet, intent, timeout: float = OP_TIMEOUT_S, **kw) -> dict:
    before_block, before_n = fake.block, len(fake.submissions)
    before_storage = storage_snapshot(fake)
    task = asyncio.ensure_future(client.execute(intent, wallet, **kw))
    done, _ = await asyncio.wait({task}, timeout=timeout)
    if not done:
        # Record where it is stuck (innermost SDK frames), then cancel it.
        # Task.get_stack() gives only the outermost frame of a suspended coroutine,
        # so follow the cr_await / ag_await chain down to the innermost await.
        frames, aw = [], task.get_coro()
        while aw is not None and len(frames) < 60:
            fr = getattr(aw, "cr_frame", None) or getattr(aw, "ag_frame", None)
            if fr is None:
                frames.append(type(aw).__name__)
                break
            frames.append(f"{Path(fr.f_code.co_filename).name}:{fr.f_lineno} {fr.f_code.co_name}")
            aw = getattr(aw, "cr_await", None) or getattr(aw, "ag_await", None)
        task.cancel()
        with contextlib.suppress(BaseException):
            await task
        outcome = {
            "success": False,
            "message": f"timed out after {timeout:.0f}s",
            "stuck_at": frames[-6:],
        }
    elif task.exception() is not None:
        e = task.exception()
        outcome = {"success": False, "message": f"{type(e).__name__}: {e}"[:300]}
    else:
        res = task.result()
        outcome = {"success": bool(res.success), "message": res.message}
    new = fake.submissions[before_n:]
    outcome["submitted_calls"] = [f"{c.module}.{c.function}" for c, _, _ in new]
    outcome["block_delta"] = fake.block - before_block
    outcome["state_changed"] = storage_snapshot(fake) != before_storage
    return outcome


async def capabilities(fake_mod, wallet) -> None:
    fake = fake_mod.FakeSubstrate()
    client = bt.Client("local", substrate=fake)
    await client.connect()
    MEM["after Client(substrate=FakeSubstrate()) + connect"] = rss_mb()

    netuid = 1

    # 1. create subnet
    r = await run_op(fake, client, wallet, bt.RegisterSubnet())
    ROWS.append(
        Row(
            "create subnet (RegisterSubnet)",
            "partially" if r["submitted_calls"] else "missing",
            f"SDK composes+signs {r['submitted_calls'] or 'nothing'}; result: {r['message']!r}. "
            f"Fake records the call; chain state changed: {r['state_changed']}.",
            r,
        )
    )

    # 2. register neuron. BurnedRegister sets mev_shield_required=True
    # (intents/registration.py:140), so it always takes the MEV Shield (encrypted) path and
    # shielded=False is ignored. With no NextKey the executor sleeps 2 x block_time (12 s)
    # and raises, so allow 40 s. Third attempt: seed the fake with a real ML-KEM-768 key.
    r_default = await run_op(fake, client, wallet, bt.BurnedRegister(netuid=netuid), timeout=40)
    r_unshielded = await run_op(
        fake, client, wallet, bt.BurnedRegister(netuid=netuid), timeout=40, shielded=False
    )
    key_source = "kyber-py ML_KEM_768.keygen()"
    try:
        from kyber_py.ml_kem import ML_KEM_768

        fake.mev_key, _dk = ML_KEM_768.keygen()
    except ImportError:
        key_source = "random 1184 bytes (kyber-py not installed)"
        fake.mev_key = os.urandom(1184)
    # The shielded path then waits for the inner extrinsic's block to be *finalized*;
    # FakeSubstrate's finalized head stays at 100, so let it keep pace with the chain.
    fake.finalized = 10**9
    r = await run_op(fake, client, wallet, bt.BurnedRegister(netuid=netuid), timeout=40)
    ROWS.append(
        Row(
            "register neuron (BurnedRegister)",
            "partially" if r["submitted_calls"] and r["success"] else "missing",
            "Requires MEV Shield (mev_shield_required=True). With no NextKey: "
            f"{r_default['message']!r}. shielded=False is ignored: {r_unshielded['message']!r}. "
            f"With a Shield key seeded ({key_source}) and the finalized head advanced: submitted "
            f"{r['submitted_calls'] or 'nothing'}; result: {r['message']!r}; chain state "
            f"changed: {r['state_changed']}. No UID is assigned.",
            {"no_key": r_default, "unshielded": r_unshielded, "with_key": r},
        )
    )

    # 3. serve axon
    r = await run_op(fake, client, wallet, bt.ServeAxon(netuid=netuid, ip="127.0.0.1", port=8091))
    ROWS.append(
        Row(
            "serve axon (ServeAxon)",
            "partially" if r["submitted_calls"] else "missing",
            f"submitted {r['submitted_calls'] or 'nothing'}; result: {r['message']!r}. "
            "Endpoint is not readable back (no Axons storage written). v11 has no axon "
            "server: ServeAxon only publishes ip:port.",
            r,
        )
    )

    # 4. set weights
    r = await run_op(fake, client, wallet, bt.SetWeights(netuid=netuid, uids=[0], weights=[1.0]))
    ROWS.append(
        Row(
            "set weights (SetWeights)",
            "partially" if r["submitted_calls"] else "missing",
            f"submitted {r['submitted_calls'] or 'nothing'}; result: {r['message']!r}. "
            "Weights are not stored; preflight passes only because defaults are permissive.",
            r,
        )
    )

    # 5. read metagraph: unseeded, then hand-seeded
    detail: dict = {}
    try:
        mg = await asyncio.wait_for(client.subnets.metagraph(netuid), OP_TIMEOUT_S)
        detail["unseeded"] = repr(mg)[:200]
    except Exception as e:
        detail["unseeded"] = f"{type(e).__name__}: {e}"[:300]
    ROWS.append(
        Row(
            "read metagraph (client.subnets.metagraph)",
            "missing",
            "One runtime call (SubnetInfoRuntimeApi.get_metagraph). The fake answers "
            f"None unless the test hand-seeds the whole decoded dict: got {detail['unseeded']!r}. "
            "Writes above never show up in it.",
            detail,
        )
    )

    # 6. advance block
    try:
        detail = {"block_before": await head(client)}
        fake.block += 5  # the only way to move the head: test code mutates the fake
        detail["block_after_manual_bump"] = await head(client)
    except Exception as e:
        detail = {"block_before": "?", "block_after_manual_bump": f"{type(e).__name__}: {e}"}
    heads = []
    try:
        async for h in fake.blocks():
            heads.append(h["header"]["number"])
    except Exception as e:
        detail["blocks_error"] = repr(e)
    detail["blocks_stream"] = heads
    ROWS.append(
        Row(
            "advance block",
            "partially",
            "No block production. The head moves +1 per submit, or when test code sets "
            f"fake.block (read back {detail['block_before']} -> "
            f"{detail['block_after_manual_bump']}); blocks() yields 3 synthetic heads "
            f"{heads} then ends. No epochs, tempo or emissions run.",
            detail,
        )
    )
    await client.close()


def main() -> int:
    probe_entry_points()
    fake_mod = load_fake()
    with tempfile.TemporaryDirectory(prefix="lnl-probe-") as tmp:
        w = bt.Wallet(name="probe", hotkey="default", path=tmp)
        w.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
        w.create_new_hotkey(use_password=False, overwrite=True, suppress=True)
        asyncio.run(capabilities(fake_mod, w))
    MEM["peak RSS (ru_maxrss)"] = peak_mb()

    import importlib.metadata as md

    out = []
    out.append(
        f"bittensor {md.version('bittensor')}, bittensor-core {md.version('bittensor-core')}, "
        f"Python {sys.version.split()[0]}, {sys.platform}; `import bittensor` took {IMPORT_S:.2f}s"
    )
    out.append("\n### Memory (RSS)\n\n| Point | MB |\n|---|---|")
    out += [f"| {k} | {v:.1f} |" for k, v in MEM.items()]
    out.append("\n### v10 mock entry points\n\n| Entry point | Result |\n|---|---|")
    out += [f"| `{k}` | {v} |" for k, v in ENTRY_POINTS]
    out.append(
        "\n### Capabilities via `Client(substrate=FakeSubstrate())`\n\n"
        "| Capability | Status | Notes |\n|---|---|---|"
    )
    out += [f"| {r.capability} | **{r.status}** | {r.notes} |" for r in ROWS]
    print("\n".join(out))

    if p := os.environ.get("LNL_PROBE_JSON"):
        Path(p).write_text(
            json.dumps(
                {
                    "memory_mb": MEM,
                    "import_seconds": IMPORT_S,
                    "entry_points": ENTRY_POINTS,
                    "rows": [r.__dict__ for r in ROWS],
                },
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
