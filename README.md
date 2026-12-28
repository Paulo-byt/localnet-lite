# Localnet Lite

[![CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml/badge.svg?event=push)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml)
[![Parity with the official localnet](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml/badge.svg?event=push)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml)
[![Docs run as written](https://github.com/Paulo-byt/localnet-lite/actions/workflows/fresh-user.yml/badge.svg?event=push)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/fresh-user.yml)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/Paulo-byt/localnet-lite)

**Test Bittensor subnets on an ordinary laptop.**

Bittensor's local chain needs Docker or a Rust build, and its guides don't cover Windows:
[on an 8 GB laptop with a browser and editor open, it's out of reach](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/PROPOSAL.md#1-the-problem).
Localnet Lite runs a chain, a miner and a validator in
[about 160 MB](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/ram_0.4.0.md),
with no Docker and no Rust. And it matches mainnet:
[143 of 143 subnets, exactly (25 Dec 2026, spec 602)](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_yuma.md)
([133 of 133 on 5 Dec 2026, spec 498](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_yuma.md#5-dec-2026-runtime-498-133-of-133)).

**[Install (PyPI)](https://pypi.org/project/localnet-lite/)** ·
**[Quickstart](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/QUICKSTART.md)** ·
**[GitHub](https://github.com/Paulo-byt/localnet-lite)** ·
**[Try in GitHub Codespaces](https://codespaces.new/Paulo-byt/localnet-lite)** ·
[Landing page](https://paulo-byt.github.io/localnet-lite/)

**Installing from PyPI:** the plain `pip install localnet-lite` that PyPI shows installs only
the `lnl` tool, without the bittensor SDK. The full install adds the `[sdk]` extra:

```bash
pip install "localnet-lite[sdk]" --only-binary bittensor-core
```

On Windows, add `--find-links https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/bittensor-core-0.1.24-win_amd64-r10`
(upstream has no Windows wheel for the SDK's native part; [below](#windows)). Python 3.11 to
3.13 on Linux and macOS; 3.13 on Windows.

## Quick start

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.13 for you). Install it as a
package, in a new folder:

**Windows (PowerShell)**

```powershell readme
uv venv --python 3.13
uv pip install "localnet-lite[sdk]" --only-binary bittensor-core `
  --find-links https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/bittensor-core-0.1.24-win_amd64-r10
uv run lnl up
```

**macOS and Linux**

```bash readme
uv venv --python 3.13
uv pip install "localnet-lite[sdk]" --only-binary bittensor-core
uv run lnl up
```

That starts the Lite chain with the dev accounts funded. `uv run lnl top` shows it live, and
`uv run lnl down` stops it. To run a miner and a validator against it and create your own
subnet, follow **[docs/QUICKSTART.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/QUICKSTART.md)** (about 5 minutes; Windows first,
then macOS/Linux). CI runs both of these on all three OSes exactly as written, installing a
wheel built from the commit under test.

- **From PyPI** ([releases](https://github.com/Paulo-byt/localnet-lite/blob/main/CHANGELOG.md)). To try unreleased
  changes on `main`, use the spec `"localnet-lite[sdk] @ git+https://github.com/Paulo-byt/localnet-lite"`
  instead (that needs git).
- **`--only-binary bittensor-core`** means nothing is ever compiled. Upstream has no Windows
  wheel for the SDK's native part, so on Windows `--find-links` takes the one this project
  builds and attests ([below](#windows)).
- **With pip instead of uv:** make a venv (Python 3.11 to 3.13 on Linux and macOS, 3.13 on
  Windows), activate it, and run `pip install` with the same arguments. CI tests pip and uv
  on all three OSes, and each Python version.

To work on Localnet Lite itself, or to run the bundled examples, clone it instead (that needs
[git](https://git-scm.com/downloads)):

```sh readme-clone
git clone https://github.com/Paulo-byt/localnet-lite
cd localnet-lite
uv run lnl up
```

## What it does

| Mode | What runs where |
|---|---|
| **Lite** | A small simulated chain on your laptop, shared by your miner and validator processes. Yuma consensus and emissions are ported from the official runtime. |
| **Real** | The official subtensor localnet in a GitHub Codespace, forwarded to your laptop (`lnl up --real`). |
| **Parity** | The same scenario on Lite and on Real, with every difference reported (`lnl parity`). |

Your code connects with one line, `client = localnet_lite.connect()`. `LNL_MODE` picks Lite,
Real, or (unset) the normal SDK client.

### Fork a real subnet, warp ahead, ask why

```text
lnl fork --netuid 64        # mainnet subnet 64 on your laptop (read-only capture, then offline)
lnl warp 5000               # every block runs: epochs, emission, immunity; 2 s on the laptop
lnl why 21 --netuid 64      # why uid 21 got its incentive, dividends and emission
```

- **[`lnl fork`](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/FORK.md)** copies one mainnet subnet onto your laptop: every
  neuron, with its stake, weights and bonds. Your own miner or validator joins it. Anything
  approximated is listed.
- **[`lnl warp`](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WARP.md)** fast-forwards the chain, block by block, while your
  miner and validator keep running.
- **[`lnl why`](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WHY.md)** explains, in plain words, why a neuron earned what it
  did: who weighted it, what consensus cut, and which bonds paid it. It works on Lite, on a
  fork, and (with `--real`) on an epoch read off a real chain.

All 143 mainnet subnets' latest epochs (25 Dec 2026, runtime spec 602) replay through Lite
exactly, including 303,825 values Lite computes from the chain's inputs alone; so did all 133
on 5 Dec 2026 (spec 498)
([the evidence for both, and why it isn't circular](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_yuma.md)).

### Fits your workflow

- **pip:** `pip install "localnet-lite[sdk]"`, then the `lnl` command and
  `localnet_lite.connect()` in your code.
- **pytest:** the fixtures `lite_chain`, `lite_client` and `dev_wallet` put a Lite chain
  inside the test process, with no `lnl up`. Blocks come on demand, so two epochs take
  milliseconds ([PYTEST.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/PYTEST.md); the full example there runs as a test):

  ```python
  def test_my_miner_earns(lite_chain, lite_client, dev_wallet):
      ...  # a subnet, a miner, the validator's weights
      lite_chain.warp(20)  # two epochs
      assert lite_client.subnets.metagraph(net).neurons[1].incentive == 1.0
      print(lite_chain.why(1, net))  # why it earned what it did
  ```

  In-process mode gives the same result as `lnl up`'s chain on every scenario, on Linux,
  Windows and macOS, and ran the 6 scenarios 2.5 times faster on the laptop
  ([measured](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/PYTEST.md#how-it-compares-with-lnl-up)).
- **GitHub Actions:** your tests and scenarios on Lite, a per-neuron incentive report in the
  job summary, and the incentive changes against your base branch on every pull request
  ([ACTION.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/ACTION.md)):

  ```yaml
  - uses: Paulo-byt/localnet-lite@v0.3.0
    with:
      test-command: python -m pytest
      scenarios: scenarios/*.yaml
  ```

### How incentive is distributed on mainnet

`lnl why`'s engine, run on every neuron of the 133 stored mainnet epochs (34,159 miners,
5 Dec 2026). **When a mainnet miner earned no incentive, the usual reason (80.3% of cases)
was that no validator weighted it at all**: the first cause `lnl why` shows for a miner, and
the first thing to check on your own subnet. Across all miners, 18.7% earned incentive in
their subnet's latest epoch. Read that with the context the data can't separate: many
subnets pay only their top miners by design, many direct weight to the owner's hotkey to
burn or recycle emission, and idle or newly registered uids count among the zeros. Six
findings, all aggregate, with what the data can't show and the command that reproduces them
offline: [mainnet_insights.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_insights.md).

![How incentive is distributed on mainnet](https://raw.githubusercontent.com/Paulo-byt/localnet-lite/main/docs/evidence/mainnet_insights.svg)

**Network:** once installed, Lite needs no network, unless a subnet turns commit-reveal
weights (or timelocked commitments) on. Then, as the real chain does, it fetches drand
beacon pulses to reveal them. Offline, `lnl status` says the beacon can't be reached and how
many commits are waiting; as on the chain, a weight commit not revealed by the end of its
reveal epoch is dropped. Commit-reveal is off by default on Lite.

### Commands

`lnl --help` shows them in the same two groups.

**Start here**

| Command | |
|---|---|
| `lnl doctor` | Checks RAM, ports and Python, and recommends Lite or Real mode |
| `lnl up` / `lnl down` | Starts and stops the Lite chain |
| `lnl status` / `lnl top` | Shows the chain, its subnets and memory; `top` watches it live |

**Go further**

| Command | |
|---|---|
| `lnl fork --netuid N` / `lnl fork load FILE` / `lnl fork save FILE` | A mainnet subnet on Lite ([FORK.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/FORK.md)) |
| `lnl warp <blocks>` | Fast-forwards Lite; every block runs ([WARP.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WARP.md)) |
| `lnl why <uid>` | Why a neuron got its incentive, dividends and emission ([WHY.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WHY.md)) |
| `lnl parity <file>` | Runs a scenario on Lite and Real, and reports matches and differences |
| `lnl scenario run <file>` | Runs a scenario ([scenarios/](https://github.com/Paulo-byt/localnet-lite/tree/main/scenarios)) on a private Lite chain |
| `lnl scenario report <files>` | Each neuron's incentive, dividends and emission per scenario, with `lnl why` for every zero, and a diff against a base report (the GitHub Action's report) |
| `lnl new subnet <name>` | Scaffolds a ready-to-run subnet project from the reference subnet |
| `lnl up --real` / `lnl down --real` | Real mode: the official localnet in one GitHub Codespace ([REAL_MODE.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/REAL_MODE.md)) |

## Proof

Each claim links to the run or file that shows it.

| Claim | Evidence |
|---|---|
| Lite and the official localnet agree on every field parity compares, in every scenario: steps, Yuma's consensus, incentive, dividends, emission and bonds, every stake to the smallest unit (the rao, a billionth of a token), and every pool, three subnets emitting at once included. Each scenario runs on its own fresh official localnet, 0 expected differences ([staking_gap.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/staking_gap.md), [run 47331475059](https://github.com/Paulo-byt/localnet-lite/actions/runs/47331475059)). On the localnet v602 image too ([run 51974022609](https://github.com/Paulo-byt/localnet-lite/actions/runs/51974022609)). A 1-rao difference found later in `multi_subnet`'s pool, from Lite's rounding of each subnet's TAO share, is fixed: 6 of 6 PARITY on the fix ([run 52283230173](https://github.com/Paulo-byt/localnet-lite/actions/runs/52283230173), [D31](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md)) | Every push: [Real mode and parity](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml) (official image at the captured digest). Live codespace: [parity report](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/parity_live_basic.txt) |
| Every mainnet subnet's latest epoch replays through Lite's Yuma exactly: 143 of 143 subnets, 387,071 of 387,071 stored values, on 25 Dec 2026, mainnet runtime spec 602, in all four consensus variants mainnet runs (classic Yuma, Yuma3, Yuma3 with liquid alpha, Null). The epoch's emission budget isn't stored on chain and is recovered from the chain's own outputs. 303,825 values are independent of it: incentive, consensus, bonds, dividends, trust, permits, activity and stake weight. 37,957 miner payouts take their total from the chain's event. 45,289 (emission, and two-mechanism subnets' folded values) use it: a consistency check. The 5 Dec 2026 capture (spec 498) still replays 133 of 133 (364,432 values, 285,908 independent): from spec 499 a two-mechanism subnet's emission is summed, not weighted, and the replay follows each capture's runtime ([D27](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md#d27-the-emission-fold-across-mechanisms-follows-the-captures-runtime-2026-12-25)) | [mainnet_yuma.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_yuma.md), capture runs [51749335865](https://github.com/Paulo-byt/localnet-lite/actions/runs/51749335865) (25 Dec) and [47485678579](https://github.com/Paulo-byt/localnet-lite/actions/runs/47485678579) (5 Dec); every push replays both offline ([CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml)) |
| `lnl why` on every neuron of the 133 stored mainnet epochs (34,159 miners): when a miner earned no incentive, the usual reason (80.3% of cases) was that no validator weighted it. Aggregate only, with the context the data can't separate (winner-takes-all designs, owner-hotkey burns, idle and new uids). Only values independent of the emission budget are used, and each epoch's replayed incentive is checked against mainnet's first | [mainnet_insights.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_insights.md), [per-subnet data](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_insights.json); regenerated offline on every push ([CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml)) |
| In-process mode (`connect(in_process=True)`, the pytest fixtures) gives exactly the same result as `lnl up`'s chain on every shipped scenario, on Linux, Windows and macOS | [tests/test_inprocess.py](https://github.com/Paulo-byt/localnet-lite/blob/main/tests/test_inprocess.py), every push ([CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml): sdk jobs) |
| The GitHub Action runs a scaffolded subnet's tests and every scenario on Linux, Windows and macOS, with a per-neuron report, and on a pull request the incentive changes against main | [a pull request's job summary](https://github.com/Paulo-byt/localnet-lite/actions/runs/48408039989), [Action workflow](https://github.com/Paulo-byt/localnet-lite/actions/workflows/action-test.yml), [ACTION.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/ACTION.md) |
| `lnl fork` runs a stored mainnet subnet offline; the reference miner and validator register on it, set weights, and `lnl why` explains the result, on Linux, macOS and Windows | [CI: tools/fork_check.py](https://github.com/Paulo-byt/localnet-lite/blob/main/tools/fork_check.py), every push |
| `lnl why --real` reads an epoch off the official localnet, replays it through Lite's Yuma, and matches what the chain stored | [CI: Real mode and parity](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml), probes job, every push |
| `lnl warp`: a warp leaves exactly the state the same blocks made one by one would; a client is answered within 1 s throughout a long warp | [tests/test_warp.py](https://github.com/Paulo-byt/localnet-lite/blob/main/tests/test_warp.py) |
| Real mode works end to end on a live codespace: node ready in about 80 s warm and 130 s cold; the `gh` forwarder uses about 40 MB on the laptop | [live run, 1 Dec](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/real_mode_live_2026-12-01.md), [first run, 30 Nov](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/real_mode_live_2026-11-30.md) |
| Neuron registration through a remote link was fixed after a root-cause investigation: 0 of 20 landed before; 15 of 15 since, all on the first attempt, in the permanent CI test through a 300 ms-RTT proxy (30 Nov to 2 Dec) | [investigation](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/registration_investigation.md), [every CI run](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/remote_link_ci_history.md) |
| Chain + miner + validator together use about 160 MB of RAM: the sum of each process's peak resident memory while the reference subnet runs two rounds at 0.25 s blocks. The chain process alone (`lnl-state`, the memory `lnl status` shows) peaks at 28 to 29 MB | [measured on 0.4.0, 26 Dec](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/ram_0.4.0.md) on a Windows 11 laptop, two runs: 160.3 and 159.8 MB (lnl-state 28.8 and 28.6 MB); no process left behind. windows-latest CI: 167.7 MB, which `lnl doctor` uses as its floor. 0.3.x measured about 170 MB ([DECISIONS.md D9](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md#d9-measured-lite-ram-doctors-threshold-2026-11-29-supersedes-d4s-20-gb)) |
| Every scenario, and a freshly scaffolded subnet's, runs end to end on Lite on Windows with the real SDK (7 of 7) | [CI: sdk-windows, 4 Dec](https://github.com/Paulo-byt/localnet-lite/actions/runs/47337527199/job/145056600790) |
| The miner and validator run natively on Windows (for development) | [CI: sdk-windows](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml) |
| A Windows build of `bittensor-core`, built in CI from the official sdist, with checksums and a provenance attestation | [release](https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.24-win_amd64-r10), [windows-wheel.yml](https://github.com/Paulo-byt/localnet-lite/blob/main/.github/workflows/windows-wheel.yml) |
| Published on PyPI with full provenance: the wheel and sdist were built and uploaded by this repository's `publish-pypi.yml` through trusted publishing (no API token), each with a signed attestation, and the published version installs and runs on all three OSes | [PyPI](https://pypi.org/project/localnet-lite/), [publish run](https://github.com/Paulo-byt/localnet-lite/actions/runs/47423288981), [install check](https://github.com/Paulo-byt/localnet-lite/actions/runs/47425723913) |
| Checked nightly against the newest bittensor SDK, bittensor-core and official localnet image: the full suite on Linux and Windows, parity, a mainnet replay sample and the SDK's chain-call trace; a failure opens one public issue | [Upstream watch runs](https://github.com/Paulo-byt/localnet-lite/actions/workflows/upstream-watch.yml), [CI.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/CI.md#upstream-watch-the-newest-sdk-and-localnet-image-nightly) |
| The docs work as written | [fresh-user](https://github.com/Paulo-byt/localnet-lite/actions/workflows/fresh-user.yml) |

**Limitations:** everything Lite doesn't do, or does differently from the real chain, is listed
in [docs/LIMITATIONS.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/LIMITATIONS.md), each item FIXED (with evidence), UPSTREAM,
BY DESIGN or NOT YET.

## The bittensor SDK

The SDK is an optional extra (`[sdk]`), pinned in `pyproject.toml`. The install above
includes it. In a clone: `uv sync --extra sdk` on Linux and macOS; Windows needs the steps in
[QUICKSTART.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/QUICKSTART.md#from-a-clone).

### Windows

Upstream publishes no Windows wheel for `bittensor-core`, the SDK's native part, so a plain
install would try to compile Rust. This repository builds that wheel in CI from the official
PyPI sdist and attaches it to a GitHub Release, with a `SHA256SUMS` file and a
build-provenance attestation. Python 3.13 is required on Windows: on older Pythons the SDK
can't write wallet files, so `lnl doctor` reports an error and `lnl` refuses to run there
(Linux and macOS work on 3.11 to 3.13).

The install above fetches it through `--find-links`; the clone steps download it and check
its checksum. To verify the build provenance of a downloaded copy too:

```powershell
gh attestation verify wheels/bittensor_core-0.1.24-cp310-abi3-win_amd64.whl --repo Paulo-byt/localnet-lite `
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

- [docs/QUICKSTART.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/QUICKSTART.md): install to your own subnet
- [docs/TROUBLESHOOTING.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/TROUBLESHOOTING.md): every error message and its fix
- [docs/REAL_MODE.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/REAL_MODE.md): Real mode, its costs, and any Docker host instead
- [docs/ARCHITECTURE.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/ARCHITECTURE.md) and [docs/DECISIONS.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md): design and decisions
- [docs/WALKTHROUGH.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WALKTHROUGH.md): a step-by-step demo

Built for the 2026 Bittensor Global Hackathon, Developer Tools & Infrastructure track.

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Repository rules for contributors (and for AI assistants) are in [CLAUDE.md](https://github.com/Paulo-byt/localnet-lite/blob/main/CLAUDE.md).

## Hackathon disclosure

**Built during the hackathon.** The repository's first commit is `e8a1beb`, on 29 Nov 2026,
after the hackathon started on 27 Nov 2026. Every file's history starts then or later, and no
third-party code is copied into the repository. So nothing here predates the hackathon.

**Ported, not invented.** Lite's Yuma epoch, emission, subnet pools, registration, weights and
commit-reveal rules, and related chain logic are ported to Python from the official subtensor
runtime source: `RaoFoundation/subtensor` at commit `24e1fc7b` (spec 497, Apache-2.0), and,
for 0.4.0, at `2b776f21` (spec 602, the localnet v602 image Lite's chain now follows): the
coinbase's whole-rao rounding and the weights pre-check. Spec 602, also mainnet's runtime on
25 Dec 2026, runs the same epoch code except that from spec 499 a subnet with several
mechanisms sums each uid's emission across them, which Lite selects by spec
([D12](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md#d12-yuma-consensus-and-the-coinbase-ported-from-the-runtime-2026-12-01),
[D24](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md#d24-mainnet-runs-the-same-epoch-code-lites-yuma-replays-it-2026-12-05),
[D27](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md#d27-the-emission-fold-across-mechanisms-follows-the-captures-runtime-2026-12-25)).
Our work is the port, its tests, the parity checks against the official localnet, the mainnet
replay checks, and the tool around it: the CLI, Real mode, fork, warp and why, the pytest
fixtures, the GitHub Action and the Windows wheel build.

**Used, not written** (each under its own licence, and unmodified except where its row says):

| What | Licence | How we use it |
|---|---|---|
| bittensor SDK | Apache-2.0 | A dependency; the version is pinned in one place, the `sdk` extra in [pyproject.toml](https://github.com/Paulo-byt/localnet-lite/blob/main/pyproject.toml) |
| bittensor-core (the SDK's native part) | Apache-2.0 | Its PyPI sdist, compiled for Windows in our CI ([windows-wheel.yml](https://github.com/Paulo-byt/localnet-lite/blob/main/.github/workflows/windows-wheel.yml)) and published with checksums and an attestation. 0.1.14 (release r5) is unmodified. 0.1.24 (release r10) is built without the optional `pq-prover` feature, with one line added to its Cargo manifest so it links under MSVC; no code changed ([D29](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md)) |
| Official subtensor localnet image (`ghcr.io/raofoundation/subtensor-localnet`, pinned by digest) | Apache-2.0 | Real mode and CI's parity checks |
| subtensor's `FakeSubstrate` test harness | Apache-2.0 | Fetched by CI at the same commit and checked by SHA-256, not copied in |
| typer, rich, pydantic, PyYAML | MIT | Dependencies |
| psutil | BSD-3-Clause | Dependency |
| Desearch (subnet 22), Numinous, the bittensor subnet template | MIT | CI fetches them at pinned commits and runs their code on Lite, to check compatibility; not copied in |
| drand quicknet beacon | (a public service) | Commit-reveal reads its pulses, as the real chain does |
| Mainnet data | (public chain state) | Read-only captures of 143 subnets (25 Dec 2026) and 133 (5 Dec 2026), the test fixtures |

Tooling: uv, GitHub Actions (each pinned by commit SHA) and GitHub Codespaces.

**AI assistance.** Built with AI coding assistance (Claude Code), with every change tested in
CI.

## License

MIT. See [LICENSE](https://github.com/Paulo-byt/localnet-lite/blob/main/LICENSE).
