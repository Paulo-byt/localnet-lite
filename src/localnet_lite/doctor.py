"""`lnl doctor`: inspect this machine and recommend Lite or Real mode.

Every check is a small function so tests can replace it. Nothing here starts
a process or leaves a socket open.
"""

from __future__ import annotations

import contextlib
import platform
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum

import psutil

GIB = 1024**3

# Ports used by the official local chain (subtensor localnet): node RPC/WebSocket.
CHAIN_PORTS: tuple[int, ...] = (9944, 9945)

# Free RAM needed to recommend Lite mode (docs/DECISIONS.md D9): the measured peak of
# lnl-state + 1 miner + 1 validator running the reference subnet (sum of each process's
# own peak, the higher of this repo's dev laptop and windows-latest CI), plus headroom.
LITE_MEASURED_PEAK_MB = 168.3
HEADROOM_GB = 0.5
LITE_MIN_AVAILABLE_BYTES = int(LITE_MEASURED_PEAK_MB * 1024**2 + HEADROOM_GB * GIB)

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
    # Filled only when Real mode is recommended because RAM is short.
    top_apps: tuple[AppMemory, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def busy_ports(self) -> list[int]:
        return [p for p, free in self.ports_free.items() if not free]

    @property
    def freeable_bytes(self) -> int:
        return sum(a.bytes for a in self.top_apps)

    @property
    def lite_fits_after_closing(self) -> bool:
        return self.available_ram_bytes + self.freeable_bytes >= LITE_MIN_AVAILABLE_BYTES


def os_info() -> tuple[str, str]:
    """Return (system, release), e.g. ("Windows", "11")."""
    return platform.system(), platform.release()


def python_version() -> str:
    return platform.python_version()


WALLET_FIX = "uv python install 3.13, then recreate the environment: uv venv --python 3.13"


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
        ).stdout.split()
        return int(out[0]), int(out[1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def wallet_warnings(os_name: str) -> tuple[str, ...]:
    found = [wallet_python_warning(os_name, tuple(sys.version_info[:2]), "This Python")]
    on_path = path_python_version()
    if on_path is not None and on_path != tuple(sys.version_info[:2]):
        found.append(wallet_python_warning(os_name, on_path, "`python` on your PATH"))
    return tuple(w for w in found if w)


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


def recommend(total_bytes: int, available_bytes: int) -> tuple[Mode, str]:
    """Pick a mode from memory alone, with a one-line reason."""
    avail = available_bytes / GIB
    total = total_bytes / GIB
    if available_bytes >= LITE_MIN_AVAILABLE_BYTES:
        return Mode.LITE, (
            f"{avail:.1f} GB of {total:.1f} GB RAM is free, enough for Lite mode "
            f"(measured ~{LITE_MEASURED_PEAK_MB:.0f} MB for chain + miner + validator)."
        )
    return Mode.REAL, (
        f"Only {avail:.1f} GB of {total:.1f} GB RAM is free and Lite mode needs about "
        f"{LITE_MIN_AVAILABLE_BYTES / GIB:.1f} GB. Real mode runs the chain in Codespaces instead."
    )


def run_checks() -> DoctorReport:
    os_name, os_release = os_info()
    total, available = memory()
    mode, reason = recommend(total, available)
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
        top_apps=top_apps() if mode is Mode.REAL else (),
        warnings=wallet_warnings(os_name),
    )
