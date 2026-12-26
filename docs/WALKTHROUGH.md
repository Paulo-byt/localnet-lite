# Checkpoint 2 walkthrough: a subnet on a 7.9 GB Windows laptop, no Docker, no Rust

The exact commands, in order, to record the demo. They were dry-run on the dev laptop
(Windows 11, 7.9 GB, Chrome and VS Code open) on 2026-11-29; the "you should see" lines come
from that run.

**Setup:** Windows Terminal with **five PowerShell tabs** (or split panes: `Alt+Shift+D`),
each `cd`'d to the repo root (`C:\Users\User\code\localnet-lite`). Name them by role:

| Tab | Role |
|---|---|
| T1 | control: doctor, up, status, down |
| T2 | subnet owner |
| T3 | miner |
| T4 | validator |
| T5 | `lnl top` |

All five tabs must use the same folder: Lite keeps its state in `.lnl\` there.

---

## 0. One-time: install the SDK (before recording)

Run once in **T1** (it's also the README's Windows section). It downloads our published
`bittensor-core` wheel, verifies it, and installs the pinned SDK from binaries only:

```powershell
$tag = gh release list --repo Paulo-byt/localnet-lite --exclude-drafts --limit 1 --json tagName -q '.[0].tagName'
gh release download $tag --repo Paulo-byt/localnet-lite --dir wheels
cd wheels
Get-Content SHA256SUMS | ForEach-Object {
  $hash, $file = $_ -split '\s+\*?', 2
  if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $hash) { throw "MISMATCH: $file" }
  "OK  $file"
}
gh attestation verify (Get-Item *.whl) --repo Paulo-byt/localnet-lite `
  --signer-workflow Paulo-byt/localnet-lite/.github/workflows/windows-wheel.yml
cd ..
uv sync
uv export --extra sdk --no-hashes --no-emit-project --quiet -o sdk-requirements.txt
uv pip install --only-binary :all: --find-links wheels -r sdk-requirements.txt
uv run python -c "import bittensor; print('bittensor', bittensor.__version__)"
```

**You should see:** four `OK` lines, the attestation verified, and the SDK version printed.
(Don't run a plain `uv sync` afterwards: it would remove the SDK again. `uv run` keeps it.)

---

## 1. T1: check the machine

```powershell
uv run lnl doctor
```

**You should see:** a table (OS Windows 11, Python 3.13, RAM total 7.9 GB, RAM available
~1 GB, ports 9944/9945 free, Docker "found" but not needed), then a recommendation (D17). With
0.7 GB or more free: `Recommendation: Lite mode. ... Lite uses up to 168 MB (chain + miner +
validator), which leaves room for Windows and your other apps.` With less, as in this capture
on the test laptop (3 Dec, Chrome and VS Code open):
`Recommendation: Lite mode, but close apps first. 644 MB of 7.9 GB RAM is free. Lite uses up to 168 MB (chain + miner + validator), so it will run; but with under 0.7 GB free, Windows is near its limit and everything may slow down.`
followed by the top apps by memory and `Closing these would free ~4.3 GB, enough to run Lite comfortably.`
Either way, carry on: Lite runs.

## 2. T1: start the Lite chain

```powershell
uv run lnl up
uv run lnl status
```

**You should see:** `Lite chain up at 127.0.0.1:<port> in ~1.3 s (pid …, network label ws://lite.localnet-lite.invalid, 0.25 s blocks).`
and `Dev accounts funded: //Alice, //Bob, //Charlie, //Dave, //Eve, //Ferdie`. Then `status`:
`running …`, `block <n>  subnets [0, 1]  neurons 1 … RSS ~27 MB`.

## 3. T5: start the live view now, so the audience watches everything appear

```powershell
uv run lnl top
```

**You should see:** a full-window view (the terminal's alternate screen) refreshing every
second: `block <n>   ~4 blocks/s   (0.25 s blocks)`, then
`subnet 1 (α)  not started (no start_call yet)` with one neuron (Alice, owner), and a RAM table with just
`lnl-state` (~27 MB). Leave it running.

## 4. T2: the subnet owner creates and activates a subnet

```powershell
$env:LNL_MODE = "lite"
uv run python -m examples.reference_subnet.owner
```

**You should see:** `subnet 2 created and activated; export LNL_NETUID=2` (a few seconds).
**In T5:** a new table, `subnet 2 β  emitting`, with uid 0 = the owner (`5GnAm6…7HQR (owner)`,
permit `yes`).

## 5. T3: the miner registers, publishes its address and serves

```powershell
$env:LNL_MODE = "lite"; $env:LNL_NETUID = "2"
uv run python -m examples.reference_subnet.miner
```

**You should see:** `miner uid 1 serving http://127.0.0.2:8091/sort`. It keeps running.
(It publishes 127.0.0.2 because the real chain rejects exactly 127.0.0.1, and so does Lite.)
**In T5:** uid 1 (`5CS3j9…ccoM`) with ip:port `127.0.0.2:8091`, and `miner` in the RAM table
(~57 MB).

## 6. T4: the validator finds the miner, scores it and sets weights

```powershell
$env:LNL_MODE = "lite"; $env:LNL_NETUID = "2"
uv run python -m examples.reference_subnet.validator --blocks-per-round 20
```

**You should see:** `validator uid 0` straight away (the owner validates; on a new subnet
only the owner holds a validator permit, as on the real chain). The **first round waits up to
~25 s**: the chain counts the 100-block weights rate limit from registration, and Lite does
too. Then one line per round, every ~25 s:
`validator scored miner uid 1: 0.97… · weights set ✓` (on a console that can't show `·` and `✓`: `- weights set (ok)`).
**In T5:** uid 0's `latest weights` becomes `1: 100%`, `validator` appears in the RAM table
(up to about 66 MB), and the total stays under about 160 MB, the sum of the three peaks
([ram_0.4.0.md](evidence/ram_0.4.0.md)).

**Point to make on camera:** a chain, a miner and a validator, as three separate Windows
processes, in about 160 MB (measured on 0.4.0: 159.8 and 160.3 MB, [ram_0.4.0.md](evidence/ram_0.4.0.md)), with no Docker, no WSL and no Rust.

## 7. Stop everything

1. **T5:** `Ctrl+C`. The window returns to your shell, the last frame is printed once, then
   `lnl top stopped.`
2. **T4:** `Ctrl+C`. You see `validator stopped.`
3. **T3:** `Ctrl+C`. You see `miner stopped.`
4. **T1:**

```powershell
uv run lnl down
uv run lnl status
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'localnet_lite|reference_subnet' }
Test-Path $HOME\.bittensor
```

**You should see:** `Lite chain stopped.`, then `Lite chain is not running. Start it with: lnl up`,
then **no processes** listed, and `False` (nothing was written to `~\.bittensor`).

---

**If something differs:**
- `lnl up` says "already running": a previous run is still up. Run `uv run lnl down` first.
- The miner fails to bind 8091 (port in use): add `--port 8092`; T5 shows the new address.
- `ModuleNotFoundError: bittensor`: step 0 was undone by a plain `uv sync`. Re-run its last three lines.
- A firewall prompt shouldn't appear (everything listens on loopback); if one does, Cancel is fine.
