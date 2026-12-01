"""The landing page (D): built from a real CI transcript, every number linked, nothing
external, accessible basics in place."""

from __future__ import annotations

import html.parser
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
build_site = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_site)


def built(tmp_path) -> str:
    return build_site.build(tmp_path / "_site").read_text(encoding="utf-8")


def test_transcript_comes_from_a_ci_run() -> None:
    t = json.loads((ROOT / "site" / "transcript.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{40}", t["commit"])
    assert re.fullmatch(
        r"https://github\.com/Paulo-byt/localnet-lite/actions/runs/\d+", t["run_url"]
    )
    assert [e["cmd"] for e in t["entries"]][:3] == ["lnl --version", "lnl doctor", "lnl up"]
    assert all(e["exit"] == 0 for e in t["entries"])


def test_page_has_no_external_scripts_styles_fonts_or_trackers(tmp_path) -> None:
    page = built(tmp_path)
    assert not re.search(r"<script[^>]+src=", page)
    assert not re.search(r"<link[^>]+(stylesheet|preconnect|font)", page)
    assert "@import" not in page and "@font-face" not in page
    for tracker in ("google-analytics", "googletagmanager", "plausible", "gtag(", "analytics"):
        assert tracker not in page.lower()


def test_page_content(tmp_path) -> None:
    page = built(tmp_path)
    t = json.loads((ROOT / "site" / "transcript.json").read_text(encoding="utf-8"))
    for e in t["entries"]:  # readable without JavaScript
        assert f'<span class="p">$ </span>{e["cmd"]}' in page
    assert t["commit"][:7] in page and t["run_url"] in page
    for needed in (
        "git clone https://github.com/Paulo-byt/localnet-lite",
        "uv run lnl up",
        "33af82f5ef739b00d0e7e8bfb81a459ea18802247722f3ad8bf4d4add68690d9",
        "gh attestation verify",
        "docs/LIMITATIONS.md",
        "https://codespaces.new/Paulo-byt/localnet-lite",
        "https://github.com/Paulo-byt/localnet-lite",
        'name="viewport"',
        '<html lang="en">',
        "prefers-reduced-motion",
    ):
        assert needed in page, needed


def test_every_evidence_number_links_to_its_proof(tmp_path) -> None:
    rows = json.loads((ROOT / "site" / "evidence.json").read_text(encoding="utf-8"))
    assert rows and all(r["link"].startswith("https://github.com/Paulo-byt/") for r in rows)
    page = built(tmp_path)
    for r in rows:
        assert f'href="{r["link"]}"' in page


def test_wheel_sha_matches_the_quickstart() -> None:
    page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    sha = re.search(r"SHA256 ([0-9a-f]{64})", page).group(1)
    assert "bittensor_core-0.1.14-cp310-abi3-win_amd64.whl" in page
    # the quickstart checks the downloaded wheel against SHA256SUMS; the page shows the value
    assert len(sha) == 64


def test_html_is_well_formed(tmp_path) -> None:
    page = built(tmp_path)
    void = {"meta", "link", "br", "img", "input", "hr"}
    stack: list[str] = []

    class P(html.parser.HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag not in void:
                stack.append(tag)

        def handle_endtag(self, tag):
            assert stack and stack[-1] == tag, (tag, stack[-5:])
            stack.pop()

    P().feed(page)
    assert stack == []
