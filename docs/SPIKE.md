# Phase 1 spikes (2026-11-29)

Three throwaway spikes answer the questions that decide Lite mode's architecture.
SDK pin: the `sdk` extra in `pyproject.toml` (see DECISIONS.md D2). Its native dependency is
`bittensor-core` `<CORE>`, as locked in `uv.lock`. Versions are written here as `<SDK>` and `<CORE>`; their values are recorded only in DECISIONS.md D5 (CLAUDE.md rule c).

| # | Question | Answer | Evidence |
|---|---|---|---|
| 1 | Can we give Windows users a `bittensor-core` wheel without a local Rust build? | **Yes, built in CI.** The SDK then fully works on Windows **with Python 3.13**. On 3.12 the native code works but wallet writes fail (an SDK bug, not ours). | Runs [46213600969](https://github.com/Paulo-byt/localnet-lite/actions/runs/46213600969) (build) and [46215278957](https://github.com/Paulo-byt/localnet-lite/actions/runs/46215278957) (tests) |
| 2 | What does the SDK's mock support? | **There is no mock in v11.** The supported seam is `Client(substrate=...)`. Upstream's `FakeSubstrate` accepts every write but applies none. `import bittensor` costs about 44 MB. | `sdk-mock-probe` job, CI run [46215277690](https://github.com/Paulo-byt/localnet-lite/actions/runs/46215277690) |
| 3 | Can several processes share one simulated chain state cheaply? | **Yes.** A 24–29 MB server plus 19–23 MB per client, consistent under real interleaving, with nothing left running, on all 3 OSes. | `spikes/state_server`, CI run [46213884923](https://github.com/Paulo-byt/localnet-lite/actions/runs/46213884923) and local runs |

---

## Spike 1: Windows wheel for `bittensor-core`

**Setup.** `.github/workflows/windows-wheel.yml` (manual) runs on `windows-latest` with
CPython 3.12. `spikes/windows_wheel/pins.py` reads the pins from `pyproject.toml` and
`uv.lock`, so CI repeats no version numbers. It then downloads the official PyPI sdist and
refuses to build unless its sha256 matches **both** `uv.lock` and PyPI's JSON API.

| Item | Value |
|---|---|
| sdist | `bittensor_core-<CORE>.tar.gz`, 1,302,642 bytes |
| sdist sha256 (lock = PyPI = downloaded) | `a7b85e2ffc2818bd624c7c3938ea61de2d844bfd9be2f08c983b5499ce895c07` |
| Build backend | maturin (PEP 517), pinned `maturin==1.16.0` (sdist allows `>=1.7,<2.0`); PyO3 0.23, `abi3-py310`; Rust edition 2024; default feature `ledger` |
| Toolchain | runner's stable Rust (MSVC), `cargo --locked` via `MATURIN_PEP517_ARGS` |
| Wheel | `bittensor_core-<CORE>-cp310-abi3-win_amd64.whl`, **6,144,725 bytes (5.9 MiB)**, sha256 `1b7bf9a13c785c2812e66dc29b734f8a1bb9f862b30ccf9c90107afd039b3352`. abi3, so the one wheel covers cp312 and cp313. |
| Build time | **682 s** compile, cold with no cache (791 s for the whole job) |
| CI time used | **19.0 min of runner time over 4 runs**, against a 6 h time-box |

### Attempts

| # | Run | Result | Cause, and what changed |
|---|---|---|---|
| 1 | [46212745584](https://github.com/Paulo-byt/localnet-lite/actions/runs/46212745584) | build failed (77 s) | The **sdist's `Cargo.lock` is stale**: cargo must rewrite it, so `--locked` refuses. Fix: run the same `cargo metadata` that maturin runs, record the diff, then build `--locked` against that. The diff turned out to be **cosmetic**: one `[[patch.unused]]` entry (`sc-informant`) moves position, with no version or commit changes. |
| 2 | [46213164601](https://github.com/Paulo-byt/localnet-lite/actions/runs/46213164601) | build failed (214 s) | **Vendored OpenSSL** (`openssl-src`, used by `bittensor-core` and `fernet`) failed in `Configure`: Git Bash's MSYS Perl lacks `Locale::Maketext::Simple`. Fix: `OPENSSL_SRC_PERL=C:/Strawberry/perl/bin/perl.exe`. |
| 3 | [46213600969](https://github.com/Paulo-byt/localnet-lite/actions/runs/46213600969) | **build OK**; test 4/7 | The wheel builds. The offline test fails creating a wallet: `AttributeError: module 'os' has no attribute 'fchmod'`. |
| 4 | [46215278957](https://github.com/Paulo-byt/localnet-lite/actions/runs/46215278957) | 3.13: **7/7**; 3.12: 4/7 | Same wheel (reused via `wheel_run_id`), tested on 3.12 and 3.13. |

### Offline smoke test (`spikes/windows_wheel/offline_smoke.py`)

The test job installs **binaries only** (`--only-binary :all:`), with our wheel from
`--find-links` and everything else from PyPI. Keys are throwaway, created in a temp dir.

| Check | Win + 3.13 | Win + 3.12 |
|---|---|---|
| `import bittensor` (`<SDK>`) + `bittensor_core` (`<CORE>`) | PASS (2.57 s) | PASS (1.52 s) |
| native module is `bittensor_core.pyd` | PASS | PASS |
| sr25519: `//Alice` derives `5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY` (known answer) | PASS | PASS |
| create wallet (coldkey + hotkey, no password) | PASS | **FAIL**: `os.fchmod` |
| reload wallet from keyfiles | PASS | FAIL (no keyfile) |
| sign + verify with hotkey | PASS (64-byte sig) | FAIL (no keyfile) |
| Balance arithmetic | PASS | PASS |

**Root cause of the 3.12 failures (SDK, pure Python).** `bittensor/keyfiles.py:172` calls
`os.fchmod(fd, 0o600)` unconditionally whenever it writes a keyfile. CPython added `os.fchmod`
on Windows only in 3.13. So on Windows with Python ≤ 3.12, the SDK can't create or save any
wallet, whatever wheel is installed. Other POSIX-only imports in the SDK are guarded
(`fcntl` in `wallet.py`) or limited to interactive input (`termios` in `masked_input.py`,
not exercised here).

### Supply-chain record (the sdist's `Cargo.lock`, confirmed against what cargo fetched)

510 packages in total: **486 from crates.io**, plus these git sources:

| Repository | Declared ref | Locked commit | Compiled crates | Unused `[patch]` crates |
|---|---|---|---|---|
| https://github.com/RaoFoundation/polkadot-sdk.git | `rev=cacb4310f20c7cac83eb3ccd8ed5a5ad4212608a` | `cacb4310f20c7cac83eb3ccd8ed5a5ad4212608a` | 17 | 83 |
| https://github.com/ideal-lab5/timelock | `rev=5416406cfd32799e31e1795393d4916894de4468` | `5416406cfd32799e31e1795393d4916894de4468` | 1 (`tle`) | 0 |
| https://github.com/gztensor/zstd-safe | `rev=42cc34ef6abe5d35d982f6afefb5d7e4e69f5f18` | `42cc34ef6abe5d35d982f6afefb5d7e4e69f5f18` | 0 | 1 |
| https://github.com/gztensor/zstd-sys | **none (default branch)** | `01e299b6ce8d08af5a3429f7ceb956f8355cf1aa` | 0 | 1 |

- **Compiled from git (18):** from polkadot-sdk, `sp-core`, `sp-crypto-hashing`,
  `sp-debug-derive`, `sp-externalities`, `sp-io`, `sp-keystore`, `sp-panic-handler`,
  `sp-runtime-interface`, `sp-runtime-interface-proc-macro`, `sp-state-machine`, `sp-std`,
  `sp-storage`, `sp-tracing`, `sp-trie`, `sp-wasm-interface`, `substrate-bip39` and
  `substrate-prometheus-endpoint`; from timelock, `tle`.
- **What cargo actually checked out** (`~/.cargo/git/checkouts`, attempt 3):
  `polkadot-sdk@cacb431`, `timelock@5416406`, `zstd-safe@42cc34e`, `zstd-sys@01e299b`. These
  match the lock.
- **Third-party forks:** `gztensor/zstd-safe` and `gztensor/zstd-sys` are
  `[patch.crates-io]` entries in the workspace `Cargo.toml`. `bittensor-core` doesn't compile
  them (they appear only under `[[patch.unused]]`), but cargo still **fetches** them during
  resolution. `zstd-sys` has **no `rev`**, so only `Cargo.lock` pins it to a moving branch. That
  is one reason a `--locked` build matters.
- **Native code compiled from source:** vendored OpenSSL (`openssl-src`), via `openssl` →
  `bittensor-core` and `fernet`.
- Also present: a `[patch."https://github.com/opentensor/polkadot-sdk"]` block that redirects
  100 crates to `RaoFoundation/polkadot-sdk@cacb4310`, a leftover from the org rename.
- The sdist's exact source commit can't be pinned down. Upstream commit `24e1fc7b` (the
  release-497 merge, 2026-11-25 22:16Z) has the same polkadot-sdk rev, and its
  `sdk/python/bittensor/*` files are byte-identical to the `<SDK>` wheel, but its `Cargo.lock`
  differs from the sdist's. We build from the PyPI sdist, which is the authoritative artifact.

**Upstream proposal:** drafted in `docs/UPSTREAM_PROPOSAL.md` for review. Nothing has been
sent.

---

## Spike 2: what can the v11 SDK do without a chain?

**Setup.** CI job `sdk-mock-probe` (ubuntu-latest, CPython 3.12.16) runs
`spikes/sdk_mock/probe.py`. The fake is upstream's own `sdk/python/tests/harness/fake_substrate.py`,
fetched at commit `24e1fc7b` (its SDK sources match `<SDK>` byte for byte) and checked by sha256
`14eeeef8…ffdd`; it's Apache-2.0 and not vendored. Throwaway wallet in a temp dir.

### Memory (RSS, Linux)

| Point | MB |
|---|---|
| Python + psutil baseline | 30.6 |
| after `import bittensor` | **74.6** (+44.0) |
| after `Subtensor("local")` (cold: no thread, loop or socket) | 74.6 |
| after `Client(substrate=FakeSubstrate())` + connect | **76.6** |
| peak (`ru_maxrss`) | 76.6 |

`import bittensor` takes 0.9 s on Linux, and 1.5–2.6 s on Windows (Spike 1).

### Mock entry points

| Entry point | Result |
|---|---|
| `bt.MockSubtensor` | removed: *"removed — test against a local node instead"* |
| `bt.SubtensorApi` | doesn't exist |
| `bt.Subtensor(mock=True)` | `TypeError: unexpected keyword argument 'mock'` |
| **v11 equivalent** | `bt.Client(network, substrate=<any Substrate>)`, the documented chain-access seam (`bittensor/_substrate.py`): *"an in-memory fake for tests needs no network at all"*. Reads return plain decoded values; writes take a composed call and return `ExtrinsicResult`. No SCALE or metadata is needed. |

### Capability table: `Client(substrate=FakeSubstrate())`

| Capability | Status | Notes |
|---|---|---|
| create subnet (`RegisterSubnet`) | **partially** | SDK composes and signs `SubtensorModule.register_network` → `Success`. **No state changes.** |
| register neuron (`BurnedRegister`) | **partially** | **Requires MEV Shield** (`mev_shield_required = True`, `intents/registration.py:140`; `shielded=False` is ignored). With no NextKey: `ChainError: MEV Shield NextKey not available` (after 2 × 12 s sleeps). With a real ML-KEM-768 key seeded and the finalized head advanced: `MevShield.submit_encrypted` → `Success`. No UID is assigned. |
| serve axon (`ServeAxon`) | **partially** | `SubtensorModule.serve_axon` → `Success`. Not readable back. v11 has no axon server at all: `ServeAxon` only publishes ip:port. |
| set weights (`SetWeights`) | **partially** | `SubtensorModule.set_mechanism_weights` → `Success`. Not stored; preflight passes only because the fake's defaults are permissive. |
| read metagraph (`client.subnets.metagraph`) | **missing** | One runtime call, `SubnetInfoRuntimeApi.get_metagraph`. The fake returns `None` unless the test hand-seeds the whole decoded dict, so writes never show up in it. |
| advance block | **partially** | No block production. The head moves +1 per submit or when test code sets it; `blocks()` yields 3 synthetic heads and ends. No tempo, epochs or emissions. |

**Other v11 facts that matter for Lite mode:**
- v11 has **no axon/dendrite/synapse networking stack** (*"publish your endpoint with the
  ServeAxon intent, keep your own HTTP layer, and authenticate requests with
  bittensor.http_auth"*). So Lite mode only has to simulate the *chain*: miner↔validator
  traffic is the user's own HTTP.
- `"local"` resolves to `BT_CHAIN_ENDPOINT` or `ws://127.0.0.1:9944`. There's no environment
  hook for choosing a `Substrate`, so injection means one line of user code
  (`Client(substrate=...)`) or a `sitecustomize` shim.

---

## Spike 3: cross-process chain state (no SDK)

**Setup.** `spikes/state_server/` holds three pieces: `server.py`, a single asyncio process
(stdlib only) with block clock, subnets, neurons, axons and weights, using newline-delimited
JSON over localhost TCP, one atomic op at a time on one event loop; `client.py`, a blocking
client run as separate **miner** (register + serve axon × N) and **validator** (read metagraph
+ set weights × N) OS processes; and `run_spike.py`, which starts everything, checks the final
state and RSS, and fails if any process is left running. It also runs as a test
(`tests/test_spike_state_server.py`) on all three CI OSes.

### RAM: 1000 ops per role, peak RSS in MB

| OS (Python) | server | miner | validator | sum | server ready | whole run |
|---|---|---|---|---|---|---|
| Windows 11 dev laptop (3.12.0), 3 runs | 25.8–26.0 | 18.4–18.7 | 20.9–21.2 | ≈ 66 | 0.38–0.84 s | 9–10 s |
| windows-latest (3.12.10) | 26.9 | 19.2 | 22.0 | 68.1 | 0.10 s | 3.2 s |
| ubuntu-latest (3.12.16) | 24.0 | 19.1 | 20.3 | 63.4 | 0.06 s | 3.4 s |
| macos-latest (3.12.10) | 29.2 | 20.2 | 23.4 | 72.8 | 0.08 s | 4.5 s |

Latency per call (CI): p50 0.16–0.18 ms (miner) and 0.6–1.3 ms (validator, whose reads grow
with the metagraph); p99 under 11 ms everywhere.

### Checks (all PASS on every run)

- Every miner registered exactly once; UIDs unique and dense (0..N).
- Every miner's axon is stored.
- **Real interleaving**: the validator saw about 275 distinct miner counts while the miner
  process was still writing.
- The validator's latest weights cover exactly what it saw, normalised to 1.0.
- The block clock advanced.
- The server exits cleanly on `shutdown`, and **no process is left running**.

**What this proves.** The Lite process model (one small state server, many SDK-side processes)
costs about 25 MB plus about 20 MB per client before the SDK is loaded. Per-op atomicity on a
single event loop gives consistent state without locks.

---

## Combined budget estimate (chain + 1 miner + 1 validator)

| Component | Evidence | MB |
|---|---|---|
| Lite state server | Spike 3 | ~26–29 |
| Miner: Python + `import bittensor` + client | Spike 2 (76.6) | ~77 |
| Validator: same | Spike 2 | ~77 |
| **Total, before user model code** | | **≈ 180–185 MB** |

That leaves about 1.3 GB of the 1.5 GB target for the user's own miner and validator logic.
The open item is the per-client cost of the *real* Lite backend, which replaces the 2 MB
`FakeSubstrate` with an IPC client.
