# Localnet Lite

[![CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml/badge.svg)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml)
[![Parity with the official localnet](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml/badge.svg)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml)
[![Docs run as written](https://github.com/Paulo-byt/localnet-lite/actions/workflows/fresh-user.yml/badge.svg)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/fresh-user.yml)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/Paulo-byt/localnet-lite)

Test a Bittensor subnet on an ordinary laptop, including 8 GB Windows machines (developed and
measured on a [7.9 GB Windows 11 laptop](docs/DECISIONS.md)), without Docker and without
building the Rust chain locally.

## Quick start

You need [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/) (uv
installs Python 3.13 for you):

```sh readme
git clone https://github.com/Paulo-byt/localnet-lite
cd localnet-lite
uv run lnl up
```

That starts the Lite chain with the dev accounts funded. `uv run lnl top` shows it live, and
`uv run lnl down` stops it. To run a miner and a validator against it and create your own
subnet, follow **[docs/QUICKSTART.md](docs/QUICKSTART.md)** (about 5 minutes; Windows first,
then macOS/Linux). CI runs both of these on all three OSes exactly as written.

## What it does

| Mode | What runs where |
|---|---|
| **Lite** | A small simulated chain on your laptop, shared by your miner and validator processes. Yuma consensus and emissions are ported from the official runtime. |
| **Real** | The official subtensor localnet in a GitHub Codespace, forwarded to your laptop (`lnl up --real`). |
| **Parity** | The same scenario on Lite and on Real, with every difference reported (`lnl parity`). |

Your code connects with one line, `client = localnet_lite.connect()`. `LNL_MODE` picks Lite,
Real, or (unset) the normal SDK client.

| Command | |
|---|---|
| `lnl doctor` | Checks RAM, ports and Python, and recommends Lite or Real mode |
| `lnl up` / `lnl down` / `lnl status` / `lnl top` | Starts, stops, inspects and watches the Lite chain |
| `lnl up --real` / `lnl down --real` | Real mode in one GitHub Codespace ([REAL_MODE.md](docs/REAL_MODE.md)) |
| `lnl scenario run <file>` | Runs a scenario ([scenarios/](scenarios/)) on a private Lite chain |
| `lnl parity <file>` | Runs it on Lite and Real, and reports matches and differences |
| `lnl new subnet <name>` | Scaffolds a ready-to-run subnet project from the reference subnet |

## Proof

Each claim links to the run or file that shows it.

| Claim | Evidence |
|---|---|
| Lite and the official localnet agree on every step, and on Yuma's consensus, incentive, dividends, emission (to the rao) and bonds, in every scenario but one: after staking, two validators split dividends differently ([LIMITATIONS B12](docs/LIMITATIONS.md)) | Every push: [Real mode and parity](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml) (official image at the captured digest). Live codespace: [parity report](docs/evidence/parity_live_basic.txt) |
| Real mode works end to end on a live codespace: node ready in about 80 s warm and 130 s cold; the `gh` forwarder uses about 40 MB on the laptop | [live run, 1 Dec](docs/evidence/real_mode_live_2026-12-01.md), [first run, 30 Nov](docs/evidence/real_mode_live_2026-11-30.md) |
| Neuron registration through a remote link was fixed after a root-cause investigation: 0 of 20 landed before; 15 of 15 since, all on the first attempt, in the permanent CI test through a 300 ms-RTT proxy (30 Nov to 2 Dec) | [investigation](docs/evidence/registration_investigation.md), [every CI run](docs/evidence/remote_link_ci_history.md) |
| Chain + miner + validator together use about 170 MB of RAM; the chain process alone (the RSS `lnl status` shows) peaks at about 30–45 MB | [DECISIONS.md D9](docs/DECISIONS.md), re-measured on 2 Dec after Yuma and staking were added |
| Every scenario, and a freshly scaffolded subnet's, runs end to end on Lite on Windows with the real SDK (5 of 5) | [CI: sdk-windows, 2 Dec](https://github.com/Paulo-byt/localnet-lite/actions/runs/46870637390/job/143423563684) |
| The miner and validator run natively on Windows (for development) | [CI: sdk-windows](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml) |
| A Windows build of `bittensor-core`, built in CI from the official sdist, with checksums and a provenance attestation | [release](https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.14-win_amd64-r5), [windows-wheel.yml](.github/workflows/windows-wheel.yml) |
| The SDK's call surface is pinned by a trace from the official localnet, and a weekly job checks the latest SDK release against it | [latest-SDK drift](https://github.com/Paulo-byt/localnet-lite/actions/workflows/sdk-drift.yml) |
| The docs work as written | [fresh-user](https://github.com/Paulo-byt/localnet-lite/actions/workflows/fresh-user.yml) |

**Limitations:** everything Lite doesn't do, or does differently from the real chain, is listed
in [docs/LIMITATIONS.md](docs/LIMITATIONS.md), each item FIXED (with evidence), UPSTREAM or
BY DESIGN.

## The bittensor SDK

The SDK is an optional extra, pinned in `pyproject.toml`.

**Linux and macOS:** `uv sync --extra sdk`.

### Windows

Upstream publishes no Windows wheel for `bittensor-core`, the SDK's native part, so
`uv sync --extra sdk` would try to compile Rust. This repository builds that wheel in CI from
the official PyPI sdist and attaches it to a GitHub Release, with a `SHA256SUMS` file and a
build-provenance attestation. Python 3.13 is required on Windows: on older Pythons the SDK
can't write wallet files (`lnl doctor` warns you).

[QUICKSTART.md](docs/QUICKSTART.md) downloads and checks the wheel in one block. To verify the
build provenance too:

```powershell
gh attestation verify wheels/bittensor_core-0.1.14-cp310-abi3-win_amd64.whl --repo Paulo-byt/localnet-lite `
  --signer-workflow Paulo-byt/localnet-lite/.github/workflows/windows-wheel.yml
```

The attestation proves the wheel came from `.github/workflows/windows-wheel.yml` at a specific
commit of this repository. At that commit, `uv.lock` fixes the sdist's sha256, and the
workflow refuses to build unless the downloaded sdist matches both `uv.lock` and PyPI.

`uv run` keeps the installed SDK packages. A plain `uv sync` removes them (it syncs exactly),
so re-run the install lines after it.

### Dev keys: no wallet files

For local testing, `localnet_lite.dev_keys` gives the well-known Substrate development
accounts (`//Alice`, `//Bob`, ...) as in-memory wallets that every SDK `wallet=` parameter
accepts. Nothing is written to disk. Their secrets are public, so `dev_wallet()` refuses
unless `LNL_MODE` is `lite` or `real`.

```python
import os
from localnet_lite.dev_keys import dev_wallet

os.environ["LNL_MODE"] = "lite"
alice = dev_wallet("alice")  # coldkey //Alice, hotkey //Alice//hot
```

## More

- [docs/QUICKSTART.md](docs/QUICKSTART.md): install to your own subnet
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md): every error message and its fix
- [docs/REAL_MODE.md](docs/REAL_MODE.md): Real mode, its costs, and any Docker host instead
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DECISIONS.md](docs/DECISIONS.md): design and decisions
- [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md): a step-by-step demo

Built for the 2026 Bittensor Global Hackathon, Developer Tools & Infrastructure track.

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Repository rules for contributors (and for AI assistants) are in [CLAUDE.md](CLAUDE.md).

## License

MIT. See [LICENSE](LICENSE).
