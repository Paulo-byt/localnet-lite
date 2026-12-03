"""The official subnet template under the pinned SDK (readiness A3): it can't start.

    python tools/compat/template_on_v11.py PATH_TO_TEMPLATE_CHECKOUT

RaoFoundation/bittensor-subnet-template (formerly opentensor/) is archived; its README says it
targets SDK v10 and "will not work with current releases", because v11 removed the
Axon/Dendrite/Synapse networking stack. This checks that statement against the SDK this
repository pins: every `bt.<name>` the template's code uses, whether v11 still has it, and
what importing the template's protocol module does. Exits 0 when the result is the
documented one (the template can't import), 1 if it unexpectedly imports.
"""

from __future__ import annotations

import ast
import importlib
import sys
from importlib.metadata import version
from pathlib import Path


def bt_names(root: Path) -> dict[str, set[str]]:
    used: dict[str, set[str]] = {}
    for f in sorted(root.rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        for n in ast.walk(tree):
            if (
                isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name)
                and n.value.id == "bt"
            ):
                used.setdefault(n.attr, set()).add(str(f.relative_to(root)))
    return used


def main() -> int:
    root = Path(sys.argv[1]).resolve()
    import bittensor as bt

    print(f"bittensor {version('bittensor')} (this repository's pin)")
    missing = {}
    for name, files in sorted(bt_names(root).items()):
        present = hasattr(bt, name)
        where = ", ".join(sorted(files))[:90]
        print(f"  bt.{name:<14} {'present' if present else 'MISSING'}  ({where})")
        if not present:
            missing[name] = files
    sys.path.insert(0, str(root))
    try:
        importlib.import_module("template.protocol")
    except Exception as e:
        print(f"import template.protocol: {type(e).__name__}: {e}")
        print(
            f"RESULT: the template can't start on SDK v11 ({len(missing)} bt.* names missing), "
            "as its README says. Not a Lite limitation: it fails before any chain call."
        )
        return 0
    print("RESULT: the template imported under v11, unlike its README says; investigate")
    return 1


if __name__ == "__main__":
    sys.exit(main())
