"""List every git-sourced Rust dependency in a Cargo workspace, as a Markdown table.

Usage:  python git_deps.py <dir containing Cargo.lock and Cargo.toml>

Reads Cargo.lock (resolved commits) and Cargo.toml (declared rev/tag/branch, and
[patch] sections). Git sources listed only under [[patch.unused]] aren't compiled
into the crate, but cargo still fetches them during resolution, so they belong in
the supply-chain record too.
"""

from __future__ import annotations

import sys
import tomllib
from collections import defaultdict
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def parse_source(source: str) -> tuple[str, str, str]:
    """'git+https://x/y?rev=abc#def' -> ('https://x/y', 'rev=abc', 'def')."""
    url = source.removeprefix("git+")
    url, _, commit = url.partition("#")
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    ref = ", ".join(f"{k}={v[0]}" for k, v in sorted(query.items())) or "(none: default branch)"
    repo = parts._replace(query="").geturl()
    return repo, ref, commit


def main(root: Path) -> int:
    lock = tomllib.loads((root / "Cargo.lock").read_text(encoding="utf-8"))
    manifest = tomllib.loads((root / "Cargo.toml").read_text(encoding="utf-8"))

    # (repo, ref, commit) -> {"used": [...crates], "unused_patch": [...crates]}
    seen: dict[tuple[str, str, str], dict[str, list[str]]] = defaultdict(
        lambda: {"used": [], "unused_patch": []}
    )
    for pkg in lock.get("package", []):
        src = pkg.get("source", "")
        if src.startswith("git+"):
            seen[parse_source(src)]["used"].append(f"{pkg['name']} {pkg['version']}")
    for pkg in lock.get("patch", {}).get("unused", []):
        src = pkg.get("source", "")
        if src.startswith("git+"):
            seen[parse_source(src)]["unused_patch"].append(f"{pkg['name']} {pkg['version']}")

    print("| Repository | Declared ref | Locked commit | Compiled crates | Unused [patch] crates |")
    print("|---|---|---|---|---|")
    for (repo, ref, commit), crates in sorted(seen.items()):
        used, unused = crates["used"], crates["unused_patch"]
        print(f"| {repo} | `{ref}` | `{commit}` | {len(used)} | {len(unused)} |")

    print()
    print("Compiled git crates:")
    for (repo, _, _), crates in sorted(seen.items()):
        for c in sorted(crates["used"]):
            print(f"- {c}  ({repo})")

    print()
    print("[patch] sections declared in Cargo.toml (grouped):")
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for table, entries in manifest.get("patch", {}).items():
        for name, spec in entries.items():
            if isinstance(spec, dict) and "git" in spec:
                ref = next(
                    (f"{k}={spec[k]}" for k in ("rev", "tag", "branch") if k in spec), "none"
                )
                groups[(table, spec["git"], ref)].append(name)
    for (table, git, ref), names in sorted(groups.items()):
        shown = ", ".join(sorted(names)[:3]) + (", ..." if len(names) > 3 else "")
        print(f"- [patch.{table}] -> {git} ({ref}): {len(names)} crate(s): {shown}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
