# Quickstart: a subnet running on your laptop in about 5 minutes

You'll install Localnet Lite and check your machine. Then you'll start the Lite chain, create
your own subnet project, and run its miner and validator against the chain. You don't need
Docker, Rust or a wallet.

**You need:** [uv](https://docs.astral.sh/uv/getting-started/installation/), and
[git](https://git-scm.com/downloads) only to work from a clone.
uv installs Python 3.13 for you. The install needs the internet; everything after it works
offline (only commit-reveal weights, off by default, need the drand beacon online).

CI runs every command on this page exactly as written, on Windows, macOS and Linux
(`.github/workflows/fresh-user.yml`), so the page can't drift from what works. There it
installs a wheel built from the commit under test in place of the PyPI package below: the
same install, at the commit under test. Reading and typing make up most of the 5 minutes.

## Windows (PowerShell)

**1. Install** into a new folder's `.venv`. Upstream has no Windows wheel for the SDK's native
part (`bittensor-core`), so `--find-links` takes the one this project builds in CI and
publishes with a checksum and a build-provenance attestation (the README shows how to verify
it); `--only-binary bittensor-core` makes sure nothing is ever compiled.

```powershell quickstart
uv venv --python 3.13
uv pip install "localnet-lite[sdk]" --only-binary bittensor-core `
  --find-links https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/bittensor-core-0.1.24-win_amd64-r10
.venv\Scripts\activate
```

If PowerShell says running scripts is disabled, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate again.

**Verify the Windows wheel (optional).** Upstream ships no Windows wheel for the SDK's native
part, so this project builds one in CI from the official PyPI sdist (SHA-256 checked) and
publishes it with checksums and a build-provenance attestation. It has two recorded changes,
no code changed: it is built without the optional local PQ seed-migration prover
(`pq-prover`), whose RISC Zero dependencies don't build with MSVC, and one line in
`sdk/bittensor-core-py/Cargo.toml` turns on `risc0-zkvm-platform`'s `export-syscalls`
feature so it links on Windows (`source-changes.diff` in the release; DECISIONS.md D29)
([release](https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.24-win_amd64-r10),
[windows-wheel.yml](https://github.com/Paulo-byt/localnet-lite/blob/main/.github/workflows/windows-wheel.yml)).
To check a downloaded copy (each line ending in a backtick continues on the next):

```powershell
# bittensor_core-0.1.24-cp310-abi3-win_amd64.whl
# SHA256 3bda415aaf96642b35415aa1352bb264d661965e56a2d17f0fe1605e1a67205b
gh attestation verify `
  bittensor_core-0.1.24-cp310-abi3-win_amd64.whl `
  --repo Paulo-byt/localnet-lite `
  --signer-workflow `
  Paulo-byt/localnet-lite/.github/workflows/windows-wheel.yml
```

**2. Check the machine.** `lnl doctor` reports RAM, ports and Python, and recommends a mode:
Lite (it uses about 170 MB), Lite but close apps first (under 0.7 GB free), or Real (less free
than Lite itself uses).

```powershell quickstart
lnl doctor
```

**3. Create your subnet and start the Lite chain in it.** `lnl new subnet` writes a
ready-to-run project (a copy of the reference subnet: miner, validator, protocol, scenario,
tests). The chain runs in the background, ready in about a second, with the dev accounts
funded. It keeps its state in the folder you start it from (`.lnl`), so run your subnet's
commands from that folder too.

```powershell quickstart
lnl new subnet my-subnet
cd my-subnet
lnl up
```

**4. Run your subnet.** The owner creates the subnet, the miner registers and serves, and the
validator queries it, scores it and sets weights. (Normally you'd run the miner in its own
terminal; here it runs in the background and is stopped at the end.)

```powershell quickstart
$env:LNL_MODE = "lite"
python -m my_subnet.owner
$miner = Start-Process python -ArgumentList "-m", "my_subnet.miner", "--port", "8091" -NoNewWindow -PassThru
python -m my_subnet.validator --rounds 1
taskkill /T /F /PID $miner.Id | Out-Null
lnl down
```

The validator prints a line like `validator scored miner uid 1: 0.971 · weights set ✓`. While
the chain runs, `lnl top` shows the subnet, the neurons and the weights live.

**5. Test it.** The project's tests cover the protocol and the signed miner/validator
exchange; its scenario replays the subnet's chain actions on a private Lite chain:

```powershell quickstart
uv pip install pytest
python -m pytest
lnl scenario run scenario.yaml
```

Edit `my_subnet/protocol.py` to change the task; `README.md` in the project shows the rest.

## macOS and Linux

```bash quickstart
uv venv --python 3.13
uv pip install "localnet-lite[sdk]" --only-binary bittensor-core
source .venv/bin/activate
lnl doctor
lnl new subnet my-subnet
cd my-subnet
lnl up
export LNL_MODE=lite
python -m my_subnet.owner
python -m my_subnet.miner --port 8091 &
MINER=$!
python -m my_subnet.validator --rounds 1
kill "$MINER"
lnl down
uv pip install pytest
python -m pytest
lnl scenario run scenario.yaml
```

The steps are the ones explained under Windows above.

## From a clone

To work on Localnet Lite itself, or to run the bundled examples (`examples/reference_subnet`),
clone the repository. CI runs these blocks as written too.

**Windows (PowerShell).** This downloads the attested `bittensor-core` wheel and checks it
against the release's `SHA256SUMS` before installing.

```powershell clone
git clone https://github.com/Paulo-byt/localnet-lite
cd localnet-lite
uv sync
$ProgressPreference = "SilentlyContinue"
$base = "https://github.com/Paulo-byt/localnet-lite/releases/download/bittensor-core-0.1.24-win_amd64-r10"
$wheel = "bittensor_core-0.1.24-cp310-abi3-win_amd64.whl"
New-Item -ItemType Directory -Force wheels | Out-Null
Invoke-WebRequest "$base/$wheel" -OutFile "wheels/$wheel"
Invoke-WebRequest "$base/SHA256SUMS" -OutFile "wheels/SHA256SUMS"
$want = (Select-String -Path wheels/SHA256SUMS -Pattern $wheel).Line.Split(" ")[0]
if ((Get-FileHash "wheels/$wheel" -Algorithm SHA256).Hash -ne $want) { throw "checksum mismatch: $wheel" }
uv export --extra sdk --no-hashes --no-emit-project --quiet -o sdk-requirements.txt
uv pip install --only-binary :all: --find-links wheels -r sdk-requirements.txt
uv run lnl doctor
uv run lnl up
$env:LNL_MODE = "lite"
uv run python -m examples.reference_subnet.owner
$miner = Start-Process uv -ArgumentList "run", "python", "-m", "examples.reference_subnet.miner", "--port", "8091" -NoNewWindow -PassThru
uv run python -m examples.reference_subnet.validator --rounds 1
taskkill /T /F /PID $miner.Id | Out-Null
uv run lnl down
uv run lnl new subnet my-subnet --dir ..
cd ../my-subnet
uv run --project ../localnet-lite python -m pytest
uv run --project ../localnet-lite lnl scenario run scenario.yaml
```

`uv run` keeps the installed SDK packages; a plain `uv sync` removes them (it syncs exactly),
so re-run the last two install lines after one.

**macOS and Linux**

```bash clone
git clone https://github.com/Paulo-byt/localnet-lite
cd localnet-lite
uv sync --extra sdk
uv run lnl doctor
uv run lnl up
export LNL_MODE=lite
uv run python -m examples.reference_subnet.owner
uv run python -m examples.reference_subnet.miner --port 8091 &
MINER=$!
uv run python -m examples.reference_subnet.validator --rounds 1
kill "$MINER"
uv run lnl down
uv run lnl new subnet my-subnet --dir ..
cd ../my-subnet
uv run --project ../localnet-lite python -m pytest
uv run --project ../localnet-lite lnl scenario run scenario.yaml
```

## Inside a GitHub Codespace

The README's **Open in GitHub Codespaces** button needs nothing on your machine but a
browser. The codespace has the repository, uv, and the **official localnet already running**
on `localhost:9944`. So you can try Lite there, and Real mode against that node, without
`lnl up --real`, which is for reaching a codespace from your laptop. In the codespace's
terminal:

```bash codespace
uv sync --extra sdk
uv run lnl doctor
uv run lnl up
export LNL_MODE=lite
uv run python -m examples.reference_subnet.owner
uv run python -m examples.reference_subnet.miner --port 8091 &
MINER=$!
uv run python -m examples.reference_subnet.validator --rounds 1
kill "$MINER"
uv run lnl down
```

Then the same subnet on the official localnet in this codespace, and the parity check:

```bash codespace
export LNL_MODE=real
uv run python -m localnet_lite.real_setup
uv run python -m examples.reference_subnet.owner
uv run python -m examples.reference_subnet.miner --port 8091 &
MINER=$!
uv run python -m examples.reference_subnet.validator --rounds 1
kill "$MINER"
uv run lnl parity scenarios/basic.yaml
```

With `LNL_MODE=real` and no `lnl up --real`, `connect()` uses `ws://127.0.0.1:9944`: here,
that is the codespace's own node. The miner and validator use subnet 2, the first one a fresh
chain creates. If the owner prints another number (the chain has run before), run the
`export LNL_NETUID=...` line it prints first. CI runs both blocks, as written, inside this devcontainer
(`real-mode.yml`, job `devcontainer`). The codespace counts against your Codespaces quota
([REAL_MODE.md](REAL_MODE.md#costs-and-quota)); stop it when you're done.

## Test it with pytest

The project `lnl new subnet` made already has a test that runs the whole subnet on a Lite
chain inside the test process, with no `lnl up`: `tests/test_on_chain.py`. Your own tests
get the same fixtures (`lite_chain`, `lite_client`, `dev_wallet`) once `localnet-lite[sdk]`
is installed:

```python
def test_my_subnet(lite_chain, lite_client, dev_wallet):
    ...
    lite_chain.warp(20)  # two epochs, in milliseconds
    print(lite_chain.why(1))  # why uid 1 earned what it did
```

See [PYTEST.md](PYTEST.md).

## The commands, in two groups

`lnl --help` lists them the same way, so the simple path comes first.

- **Start here:** `lnl doctor`, `lnl up`, `lnl down`, `lnl status`, `lnl top`: check the
  machine, run the chain, see what it's doing.
- **Go further:** `lnl fork`, `lnl warp`, `lnl why`, `lnl parity`, `lnl scenario`,
  `lnl new subnet`, and Real mode (`lnl up --real` / `lnl down --real`).

## Next

- The real chain: `lnl up --real` runs the official localnet in a GitHub Codespace
  ([REAL_MODE.md](REAL_MODE.md)), and `lnl parity scenario.yaml` (in your project) compares
  Lite with Real. In a clone, prefix them with `uv run`.
- Something failed? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
- What Lite doesn't do (yet): [LIMITATIONS.md](LIMITATIONS.md).
