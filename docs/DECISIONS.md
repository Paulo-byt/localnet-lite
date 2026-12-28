# Decisions

Newest at the bottom. Each entry gives the date, the decision, the evidence and the consequences.
Changing the bittensor pin requires a new entry here (CLAUDE.md, rule c).

---

## D1. Python 3.12 only (2026-11-29)

**Decision.** `.python-version` is `3.12` and `requires-python = "==3.12.*"`. uv picks 3.12
regardless of what `python` on PATH points to.

**Why.** The development machine's default `python` is 3.14.5, and a second interpreter
(3.12.0) is installed. The brief targets 3.12. Pinning one minor version keeps local runs, CI
and the lockfile identical. The SDK supports 3.10–3.14, so 3.12 is well inside its range.

**Revisit when** users ask to run on 3.13/3.14. Widening the pin is cheap; CI only needs a
matrix axis.

---

## D2. bittensor SDK pinned to `bittensor==11.3.7`, as an optional extra (2026-11-29)

**Decision.** Pin `bittensor==11.3.7` in exactly one place: the `sdk` extra in
`pyproject.toml` (`uv sync --extra sdk`). It is **not** a default dependency, and Phase 0
doesn't import it.

### What I verified (2026-11-29)

| Fact | Evidence |
|---|---|
| The old SDK repo is archived | `github.com/opentensor/bittensor` redirects to `RaoFoundation/bittensor`: `archived: true`, last push 2026-07-10. Its README says SDK development moved to the subtensor monorepo (`sdk/python`), which "ships as Bittensor 11: one package containing the SDK, `btcli`, and the wallet". |
| The org rename is a transfer, not a lookalike | `opentensor/subtensor` resolves to `RaoFoundation/subtensor`, with the same creation date (2023-03-02) and the same star counts. The PyPI `bittensor` and `bittensor-core` projects both list `RaoFoundation/subtensor` as their repository. |
| Latest stable is 11.3.7 | PyPI JSON API: 11.3.7 uploaded 2026-11-25. The previous stable releases were 11.3.6 (11-24) and 11.3.5 (11-20); rc builds come out in between. Not yanked. `requires-python <3.15,>=3.10`. |
| v10's last release is 10.5.0 | Still installable, but no further v10 releases are coming. |
| 11.3.7's dependencies | `bittensor-core>=0.1.10,<0.2.0`, `eth-account`, `qrcode`, `rich`, `typer`, `websockets`. The lock resolves `bittensor-core==0.1.14`. |

**Why 11.3.7.** It's the newest non-rc release, and v11 is the only maintained line. Pinning
an exact version stops the frequent releases (several a week) from changing behaviour under
us mid-hackathon.

### Windows / Python 3.12 install check: it does **not** install cleanly

- `bittensor` itself is pure Python (`py3-none-any` wheel), but it requires `bittensor-core`,
  a Rust/PyO3 extension built with maturin.
- **No `bittensor-core` release has ever shipped a Windows wheel.** I checked the file list
  of all 44 releases (0.1.0rc6 to 0.1.14) and none has a `win` wheel. 0.1.14 ships manylinux
  x86_64/aarch64 and macOS x86_64/arm64 wheels, plus an sdist. Upstream's
  `build-core-wheels.yml` says so explicitly:
  *"plus an sdist fallback for everything else (requires a Rust toolchain to build)"*.
- `uv pip install --only-binary :all: bittensor==11.3.7` on Windows / CPython 3.12.0 fails:
  *"bittensor-core>=0.1.11rc82 has no usable wheels"*.
  (0.1.10 only ever shipped as `0.1.10rc81`, so the first version that satisfies `>=0.1.10`
  is 0.1.11rc82.)
- I also tried a **source build** on this machine (Windows 11, 7.9 GB, Rust 1.98.1 MSVC
  toolchain present). uv installed maturin, then `cargo metadata` began fetching git
  dependencies: **`RaoFoundation/polkadot-sdk`** (very large) and two forks on a third-party
  account, **`gztensor/zstd-safe`** and **`gztensor/zstd-sys`**. After about 8 minutes cargo
  was still on that first fetch, with nothing compiled, so I stopped it and killed the process
  tree. This machine also has **no MSVC Build Tools** (no `vswhere`/`link.exe`), so the
  `x86_64-pc-windows-msvc` link step would have failed even after the fetch.
- v10 doesn't avoid this either: 10.5.0 depends on `bittensor-wallet` and `bittensor-drand`,
  and neither ships Windows wheels.

**Consequences.**

1. A hard dependency would make `uv sync` on Windows (this laptop and CI's `windows-latest`)
   attempt a Rust build. That breaks CLAUDE.md rule (a) and the acceptance criteria, so the
   SDK is an optional extra instead.
2. CI job `sdk-extra` installs the extra with `--no-build-package bittensor-core` on Ubuntu
   and macOS, which proves the pin resolves to wheels where upstream publishes them.
3. **Open question for Phase 1:** on native Windows, a user's miner and validator can't
   `import bittensor` without Rust plus MSVC Build Tools and a large git fetch. Lite mode's
   promise for Windows depends on resolving this. Options are listed in ARCHITECTURE.md
   (open question Q1).

**Supply-chain note.** The sdist build pulls git dependencies from `gztensor/*`, which is
outside the RaoFoundation org. That matters to anyone who builds from source.

---

## D3. `lnl doctor` memory budget: measured peak is ~36 MB (2026-11-29)

**Budget.** Peak memory under 150 MB.

**Method.**

- `scripts/measure_doctor_memory.py` runs `doctor` in a fresh interpreter and reports the
  process's peak RSS (Windows: `peak_wset`; Linux: `ru_maxrss` KiB; macOS: bytes).
  `tests/test_memory_budget.py` asserts it stays under 150 MB on every CI OS.
- I also polled the whole `uv run lnl doctor` process tree from outside every 2 ms, reading
  each process's `peak_wset`.

**Results on the dev machine** (Windows 11, 7.9 GB, CPython 3.12.0, typer 0.29.3, rich 15.0.0,
psutil 7.2.2):

| Measurement | Peak |
|---|---|
| Python process running `doctor` (5 runs) | 35.8–36.1 MB |
| `uv run lnl doctor`, whole tree (3 runs): `uv.exe` 24.2 + `lnl.exe` launcher 4.4 + venv redirector 3.8 + Python 36.0 | ≤ 68.4 MB total (sum of per-process peaks, an upper bound) |

**Notes.** typer 0.29 depends on pydantic, but pydantic isn't imported on the CLI's start-up
path (checked through `sys.modules`). `doctor.py` is imported lazily, inside the command.
Never import `bittensor` on the CLI's start-up path.

---

## D4. `lnl doctor` recommendation rule (2026-11-29, provisional; superseded by D9)

**Rule.** Recommend **Lite** if available RAM is at least 2.0 GiB (the 1.5 GiB Lite budget
plus 0.5 GiB headroom); otherwise recommend **Real**. Ports and Docker are reported but don't
change the recommendation. Busy ports print a note.

**Observed.** On the dev machine, with Chrome and VS Code open, available RAM was 1.7 GB, so
doctor recommends Real. Needs a decision (see the Phase 0 report): either keep the headroom,
or treat the OS's "available" figure as already including headroom and use 1.5 GiB.

**Update (2026-11-29, decided).** Keep 2.0 GB, as the named constant
`LITE_MIN_AVAILABLE_GB_PROVISIONAL` in `doctor.py`. It's provisional: replace it with measured
Lite-mode usage once the Lite chain exists (Spike 3 measured the bare process model at about
60–75 MB; see SPIKE.md). When doctor recommends Real for low RAM, it now lists the top 3 apps by
reclaimable memory (all processes of an app grouped) and whether closing them would be enough.
"Reclaimable" counts resident private memory only (Windows `min(rss, private)`, Linux
`rss - shared`, macOS `rss`), so shared pages across many Chrome processes aren't counted twice.

**Port check.** Bind-only probe on 127.0.0.1. On Windows it uses `SO_EXCLUSIVEADDRUSE` so a
wildcard listener elsewhere is detected. It never calls `listen()`, so there's no firewall
prompt. IPv6-only listeners aren't detected yet.

**Docker.** Detected with `shutil.which("docker")` only, without running Docker. On the dev
machine, a Docker Desktop install from March 2024 is present with its service stopped; doctor
reports the CLI path for information only.

---

## D5. Windows SDK route: CI-built `bittensor-core` wheel, time-boxed (2026-11-29)

**Decision (from the Phase 0 review).** Build `bittensor-core` for Windows in CI only, never on
the dev laptop. Time-box: about 6 hours of CI attempts.

**Outcome (Spike 1, SPIKE.md).** It worked on the 3rd build attempt, using 19 minutes of runner
time. The `cp310-abi3-win_amd64` wheel (5.9 MiB, 682 s cold build) plus `bittensor==11.3.7`
installs from binaries only and passes the offline smoke test on **Windows + Python 3.13
(7/7)**. On **Python 3.12** the native code works, but the SDK can't write wallet keyfiles:
`keyfiles.py` calls `os.fchmod`, which Windows only has from 3.13.

**Versions and artifacts.** Other docs write these as `<SDK>` / `<CORE>` (rule c).

| | Value |
|---|---|
| `<SDK>` (pin in the `sdk` extra) | `11.3.7` |
| `<CORE>` (`bittensor-core`, locked in `uv.lock`; 11.3.7 requires `>=0.1.10,<0.2.0`) | `0.1.14` |
| sdist built | `bittensor_core-0.1.14.tar.gz`, sha256 `a7b85e2ffc2818bd624c7c3938ea61de2d844bfd9be2f08c983b5499ce895c07` |
| wheel produced | `bittensor_core-0.1.14-cp310-abi3-win_amd64.whl`, sha256 `1b7bf9a13c785c2812e66dc29b734f8a1bb9f862b30ccf9c90107afd039b3352` (artifact of run 46213600969; GitHub keeps artifacts for 90 days by default) |

**Consequences.**
- D1 (Python 3.12 only) is now an open question: see ARCHITECTURE.md, open question 1.
- The wheel isn't distributed yet; how to distribute it is ARCHITECTURE.md open question 2.
- The upstream proposal is drafted (`UPSTREAM_PROPOSAL.md`) and **not sent**.
---

## D6. Move to Python 3.13 (2026-11-29; supersedes D1)

**Decision.** `.python-version` is `3.13` and `requires-python = "==3.13.*"`. CI follows
`.python-version`. On the dev machine, 3.13 is a uv-managed interpreter
(`uv python install 3.13`, CPython 3.13.18); the system Python is unchanged.

**Why.** Spike 1 (D5): on Windows, the SDK's `keyfiles.py` calls `os.fchmod`, which CPython
has on Windows only from 3.13. On 3.13, wallet creation, reload and sign/verify pass on
Windows with our wheel (7/7); on 3.12 they fail. The `cp310-abi3` wheel needs no rebuild.

**Also.** In-memory dev keys (`localnet_lite.dev_keys`) let the quickstart run with no wallet
files at all, on any Python version.
---

## D7. Wheel publishing, plug-in and reference workload (2026-11-29)

**Windows wheel publishing.** `windows-wheel.yml` with `release=true` builds from the
hash-checked sdist, writes `SHA256SUMS`, attests the wheel with
`actions/attest-build-provenance`, verifies it with `gh attestation verify` in the test job,
and creates a **draft** release; a maintainer publishes it. First draft: run 46219495847, tag
`bittensor-core-0.1.14-win_amd64-r5`, wheel sha256
`33af82f5ef739b00d0e7e8bfb81a459ea18802247722f3ad8bf4d4add68690d9`, attestation 73601944,
built at commit `332cd67`. The build is **not bit-for-bit reproducible**: the same source and
toolchain produced `1b7bf9a1…` in Spike 1. Users therefore verify by attestation and
`SHA256SUMS`, not by rebuilding.

**Plug-in.** Explicit, one line: `localnet_lite.connect()` / `connect_blocking()`, using only
public SDK constructor parameters. With `LNL_MODE` unset it is the unchanged SDK client;
unknown modes fail closed. Design only; it gets built with the Lite chain
(LITE_CHAIN_SPEC.md §2).

**Reference workload.** No official subnet template works with `<SDK>` = 11.3.7 (the only one
is archived and targets the removed Axon/Dendrite stack). The reference is our own
`examples/reference_subnet/` (owner/miner/validator, plain HTTP + btauth/1). Its `Substrate`
calls are traced in CI and define LiteSubstrate's required surface.

**Housekeeping.** All commits were rewritten to the GitHub noreply address (git-filter-repo
via `uvx`: mailmap plus a `pyproject.toml` text replacement) and force-pushed once
(`54735d7` → `3176fff`). Dates and messages are unchanged, except that filter-repo updated one
in-message reference to a rewritten commit hash.
---

## D8. Lite chain core: captured defaults, ML-KEM, and deviations from the spec (2026-11-29)

**Captured defaults.** `src/localnet_lite/defaults/localnet_capture.json` comes from the CI job
`localnet-capture.yml` against `ghcr.io/raofoundation/subtensor-localnet:devnet` (digest
`sha256:90eaa14cfa40ce0d5cf383ee8377acc91defdaf6b5d3982a7db1cf04148ffae8`, spec 497,
captured 2026-11-29; primary run 46277767386, plus the non-owner Q1 probe from run 46277003269).
Lite reads its chain parameters only from this file.

**The four spec §9 answers** (from the capture):

| Question | Answer |
|---|---|
| Q1: validator stake before `set_weights`? | Stake isn't the gate (`StakeThreshold` = 0); a **validator permit** is. The owner's uid always passes; a non-owner without a permit gets `NeuronNoValidatorPermit` (*26 Dec 2026: on the localnet v602 image the node refuses that call at submission with `BadRequest`, its pool code for the same rule; capture run 51949666480, D24*). `AddStake` with default slippage protection failed (`SlippageTooHigh`); whether staking then earns a permit wasn't confirmed. |
| Q2: `start_call` before emissions? | **Yes.** No emissions until it. `StartCallDelay` = 0 on localnet, so it's allowed immediately; it sets `FirstEmissionBlockNumber = block + 1` and `SubtokenEnabled`. |
| Q3: consensus type shape | `SubnetEpochConsensus` decodes to the plain string `"Yuma"`. |
| Q4: costs | Network: 1000 TAO lock (`NetworkMinLockCost`) + 1,731,779 rao fee. Neuron: burns `Burn[netuid]` (about 1 TAO, adjusting). A new subnet registers the owner hotkey as uid 0. |

Other captured defaults: 0.25 s blocks; tempo 10; `ImmunityPeriod` 5000; `WeightsSetRateLimit`
100 (counted from registration: the chain sets `LastUpdate` when a neuron registers);
`ServingRateLimit` 50; `MaxAllowedUids` 256; `MaxAllowedValidators` 64; `MinAllowedWeights` 1;
`MaxWeightsLimit` 65535; `ExistentialDeposit` 500 rao; only Alice is pre-funded (1,000,000 TAO);
subnets 0 and 1 exist at genesis; a new subnet is netuid 2.

**ML-KEM (MEV Shield key): no library.** The SDK's native core has `encrypt_mlkem768` but no
key generation, and no SDK dependency provides ML-KEM. Lite never decrypts (its signer records
the inner call), so it only needs a *format-valid* ML-KEM-768 public key: 3×256 coefficients
below q = 3329, ByteEncode12-packed, plus a 32-byte seed, built from `secrets`, with no secret
key in existence. Tests check that the SDK's own `encrypt_mlkem768` accepts it. Security
strength is irrelevant for local dev. (The user's instruction was to pick a library with wheels
for all three OSes if the SDK has none; avoiding the dependency altogether seemed better.)

**Lite's deliberate overrides** (`lite/defaults.py`, `LITE_OVERRIDES`):
- `CommitRevealWeightsEnabled` off. The localnet default is on, and the SDK then
  timelock-encrypts weights to a drand round inside the intent, before any `Substrate` call
  sees them; Lite can't decrypt them. Enabling it on Lite is refused with a clear error.
- `AdminFreezeWindow` 0. With tempo 10 the localnet default (10) blocks owner hyperparameter
  calls in every block but the epoch block; the capture (and Real mode) shrink it as root.
- All dev accounts funded (Bob…Ferdie 10,000 TAO each), so a quickstart needs no transfers.

**Deviations from LITE_CHAIN_SPEC.md, and why:**
1. **7 transactions, not 5.** The owner must call `start_call` (no emissions otherwise) and
   turn commit-reveal off (or weights go through drand commits). Both are now in the workload.
2. **15 storage reads, not 14.** On a real chain the executor also reads `SubnetLocked` after
   the `NetworkAdded` event; the fake-based trace never produced that event.
3. **19 Substrate methods, not 18.** The real chain's trace adds `decode_scale`: the SDK
   decodes composed calls to recognise registrations. Lite's `compose` returns bytes-only calls
   like the RPC backend's, so the SDK takes the same path.
4. **The owner validates.** On a new subnet only the owner holds a permit (Q1); a non-owner
   validator is refused on the real chain, and on Lite.
5. **The miner publishes 127.0.0.2** (or the primary IPv4 where 127/8 isn't routed, e.g.
   macOS): the chain rejects exactly 127.0.0.1 in `serve_axon`, and so does Lite.
6. **Registrations happen before `start_call`, with a bounded retry.** On the official
   localnet's 0.25 s blocks, roughly a third of shielded-registration attempts landed (captures
   3–8). The workload retries on the two observed transient errors only.
7. **No historical state.** Reads pinned to an older block see the current state.
8. **Error names corrected from the pallet source:** `serve_axon` raises
   `HotKeyNotRegisteredInNetwork` (not `NotRegistered`); burned registration's balance error is
   `NotEnoughBalanceToStake`; `register_network`'s is `CannotAffordLockCost`.
9. **Network lock cost and burn are constant** in Lite (the chain adjusts both over time).
10. **Lite's `connect()` points the SDK's token-symbol cache into `.lnl/`**, using the SDK's own
    `BTCLI_TOKEN_SYMBOLS_CACHE` setting, so `Client.connect` never writes `~/.bittensor`.
---

## D9. Measured Lite RAM; doctor's threshold (2026-11-29; supersedes D4's 2.0 GB)

**Method.** `examples/reference_subnet/run_lite.py` runs the reference subnet on Lite as
separate OS processes: `lnl up`, then owner, miner, and a validator doing 2 rounds, all at the
captured 0.25 s block time. It samples each role's process tree every 20 ms (on Windows also the
OS-recorded peak working set). **Sum of peaks** is each process's own peak added together, an
upper bound; **concurrent** is the highest simultaneous total.

| Where | Python | lnl-state | miner | validator | sum of peaks | concurrent |
|---|---|---|---|---|---|---|
| Dev laptop (Windows 11, 7.9 GB), run 1 | 3.13.18 | 43.6 | 61.7 | 62.8 | 168.1 MB | 166.8 MB |
| Dev laptop, run 2 | 3.13.18 | 44.1 | 61.7 | 62.6 | **168.3 MB** | 166.7 MB |
| windows-latest (CI run 46282097953) | 3.13.17 | 39.4 | 62.1 | 66.5 | 168.1 MB | 165.5 MB |
| ubuntu-latest (same run) | 3.13.18 | 35.1 | 69.9 | 70.2 | 175.1 MB | 174.1 MB |
| macos-latest (same run) | 3.13.17 | 31.8 | 72.2 | 75.4 | 179.4 MB | 178.7 MB |

**Re-measured 2026-12-02**, after Yuma, the coinbase and staking were added to Lite (same
method):

| Where | Python | lnl-state | miner | validator | sum of peaks | concurrent |
|---|---|---|---|---|---|---|
| Dev laptop, run 1 | 3.13.18 | 44.2 | 62.1 | 62.8 | 169.0 MB | 168.1 MB |
| Dev laptop, run 2 | 3.13.18 | 44.4 | 61.7 | 62.3 | 168.4 MB | 166.9 MB |
| windows-latest ([CI run 46774775135](https://github.com/Paulo-byt/localnet-lite/actions/runs/46774775135)) | 3.13.17 | 39.7 | 62.4 | 66.5 | 168.7 MB | 166.1 MB |
| ubuntu-latest (same run) | 3.13.18 | 35.1 | 69.9 | 69.3 | 174.3 MB | 173.8 MB |
| macos-latest (same run) | 3.13.17 | 32.1 | 71.9 | 75.1 | 179.1 MB | 178.4 MB |

Every figure is within 1 MB of the first measurement, so the threshold below stays at 168.3 MB.

**Re-measured 2026-12-04** (readiness D), after commit-reveal, registration prices and events
were added (same method):

| Where | Python | lnl-state | miner | validator | sum of peaks | concurrent |
|---|---|---|---|---|---|---|
| Dev laptop, run 1 | 3.13.18 | 45.0 | 62.1 | 62.9 | **169.9 MB** | 168.3 MB |
| Dev laptop, run 2 | 3.13.18 | 44.7 | 61.8 | 62.9 | 169.4 MB | 168.4 MB |
| windows-latest ([CI run 47235037368](https://github.com/Paulo-byt/localnet-lite/actions/runs/47235037368)) | 3.13.17 | 40.2 | 62.3 | 67.0 | 169.5 MB | 167.1 MB |
| ubuntu-latest (same run) | 3.13.18 | 35.4 | 70.1 | 69.6 | 175.1 MB | 174.5 MB |
| macos-latest (same run) | 3.13.17 | 32.5 | 72.2 | 75.6 | 180.4 MB | 179.7 MB |

The laptop peak rose by 1.6 MB, so the threshold follows it: **169.9 MB**
(`LITE_MEASURED_PEAK_MB`). That is stricter, not looser: Real is recommended slightly sooner.
The printed "about 170 MB" and D17's 0.7 GB comfort level don't change. `lnl doctor` itself
peaked at 38.9 MB (D3 budget: 150 MB).

**Re-measured again 2026-12-04, end of Phase 8** (the TAO side, commitments, the pool), same
method:

| Where | Python | lnl-state | miner | validator | sum of peaks | concurrent |
|---|---|---|---|---|---|---|
| Dev laptop, run 1 | 3.13.18 | 45.1 | 62.2 | 63.1 | **170.4 MB** | 168.7 MB |
| Dev laptop, run 2 | 3.13.18 | 43.7 | 62.1 | 63.0 | 168.8 MB | 167.3 MB |
| windows-latest ([CI run 47307510710](https://github.com/Paulo-byt/localnet-lite/actions/runs/47307510710)) | 3.13.17 | 40.2 | 62.4 | 66.7 | 169.2 MB | 166.9 MB |
| ubuntu-latest (same run) | 3.13.18 | 35.5 | 75.1 | 73.5 | 184.1 MB | 183.6 MB |
| macos-latest (same run) | 3.13.17 | 32.8 | 72.4 | 75.7 | 180.9 MB | 180.2 MB |

The floor follows the laptop peak to **170.4 MB** (still "about 170 MB"). Linux rose by about 9
MB since the morning (the miner, 70.1 to 75.1 MB); Windows and macOS moved by under 2 MB.
`lnl doctor` peaked at 39.7 MB.

**The Linux rise, explained (Phase 8B).** The miner's Linux RSS stepped from about 71 to 75 MB
at commit `0fccb5e` and stayed there. It wasn't the runner image: the morning's commit re-run
on today's image measured 70.2 MB. It wasn't Python or the packages either: same uv 0.13.12,
the same CPython 3.13.18 build, and the same 41 locked versions and wheels. The one runtime-relevant
change in `0fccb5e` was `uv.lock` (the bittensor-core pin), which gave CI's uv cache a new key,
so uv freshly downloaded several wheels instead of restoring them.

`tools/miner_mem_profile.py` (workflow `memory-diag.yml`, runs 47343403787 and 47343411419)
breaks the miner's RSS down by mapping, from each lock with its own cache:

| | old lock, old cache | new lock, new cache |
|---|---|---|
| anonymous memory | 29,040 kB | 29,036 kB |
| heap | 11,356 kB | 11,384 kB |
| python3.13 binary | 19,892 kB | 19,892 kB |
| `bittensor_core.abi3.so` | 4,164 kB | 6,660 kB |
| `_pydantic_core.so` | 3,244 kB | 4,364 kB |
| `_regex.so`, `libc.so.6` | 2,364 kB | 2,624 kB |
| **miner total** | **72,632 kB** | **76,484 kB** |

The private memory the miner allocates is identical. The difference is all in file-backed
pages of native extension libraries, the same files at the same versions. How many of a
library's pages are resident depends on the kernel's page cache and its fault-around, which
depend on how the files got onto the disk (fresh download or cache restore). So this is not a
regression and nothing to fix in our code. It also explains why only Linux moved. The Lite
floor (Windows and the laptop) is unaffected.

Every run set weights in 2 of 2 rounds and left no process running and no file in the home
directory. `lnl up` was ready in 0.05–1.7 s (target: under 10 s). About **9× under the 1.5 GB
target**, before the developer's own model code.

**Decision.** Doctor recommends Lite when free RAM is at least **measured peak + 0.5 GB =
168.3 MB + 0.5 GiB ≈ 0.66 GB** (`LITE_MEASURED_PEAK_MB`, `HEADROOM_GB` in `doctor.py`). The
peak is the higher Windows figure, the sum of peaks, to stay conservative. On the dev laptop
(1.3 GB free with Chrome and VS Code open) doctor now recommends Lite, where the provisional
2.0 GB rule said Real. *(Superseded by D17: 0.66 GB is now the comfortable level, not a
requirement; Real is recommended only below Lite's own 168 MB.)*

**Caveat.** This is the reference workload (trivial miner work). A real subnet's model code
adds its own memory on top; the headroom covers small workloads only.

---

## D10. Real mode, scenarios and parity; what parity found (2026-11-30)

**Real mode.** A compose devcontainer runs the official localnet image **pinned by digest** to
the image `localnet_capture.json` was captured from, with the image's own entrypoint. A small
workspace container shares its network. Compose was chosen over Docker-in-Docker because there
is no daemon to start, it uses less of the codespace, and the localnet runs exactly as
`docker run <image>` does in the capture and drift jobs. `lnl up --real` uses only `gh`:

- it finds or creates **one** codespace named `lnl-real`, on the machine type with the fewest
  cores, with a 30-minute idle timeout;
- it forwards 9944/9945 with `gh codespace ports forward`, the only process left running.

Nothing needs Docker on the laptop. The "any Docker host" alternative is `LNL_REAL_ENDPOINT`.

**Scenarios.** Plain YAML validated with pydantic:

- Roles map to distinct dev accounts, and the first step creates the scenario's own subnet.
- Steps are chain-level only. The reference validator's HTTP query is off-chain, so
  `basic.yaml` reproduces the workload's chain actions, not its HTTP traffic.
- A step may expect a named chain error. A run stops at the first step that doesn't go as
  expected.
- On Real, setup (reported separately, never compared) funds the roles from //Alice, and has
  root set AdminFreezeWindow to 0 before the first owner hyperparameter call.

**Parity report categories.**

- *Differences* fail the command: step outcomes, uids, hotkeys, axons, permits, `active`,
  weights rows and commit-reveal.
- *Expected differences* never fail it: incentive, dividends, rank, trust, consensus,
  emission and stake, which Lite approximates.
- *Notes*: the netuid, Real's registration retries, and setup.

**What the first CI parity run found** (run 46405369378, official image, pinned SDK):

1. `no_permit_validator`: every step matched, including `NeuronNoValidatorPermit`. (*26 Dec
   2026: against v602 both chains now answer `BadRequest` at submission; D24.*)
2. **`active` differed:** Lite always reported `True`. The runtime ignores the stored
   `ActivityCutoff` (5000). At each epoch it marks a neuron inactive when
   `last_update + factor x tempo / 1000 < current block`, with a default factor of 13889, which
   is 138 blocks at tempo 10 (`utils/misc.rs get_activity_cutoff_blocks`; subtensor docs).
   Applying that rule to the real run's blocks reproduces every observed value. **Fixed in
   Lite:** `active` is recomputed at each epoch, and an inactive validator's weights don't
   count in Lite's (approximate) emissions until it sets weights again. The default factor
   isn't in the capture (only its bounds, 1000–50000), so it's a constant in `state.py`.
   In the next run (46411341691) the rule, applied to Real's own block numbers, reproduced
   every flag. The flags still differed between the sides because Real spends many more blocks
   per run (registration retries). So `active` counts as a match when equal, and is an
   *expected difference (block timing)* when not.
3. **Retried shielded registrations fail in a second way.** Attempt 1 hits a shield flake,
   then a later, re-signed attempt fails with `AncientBirthBlock` (run 46405369378) or
   `BadProof`, "the signature does not match the extrinsic payload" (runs 46411341691 and
   46414050051). It isn't the chain's age: letting it pass block 300 first didn't help, and the
   failure then came at block ~800. Both are now retried: the SDK's own remedy for `BadProof`
   is to re-sign and retry, each attempt re-signs, and the metagraph is re-checked first.
   **Root cause open.** It's probably the same "signature does not match" that stopped the Q1
   probe (D8).
4. **Correction to D8: the other dev accounts are pre-funded too.** D8 says "only Alice is
   pre-funded", but the capture only ever read Alice's balance. The Real-side setup now records
   each role's balance before the scenario. On this image //Bob and //Charlie start with
   1,000,000 TAO, and //Dave, //Eve and //Ferdie with 2,000 TAO (run 46414050051). D8's text
   is left as written; this entry supersedes it.

**Not yet done:** a live codespace run. This laptop's gh token lacks the `codespace` scope, and
adding it needs the user's browser approval.

---

## D11. Real-mode devcontainer after the first live run (2026-11-30; amends D10)

**Changed.** D10's devcontainer was a bare base image next to the localnet, reachable only
through compose networking. That passed the Dev Containers CLI check in CI, but not
Codespaces:

- Codespaces' port forwarding runs `node` inside the dev container ("exec: node: executable
  file not found").
- `gh codespace ssh` and `gh codespace logs` need sshd.

The workspace container now has the Node.js feature (the binary only; with the feature's
apt extras the build took 18 minutes, without them 44 s) and the sshd feature. The localnet
also publishes 9944/9945 on the codespace VM's loopback.

`lnl up --real` restarts the `gh` forwarder while the node is still starting, because the
forwarder exits on the first refused connection.

**Learned.** The chain starts from genesis whenever the codespace starts. Shielded
registration through the laptop-to-codespace link failed in all 20 attempts; that's open
(REAL_MODE.md, Known issues). Evidence: `docs/evidence/real_mode_live_2026-11-30.md`.

---

## D12. Yuma consensus and the coinbase, ported from the runtime (2026-12-01)

**Source.** The captured localnet image (`ghcr.io/raofoundation/subtensor-localnet@sha256:90eaa14c…`)
carries the label `org.opencontainers.image.revision = 24e1fc7b12ea7ce9d390925dac602ba961997824`
of RaoFoundation/subtensor. It was read from the registry's image config; this is the same commit
CI's SDK fake comes from. Lite follows that commit:

| What | File at 24e1fc7b |
|---|---|
| Epoch (Yuma branch, classic bonds) | `pallets/subtensor/src/epoch/run_epoch.rs`, `epoch_mechanism_with_budgets` |
| Matrix helpers, weighted median, EMA | `pallets/subtensor/src/epoch/math.rs` |
| Per-block emission, owner/validator/miner split, epoch scheduling, payouts | `pallets/subtensor/src/coinbase/run_coinbase.rs` (`emit_to_subnets`, `drain_pending`, `distribute_emission`, `distribute_dividends_and_incentives`) |
| Emission weights (owner 11796/65535; validator half the rest; miner the remainder) | `pallets/subtensor/src/subnets/emission_weights.rs` |
| Block emission (1 alpha before halvings) | `pallets/subtensor/src/coinbase/block_emission.rs` |
| Defaults: Kappa 32767, BondsMovingAverage 900000, BondsPenalty 65535, Yuma3 off, liquid alpha off | `runtime/src/lib.rs`, `pallets/subtensor/src/lib.rs` |

**What Lite now does** (`lite/yuma.py`, `lite/fixed.py`, `lite/state.py`):

- I32F32/I64F64/U96F32 arithmetic on integer bits, in the runtime's order, truncating as the
  `fixed` crate does for non-negative values.
- Per block after `start_call`, alpha accrues to the owner, validator and miner slots.
- Every `tempo` blocks the epoch runs; it also runs before `start_call`, with nothing to pay.
  The epoch computes:
  - stake normalisation and validator permits (top-k by stake, plus the owner);
  - active stake, and the weight masks (no permit, self-weight except the owner, outdated);
  - the stake-weighted median consensus, then clipping and validator trust;
  - incentive, the classic EMA bonds and dividends;
  - the emission split, with leftover rao apportioned in uid order.
- Payouts: the owner cut goes to the owner hotkey; incentive to miners (burned for owner
  hotkeys); dividends pro rata from the validator pool, or from both pools when no one has
  incentive.
- Rank, trust and pruning score are empty lists, as the runtime returns.

**Checked.**

- Per block: 410,002,288 rao to each of the validator and miner slots, and 179,995,422 to the
  owner. Per 10-block epoch that's 4,100,022,880 and 8,200,045,760, which is what Real paid in
  every parity run.
- Real's many_miners epoch is reproduced to the rao: owner 4,100,022,880; m1 1,640,004,145;
  m2 1,229,996,853; m3 820,014,584; m4 410,007,292 (`tests/test_yuma.py`).

**Parity.** Consensus, incentive, dividends, rank, trust, emission and bonds are now compared
exactly, with no tolerance (all are integers on both chains). The scenarios end with
`wait_epochs: 2`, so both chains are read after the same epochs. Two fields remain expected
differences, each for a timing reason:

- `active`: the same rule on both, but a different number of blocks per run;
- alpha stake: it accumulates every epoch since start_call.

**Not ported:** commit-reveal masking (Lite has no commit-reveal), the Null consensus type,
mechanisms other than 0, root dividends (no root stake on a localnet), childkeys, collateral,
and the alpha-in/TAO pool injection, which affects prices, not payouts. (Later, D24: the
commit-reveal mask, Null, liquid alpha, the exact mainnet stake vector and the mechanism fold
are ported, for Lite and the mainnet replay.)

---

## D13. Real mode registers neurons in the clear (2026-12-01)

**Decision.** In Real mode, neuron registration uses `client.submit_call(burned_register,
shielded=False)`, the SDK's documented opt-out, instead of `execute(BurnedRegister)`, which
always uses MEV Shield. It lives in `localnet_lite.registration` and is used by the scenario
runner and the reference subnet. Lite mode keeps the SDK default, so the trace parity with the
real capture is unchanged.

**Why.** Through a remote link, shielded registration on the official localnet's 0.25 s blocks
can't land. The shield key is usable for about two blocks, and the 8-block era is anchored 4–6
blocks behind the head. The SDK's sequential round trips outlast both once RTT reaches about
100 ms.

| | Result |
|---|---|
| Live codespace | 0 of 20 |
| CI, shielded, ~100–500 ms RTT | 0/4 at most delays |
| CI, unshielded, 302 and 502 ms RTT | 4/4, no errors |
| CI, 0 ms RTT, either way | 4/4 |

Full record: `docs/evidence/registration_investigation.md`.

**Trade-off.** Shield protects a mempool entry from front-running. A private localnet with
public dev keys has nothing to protect, and the chain applies the same `burned_register`
either way. On a public network nothing changes: `connect()` without `LNL_MODE` is the plain
SDK. Parity now compares Lite's shielded registration with Real's unshielded one, which is the
same pallet call with the same outcome.

**Kept as a test.** `real-mode.yml`'s `remote-link` job runs `lnl parity scenarios/basic.yaml`
through a 150 ms (each way) delay proxy on every push.


**Amended 2026-12-03 (readiness A1).** It applied only to code using our helper: a developer's
own `client.execute(bt.BurnedRegister(...))` was still MEV-shielded, so it failed through the
link. Now the client `connect()` returns in Real mode (and the one inside `connect_blocking()`)
sends `BurnedRegister` through `submit_call(..., shielded=False)`, unless the caller asks for
Shield, uses a proxy, or has a policy that refuses raw calls. The SDK isn't patched: this is a
subclass of `bt.Client` using its public methods. Exact cases: REAL_MODE.md, "When MEV Shield
is used". CI checks a fresh `lnl new subnet` project and a direct `execute(BurnedRegister)`
through the 300 ms-RTT proxy.

**Amended 2026-12-26 (0.4.0, bittensor 11.3.17).** The SDK no longer has a public way to
register in the clear. `submit_call` refuses `burned_register` ("use
SubtensorModule.register_limit with limit_price in RAO"), and refuses `register_limit` with
`shielded=False` ("burned registration must be submitted MEV-shielded"). Shielded
registration still fails over a delayed link: in
[run 51890580662](https://github.com/Paulo-byt/localnet-lite/actions/runs/51890580662) it
landed 4 of 4 at 0 ms and 0 of 4 at each of 50, 100, 150 and 250 ms one-way delay
(`ShieldKeyExpired`, `ShieldInnerExpiredBeforeBroadcast`). Unshielded `register_limit` through
the same link landed 4 of 4 at 150 ms (301 ms RTT) and 4 of 4 at 250 ms (502 ms RTT), all on
the first attempt ([probe run 51903634243](https://github.com/Paulo-byt/localnet-lite/actions/runs/51903634243)).

So Real mode registers **unshielded, with `register_limit`, through the SDK's private
substrate layer** (`client._substrate`: `compose`, `query`, `submit`), and only in Real
mode's registration path (`localnet_lite.registration.register_limit_in_the_clear`, used by
the client `connect()` returns in Real mode and by the `burned_register` helper). It reads
`Burn`, caps the price at Burn x 1.05 (the SDK's own default rate tolerance, or the intent's
`max_burn_tao` / `rate_tolerance` when given), and submits the same `register_limit` call the
SDK would, signed by the same coldkey. The cases that stay shielded are unchanged (an explicit
`shielded=True`, a proxy, a policy that refuses raw calls). Lite mode and every other call use
the SDK's public API as before.

**Why it's safe on a local dev chain.** MEV Shield hides a pending registration from
front-runners. The official localnet is private to its codespace, its only accounts are the
public dev keys, and nothing of value is at stake, so there is nothing to front-run. The chain
applies the same `register_limit` either way, and the price cap still holds. On a public
network nothing changes: `connect()` without `LNL_MODE` is the plain SDK, and this path is
never used.

**Why the private layer is acceptable, and how it's watched.** It is the only way left to
send this call unshielded, and it is confined to one function. `check_private_layer` checks
the layer's shape (`_substrate` with async `compose(call)`, `query(module, storage_function,
params)` and `submit(call, keypair, period, wait_for_inclusion, wait_for_finalization)`)
before every use and fails with a message naming this decision if the SDK changes it.
`tests/test_registration.py` fails loudly on the same change, on a real `bt.Client`, and also
checks that `BurnedRegister` still wraps `register_limit`, that its parameters are unchanged,
that Lite's price cap equals the SDK's `_limit_at_price`, and that the SDK still refuses the
public route (if it stops refusing, this workaround should go). Upstream watch runs that suite
against the newest SDK every night, and its `parity` job registers through this path on the
newest localnet image.
---

## D14. Staking in Lite: the pool model, and documented parity gaps (2026-12-02)

**Decision.** Lite implements `add_stake`, `add_stake_limit`, `remove_stake` and
`remove_stake_limit`, with the pallet's validation order (`staking/stake_utils.rs` at
24e1fc7b), per-(hotkey, coldkey) positions, and the stake runtime APIs the SDK reads.

The pool is the runtime's balancer at its starting weights of 0.5/0.5, which is exact
constant product. A new subnet's pool holds the lock in both TAO and alpha (captured:
1000/1000), and the swap fee is 33/65535. Limit prices map to the largest fill that keeps
the price within the limit.

**Not modelled:** the runtime's per-block TAO/alpha injection into each pool. It depends on
network-wide emission flows and prices, and it drifts reserves and weights over time.

**Consequence, measured on the official image** (CI run 46765135703, `staking.yaml`):

- **Match:** every step (the refusal, the stake, the permit at the next epoch, both weight
  calls) and the permits.
- **Differ:** with two validators, the dividend split (Lite 0.840/0.160, Real 0.865/0.135)
  and the emission that follows it. The split follows stake, which differs by timing and by
  the missing injection.

That's not fixed-point rounding, so it gets no tolerance. It stays a reported difference
(LIMITATIONS B12).

**Documented gaps in CI.** A scenario may set `parity_known_gap: "<why>"`. CI still runs its
Real parity and publishes the report with a warning, but doesn't fail on it. `lnl parity`
still exits 1 and prints the gap under the report. Only `staking.yaml` uses it.

---

## D15. `lnl top` draws on the terminal's alternate screen (2026-12-02)

**Problem.** In Windows Terminal, resizing the window while `lnl top` ran left old frames
behind and ran lines together (a header repeated three times down the screen). The view
used Rich `Live` in the normal screen, which redraws by moving the cursor up as many rows as
the last frame had and overwriting them. A resize breaks that count: the terminal re-wraps
the old frame to the new width, so it takes more (or fewer) rows than Rich thinks, and rows
of a frame taller than the window are already in scrollback, where the cursor can't reach.

**Options.**
1. Keep the normal screen and clear it before each frame: flickers, and fills the
   scrollback with a copy of every frame.
2. Keep the normal screen and catch resizes: there is no resize signal on Windows, and the
   re-wrapped rows still can't be counted reliably.
3. **The alternate screen** (`Live(screen=True)`), as `top`, `htop` and `less` do. Each frame
   is drawn from the top-left corner and padded to exactly the window's width and height,
   so it overwrites everything the last frame drew, at any size.

**Decision.** Option 3. Also:
- the window size is checked every 0.1 s, and a change redraws at once (the chain is still
  read every `--interval`);
- on exit (Ctrl+C, `--duration`, or the chain stopping), the terminal returns to the normal
  screen with its scrollback as it was, and `lnl top` prints the last frame once (without
  the Ctrl+C hint), then `lnl top stopped.`;
- when output goes to a file or pipe, nothing is drawn live and only that final frame is
  printed. A legacy console without VT support has no alternate screen; there Rich falls
  back to the old in-place redraw and erases it on exit. Windows 10 and 11 consoles,
  Windows Terminal, macOS and Linux terminals all support the alternate screen.

Subnet symbols in the same view were in Rich's italic table title, so α read as "a" and β as
"8". Titles are now bold and upright, with the symbol in parentheses: `subnet 1 (α)`. If
the terminal's encoding can't show it, the symbol's Unicode name is shown instead:
`subnet 1 (alpha)`.

Tests (`tests/test_top_display.py`) drive the live loop on a fake clock and a forced
terminal at 40×30, 80×24 and 200×50, and through resizes in both directions. They check
that every frame starts at the top-left corner, fills exactly the window's rows and
columns, and has one header, and that each resize redraws at once at the new size.

---

## D16. Real mode checks its link on every connect; an SSH tunnel by default (2026-12-02)

**Problem.** In the owner's `demo.ps1 -Real` rehearsal, `real_setup` failed on connect right
after a good `lnl up --real`: "no response during the WebSocket handshake ... after 10s". The
relay behind `gh` stalls now and then for 10 to over 45 s. The SDK gives a WebSocket handshake
a fixed 10 s and tries once. Through `gh codespace ports forward`, every SDK connect also
took about 10 s longer than through an SSH tunnel to the same node
([investigation](evidence/real_forwarder_investigation.md)).

**Decision.**
1. Before a Real-mode client is handed out, `connect()` (and `lnl parity`) sends one RPC
   through the forwarded port. A dead or stalled forwarder is restarted under a lock, with
   up to 120 s for the node to answer again; then the error says "Run: lnl up --real".
   This applies only to the endpoint `lnl up --real` manages, never to an
   `LNL_REAL_ENDPOINT` or a Docker host.
2. Real mode returns a `bt.Client` subclass whose `connect()` retries a connection failure
   after closing and re-checking the link, up to 3 attempts. Only public methods are used;
   the SDK isn't patched and its pin is unchanged.
3. The forwarder is `gh codespace ssh -- -N -L ...` with keep-alives (`LNL_REAL_FORWARD=ports`
   for the old `gh codespace ports forward`). With the relay healthy, an SDK connect plus one
   read took 1.6–2.8 s over SSH against 11.2–20.7 s; in a stall the tunnel exits, so the next
   check restarts it. On first use `gh` creates `~/.ssh/codespaces.auto` on the laptop.
4. The forwarder's command is stored in `real.json`, so a forwarder restarted by any process
   is still recognised and killed by `lnl down --real`. It is spawned detached, and out of
   the parent's Windows job where that job allows it.
5. A failure users can act on is printed as one line with the next step; the traceback goes
   to `<state dir>/lnl-error.log` (path printed). `demo.ps1` keeps a failed run's state and
   logs.

**Rejected.**
- Raising the SDK's handshake timeout: it's a module constant, and changing it would mean
  patching the SDK.
- A background watchdog process: rule b allows only the forwarder to stay running. A check
  at connect time costs one RPC (about 0.5 s) and needs no extra process.

**Limit.** A stall during a long-running command, after its connect, still ends that command
(with the one-line message); the next command restores the link.

---

## D17. Doctor: Lite's own size, a comfortable level, and Real only when Lite won't fit (2026-12-03)

**Problem.** With 0.5 GB free, doctor said "Real mode ... Lite mode needs about 0.7 GB". Yet the
same demo then ran Lite fine (lnl top: lnl-state 43.5 MB + miner 57.4 MB), and the README, the
landing page and doctor's other message all say Lite uses about 170 MB. The 0.66 GB of D9 was
Lite plus 0.5 GB of headroom, and the message called the whole of it Lite's need.

**Measurements behind the levels.**
- **Lite itself:** 168.3 MB (D9 laptop peak, sum of the three processes' peaks); 168.4–179.1 MB
  across the laptop and CI runners on 2 Dec. Below this, Lite's own processes don't fit in free
  memory, so the OS must page them or the user's apps out: Lite is a bad idea.
- **Lite runs below the old threshold:** the owner's demo ran Lite fine with 0.5 GB free
  (3 Dec).
- **Headroom:** free memory on the 7.9 GB laptop with a browser and an editor open measured
  0.9–1.7 GB (PROPOSAL section 1), and it moves by hundreds of MB as those apps work. Keeping
  0.5 GB beyond Lite (D9's headroom) leaves room for that before the OS has to trim working
  sets and page. Pages Windows counts as available include its standby cache, so running
  them down slows every app, not only Lite.

**Decision.** Three levels (`doctor.assess`):

| Free RAM | Doctor says |
|---|---|
| ≥ 0.7 GB (`LITE_COMFORT_GB`: 168 MB + ≥ 0.5 GB headroom, rounded up) | **Lite mode.** "Lite uses about 170 MB (chain + miner + validator), which leaves room for Windows and your other apps." |
| 168 MB to 0.7 GB | **Lite mode, but close apps first.** "... so it will run; but with under 0.7 GB free, Windows is near its limit and everything may slow down." Plus the top apps by memory. |
| < 168 MB (`LITE_FLOOR_BYTES`, Lite's measured peak) | **Real mode.** "Only N MB ... is free: less than Lite itself needs." Plus the top apps by memory. |

- The comfortable level is rounded up from 0.66 to 0.7 GB, so the number printed is the
  number tested.
- Amounts under 1 GB print in MB, so "0.7 GB free" can't appear next to "under 0.7 GB".
- The top-apps line says what closing them would give: "enough to run Lite comfortably",
  "enough for Lite mode, still short of the comfortable 0.7 GB", or "still not enough for
  Lite mode".
- macOS and Linux get their own name in place of "Windows".

**Amended 26 Dec 2026 (0.4.0).** Re-measured with the same measure (sum of the three peaks, the
higher of the laptop and windows-latest CI): laptop 160.3 and 159.8 MB, windows-latest
167.7 MB ([CI run 51981652490](https://github.com/Paulo-byt/localnet-lite/actions/runs/51981652490);
[ram_0.4.0.md](evidence/ram_0.4.0.md)). The floor is now 167.7 MB rounded up to a whole
168 MB, and doctor prints that number: "Lite uses up to 168 MB (chain + miner + validator)".
Free amounts under 1 GB now print in whole MB rounded down, so just under the floor doctor
says "Only 167 MB ... is free", never the same number as the need (with rounding, 167.7 MB
free would have printed as 168). The 0.7 GB level is unchanged: 168 MB + 0.5 GB is 0.66 GB.

---

## D18. Commit-reveal weights in Lite, ported from the runtime (2026-12-03)

**Why.** Lite refused commit-reveal (B1). The official localnet reveals timelocked weights
end to end: a CI probe saw a commit revealed 4 blocks later, with the drand pulse its drand
pallet had fetched.

**What.** `lite/crv3.py` and `state.py` port two functions at 24e1fc7b:
- `subnets/weights.rs internal_commit_timelocked_weights`, the commit's checks in order;
- `coinbase/reveal_commits.rs reveal_crv3_commits_for_subnet`. Each block, before the epoch,
  commits made `RevealPeriodEpochs` epochs earlier are decrypted with their round's pulse
  and applied through the normal set-weights path, which with commit-reveal on leaves
  `LastUpdate` at the commit's block (step 18; amended 4 Dec). A missing pulse is retried every block
  of the reveal epoch. Undecryptable, mismatched-hotkey or failing commits are dropped, as
  on the chain. Commits are keyed by `SubnetEpochIndex`, with the runtime's lookahead.

**Drand.** lnl-state's worker does what the drand pallet's offchain worker does: it fetches
the quicknet pulses that pending commits wait for and, while any subnet has commit-reveal on,
the latest round as it is published, as the pallet stores every pulse (amended 4 Dec: fetching
only on demand revealed up to 3 blocks late over a 1 s link). It uses no network while
commit-reveal is off everywhere, and fetches on a thread. Decryption uses bittensor-core (the SDK's own native part), which
wraps the stored ciphertext as its `UserData`; it is loaded on the first reveal.

**Choices.**
- Lite keeps commit-reveal off by default (B6), so it still works offline; a subnet opts in
  with the hyperparameter.
- Reveals need the internet, on Lite as on the chain.

**Proof.** `scenarios/commit_reveal.yaml` reaches PARITY against the official localnet;
`tools/crv3_probe.py` reveals end to end on both chains, in the block that ends the commit's
epoch (it reports commit, reveal and due blocks).

---

## D19. Real mode survives a link stall in the middle of a command (2026-12-03; extends D16)

**Why.** D16 protected connecting; a stall after connecting still ended a long-running
command, because the SDK's transport gives up after 5 reconnects (U8).

**What.** On the link `lnl up --real` manages, Real mode's client:
- builds the SDK client with its public `retry_forever`, so the transport keeps reconnecting
  and resubmits pending requests (unanswered requests already trigger a reconnect). Each
  connect attempt is capped at 60 s, so the first connect still fails clearly;
- runs a link keeper while connected: every 10 s one RPC through the link; if it doesn't
  answer, the forwarder is restored, and if that fails the command ends with the one-line
  message;
- re-subscribes block waits to the same target block, because a reconnect ends subscriptions.

An `LNL_REAL_ENDPOINT` (not ours to manage) keeps the SDK defaults.

**Proof.** The CI drill's step 6: one connection read and waited for 120 s while its
forwarder was killed and then stalled, and carried on (block 696 to 1086).

---

## D20. Registration prices and the new pool, as the runtime; what's left of B12 (2026-12-04)

**Ported** (24e1fc7b, to the rao, `lite/prices.py`):
- the burn decays every block by f, where f^BurnHalfLife = 1/2 (Q32 binary search), and is
  bumped by BurnIncreaseMult (U64F64 1.26) after each burned registration, within
  [MinBurn, MaxBurn];
- the network lock cost (`get_network_lock_cost`): twice the last lock minus
  last_lock/100800 per block since, at least the minimum;
- a new pool's alpha is lock / the median alpha price of the existing subnets, and subnet 1's
  genesis pool is 10 TAO / 10 alpha (measured).

The capture didn't record the burn half-life, the multiplier or the reduction interval; their
runtime defaults are used.

**Not ported, so B12 remains** (measured, [pool probe](evidence/pool_probe_2026-12-03.md)): the
coinbase's TAO side. Each block, every emitting subnet gets a share of 1 TAO (by
moving-average price, through an emission gate). What can't be injected as liquidity (capped
by root proportion) buys alpha from the pool. On a fresh chain a lone subnet gets all of it,
so its price climbs before anyone stakes. Exact parity needs the moving-average prices, the
gate's fixed-point `ln`/`exp`, root proportion and the swap pallet's reservoir, bit for bit.
That port was scoped out of this phase.

The staking parity runs first in CI, on the fresh chain, so the pool starts alike on both;
it still differs (owner dividends 0.840 against 0.861) and stays a documented gap.

---

## D21. The coinbase's TAO side, exact pool arithmetic, and parity at matching block offsets (2026-12-04)

**Why.** B12: after staking, the dividend split differed (owner 0.840 on Lite, 0.863 on
Real). The split follows the two stakes, and both stakes depend on block timing as much as on
the pool ([staking_gap.md](evidence/staking_gap.md)).

**Ported** (24e1fc7b, `lite/pool.py`):
- **The TAO side of `run_coinbase`.** Each block's 1 TAO is shared by moving price
  (`get_shares`). Of a subnet's share, `get_subnet_terms` injects alpha up to
  `root_proportion` x its alpha emission. Lite has no root stake, so that cap is 0 and the
  whole share is excess TAO, which `inject_and_maybe_swap` spends on alpha, fee-free; the
  protocol keeps it (`SubnetProtocolAlpha`).
- **The moving price** (`update_moving_price`), after the coinbase and stored as I96F32.
  Its first updates truncate to 0, so a subnet gets no TAO share for about 16 blocks after
  `start_call`.
- **The swap, to the rao.** Without injections the balancer's weights stay at exactly 0.5,
  and `pow_ratio_scaled` takes its exact branch. Each U64F64 truncation of
  `convert_deltas`, and of the fee, is reproduced.
- **The first-epoch stagger** (`init_new_network`): a new subnet's `LastEpochBlock` is the
  registration block minus netuid mod tempo. Lite had used the registration block itself.

**Not ported**, because Lite never reaches it: injection as liquidity and the balancer's
weight updates and reservoirs (all need root stake). The emission gate is ported exactly for
one emitting subnet (it renormalizes away) and in floating point for several.

**Parity at matching block offsets.** On Lite every transaction gets its own block (B5); on
Real a step takes as many blocks as its round trips need. Stake and the pool change every
block, so comparing them after different block counts compares different moments. `lnl
parity` now runs Real first and records the block each step's extrinsic landed in. Lite then
replays the scenario, landing each extrinsic at the same offset from the subnet's
registration block. The report says whether every step landed on its offset. Nothing is
compared more loosely: the change only controls a variable that both chains define the same
way. `--no-align` restores the old order.
---

## D22. bittensor-core is pinned in the sdk extra (2026-12-04)

**Why.** `bittensor==11.3.7` depends on `bittensor-core` without an exact version. When PyPI
published 0.1.15, a package install on Linux and macOS took 0.1.15, a version CI had never
run with this release, and on Windows it would have tried to compile 0.1.15 from Rust, since
only 0.1.14 has our attested Windows wheel (readiness C1).

**Decision.** The `sdk` extra pins `bittensor-core==0.1.14` next to `bittensor==11.3.7`, so
every OS installs the version CI tests. The bittensor SDK pin itself is unchanged.

**Watching for new versions.** The weekly drift job (nightly Upstream watch from 25 Dec;
docs/CI.md) runs `tools/core_drift.py`: it reads the
pin from the installed metadata, compares it with PyPI's latest, and warns when a newer one
is out, saying whether it has a Windows wheel. Moving the pin needs a new entry here, and on
Windows a new attested wheel release.

**Re-measured at the end of Phase 8B** (dividend take split, the gate, commitments): on the
laptop, six runs at 170.1–171.4 MB (sum of peaks; lnl-state 45.0–46.4, miner 62.0–62.3,
validator 63.0–63.3), so the floor follows to **171.4 MB**. One further run, the first of the
session, measured 188.0 MB, because lnl-state alone peaked at 62.3 MB. It didn't recur in six
repeats, including one with the package's bytecode deleted, so it wasn't compilation. It's
recorded here unexplained rather than left out. `lnl doctor` peaked at 39.4 MB. CI (run 47337527199):
windows-latest 169.0 MB, macOS 179.1, Linux 184.6 (Linux as explained above).

**Re-measured after Phase 8C (5 Dec):** three laptop runs at 170.9, 171.1 and 171.3 MB
(lnl-state 45.4 to 46.0, miner 62.2 to 62.4, validator 63.1 to 63.4). That's within 0.1 MB of
Phase 8B, so fork, warp and why left the footprint unchanged, and doctor's 171.4 MB floor
stands. A forked 256-neuron mainnet subnet's chain process uses 29.8 MB after loading and
30.1 MB at its peak after a 5,000-block warp.

**Re-measured after Phase 8D (9 Dec):** seven laptop runs, the first of the session
included, at 170.1 to 170.8 MB (lnl-state 44.7 to 45.0, miner 62.3 to 62.7, validator 62.9
to 63.3), with no process left behind in any run. The first run, the one that measured
188.0 MB in Phase 8B, measured 170.7 MB this time. So the outlier didn't recur in 7 runs and
stays unexplained. Every multi-mechanism, in-process and Action change left the footprint
unchanged. In-process mode (D26) peaks at about 65 MB in one process for a whole scenario,
against about 112 MB for a scenario's client and its lnl-state.

**Update, 26 Dec 2026 (0.4.0).** The pin moved to `bittensor-core==0.1.24` with
`bittensor==11.3.17` (D28); the Windows wheel is release r10, built without the prover (D29).
Re-measured on 0.4.0: about 160 MB for chain, miner and validator (sum of each process's peak,
two laptop runs at 160.3 and 159.8 MB; lnl-state 28.8 and 28.6 MB; windows-latest CI 167.7 MB,
run 51981652490; [ram_0.4.0.md](evidence/ram_0.4.0.md)). Doctor's floor follows to 168 MB (D17).

---

## D23. Python 3.11 to 3.13 on Linux and macOS; Windows stays 3.13 (2026-12-04; amends D6)

**Decision.** From 0.1.1 the package allows `requires-python = ">=3.11,<3.14"` (and the
`lnl new subnet` template the same). On Windows, Localnet Lite supports Python 3.13 only:
`lnl doctor` reports an older Python as an error and exits 1, and every other `lnl` command
refuses to run with the same message (`src/localnet_lite/pyversion.py`; `lnl --version`
still answers). Development stays on 3.13 (`.python-version`).

**Why.** D6's reason applies only to Windows: before 3.13 the SDK's `keyfiles.py` calls
`os.fchmod`, which CPython lacks on Windows, so wallet files can't be written. Linux and macOS
have `os.fchmod` on every version. Python 3.11 is the floor because the code uses a 3.11 API
(`enum.StrEnum`). Package metadata can't set a minimum per OS, so the Windows rule
is enforced at run time instead.

**Evidence.** CI runs the full suite on 3.11 and 3.12 on Linux and macOS (`test`), and the
SDK jobs too (`sdk-extra`: the suite with the SDK, the scaffold, every scenario). Fresh user's
`install` job and **Install from the index** install on 3.11 and 3.12 on Linux and macOS as
well as 3.13 everywhere. Re-locking for the wider range changed no locked version; it only
added the cp311 and cp312 wheels of the same versions.

**Still true on 0.4.0 (26 Dec 2026).** bittensor 11.3.17's `keyfiles.py` still calls
`os.fchmod` (line 172), so the Windows rule stands.
---

## D24. Mainnet runs the same epoch code; Lite's Yuma replays it (2026-12-05)

**Finding.** Mainnet (finney) runs runtime spec 498; the localnet image Lite is ported from
runs 497 (24e1fc7b). The 498 release (commit d0263cbc3f, one commit after 24e1fc7b) changes
only the spec version: its release notes say "no new runtime calls, storage migrations, or
parameter changes", and the diff touches no pallet file. So one port serves both, and Lite
supports both versions without a second code path.

**What mainnet adds to the port.** Mainnet subnets use epoch branches no localnet subnet in
our scenarios reaches, all in the same `epoch_mechanism_with_budgets`: the exact I64F64 stake
vector (inherited alpha plus inherited TAO x TaoWeight, where TaoWeight is a u64 share of
u64::MAX), the commit-reveal column mask, liquid alpha (Yuma3 only), the Null consensus, and
several mechanisms per subnet. `lite/yuma.py` now ports each of them; Lite's own epochs take
the same path as before (the full suite and parity are unchanged), plus the commit-reveal mask.

**How an epoch is replayed** (`capture.py`, `replay.py`). Inputs are read at the epoch block
B-1, with weights at B when commit-reveal is on (that block reveals them before the epoch)
and the commit queue at B; outputs at B. The budget is not stored after the epoch, so it is
recovered from the chain's own outputs: the miners' share from the
`IncentiveAlphaEmittedToMiners` event, the whole budget as the one integer that reproduces
every stored emission. First laptop check (two subnets, a few dozen reads): subnets 64 and 1
(classic Yuma; commit-reveal off and on) match exactly on every stored output. The full
capture runs in GitHub Actions (`mainnet-capture.yml`); results in
`docs/evidence/mainnet_yuma.md`.

**Update, 25 Dec 2026.** Mainnet now runs runtime spec 602 (read 25 Dec 2026 at block
9,798,341). Between 24e1fc7b and v602 the epoch's numbers change in one place: from spec 499
a subnet with several mechanisms stores each uid's emission as the mechanisms' plain sum
(D27). The 25 Dec capture of 143 subnets replays exactly with that fold
([mainnet_yuma.md](evidence/mainnet_yuma.md)); the 5 Dec capture on 498 still replays
exactly with the old one.

**Update, 26 Dec 2026: Lite's chain follows the localnet v602 image.** Real's baseline moved
to the official localnet v602 (capture run 51949666480, image digest `d927a972…4d82ae`), so
Lite now reports runtime spec 602, not 497. "One port serves both" above holds for 497 and
498 only: between 498 and 602 the epoch code is identical except the two-mechanism emission
fold, which Lite selects by the capture's spec (D27). What Lite matches on v602:
- the epoch (`lite/yuma.py`): 143 of 143 mainnet spec-602 epochs replay exactly
  ([mainnet_yuma.md](evidence/mainnet_yuma.md));
- the emission fold across mechanisms from spec 499 (D27);
- the coinbase's whole-rao rounding (subtensor #3490): each block's alpha is split across the
  emission slots by largest remainder (commit 76adb42), and a dividend's nominators get the
  total less the take (bc0f14a). Parity run 51950221317 found the 10-rao-an-epoch gap;
- the weights pre-check: a weight call that fails v602's CheckWeights or CheckRateLimits
  guard is refused before inclusion, with no block, fee or events, and an error with no
  custom code of its own reads as `BadRequest` (a704407, b6c36be);
- the validator budget across validators: v602 apportions it by largest remainder, weighted by
  dividend, in account-id order (29afec7). Parity run 51971800190 found the last gap (staking:
  the owner's stake 6 rao off, the validator's 4).

With these, parity run 51974022609 on v602 reports PARITY with 0 expected differences in all
six scenarios (`basic` 45, `commit_reveal` 45, `many_miners` 86, `multi_subnet` 54,
`no_permit_validator` 58, `staking` 63 matching) and through the remote link (45) (LIMITATIONS
L29). What Lite doesn't model on v602 is in [LIMITATIONS.md](LIMITATIONS.md) (B18, B19).
Later runs found `multi_subnet`'s pool 1 rao off in 2 of 6 runs. The cause was a second
renormalization of the TAO shares, which v602 doesn't do; it is fixed in D31.

## D25. Real mode commits weights just after a drand pulse (2026-12-09)

**Finding** ([pool_flake.md](evidence/pool_flake.md)): the official localnet's "pool marked
the extrinsic invalid" on weight commits is hypothesis H3. On 0.25 s blocks the SDK's reveal
round is usually the round stored right now, and a pulse stored before inclusion makes the
pool drop the commit (132 of 132 failures in 300 diagnostic commits; nonce, era and
start-up ruled out).

**Decision.** Our code, not the SDK, picks the moment: `drand_timing.commit_moment` waits
for a new pulse (`Drand.LastStoredRound` moves) and submits, unless the head is 2 to 6 blocks
before the subnet's next epoch. There, just after a pulse, the SDK's reveal round is one
round behind and the runtime rejects the commit, so it waits for the epoch to run and goes if
the pulse is under 2 s old; otherwise it waits for the next pulse (at most 3, then submits
anyway). The scenario runner does this before every weight commit in Real mode on a subnet
with commit-reveal on, and so does the commit-reveal probe. A commit rejected before
inclusion (`InvalidRevealRound`, or the pool's "invalid") is retried up to 3 times and
reported as a recovered flake: nothing landed, so a retry can't double it. The SDK is not
patched. Five diagnosis runs (300 commits each) took failures from 132 of 300 to 0 of 300
([pool_flake.md](evidence/pool_flake.md#results-the-failure-rate-per-commit)).

**Cost.** Usually under 3 s more per weight commit in Real mode (the wait for the next
pulse), at most about 15 s (3 pulses, and 2 s after each). Lite never waits: it has no pool.

## D26. In-process mode and blocks on demand (2026-12-09)

**Decision.** `localnet_lite.connect(in_process=True)`, `LiteChain` and the pytest plugin
run the Lite chain inside the caller's process. They use the same `Server` as `lnl up`, on
an event loop of its own on one thread, and every request and result goes through the wire
codec, so the transport is the only difference. A thread (not the caller's event loop)
keeps requests serialized exactly as in the server, lets blocking helpers (`warp`, `why`)
be called from a plain test, and works under any async framework or none.

**Blocks on demand** (`block_time` 0, the default for in-process and the fixtures; also
`lnl-state --block-time 0`): no clock; each transaction makes its block as before, and a
wait for a block makes it at once. A run's blocks then don't depend on timing, so tests are
fast and repeatable, and in-process and server mode can be compared field by field: CI does
this for every scenario on three OSes (`tests/test_inprocess.py`). The drand beacon still
runs on real time, so a block waits (at most 30 s) for pulses that pending commits name and
that are out within about 9 s; offline it doesn't wait. The SDK is told a nominal 0.02 s
block time, which it needs for its reveal-round arithmetic.

**Why not the caller's event loop:** a sync test has none, and pytest-asyncio would become a
requirement. **Why not a fresh `Chain` with direct method calls:** that would skip the
server's request handling and wire types, and the equality proof would not cover it.

## D27. The emission fold across mechanisms follows the capture's runtime (2026-12-25)

**Finding.** The 25 Dec 2026 capture (143 subnets, runtime spec 602; capture run
51749335865) first replayed 142 of 143 with Lite's fold. Subnet 70 (Yuma3, two mechanisms)
differed by 1 in 7 subnet-level u16 values, and on subnets 68, 89, 93 and 107 no budget
reproduced the stored emissions, so their subnet-level values went uncompared. The cause is
RaoFoundation/subtensor
[5b97d152](https://github.com/RaoFoundation/subtensor/commit/5b97d15254bdedb42036d087158446232e54bd32)
("fix: sum stored emission across subnet mechanisms", 4 Dec 2026, PR #3381), first in
[release v499](https://github.com/RaoFoundation/subtensor/releases/tag/v499). It stores each
uid's emission as the plain sum of its mechanisms' emissions, where before each was weighted
by the mechanism's share of the budget (`weighted_acc_alpha`, as the u16 values still are).
v498 still has `weighted_acc_alpha`; v499 to v602 don't. Null subnets already summed.

**Decision.**
- `lite/mechanisms.py` has both folds: `fold_emission(values, weights, summed)`, with
  `emission_summed(spec)` true from spec 499 (`EMISSION_SUM_SPEC`).
- The mainnet replay (`replay.py`), `lnl why --real` and a forked epoch in `lnl why` pick the
  fold by the capture's `spec_version`, so both captures stay replayed exactly:
  - 5 Dec 2026, spec 498: 133 of 133, 285,908 independent values;
  - 25 Dec 2026, spec 602: 143 of 143, 303,825 independent values.
- The u16 values (consensus, dividends, validator trust, stake weight) keep the weighted fold
  on every version.
- Lite's own chain sums, as runtimes from 499 do, the current official localnet image
  (v602) included. That changes only the
  `Emission` Lite stores for a uid on a subnet with several mechanisms. What Lite pays was
  already each mechanism's amount, added up.
- A forked spec-498 epoch with two mechanisms says in its notes that Lite's later epochs sum.
  Since Lite's chain reports spec 602 (26 Dec 2026, D24), a forked 498 epoch's note reads
  "runtime 498 vs Lite's 602: identical epoch code except the two-mechanism emission fold,
  which Lite selects by the capture's spec (D27)"; the one-line version on screen (80
  characters at most) ends "except the mechanism fold (D27)".
- A replay where no budget fits through the fold now counts as not exact ("NOT COMPARED" in
  the table) instead of exact with a note. CI's test already required a recovered budget for
  every epoch.

**Why keep both.** The 5 Dec result is dated evidence that other pages cite. Replaying it
with its own runtime's fold keeps it true, and the two captures together show the change at
499 from both sides (`tests/test_mechanisms.py`, sn70 on each).

---

## D28. The SDK pin moves to bittensor 11.3.17 and bittensor-core 0.1.24 (2026-12-26; amends D2, D22)

**Decision.** The `sdk` extra pins `bittensor==11.3.17` and `bittensor-core==0.1.24`, both
uploaded to PyPI on 22 Dec 2026, the newest releases when 0.4.0 started; 11.3.17 requires
`bittensor-core>=0.1.24,<0.2.0`. Real's baseline moves with it to the official localnet v602
image (D24 update).

**Why.** Staying on 11.3.7 would leave Lite testing subnets against an SDK and a runtime that
new subnet code no longer uses: 11.3.17 changed how registration is sent, and the official
localnet image it runs against is v602 (capture run 51949666480).

**What changed in the SDK, and what Lite does about it.**
- `BurnedRegister` now always sends a MEV-shielded `register_limit` with a `limit_price` (Burn
  plus 5% unless given). Lite applies `register_limit` as v602's `do_register_limit`
  (`RegistrationPriceLimitExceeded` above the limit). Real mode registers unshielded through
  the SDK's private layer (D13, amended 26 Dec).
- Shielded submission reserves the carrier's and the inner extrinsic's nonces together
  (`reserve_nonce_pair`) and reads the shield key's expiry. Lite answers both, and includes a
  carrier in the very next block, so its key is always still valid.
- New signing arguments (era, spec) are accepted and only checked: Lite has no eras or runtime
  upgrades.
- `system_chainType` answers `"Local"`, as the official localnet's chain spec does.

**Bond reset.** v602's `reset_bonds_for_subnet` takes the uid out of every bond row of every
mechanism and removes a row left empty. The 497 port (24e1fc7b's `do_reset_bonds`) covered
mechanism 0 only and kept empty rows; Lite now follows v602.

**On Windows**, 0.1.24 has no wheel on PyPI and the full build doesn't compile with MSVC, so
the Windows wheel is built without the prover (D29).

**Evidence.** The 24 tests that failed on the new SDK pass: the full suite with the SDK passes
on the laptop (Windows, 1,129 passed, 3 skipped at 29afec7). Parity on v602:
run 51974022609 (D24 update); `multi_subnet`'s 1-rao case, fixed in D31.

---

## D29. The Windows bittensor-core 0.1.24 wheel is built without the local PQ prover (2026-12-26; amends D5)

**Decision.** The Windows wheel (release `bittensor-core-0.1.24-win_amd64-r10`) is built from
the official PyPI sdist with bittensor-core's default features minus `pq-prover`, plus one
line added to `sdk/bittensor-core-py/Cargo.toml` that turns on `risc0-zkvm-platform`'s
`export-syscalls` feature. No code is changed.

**Why.**
- The full build fails under MSVC: risc0-sys's bundled poolSTL breaks on `std::min`/`std::max`
  (C2589), then risc0-circuit-keccak's build script writes unescaped Windows paths
  ([run 51892055260](https://github.com/Paulo-byt/localnet-lite/actions/runs/51892055260)).
- Without `pq-prover` it compiles but doesn't link: `risc0-zkvm-platform` declares
  `sys_alloc_aligned` as an extern unless `export-syscalls` is on, and only the prover build
  turns it on ([run 51903357848](https://github.com/Paulo-byt/localnet-lite/actions/runs/51903357848)).
  The added line turns on the same host stub the prover build already gets.
- The prover is used only by the SDK's PQ seed-migration commands. Localnet Lite never calls
  them, and the SDK checks for the prover first: with this wheel they stop with "this
  bittensor-core build has no local PQ prover" (`bittensor/seed_migration.py`). Nothing else
  needs it.
- Patching the two RISC Zero crates' build scripts (the alternative) would change upstream
  code. The 0.3.5 fallback (stay on 11.3.7) would leave the pin behind.

**How it's kept honest.**
- The sdist's sha256 (`586db320…e623c3`) is checked against `uv.lock` and PyPI before the
  change; the change is made by `spikes/windows_wheel/source_change.py`, which adds exactly
  that line or refuses (`tests/test_source_change.py`), and ships as `source-changes.diff`.
- Built by [run 51924077543](https://github.com/Paulo-byt/localnet-lite/actions/runs/51924077543)
  at commit b332f31, attested, and published by the maintainer on 26 Dec 2026:
  `bittensor_core-0.1.24-cp310-abi3-win_amd64.whl`, 7,133,704 bytes (6.8 MiB), sha256
  `3bda415aaf96642b35415aa1352bb264d661965e56a2d17f0fe1605e1a67205b`. The release notes say
  both changes. (PyPI's Linux and macOS arm64 0.1.24 wheels, with the prover, are 49 to 52
  MiB; 0.1.14's were about 5 MiB.)
- On the laptop, in a fresh venv with this wheel and the SDK, the full suite passes (1,129
  passed, 3 skipped at 29afec7).
- Drafted, not filed: `docs/UPSTREAM_ISSUE_RISC0_SYS_MINMAX.md`,
  `UPSTREAM_ISSUE_RISC0_KECCAK_PATHS.md`, `UPSTREAM_ISSUE_CORE_NO_PROVER_LINK.md`.

---

## D30. macOS jobs run on `macos-15`, not `macos-latest` (2026-12-28)

**Decision.** Every workflow and `.github/ci_matrix.json` request `macos-15` where they
requested `macos-latest`: CI, Fresh user, the macOS workflow (through them), Publish to PyPI's
full matrix, Install from the index, Action test and Action release. Nothing else changed.

**Why.** From 26 to 28 Dec 2026, `macos-latest` jobs often got no runner: queued, then
cancelled with no steps (the record docs/CI.md describes). Some ran; but the 0.4.0 PyPI publish
needs every job of its full matrix, and it never got there:

| Run | Attempts | macOS jobs with no runner |
|---|---|---|
| Publish to PyPI, 0.4.0 to PyPI ([52169070444](https://github.com/Paulo-byt/localnet-lite/actions/runs/52169070444)) | 1 to 3 (20:46 UTC 27 Dec to 01:22 UTC 28 Dec) | 7, 5, 5 of 12; attempt 4 cancelled at 09:45 UTC with 3 still waiting. Nothing was built or uploaded. |
| macOS, on `04b5f95` ([52168825011](https://github.com/Paulo-byt/localnet-lite/actions/runs/52168825011)) | 1 to 4 | 2, 2, 2, 1 of 4; attempt 5 cancelled with 1 still waiting |
| Publish to PyPI, 0.4.0 to TestPyPI ([51989897765](https://github.com/Paulo-byt/localnet-lite/actions/runs/51989897765)) | 1 and 2 | 8, then 2; passed on attempt 3 |
| Action, on `34f6a8e` ([52145033180](https://github.com/Paulo-byt/localnet-lite/actions/runs/52145033180)) | 1 and 2 | 1 each; passed on attempt 3 |
| Install from the index, TestPyPI 0.4.0 ([52123398922](https://github.com/Paulo-byt/localnet-lite/actions/runs/52123398922)) | 1 | 2; passed on attempt 2 |

Other users have reported the same since early November 2026: `macos-latest` jobs cancelled with
zero steps after the runner couldn't be acquired
([community discussion 211885](https://github.com/orgs/community/discussions/211885),
[215089](https://github.com/orgs/community/discussions/215089)), with some reporting that
`macos-15` got a runner when `macos-latest` didn't. That is anecdotal, which is why this is
measured below rather than assumed.

**macOS is still fully tested.** `macos-15` is a current, supported GitHub-hosted label (macOS
15, arm64), named by GitHub as a recommended replacement when it retired macOS 14
([changelog, 1 Oct 2026](https://blog.github.com/changelog/2026-10-01-github-actions-macos-14-runner-image-retirement/)).
`macos-latest` moved from macOS 15 to macOS 26 in June 2026
([changelog, 14 May 2026](https://github.blog/changelog/2026-05-14-github-actions-upcoming-image-migrations/)),
so this pins the macOS version CI tested before that move. Every macOS job runs as before:
the same jobs, Pythons and installers. No label used here is retired.

**Revisit** when `macos-latest` gets runners reliably, or when GitHub announces a retirement
date for macOS 15.

## D31. A subnet's TAO share is its moving price over the total, with no second renormalization (2026-12-28; amends D24)

**Decision.** `pool.emission_shares` returns each subnet's moving price over the sum of them,
as spec 602's `evaluate_emission_gate` does on its fast path (the localnet has
`FlowPriceMaturityLambda` 0 and `FlowGateEnabled` false), and nothing more. Lite's earlier port
divided the shares by their sum a second time, the step it called
`scale_price_shares_by_miner_burn`. Spec 602 has no such step.

**Why.** Real mode on `d13a423`
([run 52270100685](https://github.com/Paulo-byt/localnet-lite/actions/runs/52270100685)):
`parity (multi_subnet)` gave 52 matching and 2 differing. Pool `alpha_in` was 947385847948 on Lite
and 947385847949 on Real. Pool `tao_in` was 1055536138953 on Lite and 1055536138952 on Real. The
rival and third pools matched. A diagnostic run on a throwaway branch
([52278253078](https://github.com/Paulo-byt/localnet-lite/actions/runs/52278253078)) ran
`multi_subnet` six times. It recorded each block's pool on Real (`tools/pool_history.py`) and on
Lite replayed at Real's offsets (`tools/lite_pool_trace.py`). Four runs matched and two differed:
- Rep 2 gave the same values as 52270100685.
- Rep 5 differed in `tao_in` only: 1053411378987 on Lite, 1053411378986 on Real.

In both, the scenario subnet's pool matched Real block by block, except that the registration
burn landed one block later in Lite's trace (with the same amount). It matched up to one block
where Lite's `SubnetExcessTao` was 802163044 and Real's was 802163043. After that block, every
block changed both pools by the same amount. On that block:
- The moving prices were 16, 11 and 3 (I96F32 bits), the gate bar was 1.0 and 1 TAO was shared.
- Spec 602 gives subnet 2 a share of 14797296376596570900 (U64F64 bits), so 802163043 rao.
- The second division raised that share by 1616061367 bits, so the floor gave 802163044 rao.

Whether a block lands on such a floor depends on where the scenario's blocks fall, and that
varies with Real's timing. That is why it showed in 2 of 6 runs.

The Real side was checked too, for something Lite doesn't model. On every block, root's
SubnetTAO was 0, the balancer reservoirs were 0 and SwapBalancer was 0.5. So neither a root
proportion nor `adjust_protocol_liquidity` played a part. The gate bar is computed as spec 602
computes it.

**Evidence.**
- Replaying all seven recorded runs on Lite with the fix gives 54 matching and 0 differing in
  each. With the old code, 52270100685's replay gives its two differences exactly.
- `tests/test_pool.py::test_shares_are_price_over_total_with_no_second_renormalization` uses the
  diverging block's values above.
- Parity on the fix: `multi_subnet` six times on the throwaway branch
  ([run 52283230173](https://github.com/Paulo-byt/localnet-lite/actions/runs/52283230173)): 6 of 6
  PARITY, 54 matching and 0 differing each. Then every scenario on main, in Real mode and
  parity on this commit (docs/PROGRESS.md).
