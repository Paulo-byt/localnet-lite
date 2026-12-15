"""How `lnl` starts processes so that none of them opens a console window on Windows.

Why: a background process used to be started with DETACHED_PROCESS, i.e. with no console.
In a virtual environment, `sys.executable` is the venv's python.exe redirector, which starts
the real interpreter as a child; a console program started by a process that has no console
gets a brand-new console, which Windows shows as an empty "python.exe" window (found in 0.3.3
while recording the demo; LIMITATIONS L27). CREATE_NO_WINDOW instead gives the process a
console of its own that has no window, and its children inherit it, so nothing is shown.
The process is still apart from the caller's console (its own process group, its own
console), so closing the terminal or pressing Ctrl+C there doesn't reach it, as before.

Linux and macOS are unchanged: a background process gets its own session.
"""

from __future__ import annotations

import subprocess
import sys

# The documented values; subprocess defines them only on Windows (the tests run everywhere).
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
CREATE_BREAKAWAY_FROM_JOB = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)

BACKGROUND_FLAGS = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW


def background(platform: str | None = None) -> dict:
    """Popen keyword arguments for a process that outlives the command that started it."""
    if (platform or sys.platform) == "win32":
        return {"creationflags": BACKGROUND_FLAGS}
    return {"start_new_session": True}


def foreground(platform: str | None = None) -> dict:
    """Popen/run keyword arguments for a short helper whose output is captured: no window,
    even when `lnl` itself runs without a console."""
    if (platform or sys.platform) == "win32":
        return {"creationflags": CREATE_NO_WINDOW}
    return {}
