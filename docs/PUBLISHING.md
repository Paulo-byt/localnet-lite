# Publishing localnet-lite to PyPI

Publishing uses PyPI **trusted publishing**. The workflow `.github/workflows/publish-pypi.yml`
proves it is this repository through GitHub's OIDC token, so no API token is stored anywhere.
It runs only when you start it by hand, and defaults to **TestPyPI**. Nothing has been
published yet.

## 0. Before the first publish: one decision

`bittensor==11.3.7` depends on `bittensor-core` without an exact version. PyPI now has
`bittensor-core` 0.1.15, while this repository locks and tests 0.1.14, and only 0.1.14 has
our attested Windows wheel. So a plain `pip install localnet-lite[sdk]`:

- on Linux and macOS, installs core 0.1.15, a version CI never tested with this release;
- on Windows, tries to build 0.1.15 from source (Rust), unless the command says
  `--only-binary bittensor-core`, which the docs' install command does.

The clean fix is to pin `bittensor-core==0.1.14` in the `sdk` extra, next to the bittensor
pin. That changes the package's dependencies, so it's your call. If you make it, record it in
DECISIONS.md as rule c asks for the SDK pin. Until then the documented commands work, and
fresh-user CI shows which core each OS gets.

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
3. Check it installs from TestPyPI (its dependencies come from the real PyPI):

```bash
python -m venv /tmp/lnl-test && . /tmp/lnl-test/bin/activate
pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ \
  "localnet-lite[sdk]" --only-binary bittensor-core
lnl --version && lnl doctor
```

On Windows (PowerShell), add our release for `bittensor-core`:

```powershell
py -3.13 -m venv $env:TEMP\lnl-test; & $env:TEMP\lnl-test\Scripts\Activate.ps1
pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ `
  "localnet-lite[sdk]" --only-binary bittensor-core `
  --find-links https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/bittensor-core-0.1.14-win_amd64-r5
lnl --version; lnl doctor
```

Stop here. Publishing to the real PyPI is the same workflow with index **`pypi`**. A version
can never be re-uploaded, so bump `version` in `pyproject.toml` for each release.

## 4. After the first PyPI release

The README, QUICKSTART and the landing page install
`"localnet-lite[sdk] @ git+https://github.com/Paulo-byt/localnet-lite"` until then. Replace
that spec with `"localnet-lite[sdk]"` everywhere, and `GIT_SPEC` in
`scripts/run_doc_commands.py` with it, so fresh-user CI keeps substituting the wheel under
test. Keep `--only-binary bittensor-core` and the Windows `--find-links`.
