"""`lnl --help` and every command's help read cleanly: no `<bool>` beside flags (Phase 8D 0.7)."""

from __future__ import annotations

import typer
from typer.testing import CliRunner

from localnet_lite.cli import app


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
        r = runner.invoke(app, [*path, "--help"], env={"COLUMNS": "200"})
        assert r.exit_code == 0, (path, r.output)
        assert "<bool>" not in r.output, path
    why = runner.invoke(app, ["why", "--help"], env={"COLUMNS": "200"}).output
    assert "<int>" in why and "--detail" in why  # value options keep their type
