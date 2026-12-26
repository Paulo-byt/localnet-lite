"""The one change made to the bittensor-core sdist before the Windows build (D29).

    python source_change.py SDIST_DIR DIFF_OUT

Adds one dependency line to `sdk/bittensor-core-py/Cargo.toml`:

    risc0-zkvm-platform = { version = "2.2.3", features = ["export-syscalls"] }

The Windows wheel is built without the `pq-prover` feature, and without it nothing turns on
risc0-zkvm-platform's `export-syscalls`, which defines the host stub for `sys_alloc_aligned`.
MSVC then fails to link (docs/UPSTREAM_ISSUE_CORE_NO_PROVER_LINK.md). The prover build turns
the same feature on through risc0-zkvm, so the stub is the one the published Linux and macOS
wheels already carry. No source code changes.

Refuses (exit 1) unless the line is absent, the manifest has exactly one `[dependencies]`
table, and the sdist's Cargo.lock already pins risc0-zkvm-platform 2.2.3 (so the change adds
no new crate). Writes a unified diff of the change to DIFF_OUT.
"""

from __future__ import annotations

import difflib
import re
import sys
from pathlib import Path

MANIFEST = "sdk/bittensor-core-py/Cargo.toml"
CRATE, VERSION = "risc0-zkvm-platform", "2.2.3"
LINE = f'{CRATE} = {{ version = "{VERSION}", features = ["export-syscalls"] }}'


def apply(sdist: Path) -> tuple[str, str]:
    """Return (before, after) of the manifest; raise ValueError when the change doesn't fit."""
    manifest = sdist / MANIFEST
    before = manifest.read_text(encoding="utf-8")
    if re.search(rf"^{re.escape(CRATE)}\s*=", before, re.M):
        raise ValueError(f"{MANIFEST} already names {CRATE}")
    if before.count("\n[dependencies]\n") != 1:
        raise ValueError(f"{MANIFEST} doesn't have exactly one [dependencies] table")
    lock = (sdist / "Cargo.lock").read_text(encoding="utf-8")
    if f'name = "{CRATE}"\nversion = "{VERSION}"' not in lock:
        raise ValueError(f"Cargo.lock doesn't pin {CRATE} {VERSION}")
    after = before.replace("\n[dependencies]\n", f"\n[dependencies]\n{LINE}\n", 1)
    return before, after


def main(argv: list[str]) -> int:
    sdist, diff_out = Path(argv[1]), Path(argv[2])
    try:
        before, after = apply(sdist)
    except ValueError as e:
        print(f"refusing: {e}", file=sys.stderr)
        return 1
    (sdist / MANIFEST).write_text(after, encoding="utf-8", newline="\n")
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            f"a/{MANIFEST}",
            f"b/{MANIFEST}",
        )
    )
    diff_out.write_text(diff, encoding="utf-8", newline="\n")
    print(diff)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
