"""`lnl top`: the data layer (tested) and a thin Rich renderer.

`snapshot()` asks the running lnl-state for its chain view and for the processes connected
through connect()/LiteSubstrate, then adds per-process RAM from psutil. `TopView.update()`
turns successive snapshots into blocks per second. `render()` only lays the data out.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from .lite import service


@dataclass
class Proc:
    name: str
    pid: int
    rss_mb: float | None  # None when the process is gone or not readable


@dataclass
class Neuron:
    uid: int
    hotkey: str
    axon: str | None
    validator_permit: bool
    owner: bool


@dataclass
class SubnetView:
    netuid: int
    symbol: str
    started: bool
    neurons: list[Neuron]
    weights: dict[int, list[tuple[int, int]]]  # validator uid -> [(dst uid, u16)]


@dataclass
class Snapshot:
    at: float
    head: int
    block_time: float
    address: str
    subnets: list[SubnetView]
    processes: list[Proc]
    blocks_per_second: float | None = None

    @property
    def total_rss_mb(self) -> float:
        return round(sum(p.rss_mb or 0.0 for p in self.processes), 1)


def short(ss58: str, head: int = 6, tail: int = 4) -> str:
    """'5GrwvaEF5zXb26Fz9rc…KutQY' -> '5Grwva…utQY'."""
    return ss58 if len(ss58) <= head + tail + 1 else f"{ss58[:head]}…{ss58[-tail:]}"


def rss_mb(pid: int) -> float | None:
    try:
        return round(psutil.Process(pid).memory_info().rss / 2**20, 1)
    except psutil.Error:
        return None


def snapshot(state_dir: Path) -> Snapshot | None:
    """One reading of the running Lite chain, or None if it isn't running."""
    run = service.read_state(state_dir)
    if run is None or not service.alive(run):
        return None
    top = service.call(run, "top")
    clients = service.call(run, "clients")
    procs = [Proc("lnl-state", run.pid, rss_mb(run.pid))]
    procs += [Proc(c["name"], c["pid"], rss_mb(c["pid"])) for c in clients if c["pid"] != run.pid]
    subnets = [
        SubnetView(
            netuid=s["netuid"],
            symbol=s["symbol"],
            started=s["started"],
            neurons=[
                Neuron(n["uid"], n["hotkey"], n["axon"], n["validator_permit"], n["owner"])
                for n in s["neurons"]
            ],
            weights={int(u): [(int(d), int(w)) for d, w in row] for u, row in s["weights"].items()},
        )
        for s in top["subnets"]
    ]
    return Snapshot(
        time.monotonic(), int(top["head"]), run.block_time, f"{run.host}:{run.port}", subnets, procs
    )


@dataclass
class TopView:
    """Keeps the previous snapshot so the next one can report blocks per second."""

    previous: Snapshot | None = field(default=None)

    def update(self, snap: Snapshot) -> Snapshot:
        if self.previous is not None and snap.at > self.previous.at:
            snap.blocks_per_second = round(
                (snap.head - self.previous.head) / (snap.at - self.previous.at), 2
            )
        self.previous = snap
        return snap


def weight_pct(row: list[tuple[int, int]]) -> list[tuple[int, float]]:
    """A validator's stored row as percentages of its total, largest first."""
    total = sum(w for _, w in row) or 1
    return sorted(((d, 100 * w / total) for d, w in row), key=lambda x: (-x[1], x[0]))


# --- rendering (thin) ---------------------------------------------------------------------


def render(snap: Snapshot | None):
    from rich.console import Group
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text

    if snap is None:
        return Panel("Lite chain is not running. Start it with: lnl up", title="lnl top")
    bps = "…" if snap.blocks_per_second is None else f"{snap.blocks_per_second:.1f}"
    header = Text(
        f"block {snap.head}   {bps} blocks/s   ({snap.block_time} s blocks)   "
        f"lnl-state at {snap.address}   Ctrl+C to quit"
    )
    parts = [header]
    for sn in snap.subnets:
        if sn.netuid == 0:
            continue  # root: no neurons in Lite
        t = Table(
            title=f"subnet {sn.netuid} {sn.symbol}  "
            f"{'emitting' if sn.started else 'not started (no start_call yet)'}",
            title_justify="left",
            expand=False,
        )
        for col in ("uid", "hotkey", "ip:port", "permit", "latest weights"):
            t.add_column(col)
        for n in sn.neurons:
            row = weight_pct(sn.weights.get(n.uid, []))
            w = ", ".join(f"{d}: {p:.0f}%" for d, p in row[:4]) + (" …" if len(row) > 4 else "")
            t.add_row(
                str(n.uid),
                short(n.hotkey) + (" (owner)" if n.owner else ""),
                n.axon or "-",
                "yes" if n.validator_permit else "-",
                w or "-",
            )
        parts.append(t)
    mem = Table(title="RAM", title_justify="left")
    mem.add_column("process")
    mem.add_column("pid", justify="right")
    mem.add_column("RSS MB", justify="right")
    for p in snap.processes:
        mem.add_row(p.name, str(p.pid), "-" if p.rss_mb is None else f"{p.rss_mb:.1f}")
    mem.add_row("total", "", f"{snap.total_rss_mb:.1f}", style="bold")
    parts.append(mem)
    return Group(*parts)
