"""Command-line entry point: `lnl`."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from localnet_lite import __version__

app = typer.Typer(
    name="lnl",
    help="Localnet Lite: test Bittensor subnets on a laptop.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"lnl {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            help="Show the version and exit.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """Localnet Lite: test Bittensor subnets on a laptop."""


@app.command()
def doctor() -> None:
    """Check this machine and recommend Lite or Real mode."""
    from localnet_lite.doctor import GIB, run_checks

    report = run_checks()
    console = Console()

    table = Table(title="lnl doctor", show_header=True, header_style="bold")
    table.add_column("Check")
    table.add_column("Result")

    table.add_row("OS", f"{report.os_name} {report.os_release}")
    table.add_row("Python", report.python_version)
    table.add_row("RAM total", f"{report.total_ram_bytes / GIB:.1f} GB")
    table.add_row("RAM available", f"{report.available_ram_bytes / GIB:.1f} GB")
    for port, free in report.ports_free.items():
        table.add_row(f"Port {port}", "[green]free[/]" if free else "[yellow]in use[/]")
    table.add_row(
        "Docker",
        f"found: {report.docker_path}" if report.docker_path else "not found (not needed)",
    )
    console.print(table)

    if report.busy_ports:
        ports = ", ".join(str(p) for p in report.busy_ports)
        console.print(
            f"[yellow]Note:[/] port(s) {ports} are in use. Another chain node may be running."
        )

    console.print(f"[bold]Recommendation: {report.mode.value} mode.[/] {report.reason}")

    if report.top_apps:
        console.print("Top apps by memory:")
        for app_mem in report.top_apps:
            procs = f"{app_mem.processes} process{'es' if app_mem.processes != 1 else ''}"
            console.print(f"  {app_mem.name:<24} {procs:>14}  {app_mem.bytes / GIB:5.1f} GB")
        verdict = (
            "enough for Lite mode"
            if report.lite_fits_after_closing
            else "still not enough for Lite mode"
        )
        console.print(f"Closing these would free ~{report.freeable_bytes / GIB:.1f} GB, {verdict}.")
