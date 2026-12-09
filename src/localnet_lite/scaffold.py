"""`lnl new subnet <name>`: a ready-to-run subnet project from the reference subnet.

    lnl new subnet my-subnet            # creates ./my-subnet with package my_subnet

The miner, validator, owner, protocol and chain modules are the reference subnet's own
(`examples/reference_subnet`; a test keeps the copies identical), so a new project starts
from code that CI runs end to end on Lite and on the official localnet. No network access
is needed: everything comes from files inside this package.
"""

from __future__ import annotations

import keyword
import re
from importlib import resources
from pathlib import Path

TEMPLATE = "subnet"
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
MODULES = ("__init__.py", "protocol.py", "chain.py", "owner.py", "miner.py", "validator.py")


class ScaffoldError(ValueError):
    """A name or destination `lnl new subnet` can't use (the message says why)."""


def package_name(name: str) -> str:
    """'My-Subnet' -> 'my_subnet': a valid, non-keyword Python package name."""
    if not NAME_RE.match(name):
        raise ScaffoldError(
            f"invalid subnet name {name!r}: use letters, digits, '-' or '_', starting with a "
            "letter (at most 64 characters)"
        )
    pkg = name.lower().replace("-", "_")
    if keyword.iskeyword(pkg) or pkg in {"localnet_lite", "bittensor", "tests", "test"}:
        raise ScaffoldError(f"{name!r} would shadow a Python name ({pkg}); pick another")
    return pkg


def _render(text: str, name: str, pkg: str) -> str:
    return (
        text.replace("examples.reference_subnet", pkg)
        .replace("__PACKAGE__", pkg)
        .replace("__NAME__", name)
    )


def new_subnet(name: str, parent: Path) -> Path:
    """Create `parent/name` and return it. Refuses to touch an existing non-empty folder."""
    pkg = package_name(name)
    root = parent / name
    if root.exists() and any(root.iterdir()):
        raise ScaffoldError(f"{root} already exists and isn't empty; pick another name or folder")
    tpl = resources.files("localnet_lite") / "templates" / TEMPLATE
    files: dict[Path, str] = {}
    for module in MODULES:
        files[Path(pkg) / module] = (tpl / "package" / module).read_text(encoding="utf-8")
    for src, dest in (
        ("README.md.tmpl", "README.md"),
        ("pyproject.toml.tmpl", "pyproject.toml"),
        ("scenario.yaml", "scenario.yaml"),
        ("tests/test_protocol.py.tmpl", "tests/test_protocol.py"),
        ("tests/test_miner.py.tmpl", "tests/test_miner.py"),
        ("tests/test_on_chain.py.tmpl", "tests/test_on_chain.py"),
    ):
        files[Path(dest)] = tpl.joinpath(*src.split("/")).read_text(encoding="utf-8")
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_render(text, name, pkg), encoding="utf-8", newline="\n")
    return root
