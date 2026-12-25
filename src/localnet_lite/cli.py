"""Command-line entry point: `lnl`."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from typer.core import TyperGroup

from localnet_lite import __version__


def _flag_type(self, ctx):
    """Typer's Rich help shows `<bool>` beside every flag; a flag takes no value, so show
    no type for it (value options keep theirs, e.g. `--netuid <int>`)."""
    return None if self.is_flag else _value_type(self, ctx)


try:  # typer.core is Typer's own module; if it changes shape, the help just keeps <bool>
    from typer.core import TyperOption

    _value_type = TyperOption.display_type_rich
    TyperOption.display_type_rich = _flag_type
except (ImportError, AttributeError):  # pragma: no cover
    pass


class _Lnl(typer.Typer):
    """`lnl` as installed: an unexpected failure prints one plain line and the path of the
    log holding the traceback (errors.report), never a raw traceback."""

    def __call__(self, *args, **kwargs):
        try:
            return super().__call__(*args, **kwargs)
        except Exception as e:
            from localnet_lite.errors import report

            report(e)
            raise SystemExit(1) from None


# `lnl --help` in two groups, so a newcomer sees the simple path first (README, QUICKSTART)
START = "Start here"
FURTHER = "Go further"
ORDER = ["doctor", "up", "down", "status", "top"]  # start here
ORDER += ["fork", "warp", "why", "parity", "scenario", "new"]  # go further


class _Ordered(TyperGroup):
    """The help lists commands in ORDER (the start-here path first), not by definition."""

    def list_commands(self, ctx: object) -> list[str]:
        names = list(self.commands)
        return [n for n in ORDER if n in names] + [n for n in names if n not in ORDER]


app = _Lnl(
    name="lnl",
    help="Localnet Lite: test Bittensor subnets on a laptop.",
    epilog="Real mode, the official localnet in a GitHub Codespace: lnl up --real, then "
    "lnl down --real when you're done.",
    cls=_Ordered,
    no_args_is_help=True,
    add_completion=False,
)


def _columns() -> int:
    """The terminal's width (COLUMNS when set, as in tests and CI), for text printed as is."""
    import shutil

    return shutil.get_terminal_size(fallback=(100, 24)).columns


def _say(console: Console, text: str, style: str | None = None) -> None:
    """Print plain text laid out to the terminal (textfit.fit): wrapped at spaces, never at
    an NB space, continuations indented. Rich's own wrapping is off, so nothing re-breaks it."""
    from localnet_lite.textfit import fit

    console.print(fit(text, _columns()), style=style, markup=False, highlight=False, soft_wrap=True)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"lnl {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    ctx: typer.Context,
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
    # Windows needs Python 3.13 (D23). `lnl doctor` reports it with the rest of its checks.
    if ctx.invoked_subcommand != "doctor":
        from localnet_lite import pyversion

        problem = pyversion.check()
        if problem:
            Console(stderr=True).print(f"[red]Can't run here:[/] {problem}")
            raise typer.Exit(1)


@app.command(rich_help_panel=START)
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

    for warning in report.warnings:
        console.print(f"[yellow]Warning:[/] {warning}")

    console.print(f"[bold]Recommendation: {report.fit.headline}[/] {report.reason}")

    if report.top_apps:
        console.print("Top apps by memory:")
        for app_mem in report.top_apps:
            procs = f"{app_mem.processes} process{'es' if app_mem.processes != 1 else ''}"
            console.print(f"  {app_mem.name:<24} {procs:>14}  {app_mem.bytes / GIB:5.1f} GB")
        console.print(
            f"Closing these would free ~{report.freeable_bytes / GIB:.1f} GB, "
            f"{report.after_closing}."
        )

    for error in report.errors:
        console.print(f"[red]Error:[/] {error}")
    if report.errors:
        raise typer.Exit(1)


def _state_dir():
    from localnet_lite._connect import state_dir

    return state_dir()


def _up_real(port: int) -> None:
    from localnet_lite import real

    console = Console()
    try:
        run = real.up(_state_dir(), port=port, say=lambda m: console.print(m))
    except real.RealModeError as e:
        console.print(f"[red]Real mode failed:[/] {e}")
        raise typer.Exit(1) from None
    rss = real.forwarder_rss_mb(run.forward_pid)
    console.print(
        f"[green]Real localnet up[/] at {run.endpoint} (codespace {run.codespace}, "
        f"{run.machine}; {'created' if run.created else 'resumed'}; RPC answered after "
        f"{run.seconds_to_rpc:.0f} s). Laptop side: one port forwarder (`gh`), "
        f"{rss if rss is not None else '?'} MB."
    )
    console.print(
        "Note: the Real chain starts from block 0 every time the codespace starts, so subnets "
        "and registrations from earlier sessions are gone (the official image; by design).\n"
        "Use it with: [bold]LNL_MODE=real[/] and localnet_lite.connect(). The codespace stops "
        f"itself after {real.IDLE_TIMEOUT} idle. Stop it now with: lnl down --real"
    )


@app.command(rich_help_panel=START)
def up(
    block_time: Annotated[
        float | None,
        typer.Option(help="Seconds per block (default: the captured localnet's 0.25 s)."),
    ] = None,
    real_mode: Annotated[
        bool,
        typer.Option(
            "--real",
            help="Real mode instead: create or resume one GitHub Codespace running the "
            "official localnet and forward it here (needs gh with the codespace scope).",
        ),
    ] = False,
    port: Annotated[
        int, typer.Option(help="With --real: local port for the node's RPC (and port+1).")
    ] = 9944,
) -> None:
    """Start the Lite chain (lnl-state) in the background, or Real mode with --real."""
    if real_mode:
        _up_real(port)
        return
    from localnet_lite.lite import service
    from localnet_lite.lite.state import DEV_COLDKEYS

    d = _state_dir()
    run, seconds = service.up(d, block_time)
    console = Console()
    if seconds == 0.0:
        console.print(f"Lite chain already running at {run.host}:{run.port} (pid {run.pid}).")
    else:
        console.print(
            f"[green]Lite chain up[/] at {run.host}:{run.port} in {seconds:.2f} s "
            f"(pid {run.pid}, network label {run.network}, {run.block_time} s blocks)."
        )
    console.print(f"Dev accounts funded: {', '.join('//' + n.capitalize() for n in DEV_COLDKEYS)}")
    console.print(
        f"Use it with: [bold]{service.env_hint(run)}[/] and localnet_lite.connect(). "
        "Stop it with: lnl down"
    )


@app.command(rich_help_panel=START)
def down(
    real_mode: Annotated[
        bool,
        typer.Option("--real", help="Stop Real mode: the port forwarder and the codespace."),
    ] = False,
    delete: Annotated[
        bool, typer.Option("--delete", help="With --real: delete the codespace, not just stop it.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Don't ask before --delete.")] = False,
) -> None:
    """Stop the Lite chain (or, with --real, Real mode); nothing is left running."""
    console = Console()
    if delete and not real_mode:
        console.print("--delete only applies to --real.")
        raise typer.Exit(2)
    if real_mode:
        from localnet_lite import real

        if delete and not yes:
            typer.confirm("Delete the Real-mode codespace (its disk is lost)?", abort=True)
        try:
            console.print(real.down(_state_dir(), delete_codespace=delete) + ".")
        except real.RealModeError as e:
            console.print(f"[red]Real mode:[/] {e}")
            raise typer.Exit(1) from None
        return
    from localnet_lite.lite import service

    stopped = service.down(_state_dir())
    console.print("Lite chain stopped." if stopped else "Lite chain was not running.")


new_app = typer.Typer(help="Create a new project from a template.", no_args_is_help=True)
app.add_typer(new_app, name="new", rich_help_panel=FURTHER)


@new_app.command("subnet")
def new_subnet(
    name: Annotated[str, typer.Argument(help="Project folder and subnet name, e.g. my-subnet.")],
    directory: Annotated[
        str, typer.Option("--dir", help="Where to create it (default: the current folder).")
    ] = ".",
) -> None:
    """Scaffold a ready-to-run subnet: miner, validator, protocol, scenario and tests.

    A copy of the reference subnet. It works offline, on Lite, with no edits."""
    from pathlib import Path

    from localnet_lite.scaffold import ScaffoldError
    from localnet_lite.scaffold import new_subnet as scaffold

    try:
        root = scaffold(name, Path(directory))
    except ScaffoldError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    pkg = next(p.name for p in root.iterdir() if p.is_dir() and p.name != "tests")
    Console().print(f"[green]Created[/] {root}")
    typer.echo(
        f"Next, in {root}:\n"
        "  lnl up\n"
        f"  python -m {pkg}.owner        (with LNL_MODE=lite)\n"
        f"  python -m {pkg}.miner --port 8091\n"
        f"  python -m {pkg}.validator --rounds 3\n"
        "  python -m pytest\n"
        "  lnl scenario run scenario.yaml\n"
        "See README.md."
    )


scenario_app = typer.Typer(help="Scenario files (scenarios/*.yaml).", no_args_is_help=True)
app.add_typer(scenario_app, name="scenario", rich_help_panel=FURTHER)


def _load_scenario(path: str):
    from localnet_lite.scenario import ScenarioError, load

    try:
        return load(path)
    except ScenarioError as e:
        typer.echo(str(e))  # plain: a long file path must not be wrapped mid-message
        raise typer.Exit(2) from None


def _require_sdk() -> None:
    import importlib.util

    if importlib.util.find_spec("bittensor") is None:
        Console().print(
            "[red]This needs the bittensor SDK:[/] uv sync --extra sdk "
            "(on Windows, see the README's install section)."
        )
        raise typer.Exit(2)


@scenario_app.command("check")
def scenario_check(file: Annotated[str, typer.Argument(help="A scenario YAML file.")]) -> None:
    """Validate a scenario file (no chain needed)."""
    sc = _load_scenario(file)
    Console().print(f"{file}: valid ({sc.name}: {len(sc.roles)} roles, {len(sc.steps)} steps)")


@scenario_app.command("run")
def scenario_run(
    file: Annotated[str, typer.Argument(help="A scenario YAML file.")],
    block_time: Annotated[
        float | None,
        typer.Option(help="Seconds per block for the private chain (default: 0.25 s)."),
    ] = None,
    attach: Annotated[
        bool, typer.Option(help="Use the chain `lnl up` started instead of a private one.")
    ] = False,
) -> None:
    """Run a scenario on Lite: a private chain started for the run and stopped after it."""
    sc = _load_scenario(file)
    _require_sdk()
    from localnet_lite import parity

    console = Console()
    try:
        result = parity.run_lite(sc, block_time=block_time, attach=attach)
    except RuntimeError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1) from None
    for s in result["steps"]:
        ok = s["success"] and s["expected_error"] is None
        hit = not s["success"] and s["error"] == s["expected_error"]
        got = "ok" if s["success"] else f"failed: {s['error']}"
        if ok:
            shown = "[green]ok[/]"
        elif hit:
            shown = f"[green]{got} (expected)[/]"
        else:
            want = f"expected {s['expected_error'] or 'ok'}"
            shown = f"[red]{got} - UNEXPECTED, {want}[/]"
        who = f" as {s['role']}" if s["role"] else ""
        console.print(f"  {s['index']:>2}. {s['action']}{who}: {shown}")
    if result["fatal"]:
        console.print(f"[red]stopped: {result['fatal']}[/]")
    verdict = "[green]passed[/]" if result["passed"] else "[red]FAILED[/]"
    console.print(
        f"scenario {sc.name} {verdict} on Lite (netuid {result['netuid']}, {result['seconds']} s)"
    )
    if not result["passed"]:
        raise typer.Exit(1)


@scenario_app.command("report")
def scenario_report(
    files: Annotated[list[str], typer.Argument(help="Scenario YAML files.")],
    json_out: Annotated[
        str | None, typer.Option("--json", help="Write the report as JSON to this file.")
    ] = None,
    markdown: Annotated[
        str | None,
        typer.Option(help="Write the Markdown summary to this file (default: print it)."),
    ] = None,
    base: Annotated[
        str | None,
        typer.Option(help="A report to compare with (e.g. the base branch's): incentive diff."),
    ] = None,
    base_label: Annotated[
        str, typer.Option(help="What to call the base in the summary.")
    ] = "the base branch",
    fork: Annotated[
        str | None, typer.Option(help="Start each chain from this fork file (lnl fork).")
    ] = None,
) -> None:
    """Run scenarios in-process and report each neuron's incentive, dividends and emission,
    with lnl why for every neuron that earned no incentive (the GitHub Action's report)."""
    import json
    from pathlib import Path

    for f in files:
        _load_scenario(f)  # every file valid before any runs
    _require_sdk()
    from localnet_lite import report as report_mod

    console = Console()
    base_data = None
    if base is not None:
        try:
            base_data = report_mod.load_report(Path(base))
        except (OSError, ValueError) as e:
            console.print(f"[red]lnl scenario report: the base report: {e}[/]")
            raise typer.Exit(2) from None
    result = report_mod.build([Path(f) for f in files], Path(fork) if fork else None)
    text = report_mod.markdown(result, base_data, base_label)
    if json_out:
        Path(json_out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    if markdown:
        Path(markdown).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    for s in result["scenarios"]:
        verdict = "[green]passed[/]" if s["passed"] else f"[red]FAILED[/]: {s['failed_step']}"
        console.print(f"scenario {s['name']} {verdict}")
    if not result["passed"]:
        raise typer.Exit(1)


@app.command(rich_help_panel=FURTHER)
def parity(
    file: Annotated[str, typer.Argument(help="A scenario YAML file.")],
    real_endpoint: Annotated[
        str | None,
        typer.Option(
            help="The Real-mode node (default: $LNL_REAL_ENDPOINT, else the port "
            "`lnl up --real` forwarded, else ws://127.0.0.1:9944)."
        ),
    ] = None,
    block_time: Annotated[
        float | None, typer.Option(help="Seconds per block on Lite (default: 0.25 s, as Real).")
    ] = None,
    json_out: Annotated[
        str | None, typer.Option("--json", help="Also write the full results to this file.")
    ] = None,
    align: Annotated[
        bool,
        typer.Option(
            help="Run Real first, then land each Lite step at the same block offset from the "
            "subnet's registration (default). --no-align runs Lite first, as fast as it goes."
        ),
    ] = True,
) -> None:
    """Run a scenario on Lite and on Real, then report matches and differences."""
    from pathlib import Path

    sc = _load_scenario(file)
    _require_sdk()
    from localnet_lite import parity as parity_mod
    from localnet_lite import real
    from localnet_lite._connect import real_endpoint as default_endpoint

    console = Console()
    endpoint = real_endpoint or default_endpoint()
    if not real_endpoint:  # the `lnl up --real` forward: restart it if it stopped answering
        from localnet_lite._connect import check_real_link

        check_real_link()
    if not real.rpc_ready(endpoint):
        console.print(
            f"[red]No Real-mode node answers at {endpoint}.[/] Start one with `lnl up --real`, "
            "or pass --real-endpoint (any host running the official localnet image)."
        )
        raise typer.Exit(2)
    if align:  # D21: Real first; Lite then replays each step at Real's block offsets
        console.print(f"running {sc.name} on Real ({endpoint}) ...")
        real_res = parity_mod.run_real(sc, endpoint, managed_link=not real_endpoint)
        console.print(f"running {sc.name} on Lite, at Real's block offsets ...")
        lite_res = parity_mod.run_lite(sc, block_time=block_time, align=real_res)
    else:
        console.print(f"running {sc.name} on Lite ...")
        lite_res = parity_mod.run_lite(sc, block_time=block_time)
        if not real_endpoint:  # the Lite run took a while: check the link again
            check_real_link()
        console.print(f"running {sc.name} on Real ({endpoint}) ...")
        real_res = parity_mod.run_real(sc, endpoint, managed_link=not real_endpoint)
    rep = parity_mod.compare(lite_res, real_res)
    print(parity_mod.render(rep))
    if sc.parity_known_gap and not rep.ok:
        print(f"\nKnown gap (documented in the scenario): {sc.parity_known_gap}")
    if json_out:
        parity_mod.save(rep, lite_res, real_res, Path(json_out))
    if not rep.ok:
        raise typer.Exit(1)


@app.command(rich_help_panel=START)
def top(
    interval: Annotated[float, typer.Option(help="Seconds between refreshes.")] = 1.0,
    once: Annotated[bool, typer.Option(help="Print one frame and exit.")] = False,
    duration: Annotated[
        float | None, typer.Option(help="Stop after this many seconds (default: until Ctrl+C).")
    ] = None,
) -> None:
    """Live view: blocks, subnets and neurons, latest weights, RAM per process. Ctrl+C quits."""
    import time

    from localnet_lite import top as top_mod

    d, view, console = _state_dir(), top_mod.TopView(), Console()
    first = top_mod.snapshot(d)
    if first is None:
        console.print(top_mod.render(None))
        raise typer.Exit(1)
    view.update(first)
    if once:  # two readings so blocks/s is known
        time.sleep(min(interval, 1.0))
        snap = view.update(top_mod.snapshot(d) or first)
        console.print(top_mod.render(snap, encoding=console.encoding, live=False))
        return
    import contextlib

    last = first
    with contextlib.suppress(KeyboardInterrupt):
        # the live view uses the alternate screen (D15); the last frame is printed after it
        last = top_mod.run_live(
            console, lambda: top_mod.snapshot(d), interval=interval, duration=duration
        )
    console.print(top_mod.render(last, encoding=console.encoding, live=False))
    console.print("lnl top stopped.")


@app.command(rich_help_panel=START)
def status() -> None:
    """Show whether the Lite chain is running, and its block, subnets and memory."""
    from localnet_lite.lite import service

    s = service.status(_state_dir())
    console = Console()
    if s is None:
        console.print("Lite chain is not running. Start it with: lnl up")
        raise typer.Exit(1)
    from localnet_lite.textfit import NB

    _say(console, f"running pid {s['pid']} at {s['address']} ({s['network']})", "green")
    _say(
        console,
        f"block {s['head']}  subnets {s['subnets']}  neurons {s['neurons']}  "
        f"uptime {s['uptime_s']}{NB}s  memory{NB}(RSS){NB}{s['rss_mb']}{NB}MB "
        f"(peak{NB}{s['peak_rss_mb']}{NB}MB)",
    )
    if s.get("fork"):
        _say(console, f"{s['fork']} (lnl fork; docs/FORK.md)")
    if s.get("drand"):
        console.print(f"[yellow]{s['drand']}[/]")


@app.command(rich_help_panel=FURTHER)
def why(
    uid: Annotated[int, typer.Argument(help="The neuron's uid.")],
    netuid: Annotated[
        int | None,
        typer.Option(help="The subnet (default: the newest subnet that has run an epoch)."),
    ] = None,
    block: Annotated[
        int | None,
        typer.Option(help="The epoch's block (default: the latest; Lite keeps the last 4)."),
    ] = None,
    mechanism: Annotated[
        int | None,
        typer.Option(
            help="On a subnet with several mechanisms: explain this one in full (default: "
            "the combined view, each mechanism's share)."
        ),
    ] = None,
    detail: Annotated[bool, typer.Option(help="Every step, not just the main reasons.")] = False,
    json_out: Annotated[bool, typer.Option("--json", help="The full result as JSON.")] = False,
    real_mode: Annotated[
        bool,
        typer.Option(
            "--real",
            help="Explain an epoch of the Real-mode chain: its inputs are read off the chain "
            "and replayed through Lite's Yuma.",
        ),
    ] = False,
    real_endpoint: Annotated[
        str | None, typer.Option(help="With --real: the node (default: as lnl parity).")
    ] = None,
) -> None:
    """Explain why a neuron got its incentive, dividends and emission in an epoch."""
    import json

    from localnet_lite import why as why_mod

    console = Console()
    try:
        if real_mode:
            result = _why_real(uid, netuid, block, real_endpoint, mechanism)
        else:
            from localnet_lite.lite import service

            run = service.read_state(_state_dir())
            if run is None or not service.alive(run):
                console.print("Lite chain is not running. Start it with: lnl up (or lnl fork)")
                raise typer.Exit(1)
            result = service.call(
                run, "why", timeout=60, netuid=netuid, uid=uid, block=block, mechanism=mechanism
            )
    except (RuntimeError, ValueError) as e:
        msg = str(e).removeprefix("ValueError: ")
        console.print(f"[red]lnl why:[/] {msg}")
        raise typer.Exit(1) from None
    if json_out:
        print(json.dumps(result, indent=1))
    elif "mechanisms" in result:
        print(why_mod.render_mechanisms(result, width=_columns()))
    else:
        print(why_mod.render(result, detail=detail, width=_columns()))


def _why_real(
    uid: int,
    netuid: int | None,
    block: int | None,
    endpoint: str | None,
    mechanism: int | None = None,
) -> dict:
    """Read the epoch off the Real-mode chain (read-only) and replay it through Lite's Yuma."""
    import asyncio
    import os

    _require_sdk()
    from localnet_lite import capture, real, replay
    from localnet_lite import why as why_mod
    from localnet_lite._connect import real_endpoint as default_endpoint

    url = endpoint or default_endpoint()
    if not endpoint:
        from localnet_lite._connect import check_real_link

        check_real_link()
    if not real.rpc_ready(url):
        raise RuntimeError(f"no Real-mode node answers at {url}; start one with lnl up --real")
    os.environ["LNL_MODE"], os.environ["LNL_REAL_ENDPOINT"] = "real", url

    async def go() -> dict:
        import bittensor as bt

        import localnet_lite

        async with localnet_lite.connect() as c:
            n = netuid
            if n is None:
                added = await c.query_map(bt.storage.SubtensorModule.NetworksAdded, [])
                n = max(int(k) for k, on in added if on and int(k) != 0)
            return await capture.capture_epoch(c, n, block)

    fx = asyncio.run(go())
    inps, weights, _ = replay.explain_all(fx)
    b = fx["epoch_block"]
    source = (
        f"Real mode: the epoch's inputs read off the chain (blocks {b - 1} and {b}) "
        "and replayed through Lite's Yuma"
    )
    if len(inps) > 1 and mechanism is None and weights:
        from localnet_lite.lite.mechanisms import emission_summed

        return why_mod.explain_mechanisms(
            inps, weights, uid, netuid=fx["netuid"], block=b,
            hotkeys=fx["neurons"]["hotkeys"], source=source,
            emission_summed=emission_summed(fx.get("spec_version")),
        )  # fmt: skip
    m = int(mechanism or 0)
    if not 0 <= m < len(inps):
        raise ValueError(f"subnet {fx['netuid']} has no mechanism {m}")
    stored = dict(fx["outputs"]) if len(inps) == 1 else {}
    stored["incentive"] = fx["mechs"][m]["outputs"]["incentive"]
    return why_mod.explain(
        inps[m], uid, netuid=fx["netuid"], block=b, hotkeys=fx["neurons"]["hotkeys"],
        source=source, stored=stored,
    )  # fmt: skip


@app.command(rich_help_panel=FURTHER)
def warp(
    blocks: Annotated[int, typer.Argument(help="How many blocks to fast-forward.")],
    real_mode: Annotated[
        bool, typer.Option("--real", help="Refused: a real node can't be fast-forwarded.")
    ] = False,
) -> None:
    """Fast-forward the Lite chain: every block runs (epochs, emission, immunity), quickly."""
    from localnet_lite import warp as warp_mod

    console = Console()
    if real_mode:
        console.print(f"[red]{warp_mod.REAL_REFUSAL}.[/]")
        raise typer.Exit(2)
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn

    from localnet_lite.lite import service

    run = service.read_state(_state_dir())
    if run is None or not service.alive(run):
        console.print("Lite chain is not running. Start it with: lnl up (or lnl fork)")
        raise typer.Exit(1)

    def call(op: str, **kw):
        return service.call(run, op, timeout=120, **kw)

    try:
        with Progress(
            TextColumn("warping"), BarColumn(), MofNCompleteColumn(), TextColumn("blocks"),
            console=console, transient=True,
        ) as bar:  # fmt: skip
            task = bar.add_task("warp", total=blocks)
            summary = warp_mod.run(call, blocks, lambda done, _: bar.update(task, completed=done))
    except (RuntimeError, ValueError) as e:
        console.print(f"[red]lnl warp:[/] {str(e).removeprefix('ValueError: ')}")
        raise typer.Exit(1) from None
    print(warp_mod.render(summary))


fork_app = typer.Typer(
    help="A mainnet subnet on your laptop: capture it read-only, run it on Lite.",
    invoke_without_command=True,
)
app.add_typer(fork_app, name="fork", rich_help_panel=FURTHER)
CommitReveal = Annotated[
    str,
    typer.Option(
        "--commit-reveal",
        help="mainnet (as captured), on, or off (off works fully offline: reveals need drand).",
    ),
]


def _fork_file():
    return _state_dir() / "fork.json.gz"


def _start_fork(path, commit_reveal: str, block_time: float | None) -> None:
    from localnet_lite.lite import service

    if commit_reveal not in ("mainnet", "on", "off"):
        Console().print("--commit-reveal must be mainnet, on or off.")
        raise typer.Exit(2)
    d = _state_dir()
    run, seconds = service.up(d, block_time, fork=path, fork_commit_reveal=commit_reveal)
    info = service.call(run, "fork_info")
    from localnet_lite.textfit import NB

    console = Console()
    net = info["netuid"]
    _say(
        console,
        f"Forked mainnet subnet {net} ({info['neurons']} neurons, {info['variant']}) at block "
        f"{info['block']:,}, captured {info['captured_at']}.",
        "green",
    )
    _say(
        console,
        f"Lite chain up at {run.host}:{run.port} in {seconds:.1f}{NB}s; it runs offline from "
        f"here. Stop it with: lnl{NB}down",
    )
    exact = info["replay_exact"]
    _say(
        console,
        f"Mainnet's last epoch {'replays exactly' if exact else 'does NOT replay exactly'} on "
        f"Lite's Yuma. Ask about any neuron: lnl{NB}why{NB}<uid>{NB}--netuid{NB}{net}",
        None if exact else "red",
    )
    _say(console, "Approximated (docs/FORK.md):")
    for note in info["approximations"]:
        _say(console, f"  - {note}")
    _say(
        console,
        f"Your own miner or validator: {service.env_hint(run)} LNL_NETUID={net} with a dev key; "
        "registering replaces the lowest-emission stand-in whose immunity has ended.",
    )


@fork_app.callback()
def fork(
    ctx: typer.Context,
    netuid: Annotated[
        int | None, typer.Option(help="The mainnet subnet to capture (read-only) and fork.")
    ] = None,
    block: Annotated[
        int | None, typer.Option(help="One of its epoch blocks (default: its latest).")
    ] = None,
    commit_reveal: CommitReveal = "mainnet",
    block_time: Annotated[
        float | None, typer.Option(help="Seconds per block on Lite (default: 0.25 s).")
    ] = None,
) -> None:
    """Capture a mainnet subnet at its latest epoch and start Lite from it (needs internet once)."""
    if ctx.invoked_subcommand is not None:
        return
    if netuid is None:
        typer.echo(ctx.get_help())
        raise typer.Exit(2)
    _require_sdk()
    import asyncio
    import gzip
    import json

    from localnet_lite import capture

    console = Console()
    console.print(f"capturing mainnet subnet {netuid} (read-only, public endpoints) ...")

    async def go() -> dict:
        async with capture.connect_mainnet() as c:
            return await capture.capture_epoch(c, netuid, block, pause=0.05)

    try:
        fx = asyncio.run(go())
    except ValueError as e:
        console.print(f"[red]lnl fork:[/] {e}")
        raise typer.Exit(1) from None
    except Exception as e:  # the network or the endpoint
        console.print(f"[red]lnl fork: couldn't read mainnet:[/] {type(e).__name__}: {e}")
        raise typer.Exit(1) from None
    path = _fork_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(fx, separators=(",", ":")).encode(), 9, mtime=0))
    _start_fork(path, commit_reveal, block_time)


SAMPLE_FORK = "sample-sn64.json.gz"  # localnet_lite/defaults/forks/ (docs/FORK.md)


def _sample_fork():
    from importlib import resources

    return resources.files("localnet_lite") / "defaults" / "forks" / SAMPLE_FORK


@fork_app.command("load")
def fork_load(
    file: Annotated[
        str | None, typer.Argument(help="A fork file (lnl fork save, or a fixture).")
    ] = None,
    sample: Annotated[
        bool,
        typer.Option(
            "--sample",
            help="The sample fork shipped with the package: mainnet subnet 64 as captured "
            "on 5 Dec 2026 (no download).",
        ),
    ] = False,
    commit_reveal: CommitReveal = "mainnet",
    block_time: Annotated[
        float | None, typer.Option(help="Seconds per block on Lite (default: 0.25 s).")
    ] = None,
) -> None:
    """Start Lite from a saved fork, offline."""
    import gzip
    import json
    import shutil
    from pathlib import Path

    if sample == (file is not None):
        Console().print("[red]lnl fork load:[/] give a fork file or --sample (one of them)")
        raise typer.Exit(2)
    src = Path(str(_sample_fork())) if sample else Path(file)
    file = file or SAMPLE_FORK
    try:
        fx = json.loads(gzip.decompress(src.read_bytes()))
        assert fx.get("format") == 1 and "netuid" in fx
    except (OSError, ValueError, AssertionError):
        Console().print(
            f"[red]lnl fork load:[/] {file} is not a fork file (lnl fork save makes one)"
        )
        raise typer.Exit(2) from None
    dest = _fork_file()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() != dest.resolve():
        shutil.copyfile(src, dest)
    _start_fork(dest, commit_reveal, block_time)


@fork_app.command("save")
def fork_save(file: Annotated[str, typer.Argument(help="Where to write the fork file.")]) -> None:
    """Save the fork the Lite chain was started from, as a file to share or load later."""
    import shutil

    src = _fork_file()
    if not src.exists():
        Console().print(
            "[red]lnl fork save:[/] no fork here yet; make one with lnl fork --netuid N"
        )
        raise typer.Exit(1)
    shutil.copyfile(src, file)
    Console().print(f"Saved the fork to {file} ({src.stat().st_size // 1024} KB). Load it with: "
                    f"lnl fork load {file}")  # fmt: skip
