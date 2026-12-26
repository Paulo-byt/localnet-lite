"""`lnl doctor`: inspect this machine and recommend Lite or Real mode.

Every check is a small function so tests can replace it. Nothing here starts
a process or leaves a socket open.
"""

from __future__ import annotations

import contextlib
import math
import platform
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum

import psutil

from localnet_lite import winproc
from localnet_lite.pyversion import FIX, this_python, windows_python_error

GIB = 1024**3

# Ports used by the official local chain (subtensor localnet): node RPC/WebSocket.
CHAIN_PORTS: tuple[int, ...] = (9944, 9945)

MIB = 1024**2

# What Lite itself uses (docs/DECISIONS.md D9): the measured peak of lnl-state + 1 miner +
# 1 validator running the reference subnet (sum of each process's own peak, the higher of
# this repo's dev laptop and windows-latest CI). With less free than this, Lite doesn't fit.
# 0.4.0 (26 Dec 2026, evidence/ram_0.4.0.md): windows-latest CI run 51981652490 167.7 MB, the
# laptop 160.3 and 159.8 MB. 0.3.x was 171.4 MB (D22).
LITE_MEASURED_PEAK_MB = 167.7
# Whole MB, rounded up, so the floor and the number doctor prints are the same.
LITE_FLOOR_MB = math.ceil(LITE_MEASURED_PEAK_MB)
LITE_FLOOR_BYTES = LITE_FLOOR_MB * MIB
# Comfortable (D17): Lite plus at least 0.5 GB of headroom for the OS and the user's other
# apps, rounded up to a number we can print exactly. Between the floor and this, Lite runs
# (the owner's demo ran fine at 0.5 GB free) but the machine is near its limit.
HEADROOM_GB = 0.5
LITE_COMFORT_GB = 0.7
LITE_COMFORT_BYTES = int(LITE_COMFORT_GB * GIB)
assert LITE_COMFORT_BYTES >= LITE_FLOOR_BYTES + HEADROOM_GB * GIB

# How many apps to list when RAM is short.
TOP_APPS = 3

# OS processes a user can't usefully close; never suggested.
_UNCLOSEABLE = frozenset(
    {
        # Windows
        "system",
        "registry",
        "memory compression",
        "secure system",
        "idle",
        "smss",
        "csrss",
        "wininit",
        "winlogon",
        "services",
        "lsass",
        "svchost",
        "dwm",
        "fontdrvhost",
        "msmpeng",
        "searchindexer",
        "spoolsv",
        "audiodg",
        "ctfmon",
        # Linux / macOS
        "systemd",
        "init",
        "kthreadd",
        "launchd",
        "kernel_task",
        "windowserver",
    }
)


class Mode(StrEnum):
    LITE = "Lite"
    REAL = "Real"


class Fit(StrEnum):
    """How Lite fits in the free RAM (D17)."""

    COMFORTABLE = "comfortable"  # >= LITE_COMFORT_BYTES: Lite
    TIGHT = "tight"  # fits, but the OS is near its limit: Lite, close apps first
    TOO_LITTLE = "too little"  # < Lite's own peak: Real

    @property
    def headline(self) -> str:
        return {
            Fit.COMFORTABLE: "Lite mode.",
            Fit.TIGHT: "Lite mode, but close apps first.",
            Fit.TOO_LITTLE: "Real mode.",
        }[self]


@dataclass(frozen=True)
class AppMemory:
    """All processes of one app, e.g. every chrome.exe, with the RAM they hold."""

    name: str
    processes: int
    bytes: int


@dataclass(frozen=True)
class DoctorReport:
    os_name: str
    os_release: str
    python_version: str
    total_ram_bytes: int
    available_ram_bytes: int
    ports_free: dict[int, bool]
    docker_path: str | None
    mode: Mode
    reason: str
    # Filled when RAM is short (Fit.TIGHT or Fit.TOO_LITTLE).
    top_apps: tuple[AppMemory, ...] = ()
    warnings: tuple[str, ...] = ()
    fit: Fit = Fit.COMFORTABLE
    # Problems that stop Localnet Lite running here: doctor prints them and exits 1.
    errors: tuple[str, ...] = ()

    @property
    def busy_ports(self) -> list[int]:
        return [p for p, free in self.ports_free.items() if not free]

    @property
    def freeable_bytes(self) -> int:
        return sum(a.bytes for a in self.top_apps)

    @property
    def after_closing(self) -> str:
        """What closing the top apps would get you, in the words doctor prints."""
        after = self.available_ram_bytes + self.freeable_bytes
        if after >= LITE_COMFORT_BYTES:
            return "enough to run Lite comfortably"
        if after >= LITE_FLOOR_BYTES:
            return f"enough for Lite mode, still short of the comfortable {LITE_COMFORT_GB:.1f} GB"
        return "still not enough for Lite mode"


def os_info() -> tuple[str, str]:
    """Return (system, release), e.g. ("Windows", "11")."""
    return platform.system(), platform.release()


def python_version() -> str:
    return platform.python_version()


WALLET_FIX = FIX


def wallet_python_warning(os_name: str, version: tuple[int, int], where: str) -> str | None:
    """The SDK's keyfiles.py calls os.fchmod, which Windows only has from Python 3.13, so
    wallet files can't be written on Windows with an older Python (UPSTREAM_ISSUE_FCHMOD.md)."""
    if os_name != "Windows" or tuple(version) >= (3, 13):
        return None
    v = ".".join(map(str, version))
    return (
        f"{where} is Python {v}: on Windows the bittensor SDK can't write wallet files before "
        f"Python 3.13 (it calls os.fchmod). Fix: {WALLET_FIX}"
    )


def path_python_version() -> tuple[int, int] | None:
    """The version of the first `python` on PATH (what a miner is likely run with)."""
    exe = shutil.which("python")
    if exe is None:
        return None
    try:
        out = subprocess.run(
            [exe, "-c", "import sys; print(*sys.version_info[:2])"],
            capture_output=True,
            text=True,
            timeout=5,
            stdin=subprocess.DEVNULL,
            **winproc.foreground(),
        ).stdout.split()
        return int(out[0]), int(out[1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def wallet_warnings(os_name: str) -> tuple[str, ...]:
    """A warning for a `python` on PATH other than this one (what a miner may be run with).
    This Python itself is checked by python_errors: on Windows before 3.13 it is an error."""
    on_path = path_python_version()
    if on_path is None or on_path == this_python():
        return ()
    w = wallet_python_warning(os_name, on_path, "`python` on your PATH")
    return (w,) if w else ()


def python_errors(os_name: str) -> tuple[str, ...]:
    """This Python can't run Localnet Lite here (Windows before 3.13: pyversion, D23)."""
    e = windows_python_error(os_name, this_python())
    return (e,) if e else ()


def memory() -> tuple[int, int]:
    """Return (total, available) physical memory in bytes."""
    vm = psutil.virtual_memory()
    return vm.total, vm.available


def is_port_free(port: int, host: str = "127.0.0.1") -> bool:
    """True if nothing is bound to `port` on `host`.

    We try to bind (never listen, so no firewall prompt) and close at once.
    On Windows, SO_EXCLUSIVEADDRUSE makes the bind fail even when another
    process holds the port on the wildcard address. Without it, Windows lets a
    more specific bind succeed alongside it.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if sys.platform == "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind((host, port))
        except OSError:
            return False
    return True


def find_docker() -> str | None:
    """Path to a docker executable, if any. Informational only: never required."""
    return shutil.which("docker")


def reclaimable_bytes(mem_info) -> int:
    """RAM that closing this process would actually give back (an estimate).

    Summing RSS over many processes of one app (chrome, Code) counts shared
    pages several times, so we count only memory that is resident *and*
    private to the process: Windows min(rss, private), Linux rss - shared,
    macOS rss (no cheaper unique measure).
    """
    rss = mem_info.rss
    if hasattr(mem_info, "private"):  # Windows
        return min(rss, mem_info.private)
    if hasattr(mem_info, "shared"):  # Linux
        return max(rss - mem_info.shared, 0)
    return rss


def app_key(name: str) -> str:
    """Group key for a process name: case-insensitive, without .exe."""
    n = name.strip()
    return n[:-4] if n.lower().endswith(".exe") else n


def own_pids() -> set[int]:
    """This process and its ancestors (python, lnl, uv, the shell): never suggested."""
    me = psutil.Process()
    pids = {me.pid}
    with contextlib.suppress(psutil.Error):
        pids.update(p.pid for p in me.parents())
    return pids


def top_apps(n: int = TOP_APPS, exclude: set[int] | None = None) -> tuple[AppMemory, ...]:
    """The n apps holding the most reclaimable RAM, all processes of an app grouped."""
    exclude = own_pids() if exclude is None else exclude
    groups: dict[str, list[int]] = {}
    display: dict[str, str] = {}
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        info = proc.info
        name, mi = info.get("name"), info.get("memory_info")
        if not name or mi is None or info.get("pid") in exclude:
            continue  # AccessDenied leaves these None
        key = app_key(name)
        if key.lower() in _UNCLOSEABLE:
            continue
        display.setdefault(key.lower(), key)
        groups.setdefault(key.lower(), []).append(reclaimable_bytes(mi))
    apps = [AppMemory(display[k], len(v), sum(v)) for k, v in groups.items() if sum(v) > 0]
    apps.sort(key=lambda a: a.bytes, reverse=True)
    return tuple(apps[:n])


def size(n: int) -> str:
    """'650 MB' (whole MB, rounded down) under 1 GB, else '1.2 GB': never a rounded amount that
    contradicts a threshold."""
    return f"{n // MIB} MB" if n < GIB else f"{n / GIB:.1f} GB"


def os_word(os_name: str) -> str:
    return {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}.get(os_name, "the system")


def assess(total_bytes: int, available_bytes: int, os_name: str = "Windows") -> tuple[Fit, str]:
    """How Lite fits in the free RAM, with the reason doctor prints (D17)."""
    free = f"{size(available_bytes)} of {size(total_bytes)} RAM is free"
    lite = f"Lite uses up to {LITE_FLOOR_MB} MB (chain + miner + validator)"
    osw = os_word(os_name)
    if available_bytes >= LITE_COMFORT_BYTES:
        return Fit.COMFORTABLE, f"{free}. {lite}, which leaves room for {osw} and your other apps."
    if available_bytes >= LITE_FLOOR_BYTES:
        return Fit.TIGHT, (
            f"{free}. {lite}, so it will run; but with under {LITE_COMFORT_GB:.1f} GB free, "
            f"{osw} is near its limit and everything may slow down."
        )
    return Fit.TOO_LITTLE, (
        f"Only {free}: less than Lite itself needs. {lite}. "
        "Real mode runs the chain in Codespaces instead."
    )


def recommend(total_bytes: int, available_bytes: int, os_name: str = "Windows") -> tuple[Mode, str]:
    """Pick a mode from memory alone, with a one-line reason (Real only when Lite won't fit)."""
    fit, reason = assess(total_bytes, available_bytes, os_name)
    return (Mode.REAL if fit is Fit.TOO_LITTLE else Mode.LITE), reason


def run_checks() -> DoctorReport:
    os_name, os_release = os_info()
    total, available = memory()
    fit, reason = assess(total, available, os_name)
    mode = Mode.REAL if fit is Fit.TOO_LITTLE else Mode.LITE
    return DoctorReport(
        os_name=os_name,
        os_release=os_release,
        python_version=python_version(),
        total_ram_bytes=total,
        available_ram_bytes=available,
        ports_free={p: is_port_free(p) for p in CHAIN_PORTS},
        docker_path=find_docker(),
        mode=mode,
        reason=reason,
        top_apps=top_apps() if fit is not Fit.COMFORTABLE else (),
        warnings=wallet_warnings(os_name),
        fit=fit,
        errors=python_errors(os_name),
    )
