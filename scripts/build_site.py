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

SITE = Path(__file__).resolve().parents[1] / "site"


def transcript_text(t: dict) -> str:
    parts = []
    for e in t["entries"]:
        parts.append(
            f'<span class="p">$ </span>{html.escape(e["cmd"])}\n{html.escape(e["output"])}\n'
        )
    return "".join(parts).rstrip("\n")


def evidence_rows(rows: list[dict]) -> str:
    out = []
    for r in rows:
        if not r.get("link", "").startswith("https://"):
            raise SystemExit(f"evidence row without a link: {r}")
        out.append(
            f'      <tr><td class="n"><a href="{html.escape(r["link"])}">'
            f"{html.escape(r['number'])}</a></td><td>{html.escape(r['shows'])}</td></tr>"
        )
    return "\n".join(out)


def build(out: Path) -> Path:
    page = (SITE / "index.html").read_text(encoding="utf-8")
    t = json.loads((SITE / "transcript.json").read_text(encoding="utf-8"))
    ev = json.loads((SITE / "evidence.json").read_text(encoding="utf-8"))
    data = json.dumps({"entries": t["entries"]}).replace("</", "<\\/")
    fills = {
        "<!--TRANSCRIPT-->": transcript_text(t),
        "<!--DATA-->": data,
        "<!--EVIDENCE-->": evidence_rows(ev),
        "<!--COMMIT-->": html.escape(t["commit"]),
        "<!--SHORT-->": html.escape(t["commit"][:7]),
        "<!--RUN_URL-->": html.escape(
            t.get("run_url") or "https://github.com/Paulo-byt/localnet-lite/actions"
        ),
        "<!--OS-->": html.escape(t["os"]),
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
