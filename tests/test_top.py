"""`lnl top`: the data layer against a real lnl-state (no SDK; every OS), plus a smoke test
of the thin renderer and the CLI."""

from __future__ import annotations

import io
import os
import socket
import time

import pytest
from rich.console import Console
from typer.testing import CliRunner

from localnet_lite import top
from localnet_lite.cli import app
from localnet_lite.lite import service, wire
from localnet_lite.lite.state import DEV_COLDKEYS

C, B = DEV_COLDKEYS["charlie"], DEV_COLDKEYS["bob"]
HOT_C, HOT_B = (
    "5HotCharlieXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
    "5HotBobXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
)


@pytest.fixture
def chain(tmp_path):
    run, _ = service.up(tmp_path, block_time=0.02)
    yield run, tmp_path
    service.down(tmp_path)


def submit(run, module, fn, signer, **params) -> dict:
    return service.call(run, "submit", module=module, function=fn, params=params, signer=signer)


def populate(run) -> int:
    """A subnet with the owner (uid 0) and a served miner (uid 1); owner weights the miner."""
    r = submit(run, "SubtensorModule", "register_network", C, hotkey=HOT_C)
    netuid = next(e["attributes"][0] for e in r["events"] if e["event_id"] == "NetworkAdded")
    assert submit(run, "SubtensorModule", "burned_register", B, netuid=netuid, hotkey=HOT_B)[
        "success"
    ]
    assert submit(
        run,
        "SubtensorModule",
        "serve_axon",
        HOT_B,
        netuid=netuid,
        version=1,
        ip=0x7F000002,
        port=8091,
        ip_type=4,
        protocol=4,
    )["success"]
    service.call(run, "advance", n=100)  # the weights rate limit counts from registration
    assert submit(
        run,
        "SubtensorModule",
        "set_mechanism_weights",
        HOT_C,
        netuid=netuid,
        mecid=0,
        dests=[1],
        weights=[1],
        version_key=0,
    )["success"]
    return netuid


class FakeClient:
    """A process connected through LiteSubstrate says hello; we do the same by hand."""

    def __init__(self, run, name: str) -> None:
        self.s = socket.create_connection((run.host, run.port), timeout=5)
        self.f = self.s.makefile("rwb")
        self.f.write(
            wire.encode({"id": 1, "op": "hello", "args": {"pid": os.getpid(), "name": name}})
        )
        self.f.flush()
        assert wire.decode(self.f.readline())["ok"]

    def close(self) -> None:
        self.f.close()
        self.s.close()


def test_short_hotkey() -> None:
    assert top.short("5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY") == "5Grwva…utQY"
    assert top.short("abc") == "abc"


def test_weight_pct_sorted_largest_first() -> None:
    assert top.weight_pct([(1, 65535), (2, 21845)]) == [(1, 75.0), (2, 25.0)]
    assert top.weight_pct([]) == []


def test_not_running(tmp_path) -> None:
    assert top.snapshot(tmp_path) is None


def test_snapshot_subnets_neurons_weights(chain) -> None:
    run, home = chain
    netuid = populate(run)
    snap = top.snapshot(home)
    assert snap.head > 0 and snap.block_time == 0.02 and snap.address.endswith(str(run.port))
    sn = next(s for s in snap.subnets if s.netuid == netuid)
    assert [n.uid for n in sn.neurons] == [0, 1]
    owner, miner = sn.neurons
    assert owner.owner and owner.validator_permit and owner.hotkey == HOT_C
    assert miner.axon == "127.0.0.2:8091" and not miner.validator_permit
    assert sn.weights == {0: [(1, 65535)]}  # the owner's latest row, max-upscaled


def test_blocks_per_second_from_two_snapshots(chain) -> None:
    _, home = chain
    view = top.TopView()
    first = view.update(top.snapshot(home))
    assert first.blocks_per_second is None
    time.sleep(0.5)
    second = view.update(top.snapshot(home))
    assert second.head > first.head
    assert 5 < second.blocks_per_second < 100  # 0.02 s blocks: about 50 per second


def test_ram_per_connected_process_and_total(chain) -> None:
    run, home = chain
    snap = top.snapshot(home)
    assert [p.name for p in snap.processes] == ["lnl-state"]
    client = FakeClient(run, "miner")
    try:
        snap = top.snapshot(home)
        names = {p.name: p for p in snap.processes}
        assert set(names) == {"lnl-state", "miner"}
        assert names["miner"].pid == os.getpid() and names["miner"].rss_mb > 0
        assert snap.total_rss_mb == round(sum(p.rss_mb for p in snap.processes), 1)
    finally:
        client.close()
    time.sleep(0.2)
    assert [p.name for p in top.snapshot(home).processes] == ["lnl-state"]  # gone on disconnect


def test_render_is_thin_and_shows_everything(chain) -> None:
    run, home = chain
    netuid = populate(run)
    view = top.TopView()
    view.update(top.snapshot(home))
    time.sleep(0.2)
    console = Console(file=io.StringIO(), width=140, color_system=None)
    console.print(top.render(view.update(top.snapshot(home))))
    out = console.file.getvalue()
    for text in (
        f"subnet {netuid}",
        "127.0.0.2:8091",
        "(owner)",
        "1: 100%",
        "blocks/s",
        "lnl-state",
        "total",
    ):
        assert text in out, text


def test_cli_once_and_not_running(chain, monkeypatch, tmp_path) -> None:
    _, home = chain
    runner = CliRunner()
    monkeypatch.setenv("LNL_HOME", str(home))
    r = runner.invoke(app, ["top", "--once", "--interval", "0.2"], env={"COLUMNS": "140"})
    assert r.exit_code == 0, r.output
    assert "blocks/s" in r.output and "lnl-state" in r.output
    monkeypatch.setenv("LNL_HOME", str(tmp_path / "none"))
    r = runner.invoke(app, ["top", "--once"])
    assert r.exit_code == 1 and "not running" in r.output


def test_cli_duration_stops_on_its_own(chain, monkeypatch) -> None:
    import time

    _, home = chain
    monkeypatch.setenv("LNL_HOME", str(home))
    t0 = time.monotonic()
    r = CliRunner().invoke(
        app, ["top", "--duration", "0.6", "--interval", "0.2"], env={"COLUMNS": "140"}
    )
    assert r.exit_code == 0, r.output
    assert "blocks/s" in r.output
    assert time.monotonic() - t0 < 30
