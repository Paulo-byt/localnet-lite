"""`lnl warp` (Phase 8C, Part B): every block runs, quickly; immunity ends after 5000 blocks;
bonds converge over many epochs; a warp leaves exactly the state the same blocks made one by
one leave; connected clients keep being answered; Real mode is refused."""

from __future__ import annotations

import dataclasses
import itertools
import threading
import time

import pytest
from typer.testing import CliRunner

from localnet_lite import warp
from localnet_lite.cli import app
from localnet_lite.lite import service
from localnet_lite.lite.defaults import load_defaults
from localnet_lite.lite.state import DEV_COLDKEYS, Chain

ALICE = DEV_COLDKEYS["alice"]
RAO = 10**9


def chain_with_subnet(max_uids: int = 256, clock=None) -> tuple[Chain, int]:
    c = Chain(load_defaults(), clock=clock or (lambda: 1_700_000_000.0))
    c.op_submit("SubtensorModule", "register_network", {"hotkey": "owner"}, ALICE)
    net = max(c.subnets)
    c.subnets[net].params.update({"MaxAllowedUids": max_uids, "WeightsSetRateLimit": 0})
    c.op_submit("SubtensorModule", "start_call", {"netuid": net}, ALICE)
    return c, net


def register(c: Chain, net: int, hotkey: str, coldkey: str = ALICE) -> dict:
    return c.op_submit(
        "SubtensorModule", "burned_register", {"netuid": net, "hotkey": hotkey}, coldkey
    )


def local(c: Chain):
    return lambda op, **kw: getattr(c, f"op_{op}")(**kw)


def test_immunity_ends_after_5000_blocks_then_a_registration_deregisters() -> None:
    """ImmunityPeriod is 5000 on the localnet. A full subnet refuses a registration while
    everyone is immune; once immunity ends (and only then), a registration replaces the
    lowest-emission non-owner neuron, and the warp summary lists both events."""
    c, net = chain_with_subnet(max_uids=3)
    sn = c.subnets[net]
    assert int(sn.params["ImmunityPeriod"]) == 5000
    assert register(c, net, "m1")["success"] and register(c, net, "m2")["success"]
    registered = {n.hotkey: n.registered_at for n in sn.neurons}
    mark = c.op_warp_mark()
    c.op_warp(4990)
    full = register(c, net, "late")  # everyone still immune
    assert full["error_name"] == "NoNeuronIdAvailable"
    c.op_warp(20)
    s = c.op_warp_summary(mark)
    (sub,) = [x for x in s["subnets"] if x["netuid"] == net]
    ended = {e["hotkey"]: e["block"] for e in sub["immunity_ended"]}
    assert ended == {h: b + 5000 for h, b in registered.items() if h != "owner"}
    assert sub["epochs"] > 0 and sub["alpha_emitted_rao"] > 0
    assert register(c, net, "late")["success"]
    s = c.op_warp_summary(mark)
    (gone,) = s["deregistered"]
    assert (
        gone["netuid"] == net and gone["hotkey"] in {"m1", "m2"} and gone["replaced_by"] == "late"
    )
    text = warp.render(s | {"warped": s["blocks"]})
    assert "1 deregistered" in text and "immunity ended for 2" in text


def test_bonds_converge_over_many_epochs() -> None:
    """One validator weighting two miners 3:1, held for 200 epochs: Yuma3's bond EMA (rate
    1 - 0.9 = 0.1 per epoch) closes the gap to 3:1 by a factor 0.9 each epoch, so the
    successive changes shrink to nothing. Bonds are stored as u16 each epoch, which truncates,
    and the EMA carries 0.9 of each truncation forward, so they settle up to 1 / 0.1 = 10
    units below the exact 3/4 and 1/4 of 65535, as on the chain."""
    c, net = chain_with_subnet()
    sn = c.subnets[net]
    register(c, net, "m1")
    register(c, net, "m2")
    r = c.op_submit(
        "SubtensorModule",
        "set_mechanism_weights",
        {"netuid": net, "mecid": 0, "dests": [1, 2], "weights": [65535, 21845], "version_key": 0},
        "owner",
    )
    assert r["success"]
    tempo = int(sn.params["Tempo"])
    history = []
    for _ in range(200):
        c.op_warp(tempo)
        history.append(dict(sn.bonds.get(0, [])))
        c.subnets[net].neurons[0].last_update = c.head  # keep the validator active
    steps = [abs(b.get(1, 0) - a.get(1, 0)) for a, b in itertools.pairwise(history)]
    assert steps[0] > steps[20] > steps[60] and max(steps[150:]) == 0
    final = history[-1]
    assert 0 <= 65535 * 3 // 4 - final[1] <= 10 and 0 <= 65535 // 4 - final[2] <= 10


def snapshot(c: Chain) -> dict:
    """Everything a warp could change, except wall-clock timestamps."""
    return {
        "head": c.head,
        "free": dict(c.free),
        "globals": dict(c.globals),
        "dropped": c.dropped_commits,
        "subnets": {
            k: {
                f.name: getattr(sn, f.name)
                for f in dataclasses.fields(sn)
                if f.name not in ("epoch_log",)
            }
            for k, sn in c.subnets.items()
        },
    }


def test_a_warp_matches_the_same_blocks_made_one_by_one() -> None:
    a, net = chain_with_subnet()
    b, _ = chain_with_subnet()
    for c in (a, b):
        register(c, net, "m1")
        c.op_submit(
            "SubtensorModule",
            "set_mechanism_weights",
            {"netuid": net, "mecid": 0, "dests": [1], "weights": [65535], "version_key": 0},
            "owner",
        )
    warp.run(local(a), 3000)  # chunked, as the CLI does
    for _ in range(3000):
        b.produce_block()
    assert snapshot(a) == snapshot(b)
    assert a.subnets[net].epoch_index > 100


def test_progress_and_chunks() -> None:
    c, _ = chain_with_subnet()
    seen = []
    s = warp.run(local(c), 777, progress=lambda done, total: seen.append((done, total)))
    assert seen[-1] == (777, 777) and len(seen) > 1 and s["warped"] == 777 and s["blocks"] == 777
    with pytest.raises(ValueError, match="positive number"):
        warp.run(local(c), 0)


def test_connected_clients_keep_working_during_a_warp(tmp_path) -> None:
    """A real lnl-state: while a warp runs (sized to take about 3 s on this machine),
    another client is answered within a second each time, and its transactions land at
    blocks inside the warp. (Sized for 1.5 s, a macOS runner once finished it with only 2
    probes made, run 48485640901: the size is a timing estimate, so it has room to spare.)"""
    run, _ = service.up(tmp_path, block_time=0.5)
    try:

        def call(op, **kw):
            return service.call(run, op, timeout=60, **kw)

        t0 = time.perf_counter()
        warp.run(call, 2000)
        per_block = (time.perf_counter() - t0) / 2000
        blocks = max(40000, int(3.0 / per_block))
        result: dict = {}
        t = threading.Thread(target=lambda: result.update(s=warp.run(call, blocks)))
        t.start()
        worst, landed = 0.0, []
        while t.is_alive():
            t0 = time.perf_counter()
            hotkey = f"probe-{len(landed)}"
            r = call("submit", module="SubtensorModule", function="burned_register",
                     params={"netuid": 1, "hotkey": hotkey}, signer=ALICE)  # fmt: skip
            assert r["success"], r
            landed.append(r["block"])
            worst = max(worst, time.perf_counter() - t0)
            time.sleep(0.02)
        t.join()
        s = result["s"]
        assert s["warped"] == blocks and len(landed) >= 3, (blocks, landed)
        assert worst < 1.0, worst
        inside = [b for b in landed if s["from"] < b < s["to"]]
        assert len(inside) >= 2, (s["from"], s["to"], landed)
    finally:
        service.down(tmp_path)


def test_cli_refuses_real_mode() -> None:
    r = CliRunner().invoke(app, ["warp", "100", "--real"])
    assert r.exit_code == 2 and "works on Lite only" in r.output


def test_cli_warps_and_summarises(monkeypatch) -> None:
    c, _ = chain_with_subnet()

    class Run:
        pass

    monkeypatch.setattr(service, "read_state", lambda d: Run())
    monkeypatch.setattr(service, "alive", lambda r: True)
    monkeypatch.setattr(
        service, "call", lambda r, op, timeout=5, **kw: getattr(c, f"op_{op}")(**kw)
    )
    r = CliRunner().invoke(app, ["warp", "500"], env={"COLUMNS": "200"})
    assert r.exit_code == 0, r.output
    assert "Warped 500 blocks" in r.output and "epochs run" in r.output


def test_cli_without_a_chain(monkeypatch) -> None:
    monkeypatch.setattr(service, "read_state", lambda d: None)
    r = CliRunner().invoke(app, ["warp", "10"])
    assert r.exit_code == 1 and "not running" in r.output
