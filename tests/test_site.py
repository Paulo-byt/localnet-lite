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
    """The landing page, built (proof.html is built beside it)."""
    return build_site.build(tmp_path / "_site").read_text(encoding="utf-8")


def proof(tmp_path) -> str:
    build_site.build(tmp_path / "_site")
    return (tmp_path / "_site" / "proof.html").read_text(encoding="utf-8")


def visible_words(page: str) -> int:
    """Words a reader sees in <main>, the code blocks included, the terminal replays not."""
    body = page[page.index("<main") : page.index("</main>")]
    body = re.sub(r'<pre class="term[^"]*"[^>]*>.*?</pre>', "", body, flags=re.S)
    return len(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def transcript() -> dict:
    return json.loads((ROOT / "site" / "transcript.json").read_text(encoding="utf-8"))


def test_transcript_is_a_real_windows_session_with_no_personal_paths() -> None:
    t = transcript()
    assert re.fullmatch(r"[0-9a-f]{40}", t["commit"])
    assert t["os"].startswith("Windows") and t["machine"]
    assert [e["cmd"] for e in t["entries"]] == load_script("capture_transcript").COMMANDS
    assert all(e["exit"] == 0 for e in t["entries"])
    text = json.dumps(t)
    assert not re.search(r"(?i)\\\\Users\\\\|/home/|/Users/", text), "personal path"
    # the order that keeps it readable: status before the scenario's own temporary chain
    cmds = [e["cmd"] for e in t["entries"]]
    assert cmds.index("lnl status") < cmds.index("lnl scenario run scenarios/basic.yaml")


def test_caption_names_the_machine_and_explains_what_could_confuse(tmp_path) -> None:
    page = proof(tmp_path)  # the first-session replay lives on the evidence page
    t = transcript()
    assert t["machine"] in page and t["commit"][:7] in page
    assert "its own temporary chain" in page  # scenario netuid vs lnl status
    assert "chain process alone" in page and "about 170&nbsp;MB" in page  # RSS labels


def test_install_is_compact_and_the_wheel_details_live_in_the_quickstart(tmp_path) -> None:
    page = built(tmp_path)
    blocks = re.findall(r'<pre class="code wrap">(.*?)</pre>', page, re.S)
    assert len(blocks) == 2  # Windows and macOS/Linux, side by side (their URLs can't break)
    assert "pre.wrap { white-space: pre-wrap; overflow-wrap: anywhere; }" in page
    assert "gh attestation verify" not in page and "3bda415a" not in page
    quick = (ROOT / "docs" / "QUICKSTART.md").read_text(encoding="utf-8")
    assert "3bda415aaf96642b35415aa1352bb264d661965e56a2d17f0fe1605e1a67205b" in quick
    assert "gh attestation verify" in quick and "windows-wheel.yml" in quick


def test_page_has_no_external_scripts_styles_fonts_or_trackers(tmp_path) -> None:
    page = built(tmp_path) + proof(tmp_path)
    assert not re.search(r"<script[^>]+src=", page)
    assert not re.search(r"<link[^>]+(stylesheet|preconnect|font)", page)
    assert "@import" not in page and "@font-face" not in page
    for tracker in ("google-analytics", "googletagmanager", "plausible", "gtag(", "analytics"):
        assert tracker not in page.lower()


def test_page_content(tmp_path) -> None:
    page = built(tmp_path)
    for needed in (
        "git clone https://github.com/Paulo-byt/localnet-lite",
        "uv run lnl up",
        'uv pip install "localnet-lite[sdk]" --only-binary bittensor-core',
        "releases/expanded_assets/bittensor-core-0.1.24-win_amd64-r10",
        "docs/LIMITATIONS.md",
        "https://codespaces.new/Paulo-byt/localnet-lite",
        "https://github.com/Paulo-byt/localnet-lite",
        'name="viewport"',
        '<html lang="en">',
        "prefers-reduced-motion",
        'href="proof.html"',
    ):
        assert needed in page, needed
    t = transcript()
    evidence = proof(tmp_path)
    for e in t["entries"]:  # readable without JavaScript
        assert f'<span class="p">$ </span>{e["cmd"]}' in evidence
    assert t["commit"][:7] in evidence


def test_the_landing_page_is_a_short_pitch_in_order(tmp_path) -> None:
    page = built(tmp_path)
    words = visible_words(page)
    assert 450 <= words <= 850, words
    heads = re.findall(r"<h2>(.*?)</h2>", page)
    assert heads == [
        "Fork a real subnet, warp ahead, ask why",
        "How incentive is distributed on mainnet",
        "Fits your workflow",
        "Proof",
        "Install",
    ]
    strip = page[page.index('<ul class="strip">') :]
    strip = strip[: strip.index("</ul>")]
    links = re.findall(r'<li><a href="(https://[^"]+)"><b>', strip)
    assert 5 <= len(links) <= 6, links
    # the insights chart is a real image beside the page, and its breakdown isn't repeated
    assert '<img src="mainnet-insights.svg"' in page and "22,291" not in page
    assert (tmp_path / "_site" / "mainnet-insights.svg").read_text("utf-8").startswith("<svg")
    assert "<table>" not in page  # the full evidence table is one click away


def test_every_evidence_number_links_to_its_proof(tmp_path) -> None:
    rows = json.loads((ROOT / "site" / "evidence.json").read_text(encoding="utf-8"))
    own = ("https://github.com/Paulo-byt/", "https://pypi.org/project/localnet-lite/")
    assert rows and all(r["link"].startswith(own) for r in rows)
    assert any(r["link"] == "https://pypi.org/project/localnet-lite/" for r in rows)
    page = proof(tmp_path)  # every row of the full table, on its own page
    for r in rows:
        for url in [r["link"]] + [m["link"] for m in r.get("more", [])]:
            assert f'href="{url}"' in page
    assert "real-mode.yml" in page
    landing = built(tmp_path)
    for needed in ("real-mode.yml", "#1-the-problem", "#d9-measured-lite-ram"):
        assert needed in landing, needed  # the hero's claims link to their proof


def test_html_is_well_formed(tmp_path) -> None:
    for page in (built(tmp_path), proof(tmp_path)):
        check_well_formed(page)


def check_well_formed(page: str) -> None:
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


def test_the_hero_replays_a_real_fork_warp_why_session(tmp_path) -> None:
    """The hero terminal: demo.ps1 -Fork's commands, recorded on the Windows laptop."""
    fork = json.loads((ROOT / "site" / "transcript-fork.json").read_text(encoding="utf-8"))
    assert fork["flow"] == "fork" and fork["os"].startswith("Windows")
    assert [e["cmd"] for e in fork["entries"]] == load_script("capture_transcript").FORK_COMMANDS
    assert all(e["exit"] == 0 for e in fork["entries"])
    text = json.dumps(fork)
    assert not re.search(r"(?i)\\Users\\|/home/|/Users/", text), "personal path"
    assert "replays exactly" in text and "Warped 361 blocks" in text
    page = built(tmp_path)
    hero = page[: page.index("<h2>")]  # everything above the first section
    assert "only the waiting is sped up." in hero and fork["commit"] in hero
    assert 'data-transcript="fork-data"' in hero
    for button in ("Install (PyPI)", "Quickstart", "GitHub", "Try in GitHub Codespaces"):
        assert f">{button}</a>" in hero, button
    assert "LIMITATIONS.md" not in hero  # one click away, in Proof and the footer instead
    footer = page[page.index("<footer>") :]
    assert "LIMITATIONS.md" in footer and "Hackathon disclosure" in footer
    assert "29&nbsp;Nov 2026" in footer and "Claude Code" in footer
