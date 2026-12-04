"""Is there a newer bittensor-core than the one the sdk extra pins? (weekly drift job, D22)

    python tools/core_drift.py

Reads the pin from the installed package's metadata (rule c: never a second copy of a
version), and PyPI's latest release with its wheels. Prints one line per fact and, when PyPI
is ahead, a GitHub warning saying whether the new version has a Windows wheel (if not, this
project's attested build is still the only one). Exits 0 either way: it reports.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from importlib.metadata import requires

PYPI = "https://pypi.org/pypi/bittensor-core/json"


def pinned() -> str | None:
    for req in requires("localnet-lite") or []:
        m = re.match(r"bittensor-core\s*==\s*([\w.]+)\s*;.*extra\s*==\s*['\"]sdk['\"]", req)
        if m:
            return m.group(1)
    return None


def platforms(files: list[dict]) -> list[str]:
    tags = {f["filename"].rsplit("-", 1)[-1].removesuffix(".whl") for f in files
            if f["filename"].endswith(".whl")}  # fmt: skip
    found = [name for name, key in (("Linux", "linux"), ("macOS", "macosx"), ("Windows", "win"))
             if any(key in t for t in tags)]  # fmt: skip
    return found


def main() -> int:
    pin = pinned()
    with urllib.request.urlopen(PYPI, timeout=30) as r:
        data = json.load(r)
    latest = data["info"]["version"]
    wheels = platforms(data["releases"].get(latest) or [])
    print(f"bittensor-core pinned in the sdk extra: {pin}")
    print(f"bittensor-core latest on PyPI: {latest} (wheels: {', '.join(wheels) or 'none'})")
    if pin and latest != pin:
        windows = "has a Windows wheel" if "Windows" in wheels else "has no Windows wheel"
        print(
            f"::warning::bittensor-core {latest} is out (pinned {pin}); it {windows}. "
            "Test it, then move the pin with a DECISIONS.md entry."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
