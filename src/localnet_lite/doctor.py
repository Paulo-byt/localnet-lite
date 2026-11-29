"""`lnl doctor`: inspect this machine and recommend Lite or Real mode.

Every check is a small function so tests can replace it. Nothing here starts
a process or leaves a socket open.
"""

from __future__ import annotations

import platform
import shutil
import socket
import sys
from dataclasses import dataclass
from enum import StrEnum

import psutil

GIB = 1024**3

# Ports used by the official local chain (subtensor localnet): node RPC/WebSocket.
CHAIN_PORTS: tuple[int, ...] = (9944, 9945)

# Lite mode target: chain + 1 miner + 1 validator under 1.5 GiB.
LITE_BUDGET_BYTES = int(1.5 * GIB)
# Headroom left for the OS, the editor and the browser on top of the Lite budget.
HEADROOM_BYTES = int(0.5 * GIB)
LITE_MIN_AVAILABLE_BYTES = LITE_BUDGET_BYTES + HEADROOM_BYTES


class Mode(StrEnum):
    LITE = "Lite"
    REAL = "Real"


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

    @property
    def busy_ports(self) -> list[int]:
        return [p for p, free in self.ports_free.items() if not free]


def os_info() -> tuple[str, str]:
    """Return (system, release), e.g. ("Windows", "11")."""
    return platform.system(), platform.release()


def python_version() -> str:
    return platform.python_version()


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


def recommend(total_bytes: int, available_bytes: int) -> tuple[Mode, str]:
    """Pick a mode from memory alone, with a one-line reason."""
    avail = available_bytes / GIB
    total = total_bytes / GIB
    if available_bytes >= LITE_MIN_AVAILABLE_BYTES:
        return Mode.LITE, (
            f"{avail:.1f} GB of {total:.1f} GB RAM is free, enough for Lite mode "
            f"(about 1.5 GB for chain + miner + validator)."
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
    )
