"""Errors users see (no SDK import, so they're cheap to import anywhere)."""

from __future__ import annotations

import sys

REAL_HINT = "Run it against the real chain instead: LNL_MODE=real (see docs/REAL_MODE.md)."


class LiteUnsupportedError(NotImplementedError):
    """An SDK call Lite doesn't support yet. The message names it and suggests Real mode."""

    def __init__(self, what: str) -> None:
        what = what.removeprefix("Lite does not support ").removesuffix(" yet")
        super().__init__(f"Lite doesn't support {what} yet. {REAL_HINT}")
        self.what = what


_installed = False


def install_unsupported_hook() -> None:
    """Print an uncaught LiteUnsupportedError as one line, not a traceback from inside
    LiteSubstrate. Other exceptions keep the normal hook. Idempotent."""
    global _installed
    if _installed:
        return
    previous = sys.excepthook

    def hook(exc_type, exc, tb) -> None:
        if isinstance(exc, LiteUnsupportedError):
            print(f"localnet-lite: {exc}", file=sys.stderr)
            return
        previous(exc_type, exc, tb)

    sys.excepthook = hook
    _installed = True
