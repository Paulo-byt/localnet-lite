# Quickstart: a subnet running on your laptop in about 5 minutes

You'll install Localnet Lite and check your machine. Then you'll start the Lite chain, run a
miner and a validator against it, and create your own subnet project. You don't need
Docker, Rust or a wallet.

**You need:** [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/).
uv installs Python 3.13 for you.

CI runs every command on this page exactly as written, on Windows, macOS and Linux
(`.github/workflows/fresh-user.yml`), so the page can't drift from what works. There the
whole page takes 1–2 minutes per OS (59 s Linux, 66 s Windows, 111 s macOS in
[run 46773717483](https://github.com/Paulo-byt/localnet-lite/actions/runs/46773717483));
reading and typing make up the rest of the 5 minutes.

## Windows (PowerShell)

**1. Install.** Upstream has no Windows wheel for the SDK's native part (`bittensor-core`),
so this downloads the one this project builds in CI and publishes with a checksum and a
build-provenance attestation (see the README to verify the attestation too).

```powershell quickstart
git clone https://github.com/Paulo-byt/localnet-lite
cd localnet-lite
uv sync
$ProgressPreference = "SilentlyContinue"
$base = "https://github.com/Paulo-byt/localnet-lite/releases/download/bittensor-core-0.1.14-win_amd64-r5"
$wheel = "bittensor_core-0.1.14-cp310-abi3-win_amd64.whl"
New-Item -ItemType Directory -Force wheels | Out-Null
Invoke-WebRequest "$base/$wheel" -OutFile "wheels/$wheel"
Invoke-WebRequest "$base/SHA256SUMS" -OutFile "wheels/SHA256SUMS"
$want = (Select-String -Path wheels/SHA256SUMS -Pattern $wheel).Line.Split(" ")[0]
if ((Get-FileHash "wheels/$wheel" -Algorithm SHA256).Hash -ne $want) { throw "checksum mismatch: $wheel" }
uv export --extra sdk --no-hashes --no-emit-project --quiet -o sdk-requirements.txt
uv pip install --only-binary :all: --find-links wheels -r sdk-requirements.txt
```

**2. Check the machine.** `lnl doctor` reports RAM, ports and Python, and recommends a mode:
Lite (it uses about 170 MB), Lite but close apps first (under 0.7 GB free), or Real (less free
than Lite itself uses).

```powershell quickstart
uv run lnl doctor
```

**3. Start the Lite chain.** It runs in the background, ready in about a second, with the
dev accounts funded.

```powershell quickstart
uv run lnl up
```

**4. Run the reference subnet.** The owner creates the subnet, the miner registers and
serves, and the validator queries it, scores it and sets weights. (Normally you'd run the
miner in its own terminal; here it runs in the background and is stopped at the end.)

```powershell quickstart
$env:LNL_MODE = "lite"
uv run python -m examples.reference_subnet.owner
$miner = Start-Process uv -ArgumentList "run", "python", "-m", "examples.reference_subnet.miner", "--port", "8091" -NoNewWindow -PassThru
uv run python -m examples.reference_subnet.validator --rounds 1
taskkill /T /F /PID $miner.Id | Out-Null
uv run lnl down
```

The validator prints a line like `validator scored miner uid 1: 0.971 · weights set ✓`. While the chain runs,
`uv run lnl top` shows the subnet, the neurons and the weights live.

**5. Start your own subnet.** `lnl new subnet` copies the reference subnet into a new
project with its own scenario and tests:

```powershell quickstart
uv run lnl new subnet my-subnet --dir ..
cd ../my-subnet
uv run --project ../localnet-lite python -m pytest
uv run --project ../localnet-lite lnl scenario run scenario.yaml
```

Edit `my_subnet/protocol.py` to change the task; `README.md` in the new folder shows how to
run it.

## macOS and Linux

```bash quickstart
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

## Next

- The real chain: `uv run lnl up --real` runs the official localnet in a GitHub Codespace
  ([REAL_MODE.md](REAL_MODE.md)), and `uv run lnl parity scenarios/basic.yaml` compares
  Lite with Real.
- Something failed? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
- What Lite doesn't do (yet): [LIMITATIONS.md](LIMITATIONS.md).
