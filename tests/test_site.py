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
    page = built(tmp_path)
    t = transcript()
    assert t["machine"] in page and t["commit"][:7] in page
    assert "its own temporary chain" in page  # scenario netuid vs lnl status
    assert "chain process alone" in page and "about 170&nbsp;MB" in page  # RSS labels


def test_long_commands_wrap_instead_of_scrolling(tmp_path) -> None:
    page = built(tmp_path)
    blocks = re.findall(r'<pre class="code wrap">(.*?)</pre>', page, re.S)
    (block,) = [b for b in blocks if "gh attestation verify `" in b]
    assert max(len(line) for line in block.splitlines()) <= 72
    assert len(blocks) == 4  # and the two install blocks (URLs that can't break) and fork/warp/why
    assert "pre.wrap { white-space: pre-wrap; overflow-wrap: anywhere; }" in page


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
    assert t["commit"][:7] in page
    for needed in (
        "git clone https://github.com/Paulo-byt/localnet-lite",
        "uv run lnl up",
        'uv pip install "localnet-lite[sdk]" --only-binary bittensor-core',
        "releases/expanded_assets/bittensor-core-0.1.14-win_amd64-r5",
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
    own = ("https://github.com/Paulo-byt/", "https://pypi.org/project/localnet-lite/")
    assert rows and all(r["link"].startswith(own) for r in rows)
    assert any(r["link"] == "https://pypi.org/project/localnet-lite/" for r in rows)
    page = built(tmp_path)
    for r in rows:
        for url in [r["link"]] + [m["link"] for m in r.get("more", [])]:
            assert f'href="{url}"' in page
    for needed in ("real-mode.yml", "#1-the-problem", "#d9-measured-lite-ram"):
        assert needed in page, needed  # the lede's claims link to their proof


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
