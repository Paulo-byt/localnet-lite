# Localnet Lite

[![CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml/badge.svg?event=push)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml)
[![Parity with the official localnet](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml/badge.svg?event=push)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml)
[![Docs run as written](https://github.com/Paulo-byt/localnet-lite/actions/workflows/fresh-user.yml/badge.svg?event=push)](https://github.com/Paulo-byt/localnet-lite/actions/workflows/fresh-user.yml)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/Paulo-byt/localnet-lite)

Test a Bittensor subnet on an ordinary laptop, including 8 GB Windows machines (developed and
measured on a [7.9 GB Windows 11 laptop](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md)), without Docker and without
building the Rust chain locally.

**Installing from PyPI:** the plain `pip install localnet-lite` that PyPI shows installs only
the `lnl` tool, without the bittensor SDK. The full install adds the `[sdk]` extra:

```bash
pip install "localnet-lite[sdk]" --only-binary bittensor-core
```

On Windows, add `--find-links https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/bittensor-core-0.1.14-win_amd64-r5`
(upstream has no Windows wheel for the SDK's native part; [below](#windows)). Python 3.11 to
3.13 on Linux and macOS; 3.13 on Windows.

## Quick start

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.13 for you). Install it as a
package, in a new folder:

**Windows (PowerShell)**

```powershell readme
uv venv --python 3.13
uv pip install "localnet-lite[sdk]" --only-binary bittensor-core `
  --find-links https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/bittensor-core-0.1.14-win_amd64-r5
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

- **[`lnl fork`](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/FORK.md)** starts Lite from one mainnet subnet as it stood at its
  latest epoch: every neuron as a stand-in with its stake, weights and bonds. Your own miner
  or validator registers and runs against it. Everything approximated is listed.
- **[`lnl warp`](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WARP.md)** fast-forwards Lite, and connected miners and validators
  keep working through it.
- **[`lnl why`](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WHY.md)** explains in plain words:
  - which validators weighted a neuron, and with how much stake;
  - what consensus clipped;
  - what was dropped, and why;
  - which bonds paid its dividends.

  It works on Lite and on a fork, and with `--real` it replays an epoch read off a real chain.

It rests on one measured fact: **every mainnet subnet's latest epoch, 133 of 133, replays
through Lite's Yuma exactly**: 364,432 of 364,432 stored values, in all four consensus
variants mainnet runs. One input isn't stored on chain, the epoch's emission budget, so it's
recovered from the chain's own outputs. 285,908 of the values don't depend on it at all:
incentive, consensus, bonds, dividends, trust, permits, activity and stake weight. A test shows
they're unchanged whatever the budget. 35,596 (each miner's paid units) take their total from
the chain's event, so only their split is checked. 42,928 (emission, and the subnet-level
values of the 10 two-mechanism subnets) use the recovered budget, so they show consistency
([how, and why it isn't circular](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_yuma.md#is-it-circular)).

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

| Command | |
|---|---|
| `lnl doctor` | Checks RAM, ports and Python, and recommends Lite or Real mode |
| `lnl up` / `lnl down` / `lnl status` / `lnl top` | Starts, stops, inspects and watches the Lite chain |
| `lnl up --real` / `lnl down --real` | Real mode in one GitHub Codespace ([REAL_MODE.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/REAL_MODE.md)) |
| `lnl scenario run <file>` | Runs a scenario ([scenarios/](https://github.com/Paulo-byt/localnet-lite/tree/main/scenarios)) on a private Lite chain |
| `lnl parity <file>` | Runs it on Lite and Real, and reports matches and differences |
| `lnl new subnet <name>` | Scaffolds a ready-to-run subnet project from the reference subnet |
| `lnl fork --netuid N` / `lnl fork load FILE` / `lnl fork save FILE` | A mainnet subnet on Lite ([FORK.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/FORK.md)) |
| `lnl warp <blocks>` | Fast-forwards Lite; every block runs ([WARP.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WARP.md)) |
| `lnl why <uid>` | Why a neuron got its incentive, dividends and emission ([WHY.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WHY.md)) |
| `lnl scenario report <files>` | Each neuron's incentive, dividends and emission per scenario, with `lnl why` for every zero, and a diff against a base report (the GitHub Action's report) |

## Proof

Each claim links to the run or file that shows it.

| Claim | Evidence |
|---|---|
| Lite and the official localnet agree on every field parity compares, in every scenario: steps, Yuma's consensus, incentive, dividends, emission and bonds, every stake to the rao, and every pool, three subnets emitting at once included. Each scenario runs on its own fresh official localnet, 0 expected differences ([staking_gap.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/staking_gap.md), [run 47331475059](https://github.com/Paulo-byt/localnet-lite/actions/runs/47331475059)) | Every push: [Real mode and parity](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml) (official image at the captured digest). Live codespace: [parity report](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/parity_live_basic.txt) |
| Every mainnet subnet's latest epoch replays through Lite's Yuma exactly: 133 of 133 subnets, 364,432 of 364,432 stored values, in all four consensus variants mainnet runs (classic Yuma, Yuma3, Yuma3 with liquid alpha, Null), mainnet runtime spec 498. The epoch's emission budget isn't stored on chain and is recovered from the chain's own outputs. 285,908 values are independent of it: incentive, consensus, bonds, dividends, trust, permits, activity and stake weight. 35,596 miner payouts take their total from the chain's event. 42,928 (emission, and two-mechanism subnets' folded values) use it: a consistency check | [mainnet_yuma.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_yuma.md), [capture run 47485678579](https://github.com/Paulo-byt/localnet-lite/actions/runs/47485678579); every push replays all 133 offline ([CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml)) |
| `lnl why` on every neuron of the 133 stored mainnet epochs (34,159 miners): when a miner earned no incentive, the usual reason (80.3% of cases) was that no validator weighted it. Aggregate only, with the context the data can't separate (winner-takes-all designs, owner-hotkey burns, idle and new uids). Only values independent of the emission budget are used, and each epoch's replayed incentive is checked against mainnet's first | [mainnet_insights.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_insights.md), [per-subnet data](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_insights.json); regenerated offline on every push ([CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml)) |
| In-process mode (`connect(in_process=True)`, the pytest fixtures) gives exactly the same result as `lnl up`'s chain on every shipped scenario, on Linux, Windows and macOS | [tests/test_inprocess.py](https://github.com/Paulo-byt/localnet-lite/blob/main/tests/test_inprocess.py), every push ([CI](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml): sdk jobs) |
| The GitHub Action runs a scaffolded subnet's tests and every scenario on Linux, Windows and macOS, with a per-neuron report, and on a pull request the incentive changes against main | [a pull request's job summary](https://github.com/Paulo-byt/localnet-lite/actions/runs/48408039989), [Action workflow](https://github.com/Paulo-byt/localnet-lite/actions/workflows/action-test.yml), [ACTION.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/ACTION.md) |
| `lnl fork` runs a stored mainnet subnet offline; the reference miner and validator register on it, set weights, and `lnl why` explains the result, on Linux, macOS and Windows | [CI: tools/fork_check.py](https://github.com/Paulo-byt/localnet-lite/blob/main/tools/fork_check.py), every push |
| `lnl why --real` reads an epoch off the official localnet, replays it through Lite's Yuma, and matches what the chain stored | [CI: Real mode and parity](https://github.com/Paulo-byt/localnet-lite/actions/workflows/real-mode.yml), probes job, every push |
| `lnl warp`: a warp leaves exactly the state the same blocks made one by one would; a client is answered within 1 s throughout a long warp | [tests/test_warp.py](https://github.com/Paulo-byt/localnet-lite/blob/main/tests/test_warp.py) |
| Real mode works end to end on a live codespace: node ready in about 80 s warm and 130 s cold; the `gh` forwarder uses about 40 MB on the laptop | [live run, 1 Dec](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/real_mode_live_2026-12-01.md), [first run, 30 Nov](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/real_mode_live_2026-11-30.md) |
| Neuron registration through a remote link was fixed after a root-cause investigation: 0 of 20 landed before; 15 of 15 since, all on the first attempt, in the permanent CI test through a 300 ms-RTT proxy (30 Nov to 2 Dec) | [investigation](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/registration_investigation.md), [every CI run](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/remote_link_ci_history.md) |
| Chain + miner + validator together use about 170 MB of RAM; the chain process alone (the RSS `lnl status` shows) peaks at about 30–46 MB | [DECISIONS.md D9](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md), re-measured on 9 Dec after Phase 8D (7 runs on the laptop): 170.1 to 170.8 MB, unchanged; no process left behind in any run |
| Every scenario, and a freshly scaffolded subnet's, runs end to end on Lite on Windows with the real SDK (7 of 7) | [CI: sdk-windows, 4 Dec](https://github.com/Paulo-byt/localnet-lite/actions/runs/47337527199/job/145056600790) |
| The miner and validator run natively on Windows (for development) | [CI: sdk-windows](https://github.com/Paulo-byt/localnet-lite/actions/workflows/ci.yml) |
| A Windows build of `bittensor-core`, built in CI from the official sdist, with checksums and a provenance attestation | [release](https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.14-win_amd64-r5), [windows-wheel.yml](https://github.com/Paulo-byt/localnet-lite/blob/main/.github/workflows/windows-wheel.yml) |
| Published on PyPI with full provenance: the wheel and sdist were built and uploaded by this repository's `publish-pypi.yml` through trusted publishing (no API token), each with a signed attestation, and the published version installs and runs on all three OSes | [PyPI](https://pypi.org/project/localnet-lite/), [publish run](https://github.com/Paulo-byt/localnet-lite/actions/runs/47423288981), [install check](https://github.com/Paulo-byt/localnet-lite/actions/runs/47425723913) |
| The SDK's call surface is pinned by a trace from the official localnet, and a weekly job checks the latest SDK release against it | [latest-SDK drift](https://github.com/Paulo-byt/localnet-lite/actions/workflows/sdk-drift.yml) |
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

## License

MIT. See [LICENSE](https://github.com/Paulo-byt/localnet-lite/blob/main/LICENSE).
