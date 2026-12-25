"""Upstream watch (docs/CI.md): what's newest upstream, and one public issue when it breaks us.

    python tools/upstream.py resolve        # key=value lines for $GITHUB_OUTPUT
    python tools/upstream.py report RUN_ID  # in the run's last job: open or update the issue

`resolve` reads, without changing anything:
- the newest bittensor and bittensor-core releases on PyPI (no pre-releases), and whether
  bittensor-core has a Windows wheel;
- the newest official localnet image tag (`vNNN`) and its digest;
- the runtime spec version mainnet runs (one read-only RPC call);
- one mainnet subnet per epoch branch from the committed capture, for the replay sample;
- the versions the `sdk` extra pins, read from pyproject.toml (never repeated here).

`report` looks at the run's jobs. A job that really failed (not one GitHub never ran: see
`scripts/ci_capacity.py`) opens one issue titled "Upstream watch: <what broke>", or comments
on the open one and retitles it. When everything passes and an issue is open, it comments
that the run passed again; a maintainer closes it. Stdlib only; issues through the `gh` CLI.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "raofoundation/subtensor-localnet"
MAINNET_RPC = "https://lite.chain.opentensor.ai"
TITLE = "Upstream watch: "
REPORT_JOB = "report"


def fetch(url: str, *, data: bytes | None = None, headers: dict | None = None):
    """GET (or POST `data`): (the parsed JSON body, the response headers)."""
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r), dict(r.headers)


def pypi_latest(package: str) -> tuple[str, bool]:
    """(newest release, has a Windows wheel). PyPI's info.version skips pre-releases."""
    data, _ = fetch(f"https://pypi.org/pypi/{package}/json")
    version = data["info"]["version"]
    files = data["releases"].get(version) or []
    windows = any(f["filename"].endswith(".whl") and "win" in f["filename"] for f in files)
    return version, windows


def newest_tag(tags: list[str]) -> str:
    """The highest `vNNN` runtime tag (the release tags; build-*, sha-* and devnet aren't)."""
    runtime = [t for t in tags if re.fullmatch(r"v\d+", t)]
    if not runtime:
        raise SystemExit(f"no vNNN tag among {len(tags)} tags of {IMAGE}")
    return max(runtime, key=lambda t: int(t[1:]))


def localnet_image() -> tuple[str, str]:
    """(newest vNNN tag, its digest) of the official localnet image, anonymously from GHCR."""
    tok, _ = fetch(f"https://ghcr.io/token?scope=repository:{IMAGE}:pull")
    auth = {"Authorization": f"Bearer {tok['token']}"}
    tags, _ = fetch(f"https://ghcr.io/v2/{IMAGE}/tags/list?n=10000", headers=auth)
    tag = newest_tag(tags.get("tags") or [])
    accept = ", ".join(
        [
            "application/vnd.oci.image.index.v1+json",
            "application/vnd.docker.distribution.manifest.list.v2+json",
            "application/vnd.oci.image.manifest.v1+json",
            "application/vnd.docker.distribution.manifest.v2+json",
        ]
    )
    _, head = fetch(
        f"https://ghcr.io/v2/{IMAGE}/manifests/{tag}", headers={**auth, "Accept": accept}
    )
    digest = {k.lower(): v for k, v in head.items()}.get("docker-content-digest", "")
    if not digest.startswith("sha256:"):
        raise SystemExit(f"no digest for {IMAGE}:{tag}")
    return tag, digest


def mainnet_spec() -> int:
    body = json.dumps({"id": 1, "jsonrpc": "2.0", "method": "state_getRuntimeVersion"})
    data, _ = fetch(MAINNET_RPC, data=body.encode(), headers={"Content-Type": "application/json"})
    return int(data["result"]["specVersion"])


def branch_of(params: dict) -> tuple:
    return (
        params["consensus"],
        bool(params["yuma3"]),
        bool(params["liquid_alpha"]),
        bool(params["commit_reveal"]),
        int(params["mechanisms"]) > 1,
    )


def newest_capture(root: Path = ROOT / "tests" / "fixtures") -> Path:
    """The newest committed mainnet capture: the latest dated folder (mainnet-YYYY-MM-DD),
    else the first capture (mainnet, 5 Dec 2026)."""
    dated = sorted(root.glob("mainnet-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"))
    return dated[-1] if dated else root / "mainnet"


def replay_sample(fixtures: Path | None = None) -> list[int]:
    """The lowest netuid of each epoch branch in the newest committed capture: every branch
    Lite's Yuma has a mainnet example of, in a few subnets."""
    fixtures = fixtures or newest_capture()
    first: dict[tuple, int] = {}
    for f in fixtures.glob("sn*.json.gz"):
        fx = json.loads(gzip.decompress(f.read_bytes()))
        key, netuid = branch_of(fx["params"]), int(fx["netuid"])
        if key not in first or netuid < first[key]:
            first[key] = netuid
    return sorted(first.values())


def pins(pyproject: Path = ROOT / "pyproject.toml") -> dict[str, str]:
    sdk = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    out = {}
    for req in sdk["sdk"]:
        name, _, version = req.replace(" ", "").partition("==")
        out[name] = version
    return {"pinned_bittensor": out["bittensor"], "pinned_core": out["bittensor-core"]}


def resolve() -> dict[str, str]:
    bt, _ = pypi_latest("bittensor")
    core, core_windows = pypi_latest("bittensor-core")
    tag, digest = localnet_image()
    return {
        "bittensor": bt,
        "core": core,
        "core_windows_wheel": str(core_windows).lower(),
        "image_tag": tag,
        "image": f"ghcr.io/{IMAGE}@{digest}",
        "mainnet_spec": str(mainnet_spec()),
        "sample": " ".join(str(n) for n in replay_sample()),
        **pins(),
    }


# --- report -------------------------------------------------------------------------------


AREAS = (  # (title word, job-name pattern), in title order
    ("test suite", r"^suite"),
    ("parity", r"parity|probes|remote-link|scenarios|reports"),
    ("Windows wheel build", r"core-wheel"),
    ("mainnet replay", r"mainnet"),
    ("SDK call trace", r"^trace"),
    ("version lookup", r"^resolve"),
)


def failures(jobs: list[dict]) -> list[tuple[str, list[str]]]:
    """[(job name, its failed steps)] for the jobs that really failed (not GitHub capacity)."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from ci_capacity import FAILED, classify

    out = []
    for job in jobs:
        if job.get("name") == REPORT_JOB or classify(job) != FAILED:
            continue
        steps = [s["name"] for s in job.get("steps") or [] if s.get("conclusion") == "failure"]
        out.append((job["name"], steps))
    return out


def what_broke(failed: list[tuple[str, list[str]]]) -> str:
    """A short title naming the areas that broke, in a fixed order."""
    areas: list[str] = []
    for name, _ in failed:
        label = next((lab for lab, pat in AREAS if re.search(pat, name)), "other")
        if label not in areas:
            areas.append(label)
    order = [lab for lab, _ in AREAS] + ["other"]
    return ", ".join(sorted(areas, key=order.index))


def body(versions: dict, failed: list[tuple[str, list[str]]], url: str) -> str:
    rows = [
        f"- bittensor {versions.get('bittensor')} (pinned {versions.get('pinned_bittensor')})",
        f"- bittensor-core {versions.get('core')} (pinned {versions.get('pinned_core')}; "
        f"Windows wheel on PyPI: {versions.get('core_windows_wheel')})",
        f"- official localnet image {versions.get('image_tag')}: `{versions.get('image')}`",
        f"- mainnet runtime spec {versions.get('mainnet_spec')}",
    ]
    lines = [f"Run: {url}", "", "**Versions**", *rows, "", "**What failed**"]
    for name, steps in failed:
        lines.append(f"- `{name}`: " + (", ".join(f"`{s}`" for s in steps) or "(no step)"))
    lines += [
        "",
        "Upstream watch installs the newest releases over our pin inside the run; it never "
        "changes the pin or publishes anything (docs/CI.md, Upstream watch).",
    ]
    return "\n".join(lines)


def gh(*args: str, check: bool = True) -> str:
    return subprocess.run(
        ["gh", *args], capture_output=True, text=True, check=check
    ).stdout  # fmt: skip


def open_issue(repo: str) -> dict | None:
    query = f'in:title "{TITLE}"'
    listed = gh("issue", "list", "-R", repo, "--state", "open", "--search", query,
                "--json", "number,title", "--limit", "50")  # fmt: skip
    found = json.loads(listed)
    mine = [i for i in found if i["title"].startswith(TITLE)]
    return min(mine, key=lambda i: i["number"]) if mine else None


def report(repo: str, jobs: list[dict], versions: dict, url: str) -> str:
    failed = failures(jobs)
    issue = open_issue(repo)
    if not failed:
        if issue:
            gh("issue", "comment", str(issue["number"]), "-R", repo,
               "--body", f"Upstream watch passed again: {url}")  # fmt: skip
            return f"passed; commented on #{issue['number']}"
        return "passed; no issue open"
    title = TITLE + what_broke(failed)
    text = body(versions, failed, url)
    if issue:
        gh("issue", "comment", str(issue["number"]), "-R", repo, "--body", text)
        if issue["title"] != title:
            gh("issue", "edit", str(issue["number"]), "-R", repo, "--title", title)
        return f"failed; commented on #{issue['number']}: {title}"
    gh("issue", "create", "-R", repo, "--title", title, "--body", text)
    return f"failed; opened: {title}"


def main(argv: list[str]) -> int:
    if argv[:1] == ["resolve"]:
        out = resolve()
        lines = "".join(f"{k}={v}\n" for k, v in out.items())
        target = os.environ.get("GITHUB_OUTPUT")
        if target:
            with open(target, "a", encoding="utf-8") as f:
                f.write(lines)
        print(lines, end="")
        return 0
    if argv[:1] == ["report"] and len(argv) == 2:
        repo = os.environ["GITHUB_REPOSITORY"]
        sys.path.insert(0, str(ROOT / "scripts"))
        from ci_capacity import jobs

        versions = json.loads(os.environ.get("UPSTREAM_VERSIONS") or "{}")
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        url = f"{server}/{repo}/actions/runs/{argv[1]}"
        print(report(repo, jobs(repo, argv[1]), versions, url))
        return 0
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
