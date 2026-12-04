"""Errors users see (no SDK import, so they're cheap to import anywhere).

A failure the user can act on is printed as one plain line saying what failed and what to
run next; the full traceback goes to <state dir>/lnl-error.log, whose path is printed.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import traceback
from pathlib import Path

REAL_HINT = "Run it against the real chain instead: LNL_MODE=real (see docs/REAL_MODE.md)."
LOG_NAME = "lnl-error.log"

# Matched by class name anywhere in the exception's chain, so the SDK needn't be imported.
CONNECTION_ERRORS = frozenset(
    {
        "RpcConnectionError",
        "MaxRetriesExceeded",
        "RealLinkLost",
        "ConnectionRefusedError",
        "ConnectionResetError",
        "ConnectionAbortedError",
    }
)


class LiteUnsupportedError(NotImplementedError):
    """An SDK call Lite doesn't support yet. The message names it and suggests Real mode."""

    def __init__(self, what: str, instead: str | None = None) -> None:
        what = what.removeprefix("Lite does not support ").removesuffix(" yet")
        why = f": {instead}" if instead else ""
        super().__init__(f"Lite doesn't support {what} yet{why}. {REAL_HINT}")
        self.what = what


def _chain(exc: BaseException):
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def is_connection_error(exc: BaseException) -> bool:
    return any(cls.__name__ in CONNECTION_ERRORS for e in _chain(exc) for cls in type(e).__mro__)


def _first_line(exc: BaseException, limit: int = 200) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return text if len(text) <= limit else text[: limit - 1] + "…"


def failure_message(exc: BaseException, mode: str | None = None) -> str:
    """One line: what failed, and the next step."""
    mode = (os.environ.get("LNL_MODE", "") if mode is None else mode).strip().lower()
    if isinstance(exc, LiteUnsupportedError) or type(exc).__name__ == "RealLinkLost":
        return str(exc)
    if is_connection_error(exc):
        detail = _first_line(exc)
        if mode == "real":
            return f"Lost the link to the codespace ({detail}). Run: lnl up --real"
        if mode == "lite":
            return f"Lost the connection to the Lite chain ({detail}). Run: lnl up"
        return f"Lost the connection to the chain ({detail})."
    return f"{type(exc).__name__}: {_first_line(exc)}"


def write_log(exc: BaseException) -> Path | None:
    """Append the full traceback to <state dir>/lnl-error.log; returns its path."""
    from ._connect import state_dir

    path = state_dir() / LOG_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"--- {dt.datetime.now().isoformat(timespec='seconds')}  ")
            f.write(" ".join([Path(sys.argv[0]).name, *sys.argv[1:]]) + "\n")
            f.write("".join(traceback.format_exception(exc)))
        return path
    except OSError:
        return None


def report(exc: BaseException, *, file=None) -> str:
    """Print the one-line message (and where the traceback went); returns the message."""
    msg = failure_message(exc)
    log = write_log(exc)
    out = file or sys.stderr
    print(f"localnet-lite: {msg}", file=out)
    if log is not None:
        print(f"  Full details: {log}", file=out)
    out.flush()
    return msg


_installed = False


def install_error_hook() -> None:
    """Uncaught LiteUnsupportedError and connection failures print one plain line (with
    the log path) instead of a traceback from inside the SDK. Other exceptions keep the
    normal hook: in your own code, the traceback is what you need. Idempotent."""
    global _installed
    if _installed:
        return
    previous = sys.excepthook

    def hook(exc_type, exc, tb) -> None:
        if isinstance(exc, LiteUnsupportedError):
            print(f"localnet-lite: {exc}", file=sys.stderr)
            return
        if is_connection_error(exc):
            report(exc)
            return
        previous(exc_type, exc, tb)

    sys.excepthook = hook
    _installed = True


install_unsupported_hook = install_error_hook  # the Phase 6 A4 name
