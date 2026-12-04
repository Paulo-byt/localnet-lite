"""Which Pythons Localnet Lite supports, per OS (DECISIONS.md D23). Imported by the CLI on
every start, so it imports nothing heavy.

Linux and macOS: 3.11 to 3.13 (CI runs the full suite and the SDK on each). Windows: 3.13
only. On Windows the bittensor SDK's keyfiles.py calls os.fchmod, which CPython has on
Windows only from 3.13, so wallet files can't be written before it (D6), and CI tests
Windows on 3.13 alone.
"""

from __future__ import annotations

import platform
import sys

WINDOWS_MINIMUM = (3, 13)
FIX = "uv python install 3.13, then recreate the environment: uv venv --python 3.13"


def this_python() -> tuple[int, int]:
    return sys.version_info[0], sys.version_info[1]


def windows_python_error(os_name: str, version: tuple[int, int]) -> str | None:
    """The reason this Python can't run Localnet Lite on this OS, or None if it can."""
    if os_name != "Windows" or tuple(version) >= WINDOWS_MINIMUM:
        return None
    v = ".".join(map(str, version))
    return (
        f"Localnet Lite on Windows needs Python 3.13, and this is Python {v}: before 3.13 "
        f"the bittensor SDK can't write wallet files on Windows (it calls os.fchmod), and "
        f"Windows is tested on 3.13 only. Linux and macOS support 3.11 to 3.13. Fix: {FIX}"
    )


def check() -> str | None:
    """windows_python_error for the running interpreter."""
    return windows_python_error(platform.system(), this_python())
