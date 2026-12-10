"""Build the landing page: site/index.html + site/transcript.json + site/evidence.json -> OUT/.

    python scripts/build_site.py _site

The transcript is inserted twice: as plain text (readable without JavaScript and by screen
readers) and as JSON for the typing animation. Evidence rows come from site/evidence.json;
each must link to the run or file that proves it. Refuses to build a page with an external
script, stylesheet or font, or with a placeholder left unfilled.
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


def transcript_text(t: dict) -> str:
    parts = []
    for e in t["entries"]:
        parts.append(
            f'<span class="p">$ </span>{html.escape(e["cmd"])}\n{html.escape(e["output"])}\n'
        )
    return "".join(parts).rstrip("\n")


def link(url: str, text: str) -> str:
    return f'<a href="{html.escape(url)}">{html.escape(text)}</a>'


def evidence_rows(rows: list[dict]) -> str:
    out = []
    for r in rows:
        urls = [r.get("link", "")] + [m["link"] for m in r.get("more", [])]
        if not all(u.startswith("https://") for u in urls):
            raise SystemExit(f"evidence row without a link: {r}")
        more = "".join(f" ({link(m['link'], m['text'])})" for m in r.get("more", []))
        out.append(
            f'      <tr><td class="n">{link(r["link"], r["number"])}</td>'
            f"<td>{html.escape(r['shows'])}{more}</td></tr>"
        )
    return "\n".join(out)


def commit_link(t: dict, text: str) -> str:
    url = f"https://github.com/Paulo-byt/localnet-lite/commit/{html.escape(t['commit'])}"
    return f'<a href="{url}">{text}</a>'


def fork_caption(t: dict) -> str:
    """The hero replay's one line; "Real output" links the commit it was recorded at."""
    machine = html.escape(t["machine"])
    return f"{commit_link(t, 'Real output')} from {machine}; only the waiting is sped up."


def caption(t: dict) -> str:
    """The first-session replay: where it came from, and what could confuse a reader."""
    short = f"<code>{html.escape(t['commit'][:7])}</code>"
    if t.get("run_url"):
        where = f"Recorded by CI on {html.escape(t['os'])}, at commit {commit_link(t, short)}"
        where += f" ({link(t['run_url'], 'the run')})."
    else:
        where = f"Recorded on {html.escape(t['machine'])}, at commit {commit_link(t, short)}."
    out = [where]
    cmds = [e["cmd"] for e in t["entries"]]
    if any(c.startswith("lnl scenario run") for c in cmds) and "lnl status" in cmds:
        out.append(
            "<code>lnl scenario run</code> uses its own temporary chain, so its subnet isn't "
            "in <code>lnl status</code>, which shows the chain process alone (a chain, a miner "
            "and a validator together use about 170&nbsp;MB)."
        )
    doctor = next((e["output"] for e in t["entries"] if e["cmd"] == "lnl doctor"), "")
    if re.search(r"Docker\s*[│|]\s*found", doctor):
        out.append("Docker is installed on this machine, but Lite never uses it.")
    return " ".join(out)


PAGES = ("index.html", "proof.html")  # the pitch, and the full evidence one click away
CHART = ROOT / "docs" / "evidence" / "mainnet_insights.svg"


def build(out: Path) -> Path:
    """Both pages, with the shared style and script inlined and the chart copied beside
    them (nothing is fetched from elsewhere). Returns the landing page's path."""
    t = json.loads((SITE / "transcript.json").read_text(encoding="utf-8"))
    ev = json.loads((SITE / "evidence.json").read_text(encoding="utf-8"))
    fork = json.loads((SITE / "transcript-fork.json").read_text(encoding="utf-8"))
    data = json.dumps({"entries": t["entries"]}).replace("</", "<\\/")
    fork_data = json.dumps({"entries": fork["entries"]}).replace("</", "<\\/")
    fills = {
        "<!--TRANSCRIPT-->": transcript_text(t),
        "<!--DATA-->": data,
        "<!--EVIDENCE-->": evidence_rows(ev),
        "<!--CAPTION-->": caption(t),
        "<!--FORK_TRANSCRIPT-->": transcript_text(fork),
        "<!--FORK_DATA-->": fork_data,
        "<!--FORK_CAPTION-->": fork_caption(fork),
        "<!--STYLE-->": (SITE / "style.css").read_text(encoding="utf-8").rstrip(),
        "<!--SCRIPT-->": (SITE / "replay.js").read_text(encoding="utf-8").rstrip(),
    }
    out.mkdir(parents=True, exist_ok=True)
    for name in PAGES:
        page = (SITE / name).read_text(encoding="utf-8")
        for key, value in fills.items():
            page = page.replace(key, value)
        left = re.findall(r"<!--[A-Z_]+-->", page)
        if left:
            raise SystemExit(f"{name}: unfilled placeholders: {left}")
        if re.search(
            r"<script[^>]+src=|<link[^>]+stylesheet|@import|@font-face|fonts\.googleapis", page
        ):
            raise SystemExit(f"{name}: external script, stylesheet or font in the page")
        (out / name).write_text(page, encoding="utf-8")
    # the chart as a real image beside the pages (the page's alt text sums it up once)
    (out / "mainnet-insights.svg").write_text(CHART.read_text(encoding="utf-8"), "utf-8")
    (out / "transcript.json").write_text(json.dumps(t, indent=2), encoding="utf-8")
    (out / "transcript-fork.json").write_text(json.dumps(fork, indent=2), encoding="utf-8")
    return out / "index.html"


if __name__ == "__main__":
    print(build(Path(sys.argv[1] if len(sys.argv) > 1 else "_site")))
