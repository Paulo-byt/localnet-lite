"""The docs can't drift: every error message is in TROUBLESHOOTING.md, the quickstart blocks
exist and run (fresh-user CI), and relative links resolve (C)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
TROUBLESHOOTING = (ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8")

_spec = importlib.util.spec_from_file_location("rdc", ROOT / "scripts" / "run_doc_commands.py")
rdc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rdc)

# raise sites whose messages a user can see
RAISE = re.compile(
    r"raise (?:RealModeError|ScenarioError|ScaffoldError|RuntimeError|ValueError|"
    r"bt\.RpcConnectionError|SystemExit|DevKeysNotAllowed)\(\s*f?([\"'])(.+?)\1",
    re.S,
)
# Programmer errors no CLI path can trigger (checked here so new ones are a conscious choice).
INTERNAL = (
    "backend must be 'lite' or 'real'",
    "not enough data",  # lite/crv3.py: a short SCALE payload, always caught (the commit is skipped)
)
PRINTS = re.compile(r"\[(?:red|yellow)\]([^\[\"]{12,})")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("`", "").replace("\\n", " ")).lower()


def fragments(text: str) -> list[str]:
    """The literal parts of a message that a reader would search for (12+ characters)."""
    parts = re.split(r"\{[^}]*\}?", text)
    return [p.strip(" :;,.()") for p in parts if len(p.strip(" :;,.()")) >= 12]


def messages() -> list[tuple[str, str]]:
    out = []
    for path in sorted((ROOT / "src" / "localnet_lite").rglob("*.py")):
        if "lite/server.py" in path.as_posix():  # wire-level errors, shown via lnl-state error
            continue
        src = path.read_text(encoding="utf-8")
        for _q, msg in RAISE.findall(src):
            out += [(path.name, f) for f in fragments(msg)][:1]
        for msg in PRINTS.findall(src):
            out += [(path.name, f) for f in fragments(msg)][:1]
    return out


@pytest.mark.parametrize(("where", "fragment"), messages())
def test_every_error_message_is_in_troubleshooting(where, fragment) -> None:
    if fragment.startswith(INTERNAL):
        pytest.skip("internal programmer error, not user-facing")
    assert norm(fragment) in norm(TROUBLESHOOTING), f"{where}: {fragment!r} not documented"


QUICKSTART = (ROOT / "docs" / "QUICKSTART.md").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
FRESH_USER = (ROOT / ".github" / "workflows" / "fresh-user.yml").read_text(encoding="utf-8")
FIND_LINKS = re.search(r"FIND_LINKS: (\S+)", FRESH_USER).group(1)
# The docs install the release on PyPI. Until 0.4.0 is published there, that's 0.3.4, which
# needs bittensor-core 0.1.14 (release r5), while the code under test needs 0.1.24 (r10, in
# FIND_LINKS). The docs move to FIND_LINKS in the publish step (PUBLISHING.md), and this
# constant goes back to FIND_LINKS with them.
DOCS_FIND_LINKS = (
    "https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/"
    "bittensor-core-0.1.14-win_amd64-r5"
)


def test_the_clone_steps_fetch_the_core_wheel_the_checkout_pins() -> None:
    # A clone installs this checkout's pin, not the release on PyPI, so its Windows steps must
    # download the wheel for the pinned bittensor-core from FIND_LINKS's release.
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    core = re.search(r'"bittensor-core==([^"]+)"', pyproject).group(1)
    (clone,) = rdc.blocks(QUICKSTART, "powershell", "clone")
    release = FIND_LINKS.rsplit("/", 1)[1]
    assert f'releases/download/{release}"' in clone
    assert f'$wheel = "bittensor_core-{core}-cp310-abi3-win_amd64.whl"' in clone
    assert f"wheels/bittensor_core-{core}-cp310-abi3-win_amd64.whl" in README  # its attestation


def commands(block: str) -> list[str]:
    """A block's commands: continuation lines (indented) belong to the line above."""
    return [ln for ln in block.splitlines() if ln.strip() and not ln[0].isspace()]


@pytest.mark.parametrize("shell", ["powershell", "bash"])
def test_quickstart_has_runnable_blocks_for_both_shells(shell) -> None:
    main = "\n".join(rdc.blocks(QUICKSTART, shell, "quickstart"))
    for step in ("lnl doctor", "lnl up", "lnl new subnet", "my_subnet.validator", "pytest"):
        assert step in main, (shell, step)
    # the chain's state lives in the folder `lnl up` ran in (.lnl), so start it in the project
    assert main.index("cd my-subnet") < main.index("lnl up"), shell
    clone = "\n".join(rdc.blocks(QUICKSTART, shell, "clone"))
    for step in ("git clone", "uv run lnl up", "reference_subnet.validator", "lnl new subnet"):
        assert step in clone, (shell, step)


@pytest.mark.parametrize("shell", ["powershell", "bash"])
def test_readme_quickstart_is_three_commands(shell) -> None:
    (block,) = rdc.blocks(README, shell, "readme")
    assert len(commands(block)) == 3
    (clone,) = rdc.blocks(README, shell, "readme-clone")
    assert len(commands(clone)) == 3
    assert "codespaces.new/Paulo-byt/localnet-lite" in README and "LIMITATIONS.md" in README


@pytest.mark.parametrize("doc", ["README", "QUICKSTART"])
@pytest.mark.parametrize("shell", ["powershell", "bash"])
def test_install_is_one_binary_only_command_as_ci_tests_it(doc, shell) -> None:
    """The docs' install is the one the fresh-user `install` job runs: binaries only for
    bittensor-core (never a Rust build), and on Windows our release's wheel via --find-links."""
    body = "\n".join(rdc.blocks(README if doc == "README" else QUICKSTART, shell, doc.lower()))
    install = [c for c in commands(body.replace("`\n", " ")) if "localnet-lite[sdk]" in c]
    assert len(install) == 1, install
    assert rdc.SPEC in install[0] and "--only-binary bittensor-core" in install[0]
    assert "git+" not in install[0]  # from PyPI since the first release
    assert (f"--find-links {DOCS_FIND_LINKS}" in install[0]) == (shell == "powershell")
    assert "--only-binary bittensor-core" in FRESH_USER and "pip-git" in FRESH_USER


def test_runner_installs_the_wheel_under_test(tmp_path) -> None:
    md = f"```bash quickstart\nuv pip install {rdc.SPEC} --only-binary bittensor-core\n```\n"
    wheel = tmp_path / "localnet_lite-0.1.0-py3-none-any.whl"
    text = rdc.script(md, "bash", "quickstart", None, str(wheel))
    assert f'"{wheel.resolve().as_posix()}[sdk]" --only-binary bittensor-core' in text
    assert "git+" not in text
    with pytest.raises(SystemExit):
        rdc.script("```bash quickstart\nlnl up\n```\n", "bash", "quickstart", None, str(wheel))


def test_runner_clones_the_commit_under_test() -> None:
    md = "```bash quickstart\ngit clone https://github.com/Paulo-byt/localnet-lite\ncd x\n```\n"
    text = rdc.script(md, "bash", "quickstart", "/work/repo")
    assert text.startswith("set -euo pipefail")
    assert "git clone /work/repo localnet-lite" in text
    ps = rdc.script(md.replace("bash", "powershell"), "powershell", "quickstart", None)
    assert "$PSNativeCommandUseErrorActionPreference = $true" in ps


LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_relative_links_resolve(doc) -> None:
    if doc.name == "PROPOSAL.md":  # frozen Checkpoint 1 submission
        pytest.skip("frozen")
    for target in LINK.findall(doc.read_text(encoding="utf-8")):
        if "://" in target or target.startswith("mailto:"):
            continue
        assert (doc.parent / target).exists(), f"{doc.name}: broken link {target}"


REPO_LINK = re.compile(
    r"\]\(https://github\.com/Paulo-byt/localnet-lite/(?:blob|tree)/main/([^)#\s]+)(?:#[^)]*)?\)"
)


def test_readme_links_work_on_the_pypi_page() -> None:
    """README.md is the package's PyPI description, where a relative link points at
    pypi.org and breaks: every link is absolute, and each one into this repository names a
    file that exists."""
    relative = [t for t in LINK.findall(README) if "://" not in t and not t.startswith("mailto:")]
    assert not relative, relative
    targets = REPO_LINK.findall(README)
    assert targets
    for target in targets:
        assert (ROOT / target).exists(), f"README.md: broken link {target}"


def test_publishing_never_mixes_testpypi_with_another_index() -> None:
    """Phase 8B: the TestPyPI checks take only localnet-lite from TestPyPI (--no-deps), and
    its dependencies from PyPI alone: no --extra-index-url, so no dependency confusion."""
    text = (ROOT / "docs" / "PUBLISHING.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```\w*\n(.*?)```", text, re.S)
    assert blocks
    code = "\n".join(blocks)
    assert "--extra-index-url" not in code
    for line in code.replace("`\n", " ").replace("\\\n", " ").splitlines():
        if "test.pypi.org" in line:
            assert "--no-deps" in line and "localnet-lite==" in line, line
    for name in ("publish-pypi.yml", "index-install.yml"):
        workflow = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        assert "--extra-index-url" not in workflow, name
        for line in workflow.splitlines():
            if "test.pypi.org/simple" in line and not line.lstrip().startswith("#"):
                assert "--no-deps" in line and "localnet-lite==" in line, (name, line)


def test_index_install_runs_the_publishing_commands() -> None:
    """index-install.yml (CI's check of a published version) installs the way PUBLISHING.md
    tells a person to: the same venv, the same two pip commands, on all three OSes."""
    text = (ROOT / "docs" / "PUBLISHING.md").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "index-install.yml").read_text(encoding="utf-8")
    assert (
        "uv venv --seed --python 3.13" in text and 'uv venv -q --seed --python "$PYV"' in workflow
    )
    # py -3.13 finds only a python.org install, not uv's (the Windows laptop has only uv's)
    assert "py -3.13" not in "\n".join(re.findall(r"```\w*\n(.*?)```", text, re.S))
    for cmd in (
        'pip install --no-deps --index-url https://test.pypi.org/simple/ "localnet-lite==',
        'pip install "localnet-lite[sdk]==',
    ):
        assert cmd in text and cmd in workflow, cmd
    assert "--only-binary bittensor-core $LINKS" in workflow
    # Phase 8C: a stale index copy is waited out (about 25 minutes), not re-run by hand
    tries = int(re.search(r"TRIES=(\d+); WAIT=(\d+)", workflow).group(1))
    wait = int(re.search(r"TRIES=(\d+); WAIT=(\d+)", workflow).group(2))
    assert tries * wait >= 20 * 60
    assert workflow.count("until_installed pip install") == 2
    assert workflow.count("--no-cache-dir") == 2
    assert f"FIND_LINKS: {FIND_LINKS}" in workflow
    assert "actions/checkout" not in workflow
    for os_ in ("ubuntu-latest", "windows-latest", "macos-latest"):
        assert os_ in workflow


# jobs whose matrix comes from .github/ci_matrix.json (Phase 8D: macOS's full set nightly)
PLANNED = {("ci.yml", "test"): "test", ("ci.yml", "sdk-extra"): "sdk-extra",
           ("fresh-user.yml", "install"): "fresh-user-install"}  # fmt: skip


def _matrix_pythons(workflow: str, job: str, which: str = "full") -> set[tuple[str, str]]:
    """The (os, python) pairs a job's matrix runs: the product, plus its include entries;
    for a planned job, the `full` (or `push`) set in .github/ci_matrix.json."""
    import itertools
    import json

    import yaml

    if (workflow, job) in PLANNED:
        m = json.loads((ROOT / ".github" / "ci_matrix.json").read_text(encoding="utf-8"))
        sets = ("push", "macos") if which == "push" else (which,)  # every push runs both
        return {(i["os"], i["python"]) for s in sets for i in m[PLANNED[(workflow, job)]][s]}
    m = yaml.safe_load((ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))
    matrix = m["jobs"][job]["strategy"]["matrix"]
    pairs = set(itertools.product(matrix["os"], matrix["python"]))
    pairs |= {(i["os"], i["python"]) for i in matrix.get("include", [])}
    return pairs


@pytest.mark.parametrize("key", sorted(PLANNED))
def test_every_push_still_covers_each_os_and_linux_each_python(key) -> None:
    """Every push runs macOS (on 3.13, in the macOS workflow) and every Python on Linux;
    only macOS's other Pythons wait for the nightly full set (docs/CI.md)."""
    pairs = _matrix_pythons(*key, which="push")
    assert ("macos-latest", "3.13") in pairs
    assert {("ubuntu-latest", py) for py in ("3.11", "3.12", "3.13")} <= pairs
    assert {py for os_, py in pairs if os_ == "macos-latest"} == {"3.13"}


@pytest.mark.parametrize(
    ("workflow", "job"),
    [
        ("ci.yml", "test"),
        ("ci.yml", "sdk-extra"),
        ("fresh-user.yml", "install"),
        ("index-install.yml", "install"),
    ],
)
def test_ci_covers_every_python_the_package_allows(workflow, job) -> None:
    """D23: 3.11 to 3.13 on Linux and macOS, 3.13 only on Windows, each one run in CI."""
    pairs = _matrix_pythons(workflow, job)
    for os_ in ("ubuntu-latest", "macos-latest"):
        for py in ("3.11", "3.12", "3.13"):
            assert (os_, py) in pairs, (workflow, job, os_, py)
    windows = {py for os_, py in pairs if os_ == "windows-latest"}
    assert windows <= {"3.13"}, windows


def test_the_readme_discloses_what_predates_or_isnt_ours() -> None:
    """The hackathon disclosure: first commit, the ported runtime and its commit, what we use
    but didn't write with licences, and the AI assistance."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    sec = text[text.index("## Hackathon disclosure") : text.index("## License")]
    for needed in ("e8a1beb", "29 Nov 2026", "27 Nov 2026", "RaoFoundation/subtensor",
                   "24e1fc7b", "Apache-2.0", "bittensor SDK", "bittensor-core",
                   "subtensor-localnet", "MIT", "BSD-3-Clause", "Claude Code"):  # fmt: skip
        assert needed in sec, needed
    # the README top is the hero the landing page shows (it is the PyPI page)
    top = text[: text.index("## Quick start")]
    site = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    for phrase in ("needs Docker or a Rust build",
                   "143 of 143 subnets, exactly (25 Dec 2026, spec 602)",
                   "133 of 133 on 5 Dec 2026, spec 498",
                   "Install (PyPI)", "Try in GitHub Codespaces"):  # fmt: skip
        assert phrase in top and phrase in site, phrase
