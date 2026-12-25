"""Resolve the bittensor / bittensor-core pins from the repo's single sources of truth.

- The bittensor requirement comes from the `sdk` extra in pyproject.toml (CLAUDE.md rule c).
- The bittensor-core version, sdist URL and sha256 come from uv.lock, i.e. the exact
  artifact uv resolved for that pin.

Usage:
    python pins.py                 # print key=value lines (for $GITHUB_OUTPUT)
    python pins.py --print KEY     # print one value
    python pins.py --fetch DIR     # also download the sdist, verify sha256 against the
                                   # lock AND PyPI's JSON API, and extract it into DIR
    python pins.py --core-version X --fetch DIR
                                   # Upstream watch: a version the lock doesn't pin,
                                   # verified against PyPI only (no lock entry exists)

Only the standard library is used, so this runs before any project install.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def resolve() -> dict[str, str]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    reqs = [  # the SDK itself; bittensor-core is pinned in the extra too (D22)
        r
        for r in pyproject["project"]["optional-dependencies"]["sdk"]
        if r.replace(" ", "").split("==")[0].split(">")[0].split("<")[0] == "bittensor"
    ]
    if len(reqs) != 1 or "==" not in reqs[0]:
        raise SystemExit(f"expected exactly one pinned bittensor==X in the sdk extra, got {reqs}")
    bt_req = reqs[0].replace(" ", "")
    bt_version = bt_req.split("==", 1)[1]

    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    pkgs = {p["name"]: p for p in lock["package"]}
    if pkgs["bittensor"]["version"] != bt_version:
        raise SystemExit("uv.lock is out of date with the sdk extra; run `uv lock`")
    core = pkgs["bittensor-core"]
    sdist = core["sdist"]
    algo, digest = sdist["hash"].split(":", 1)
    if algo != "sha256":
        raise SystemExit(f"unexpected hash algorithm in uv.lock: {algo}")
    return {
        "bittensor_req": bt_req,
        "bittensor_version": bt_version,
        "core_version": core["version"],
        "core_sdist_url": sdist["url"],
        "core_sdist_name": sdist["url"].rsplit("/", 1)[1],
        "core_sdist_sha256": digest,
        "core_sdist_size": str(sdist["size"]),
    }


def pypi_sdist(version: str) -> dict:
    with urllib.request.urlopen(
        f"https://pypi.org/pypi/bittensor-core/{version}/json", timeout=30
    ) as r:
        data = json.load(r)
    (sdist,) = [u for u in data["urls"] if u["packagetype"] == "sdist"]
    return sdist


def pypi_sdist_sha256(version: str) -> str:
    return pypi_sdist(version)["digests"]["sha256"]


def resolve_unlocked(version: str) -> dict[str, str]:
    """Upstream watch only (docs/CI.md): a bittensor-core version the lock doesn't pin. Its
    sdist is checked against PyPI alone (twice: the release's JSON, then the download)."""
    sdist = pypi_sdist(version)
    return {
        "bittensor_req": "",
        "bittensor_version": "",
        "core_version": version,
        "core_sdist_url": sdist["url"],
        "core_sdist_name": sdist["filename"],
        "core_sdist_sha256": sdist["digests"]["sha256"],
        "core_sdist_size": str(sdist["size"]),
    }


def fetch(pins: dict[str, str], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    target = out / pins["core_sdist_name"]
    log(f"downloading {pins['core_sdist_url']}")
    with urllib.request.urlopen(pins["core_sdist_url"], timeout=120) as r:
        body = r.read()
    actual = hashlib.sha256(body).hexdigest()
    from_pypi = pypi_sdist_sha256(pins["core_version"])
    log(f"sha256 actual   {actual}")
    source = "uv.lock" if pins["bittensor_version"] else "PyPI JSON"
    log(f"sha256 {source:<8} {pins['core_sdist_sha256']}")
    log(f"sha256 PyPI API {from_pypi}")
    if not (actual == pins["core_sdist_sha256"] == from_pypi):
        raise SystemExit("sdist sha256 mismatch: refusing to build")
    if len(body) != int(pins["core_sdist_size"]):
        raise SystemExit("sdist size mismatch: refusing to build")
    target.write_bytes(body)
    with tarfile.open(target) as tf:
        tf.extractall(out, filter="data")  # rejects absolute paths, links outside, etc.
    log(f"verified and extracted to {out}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", dest="key")
    ap.add_argument("--fetch", type=Path)
    ap.add_argument("--core-version", help="Upstream watch: a version the lock doesn't pin")
    args = ap.parse_args()
    pins = resolve_unlocked(args.core_version) if args.core_version else resolve()
    if args.key:
        print(pins[args.key])
        return 0
    if args.fetch:
        fetch(pins, args.fetch)
    for k, v in pins.items():
        print(f"{k}={v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
