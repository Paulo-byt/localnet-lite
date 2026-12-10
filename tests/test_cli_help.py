"""`lnl --help` and every command's help read cleanly: no `<bool>` beside flags (Phase 8D 0.7)."""

from __future__ import annotations

import re

import typer
from typer.testing import CliRunner

from localnet_lite.cli import app

ANSI = re.compile(r"\x1b\[[0-9;]*m")
ENV = {"COLUMNS": "200", "NO_COLOR": "1", "TERM": "dumb"}


def plain(text: str) -> str:
    """The help as a reader sees it: colour codes (CI consoles get them) removed."""
    return ANSI.sub("", text)


def commands(group, prefix: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    out = [prefix]
    for name, cmd in group.commands.items():
        if hasattr(cmd, "commands"):  # a group (Typer vendors its own click)
            out += commands(cmd, (*prefix, name))
        else:
            out.append((*prefix, name))
    return out


def test_no_bool_metavar_in_any_help() -> None:
    root = typer.main.get_command(app)
    runner = CliRunner()
    seen = commands(root)
    assert ("why",) in seen and ("fork", "load") in seen and len(seen) > 12
    for path in seen:
        r = runner.invoke(app, [*path, "--help"], env=ENV)
        assert r.exit_code == 0, (path, r.output)
        assert "<bool>" not in plain(r.output), path
    why = plain(runner.invoke(app, ["why", "--help"], env=ENV).output)
    assert "<int>" in why and "--detail" in why  # value options keep their type


def test_help_shows_the_simple_path_first() -> None:
    """`lnl --help` in two groups: "Start here" (doctor, up, down, status, top) and "Go
    further" (the rest), each in that order; no command removed or renamed."""
    out = plain(CliRunner().invoke(app, ["--help"], env=ENV).output).replace("│", "|")
    start, further = out.index("Start here"), out.index("Go further")
    assert start < further
    names = re.findall(r"^\| (\w+)\s", out, re.M)
    assert names == ["doctor", "up", "down", "status", "top",
                     "fork", "warp", "why", "parity", "scenario", "new"]  # fmt: skip
    for name in ("doctor", "up", "down", "status", "top"):
        assert start < out.index(f"| {name} ") < further, name
    assert "lnl up --real" in out  # Real mode has no command of its own
    root = typer.main.get_command(app)
    assert set(root.commands) == set(names)  # nothing removed or renamed
