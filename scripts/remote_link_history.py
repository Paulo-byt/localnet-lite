"""Every run of the permanent remote-link CI test, from the Actions history, as Markdown.

    python scripts/remote_link_history.py docs/evidence/remote_link_ci_history.md

The `remote-link` job of "Real mode and parity" (.github/workflows/real-mode.yml) runs
`lnl parity basic` against the official localnet through a proxy that delays each direction
by 150 ms (300 ms round trip), like the codespace port forward. Its report artifact
(parity-remote-link.json) records the miner's registration on the official node: whether
it landed and after how many attempts. This script lists every completed run (cancelled
runs, superseded by a newer push, upload nothing) and totals them. Needs `gh`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = "Paulo-byt/localnet-lite"
RUN_URL = "https://github.com/{repo}/actions/runs/{run}/job/{job}"


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


def registration(report: dict) -> dict:
    """The miner's registration on the official node, from one parity JSON report."""
    steps = [s for s in report["real"]["steps"] if s["action"] == "register"]
    return {
        "landed": sum(1 for s in steps if s["success"]),
        "tried": len(steps),
        "attempts": [s.get("attempts", 1) for s in steps],
        "parity": "PARITY" if report["report"]["ok"] else "DIFFERENCES FOUND",
        "differences": [d["what"] for d in report["report"].get("differences", [])],
    }


def collect() -> list[dict]:
    runs = json.loads(
        gh("run", "list", "--repo", REPO, "--workflow", "real-mode.yml", "--limit", "500",
           "--json", "databaseId,headSha,createdAt")
    )  # fmt: skip
    rows = []
    for r in runs:
        jobs = json.loads(gh("api", f"repos/{REPO}/actions/runs/{r['databaseId']}/jobs"))["jobs"]
        job = next((j for j in jobs if j["name"] == "remote-link"), None)
        if job is None or job["conclusion"] in (None, "cancelled", "skipped"):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                ["gh", "run", "download", str(r["databaseId"]), "--repo", REPO,
                 "-n", "parity-remote-link", "-D", tmp],
                capture_output=True,
            )  # fmt: skip
            found = list(Path(tmp).glob("*.json"))
            if not found:
                continue
            reg = registration(json.loads(found[0].read_text(encoding="utf-8")))
        rows.append(
            {
                "url": RUN_URL.format(repo=REPO, run=r["databaseId"], job=job["id"]),
                "commit": r["headSha"][:7],
                "date": r["createdAt"][:10],
                "job": job["conclusion"],
                **reg,
            }
        )
    return rows


def render(rows: list[dict]) -> str:
    landed = sum(r["landed"] for r in rows)
    tried = sum(r["tried"] for r in rows)
    first = sum(a == 1 for r in rows for a in r["attempts"])
    out = [
        "# Registration through a 300 ms-RTT link: every CI run",
        "",
        "The permanent CI test (`remote-link` job in `.github/workflows/real-mode.yml`) runs",
        "`lnl parity basic` against the official localnet through `tools/delay_proxy.py`",
        "(150 ms each way). Generated from the Actions history by",
        "`scripts/remote_link_history.py`; cancelled runs upload no report and aren't listed.",
        "",
        f"**Miner registrations landed: {landed} of {tried}, {first} on the first attempt,"
        f" across {len(rows)} runs.** Before the fix, 0 of 20 shielded registrations landed",
        "through the codespace link ([investigation](registration_investigation.md)).",
        "",
        "| Run | Date | Commit | Registration | Attempts | Parity | Job |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        out.append(
            f"| [run]({r['url']}) | {r['date']} | `{r['commit']}` | {r['landed']}/{r['tried']} "
            f"| {', '.join(map(str, r['attempts']))} | {r['parity']} | {r['job']} |"
        )
    differ = [r for r in rows if r["parity"] != "PARITY"]
    if differ:
        out += ["", "Runs where parity found a difference:"]
        for r in differ:
            diffs = ", ".join(r["differences"]) or "none"
            out.append(
                f"- `{r['commit']}` (job {r['job']}): registration {r['landed']}/{r['tried']}; "
                f"differences: {diffs}"
            )
        out += [
            "",
            "Until `8629b3b` the job piped parity into `tee` without `pipefail`, so it passed",
            "even when parity found a difference. `8629b3b` added `pipefail`, and `06df185`",
            "fixed the bonds difference (observation reads pinned to one block).",
        ]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    text = render(collect())
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(text, encoding="utf-8")
    print(text)
