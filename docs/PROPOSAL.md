# Localnet Lite — Project Proposal

**Track:** Developer Tools & Infrastructure
**Repository:** https://github.com/Paulo-byt/localnet-lite (MIT licence)
**Team:** Paul Adesola, solo

> Build and test Bittensor subnets on an ordinary laptop, including Windows, with no Docker and no Rust toolchain.

---

## 1. The problem

To test a subnet today, a developer runs three things at once: the local chain (subtensor), a miner and a validator. The official guide offers two ways to get the chain: a Docker image or a Rust source build. Ordinary hardware struggles with both, and Windows is officially unsupported.

What we found on a 7.9 GB Windows laptop and in the official sources:

- **The SDK cannot be installed on native Windows.** Bittensor's own migration guide states that Windows is unsupported natively and points users to WSL. The native dependency `bittensor-core` ships wheels only for Linux and macOS; on any other platform it builds from source, which needs a Rust toolchain plus the MSVC build tools. Our attempted source build on the laptop was still cloning `polkadot-sdk` after 8 minutes, and could never have linked, because MSVC wasn't installed.
- **Mining and validating are officially unsupported on Windows too.** The official mining guide says mining and validating are not supported on Windows and tells developers to run miners on Linux or macOS; the validating guide says the same. So a Windows developer can't even run a miner and a validator locally to test their own subnet.
- **Little memory is left for development.** With Windows, a browser, an editor and our coding tools' terminals open, free memory on the laptop measured between 0.9 and 1.7 GB across several readings, before any chain, miner or validator was started.
- **The current SDK has no offline mode.** Older SDKs had an in-process `MockSubtensor` for unit tests. v11 removed it: `Subtensor(mock=True)` raises a `TypeError`. Upstream's own test fake doesn't store state, so created subnets, weights and served addresses can't be read back.
- **There's no working starter subnet.** The only official template is archived, and its README says it "will not work with current releases" because v11 removed Axon/Dendrite.

So a developer on ordinary hardware has three options: pay for a cloud server before knowing whether the idea works, test on the shared public testnet, or give up. Every developer who gives up at setup is a subnet that never gets built.

## 2. The solution

Localnet Lite is a CLI (`lnl`) with three modes and one line of integration.

| Mode | What it does | Status |
|---|---|---|
| **Lite** | A lightweight simulated chain (`lnl-state`) shared by every process, so a miner and a validator in separate terminals see the same subnet. It runs on the laptop with no Docker and no Rust. | **Working on Windows, macOS and Linux** |
| **Real** | The official subtensor localnet running in GitHub Codespaces, forwarded to the laptop. | Planned (milestone below) |
| **Parity** | Runs the same workload on Lite and on the real chain and reports every difference. | A first parity test already runs in CI; a user-facing command is planned |

**One line of integration (working now):**

```python
client = localnet_lite.connect()
```

`LNL_MODE` selects Lite, Real or the normal SDK client. With `LNL_MODE` unset, behaviour is identical to the standard SDK, so the line is safe to leave in production code. An unknown mode raises an error instead of silently falling through to the mainnet (finney). It uses only public SDK parameters (`Client(substrate=...)`) and never patches SDK internals. There is a blocking version as well as the async one.

**Commands working now:**
- `lnl doctor`: checks the machine and recommends a mode. When it recommends Real mode because memory is low, it names the apps using the most memory.
- `lnl up`, `lnl down` and `lnl status`: the chain is ready in 0.05–1.7 s.
- `lnl top`: a live view, refreshed every second, of the block number and blocks per second; each subnet and its neurons (uid, hotkey, ip:port, validator permit); each validator's latest weights; and RAM per process with a total.

**Planned:** `lnl new subnet` (scaffolds a working miner and validator).

## 3. Work already done (with evidence)

Everything below is in the repository. The latest CI run is green on every job on Ubuntu, Windows and macOS, with 126 tests passing on each OS.

- **A working Lite chain.**
  - It answers every chain call the SDK makes in our reference workload: **19 Substrate methods**; across them, **15 storage reads, 1 runtime API and 7 transactions**. Each is tested through the real SDK client, with chain error names and ordering matching the pallet's own.
  - Our reference subnet runs end to end on Lite on all three operating systems, as separate processes: the owner creates the subnet, the miner registers and serves, and the validator finds the miner, scores it and sets weights.
  - **The miner and validator run natively on Windows**, on the 7.9 GB test laptop and in Windows CI, even though the official guides say Windows isn't supported for mining or validating. Our claim is limited to **development and testing**: we don't claim production mining on Windows is supported, and Real mode and mainnet deployment still point to Linux or macOS.
- **Defaults captured from the real chain, not guessed.** A CI job runs the official localnet image, recording the image digest and spec version, and records its actual behaviour:
  - 0.25 s blocks; tempo 10; immunity period 5000.
  - Weights rate limit of 100 blocks; serving rate limit of 50.
  - Subnet cost of 1000 TAO; a registration burn of about 1 TAO.
  - Validator permits gate weight-setting; `start_call` is required before emissions.

  Lite takes its defaults from that capture. It overrides three of them for development (commit-reveal off, admin freeze window 0, all dev accounts funded), with the reasons recorded in the repo.
- **Trace parity against the real chain.** A CI test compares Lite's sequence of chain calls with a stored trace from the official localnet. They match apart from clock reads.
- **Drift detection against the latest SDK.** A weekly CI job (Mondays, and on demand) installs the **latest** bittensor release from PyPI, re-runs the workload against the official localnet image, and fails with a clear diff if any chain call is added, removed or renamed. Its first run passed with an identical call set. The latest release is currently the same as our pin, so it couldn't yet catch a real change, but a separate test proves the comparison detects added, removed and renamed calls.
- **Measured memory.** Lite chain + miner + validator together use **168 MB** on the laptop (168 MB on Windows CI, 175 MB on Linux, 179 MB on macOS): about 9× under our 1.5 GB budget. Doctor's Lite-mode threshold is set from this measurement plus 0.5 GB of headroom (about 0.66 GB free), so the test laptop now qualifies for Lite mode.
- **A public Windows build of `bittensor-core`** (the first we could find): https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.14-win_amd64-r5
  - Built in GitHub Actions from the official PyPI sdist, with the hash checked against both the lockfile and PyPI. The release build compiled in 416 s and produced a 5.9 MiB wheel that installs on Python 3.10 and later. It is fully usable on Python 3.13; on 3.12 the SDK's own `os.fchmod` bug (below) stops wallet files from being written.
  - The offline smoke test passes 7/7 on Python 3.13: the native module, the known `//Alice` address, wallet create and reload, and sign/verify.
  - Each release ships with `SHA256SUMS`, a build record, a full git-dependency record and a GitHub build-provenance attestation (`gh attestation verify`). An anonymous download matches the published checksums, and a tampered copy is rejected.
  - Windows CI installs this wheel exactly as the README describes.
- **Upstream findings, drafted and not yet sent:**
  - Official Windows wheels, with our workflow as a reference.
  - A third-party `zstd-sys` fork pinned only in the lockfile, not in `Cargo.toml`.
  - A slightly stale `Cargo.lock` inside the sdist.
  - A bug: `keyfiles.py` calls `os.fchmod`, which doesn't exist on Windows before Python 3.13, so wallet files can't be written on 3.12.
- **A reference subnet for the current SDK** (`examples/reference_subnet/`): a miner serving signed HTTP and a validator that scores and sets weights. It replaces the archived official template.

## 4. Architecture

```
miner.py ─┐                           ┌─ Real mode: official localnet
          ├─ localnet_lite.connect() ─┤   (GitHub Codespaces, forwarded) [planned]
validator ┘   (SDK Client, public     └─ Lite mode: lnl-state server     [working]
               substrate= parameter)       (blocks, accounts, subnets,
                                            neurons, weights, metagraph)
```

The SDK passes plain decoded values through `Client(substrate=...)`, so Lite never deals with SCALE encoding, runtime metadata or WebSockets. MEV-Shield-encrypted registration is handled without decrypting anything, because Lite's own signer records the inner call. Emissions are a simplified model clearly labelled as approximate, not Yuma. Lite keeps no historical state. We deliberately don't fake a WebSocket node on port 9944: Real mode already gives full fidelity.

## 5. Milestones

| Milestone | Date | Deliverable |
|---|---|---|
| Lite chain core | **Done (29 Nov)** | `lnl-state`, all 19 traced methods, `connect()`, `lnl up/down/status`, `lnl top`, end to end on 3 OSes, 168 MB measured, weekly drift job |
| Checkpoint 1 | by 6 Dec | This proposal |
| **Checkpoint 2** | 13–22 Dec | A recorded walkthrough on the 7.9 GB Windows laptop. Already done ahead of time: `lnl top` and the weekly latest-SDK drift job |
| Real mode and parity | 22 Dec – 2 Jan | Codespaces devcontainer, `lnl up --real`, a user-facing `lnl parity` command, plain scenario files |
| Developer experience and release | 2–7 Jan | `lnl new subnet`, docs and quickstart, a PyPI release |
| Final submission | by 11 Jan | Demo video, go-to-market pitch, final documentation |

## 6. How it scores against the Track 2 criteria

- **Practical utility and impact (25%):** it removes the hardware barrier at the first step. It also makes the SDK installable on native Windows, and lets Windows developers run a miner and a validator locally for development, which the official guides say isn't supported.
- **Technical execution and reliability (25%):** three-OS CI, 126 tests per OS, defaults captured from the real chain, trace parity, weekly drift detection against the latest SDK, measured memory budgets, attested builds.
- **Developer experience and ease of adoption (15%):** one line of integration, a doctor that explains itself, a chain ready in under 2 s, a live `lnl top` view.
- **Interoperability and extensibility (15%):** public SDK interfaces only; the official localnet as the reference; Real mode planned on the official image.
- **Problem relevance and significance (10%):** new subnets need new builders, and most of the world's developers use ordinary laptops.
- **Originality and differentiation (10%):** we found no existing tool that targets low-spec or Windows machines. Older SDKs had `MockSubtensor`, an in-process helper for unit tests, but v11 removed it.

## 7. Go-to-market

- **First users:** hackathon participants (including future HackQuest cohorts), new subnet teams, Bittensor education programmes, and Windows and low-spec developers worldwide.
- **Channels:** PyPI (`pip install localnet-lite`, planned), GitHub Releases for the Windows wheels, Bittensor developer community channels, and a "zero to running subnet in 10 minutes" walkthrough video.
- **Upstream path:** after this checkpoint, we will offer maintainers the findings above, including official Windows wheels with our workflow as a reference. If they're adopted, every Windows developer benefits, whether or not they use Localnet Lite.
- **Sustainability:** MIT-licensed. The weekly latest-SDK job flags any release that changes chain calls, which keeps maintenance predictable.

## 8. Risks

| Risk | Mitigation |
|---|---|
| SDK changes between releases | One pinned version, plus a weekly job against the latest SDK release that fails on any change in chain calls |
| Lite behaviour drifting from the real chain | Defaults captured from the official localnet; trace parity in CI; emissions labelled approximate |
| Trust in a third-party Windows wheel | Hash-checked official sdist, `SHA256SUMS`, build-provenance attestation, a full dependency record |
| Codespaces quota | Lite mode never needs it; for Real mode we will document running the official image on any other Docker host |
