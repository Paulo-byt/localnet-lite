#!/usr/bin/env bash
# The Action's install step (action.yml): a venv of its own with localnet-lite[sdk], on PATH
# for the steps after it. From PyPI by default; on Windows bittensor-core comes from this
# repository's attested wheel releases (PyPI has no Windows wheel), as QUICKSTART installs it.
set -euo pipefail
venv="$RUNNER_TEMP/lnl-venv"
uv venv --seed --quiet --python "$PYV" "$venv"  # --seed: pip too, for your own installs
if [ "$RUNNER_OS" = Windows ]; then bin="$venv/Scripts"; else bin="$venv/bin"; fi
echo "$bin" >> "$GITHUB_PATH"
echo "VIRTUAL_ENV=$venv" >> "$GITHUB_ENV"
export VIRTUAL_ENV="$venv"
if [ -n "${PACKAGE:-}" ]; then
  req="$PACKAGE"
else
  # uses: Paulo-byt/localnet-lite@v0.3.0 installs 0.3.0
  if [ -z "${VERSION:-}" ] && [[ "${GITHUB_ACTION_REF:-}" =~ ^v([0-9]+\.[0-9]+\.[0-9]+)$ ]]; then
    VERSION="${BASH_REMATCH[1]}"
  fi
  req="localnet-lite[sdk]${VERSION:+==$VERSION}"
fi
args=(--only-binary bittensor-core)
if [ "$RUNNER_OS" = Windows ]; then
  repo="${GITHUB_ACTION_REPOSITORY:-}"
  repo="${repo:-Paulo-byt/localnet-lite}"
  tags="$(gh release list --repo "$repo" --exclude-drafts --limit 100 --json tagName \
          -q '.[].tagName' | grep '^bittensor-core-.*-win_amd64-' || true)"
  [ -n "$tags" ] || { echo "::error::no bittensor-core Windows wheel release in $repo"; exit 1; }
  for t in $tags; do args+=(--find-links "https://github.com/$repo/releases/expanded_assets/$t"); done
fi
echo "installing $req"
uv pip install --quiet "${args[@]}" "$req"
# GITHUB_PATH takes effect from the next step: check with the venv's own binaries here
"$bin/lnl" --version
"$bin/python" -c "import bittensor, importlib.metadata as m; print('bittensor', m.version('bittensor'))"
