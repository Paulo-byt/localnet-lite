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


def caption(t: dict) -> str:
    """Where the transcript came from, and what a reader needs to read it right."""
    commit = (
        f'commit <a href="https://github.com/Paulo-byt/localnet-lite/commit/'
        f'{html.escape(t["commit"])}"><code>{html.escape(t["commit"][:7])}</code></a>'
    )
    if t.get("run_url"):
        where = (
            f"recorded by CI on {html.escape(t['os'])} ({commit}, {link(t['run_url'], 'the run')})"
        )
    else:
        os_ = "" if t["os"] in t["machine"] else f" ({html.escape(t['os'])})"
        where = f"recorded on {html.escape(t['machine'])}{os_}, at {commit}"
    out = [f"A real session {where}. Output is as recorded; only the waiting is sped up."]
    cmds = [e["cmd"] for e in t["entries"]]
    if any(c.startswith("lnl scenario run") for c in cmds):
        out.append(
            "<code>lnl scenario run</code> runs on its own temporary chain, so its subnet "
            "never appears in <code>lnl status</code>."
        )
    if "lnl status" in cmds:
        out.append(
            "The RSS in <code>lnl status</code> is the chain process alone; a chain, a miner "
            "and a validator together use about 170&nbsp;MB."
        )
    doctor = next((e["output"] for e in t["entries"] if e["cmd"] == "lnl doctor"), "")
    if re.search(r"Docker\s*[│|]\s*found", doctor):
        out.append(
            "Docker happens to be installed on this machine: doctor only reports it, and Lite "
            "never uses it."
        )
    return " ".join(out)


def build(out: Path) -> Path:
    page = (SITE / "index.html").read_text(encoding="utf-8")
    t = json.loads((SITE / "transcript.json").read_text(encoding="utf-8"))
    ev = json.loads((SITE / "evidence.json").read_text(encoding="utf-8"))
    data = json.dumps({"entries": t["entries"]}).replace("</", "<\\/")
    fills = {
        "<!--TRANSCRIPT-->": transcript_text(t),
        "<!--DATA-->": data,
        "<!--EVIDENCE-->": evidence_rows(ev),
        "<!--CAPTION-->": caption(t),
        # the mainnet insights chart, inlined: nothing on the page is fetched from elsewhere
        "<!--INSIGHTS_CHART-->": (ROOT / "docs" / "evidence" / "mainnet_insights.svg")
        .read_text(encoding="utf-8")
        .strip(),
    }
    for key, value in fills.items():
        page = page.replace(key, value)
    left = re.findall(r"<!--[A-Z_]+-->", page)
    if left:
        raise SystemExit(f"unfilled placeholders: {left}")
    if re.search(
        r"<script[^>]+src=|<link[^>]+stylesheet|@import|@font-face|fonts\.googleapis", page
    ):
        raise SystemExit("external script, stylesheet or font in the page")
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(page, encoding="utf-8")
    (out / "transcript.json").write_text(json.dumps(t, indent=2), encoding="utf-8")
    return out / "index.html"


if __name__ == "__main__":
    print(build(Path(sys.argv[1] if len(sys.argv) > 1 else "_site")))
