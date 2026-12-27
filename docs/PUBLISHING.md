# Publishing localnet-lite to PyPI

Publishing uses PyPI **trusted publishing**. The workflow `.github/workflows/publish-pypi.yml`
proves it is this repository through GitHub's OIDC token, so no API token is stored anywhere.
It runs only when you start it by hand, and defaults to **TestPyPI**.

**Status (4 Dec):** 0.1.0 is on TestPyPI (<https://test.pypi.org/project/localnet-lite/0.1.0/>,
publish run 47417095039). It installed as step 3 says on Linux, Windows and macOS (run
47417475487) and on the Windows laptop. **0.1.0 is on PyPI**
(<https://pypi.org/project/localnet-lite/>, publish run 47423288981, with a provenance
attestation for each file) and installs from PyPI alone on all three OSes (run 47425723913).

**Status (5 Dec):** 0.1.1 is on TestPyPI (<https://test.pypi.org/project/localnet-lite/0.1.1/>,
publish run 47475895813) and installed as step 3 says on Linux and macOS with Python 3.11,
3.12 and 3.13, and on Windows with 3.13 (run 47475984918). **0.1.1 is on PyPI** (publish run
47480555265, an attestation for each file) and installs from PyPI alone on all 7
Python/OS jobs (run 47480860855).

**Status (5 Dec, later):** 0.2.0 is on TestPyPI (<https://test.pypi.org/project/localnet-lite/0.2.0/>,
publish run 47511884410, from `2c5a0d6`). It installed on all 7 Python/OS jobs (run
47511967708); two Ubuntu jobs found it on their second try, waiting out a stale index copy
without a re-run. It is not on PyPI yet.

A runner's copy of an index can list only the previous version for minutes after an upload
(it happened on both runs above, and each needed a re-run). **Install from the index** now
waits it out itself: up to 50 tries, 30 s apart, with pip's cache off. A version that isn't
installable after that is a real failure; don't bump the version for a stale index.

## 0. bittensor-core is pinned (D22)

`bittensor` depends on `bittensor-core` without an exact version. So the `sdk` extra pins
`bittensor-core` exactly too (the versions are in `pyproject.toml` only; D22, D28): the
version CI tests on every OS, and the one with this project's attested Windows wheel. On
Windows the install still needs `--find-links` to that wheel's release, and
`--only-binary bittensor-core` so that nothing is ever compiled. The nightly Upstream watch
says when a newer bittensor-core is out, and whether its Windows wheel builds.

**When a release moves the pinned bittensor-core (0.4.0: 0.1.14 → 0.1.24),** the public docs
keep the old Windows release until the new version is on PyPI, because PyPI's current
release still needs the old core. In one commit, right after the PyPI publish:

1. README (install line, `readme` block, the Windows build's release row in the evidence
   table), `site/index.html`, and QUICKSTART's `quickstart` block and wheel note: the r5
   release → r10, the 0.1.14 wheel and its SHA-256 → 0.1.24's, and QUICKSTART's note says the
   wheel's two recorded changes (D29).
2. `tests/test_docs.py`: `DOCS_FIND_LINKS` back to `FIND_LINKS`; `tests/test_site.py`: the
   release and SHA-256 it expects.
3. `.github/workflows/fresh-user.yml`: `DOCS_AS_PUBLISHED_ON_WINDOWS` to `"false"`.

Then wait for every workflow on that commit to pass, and run **Install from the index** with
index `pypi`.

## 1. Register the trusted publishers (once, in a browser)

Do this on **both** sites, logged in as the account that should own the project.

**TestPyPI:** <https://test.pypi.org/manage/account/publishing/>, under "Add a new pending
publisher", choose GitHub, and fill in:

| Field | Value |
|---|---|
| PyPI project name | `localnet-lite` |
| Owner | `Paulo-byt` |
| Repository name | `localnet-lite` |
| Workflow name | `publish-pypi.yml` |
| Environment name | `testpypi` |

**PyPI:** <https://pypi.org/manage/account/publishing/>, with the same values except
**Environment name: `pypi`**.

A pending publisher reserves nothing until the first upload. If someone registers the name
first, the pending publisher stops working (the name was free on 2 Dec).

## 2. Protect the real index (recommended, once)

On GitHub: repository **Settings → Environments**. The `testpypi` and `pypi` environments
appear after the first run that uses them, or you can create them now. Open **`pypi`** and add
yourself under **Required reviewers**. Then a run to the real PyPI waits for your approval
before anything is uploaded.

## 3. Dry run on TestPyPI

1. GitHub → **Actions** → **Publish to PyPI** → **Run workflow**, branch `main`, index
   **`testpypi`** (the default) → Run.
2. The `build` job builds the sdist and wheel, runs `twine check --strict`, and installs the
   wheel in a clean venv: `lnl --version`, `doctor`, `new subnet`, `up`, `status`, `down`.
   The `publish` job then uploads to TestPyPI through OIDC.
3. Check it installs from TestPyPI. Take **only `localnet-lite` itself** from TestPyPI, with
   `--no-deps` and the exact version, then its dependencies from PyPI alone. Never add
   TestPyPI as an extra index: anyone can upload a package there under any free name, so
   `--extra-index-url https://test.pypi.org/simple/` would let a TestPyPI package stand in for
   a real dependency (dependency confusion). Replace `0.1.0` with the version you published.

```bash
uv venv --seed --python 3.13 /tmp/lnl-test && . /tmp/lnl-test/bin/activate
# 1) the package alone, from TestPyPI only
pip install --no-deps --index-url https://test.pypi.org/simple/ "localnet-lite==0.1.0"
# 2) its dependencies, from PyPI only (localnet-lite 0.1.0 is already installed, so pip
#    fetches nothing named localnet-lite here)
pip install "localnet-lite[sdk]==0.1.0" --only-binary bittensor-core
lnl --version && lnl doctor
```

On Windows (PowerShell), step 2 also takes this project's attested `bittensor-core` wheel:

```powershell
uv venv --seed --python 3.13 $env:TEMP\lnl-test; & $env:TEMP\lnl-test\Scripts\Activate.ps1
pip install --no-deps --index-url https://test.pypi.org/simple/ "localnet-lite==0.1.0"
pip install "localnet-lite[sdk]==0.1.0" --only-binary bittensor-core `
  --find-links https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/bittensor-core-0.1.24-win_amd64-r10
lnl --version; lnl doctor
```

`--find-links` points at this repository's own GitHub release, not a package index anyone
can publish to, and `--only-binary bittensor-core` rules out source builds. (`uv venv --seed`
makes the venv with pip in it; `py -3.13` finds only a python.org install, not uv's.)

CI runs the same check on Linux, Windows and macOS, on clean runners with no checkout:
**Actions → Install from the index → Run workflow**, index `testpypi`, the version. The
workflow (`index-install.yml`) then runs `lnl --version`, `doctor`, `new subnet`,
`scenario run`, `up`, `status` and `down`.

The workflow's own check (step 2 above, the `build` job) installs the wheel it just built from
`dist/`, with its dependencies from PyPI's default index only, so it has no such exposure.
Stop here. Publishing to the real PyPI is the same workflow with index **`pypi`**. A version
can never be re-uploaded, so bump `version` in `pyproject.toml` for each release.

## 4. After the first PyPI release

Done: the README, QUICKSTART and the landing page install `"localnet-lite[sdk]"` from PyPI,
with `--only-binary bittensor-core` and, on Windows, `--find-links`. Fresh-user CI still
substitutes the wheel built from the commit under test (`SPEC` in
`scripts/run_doc_commands.py`), and its `pip-git` job keeps the README's spec for unreleased
changes (`@ git+https://...`) working. Then run **Install from the index** with index `pypi`
and the released version.
