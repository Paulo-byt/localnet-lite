# Localnet Lite

Test a Bittensor subnet on an ordinary laptop, including 8 GB Windows machines, without Docker
and without building the Rust chain locally.

> Status: **Lite mode works** on Windows, macOS and Linux: `lnl up` / `lnl top` / `lnl down`,
> `localnet_lite.connect()`, and a reference subnet that runs end to end (about 168 MB for
> chain + miner + validator). Scenario files, `lnl scenario run` and `lnl parity` work; parity
> runs in CI against the official localnet image. `lnl up --real` (Codespaces) starts and the node is reachable from the laptop
> (130 s cold, 84 s warm), but registering a neuron through the codespace link doesn't work
> yet, so the reference subnet hasn't completed on a live codespace ([docs/REAL_MODE.md](docs/REAL_MODE.md)). A step-by-step demo:
> [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md). Built for the 2026 Bittensor Global Hackathon,
> Developer Tools & Infrastructure track.

## Modes

| Mode | What runs where | Goal |
|------|-----------------|------|
| **Lite** | A small simulated chain on your laptop, shared by your miner and validator processes | chain + 1 miner + 1 validator under 1.5 GB RAM, starting in under 10 s |
| **Real** | The official local chain (subtensor) in GitHub Codespaces, tunnelled to your laptop | real chain behaviour without running it locally |
| **Parity** | The same scenario run on Lite and Real, with the differences reported | evidence that Lite mode can be trusted |

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design draft and
[docs/DECISIONS.md](docs/DECISIONS.md) for recorded decisions.

## Quick start

Requires [uv](https://docs.astral.sh/uv/). uv installs Python 3.13 for you if you don't have it.

```sh
git clone <this repo> && cd localnet-lite
uv sync
uv run lnl --version
uv run lnl doctor
uv run lnl up        # start the Lite chain (dev accounts funded)
uv run lnl top       # live view: blocks, subnets, neurons, weights, RAM per process
uv run lnl down      # stop it; nothing is left running
```

Your code connects with one line: `client = localnet_lite.connect()` (set `LNL_MODE=lite`).
The reference miner and validator need the SDK installed (below).

`lnl doctor` reports your OS, Python version, total and available RAM, whether ports 9944 and
9945 are free, and whether Docker is present. It then recommends Lite or Real mode. If RAM is
short, it also lists the apps using the most memory.

### Scenarios, parity and Real mode (need the SDK)

```sh
uv run lnl scenario run scenarios/basic.yaml      # on a private Lite chain, stopped afterwards
uv run lnl up --real                              # one GitHub Codespace running the official localnet
uv run lnl parity scenarios/basic.yaml            # the same scenario on Lite and Real, compared
uv run lnl down --real                            # stop the codespace (--delete removes it)
```

[`scenarios/`](scenarios/) holds `basic.yaml` (the reference workload's chain actions),
`many_miners.yaml` and `no_permit_validator.yaml`. `lnl parity` lists matching calls and
state, differences, and the fields Lite only approximates (emissions), which are labelled as
expected differences. Real mode needs `gh` with the `codespace` scope. Its costs, and how to
use any Docker host instead, are in [docs/REAL_MODE.md](docs/REAL_MODE.md).

## The bittensor SDK

The SDK is an optional extra, pinned in `pyproject.toml`.

**Linux and macOS:** `uv sync --extra sdk`.

### Windows

Upstream publishes no Windows wheel for `bittensor-core`, the SDK's native part, so
`uv sync --extra sdk` would try to compile Rust. This repository builds that wheel in CI from
the official PyPI sdist and attaches it to a GitHub Release, with a `SHA256SUMS` file and a
build-provenance attestation. Python 3.13 is required on Windows: on older Pythons the SDK
can't write wallet files.

1. **Download** the release assets (pick `<tag>` from the
   [Releases page](https://github.com/Paulo-byt/localnet-lite/releases)):

   ```powershell
   gh release download <tag> --repo Paulo-byt/localnet-lite --dir wheels
   ```

2. **Verify** the checksums, then that the wheel was built by this repository's workflow:

   ```powershell
   cd wheels
   # Git Bash / WSL: sha256sum -c SHA256SUMS
   Get-Content SHA256SUMS | ForEach-Object {
     $hash, $file = $_ -split '\s+\*?', 2
     if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $hash) { throw "MISMATCH: $file" }
     "OK  $file"
   }
   gh attestation verify (Get-Item *.whl) --repo Paulo-byt/localnet-lite `
     --signer-workflow Paulo-byt/localnet-lite/.github/workflows/windows-wheel.yml
   cd ..
   ```

   The attestation proves the wheel came from `.github/workflows/windows-wheel.yml` at a
   specific commit of this repository. At that commit, `uv.lock` fixes the sdist's sha256,
   and the workflow refuses to build unless the downloaded sdist matches both `uv.lock` and
   PyPI. The release notes list the sdist URL and hash.

3. **Install** the exact locked SDK versions, binaries only (no Rust, no compiler):

   ```powershell
   uv sync
   uv export --extra sdk --no-hashes --no-emit-project --quiet -o sdk-requirements.txt
   uv pip install --only-binary :all: --find-links wheels -r sdk-requirements.txt
   uv run python -c "import bittensor; print(bittensor.__version__)"
   ```

   `uv run` keeps these packages. A plain `uv sync` removes them again (it syncs exactly), so
   re-run step 3 after it.

### Dev keys: no wallet files

For local testing, `localnet_lite.dev_keys` gives the well-known Substrate development
accounts (`//Alice`, `//Bob`, ...) as in-memory wallets that every SDK `wallet=` parameter
accepts. Nothing is written to disk.

```python
import os
from localnet_lite.dev_keys import dev_wallet

os.environ["LNL_MODE"] = "lite"  # dev keys are refused unless LNL_MODE is lite or real
alice = dev_wallet("alice")  # coldkey //Alice, hotkey //Alice//hot
```

Their secrets are public, so never use them on a real network.

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Repository rules for contributors (and for AI assistants) are in [CLAUDE.md](CLAUDE.md).

## License

MIT. See [LICENSE](LICENSE).
