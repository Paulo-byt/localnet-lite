"""`lnl top` on screen: every frame fills the alternate screen at any size, before and after
resizes, so nothing is left behind; subnet symbols are shown so they can't be misread."""

from __future__ import annotations

import io
import re

import pytest
from rich.cells import cell_len
from rich.console import Console
from typer.testing import CliRunner

from localnet_lite import top
from localnet_lite.cli import app

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
HOME = "\x1b[H"
ALT_ON, ALT_OFF = "\x1b[?1049h", "\x1b[?1049l"
# Greek and Hebrew written as escapes: in source they look like Latin letters (ruff RUF001)
ALPHA, BETA, TAU, SHIN = "\u03b1", "\u03b2", "\u03a4", "\u05e9"


def snap(head: int = 100, at: float = 0.0) -> top.Snapshot:
    owner = top.Neuron(0, "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY", None, True, True)
    miner = top.Neuron(
        1, "5FHneW46xGXgs5mUiveU4sbTyGBzmstUspZC92UhjJM694ty", "127.0.0.2:8091", False, False
    )
    return top.Snapshot(
        at=at,
        head=head,
        block_time=0.25,
        address="127.0.0.1:53164",
        subnets=[
            top.SubnetView(0, TAU, True, [], {}),
            top.SubnetView(1, ALPHA, True, [owner, miner], {0: [(1, 65535)]}),
            top.SubnetView(2, BETA, False, [owner], {}),
        ],
        processes=[top.Proc("lnl-state", 4242, 27.5), top.Proc("validator", 4343, 62.0)],
    )


def terminal(width: int, height: int, encoding: str = "utf-8") -> Console:
    file = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict", newline="")
    return Console(
        file=file,
        force_terminal=True,
        width=width,
        height=height,
        color_system="standard",
        legacy_windows=False,
    )


def written(console: Console) -> str:
    console.file.flush()
    return console.file.buffer.getvalue().decode(console.file.encoding)


def plain(console: Console, renderable) -> str:
    c = Console(file=io.StringIO(), width=console.width, color_system=None)
    c.print(renderable)
    return c.file.getvalue()


# -- symbols --------------------------------------------------------------------------------


def test_symbol_label_in_parentheses_with_an_ascii_fallback() -> None:
    assert top.symbol_label(ALPHA) == f"({ALPHA})"
    assert top.symbol_label(BETA, "utf-8") == f"({BETA})"
    assert top.symbol_label(ALPHA, "ascii") == "(alpha)"
    assert top.symbol_label(BETA, "cp1252") == "(beta)"
    assert top.symbol_label(ALPHA, "no-such-codec") == "(alpha)"
    assert top.symbol_label(SHIN, "ascii") == "(shin)"


def test_titles_read_as_written_and_are_not_italic() -> None:
    c = terminal(100, 40)
    frame = top.render(snap(), encoding=c.encoding)
    text = plain(c, frame)
    assert f"subnet 1 ({ALPHA})  emitting" in text
    assert f"subnet 2 ({BETA})  not started" in text
    segs = [s for s in c.render(frame) if ALPHA in s.text or BETA in s.text or "RAM" in s.text]
    assert len(segs) >= 3
    for s in segs:
        assert s.style is None or not s.style.italic, (s.text, s.style)


def test_legacy_codepage_terminal_gets_names_not_question_marks() -> None:
    # cp1252: a Windows console without UTF-8 has no Greek letters (Rich draws ASCII borders)
    c = terminal(100, 40, encoding="cp1252")
    c.print(top.render(snap(), encoding=c.encoding, live=False))
    out = written(c)  # the file is strict cp1252: a Greek letter here would have raised
    assert "subnet 1 (alpha)" in out and "subnet 2 (beta)" in out


# -- frames ---------------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def drive(console: Console, sizes: list[tuple[int, int]], *, interval: float = 1.0):
    """run_live for 6 s on a fake clock; the window takes each size in turn, 1 s apart,
    changing half-way between two chain reads (a resize alone must redraw)."""
    clock, heads = Clock(), iter(range(100, 10_000, 4))
    schedule = {round(1.5 + i, 1): s for i, s in enumerate(sizes[1:])}
    console.size = sizes[0]

    def sleep(dt: float) -> None:
        clock.t = round(clock.t + dt, 1)
        if clock.t in schedule:
            console.size = schedule[clock.t]

    last = top.run_live(
        console,
        lambda: snap(next(heads), clock()),
        interval=interval,
        duration=6.0,
        poll=0.1,
        clock=clock,
        sleep=sleep,
    )
    return last, written(console)


def frames(out: str) -> list[list[str]]:
    assert out.count(ALT_ON) == 1 and out.count(ALT_OFF) == 1
    inside = out[out.index(ALT_ON) + len(ALT_ON) : out.index(ALT_OFF)]
    return [ANSI.sub("", f).split("\n") for f in inside.split(HOME) if ANSI.sub("", f).strip()]


def check_frame(lines: list[str], width: int, height: int) -> None:
    # The whole screen, every row padded to the full width: nothing from an earlier,
    # differently sized frame can survive, and no row wraps onto the next.
    assert len(lines) == height, (len(lines), height)
    assert all(cell_len(line) == width for line in lines), {cell_len(x) for x in lines}
    assert sum(line.lstrip().startswith("block ") for line in lines) == 1  # one header
    assert lines[0].startswith("block ")


@pytest.mark.parametrize("size", [(40, 30), (80, 24), (200, 50)], ids=["narrow", "normal", "wide"])
def test_every_frame_fills_the_screen_at_any_size(size) -> None:
    _, out = drive(terminal(*size), [size])
    fs = frames(out)
    assert len(fs) >= 6  # first frame + one per chain read
    for lines in fs:
        check_frame(lines, *size)
    assert f"subnet 1 ({ALPHA})" in "\n".join(fs[-1])


def test_resizes_in_both_directions_redraw_cleanly() -> None:
    sizes = [(120, 40), (50, 20), (160, 45), (70, 30), (120, 40)]
    _, out = drive(terminal(*sizes[0]), sizes, interval=10.0)  # no chain read after the first
    fs = frames(out)
    seen = []
    for lines in fs:
        width, height = cell_len(lines[0]), len(lines)
        check_frame(lines, width, height)
        if not seen or seen[-1] != (width, height):
            seen.append((width, height))
    assert seen == sizes  # each resize redrew at once, at the new size, in order


def test_leaves_the_alternate_screen_on_ctrl_c_and_returns_the_last_state() -> None:
    c, calls = terminal(80, 24), iter([snap(100), snap(104), KeyboardInterrupt])

    def read():
        got = next(calls)
        if got is KeyboardInterrupt:
            raise KeyboardInterrupt
        return got

    last = top.run_live(c, read, interval=0.1, poll=0.1, sleep=lambda _: None)
    assert last.head == 104
    out = written(c)
    assert out.count(ALT_ON) == 1 and out.rindex(ALT_OFF) > out.rindex(HOME)


def test_cli_prints_the_last_frame_then_stopped_after_ctrl_c(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(top, "snapshot", lambda d: snap(120))

    def interrupted(*a, **kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(top, "run_live", interrupted)
    r = CliRunner().invoke(app, ["top"], env={"COLUMNS": "100"})
    assert r.exit_code == 0, r.output
    assert "Traceback" not in r.output
    assert "block 120" in r.output and f"subnet 1 ({ALPHA})" in r.output
    assert "Ctrl+C to quit" not in r.output  # the frame after exit is a record, not a prompt
    assert r.output.rstrip().endswith("lnl top stopped.")
