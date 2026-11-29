# Localnet Lite — Project Proposal

**Track:** Developer Tools & Infrastructure
**Repository:** https://github.com/Paulo-byt/localnet-lite (MIT licence)
**Team:** Paul Adesola, solo

> Build and test Bittensor subnets on an ordinary laptop, including Windows, with no Docker and no Rust toolchain.

---

## 1. The problem

To test a subnet today, a developer has to run three things at once: the local chain (subtensor), a miner and a validator. The chain comes as a Docker image or a Rust source build. On a typical 8 GB laptop that setup is close to unusable. On Windows it fails before it starts.

We measured this rather than assuming it:

- **The SDK cannot be installed on native Windows.** Its native dependency `bittensor-core` has never shipped a Windows wheel in any of its 44 releases. Installing it means building from source, which needs a Rust toolchain plus the MSVC build tools. On our 7.9 GB test laptop, the source build was still cloning `polkadot-sdk` after 8 minutes, and it could never have linked, because MSVC wasn't installed.
- **Memory is already gone before any work starts.** With only Windows, a browser and an editor open, the same laptop had 1.4–1.7 GB free. A Docker VM plus a chain node plus two Python processes doesn't fit.
- **The SDK no longer has an offline mode.** In v11, `MockSubtensor` has been removed, `Subtensor(mock=True)` raises a `TypeError`, and upstream's own test fake doesn't store state: created subnets, weights and served addresses can't be read back.
- **There's no working starter subnet.** The only official template is archived, and its README says it "will not work with current releases", because v11 removed Axon/Dendrite.

That leaves a developer on ordinary hardware three options: pay for a cloud server before knowing whether the idea works, test on the shared public testnet, or give up. Every developer who gives up at setup is a subnet that never gets built.

## 2. The solution

Localnet Lite is a CLI (`lnl`) with three modes and one line of integration.

| Mode | What it does | Runs where |
|---|---|---|
| **Lite** | A lightweight simulated chain (`lnl-state`) shared by every process, so a miner and a validator in separate terminals see the same subnet. | The laptop, with no Docker and no Rust |
| **Real** | The official subtensor localnet in GitHub Codespaces, forwarded to the laptop. | The cloud |
| **Parity** | Runs the same scenario on Lite and Real and reports every difference. | Both |

**One line of integration:**

```python
client = localnet_lite.connect()
```

The `LNL_MODE` environment variable selects Lite, Real, or the normal SDK client. With `LNL_MODE` unset, behaviour is identical to the standard SDK, so the line is safe to leave in production code. An unknown mode raises an error rather than silently falling through to the mainnet (finney). It uses only public SDK parameters (`Client(substrate=...)`) and never patches SDK internals.

**Supporting commands:** `lnl doctor` checks the machine, recommends a mode, and names the apps using the most memory. Planned commands are `lnl up`, `lnl down` and `lnl status`; `lnl top`, a live view of blocks, neurons, weights and per-process RAM; and `lnl new subnet`, which scaffolds a working miner and validator.

## 3. Work already done (with evidence)

Everything below is in the repository, with CI green on Ubuntu, Windows and macOS.

- **The first public Windows build of `bittensor-core` we could find** (official docs say Windows is unsupported natively and point users to WSL). It is built in GitHub Actions from the official PyPI sdist, with the hash checked against both the lockfile and PyPI. The build took 682 s to compile and produced a 5.9 MiB wheel covering Python 3.12 and 3.13. Its offline smoke test passes 7/7 on Python 3.13: the native module, the known `//Alice` address, wallet create and reload, and sign/verify. Each release ships with `SHA256SUMS` and a GitHub build-provenance attestation, so users can confirm the wheel came from our workflow (`gh attestation verify`). A tampered copy is rejected.
- **A supply-chain record of the build.** Every git dependency is listed with its commit. Two findings are documented for upstream: a third-party `zstd-sys` fork that is pinned only in the lockfile, not in `Cargo.toml`; and a slightly stale `Cargo.lock` inside the sdist. We also found an upstream bug: `keyfiles.py` calls `os.fchmod`, which doesn't exist on Windows before Python 3.13, so wallet files can't be written on 3.12.
- **A recorded SDK trace instead of guesswork.** Our reference subnet (`examples/reference_subnet/`: an owner, a miner serving signed HTTP, and a validator that scores and sets weights) runs against the SDK while every chain call is traced. Lite needs to answer exactly **18 methods: 14 storage reads, 1 runtime API and 5 transactions.** The trace is identical on Windows and Linux, and CI re-runs it on every push, so a new SDK release that changes the calls is caught automatically.
- **Measured memory.**
  - `import bittensor` adds about 44 MB (74.6 MB in total), and a connected client peaks at 76.6 MB.
  - Our shared-state prototype uses 24–29 MB for the server and 19–23 MB per client process. A validator read the state mid-write about 275 times per run and it stayed consistent every time.
  - **Estimate for chain + miner + validator: about 185 MB** before the developer's own code, against a 1.5 GB budget.
  - `lnl doctor` peaks at 68 MB for its whole process tree, and a test enforces a 150 MB limit on every OS.
- **A written specification** (`docs/LITE_CHAIN_SPEC.md`). It covers the state model; a metagraph computed from that state; exact chain error names, checked against the SDK's own error catalogue; instant finality; MEV-Shield-encrypted registration, which Lite handles without decrypting anything because its own signer records the inner call; and an emission model clearly labelled as approximate, not Yuma.

## 4. Architecture

```
miner.py ─┐                           ┌─ Real mode: official localnet
          ├─ localnet_lite.connect() ─┤   (GitHub Codespaces, forwarded)
validator ┘   (SDK Client, public     └─ Lite mode: lnl-state server
               substrate= parameter)       (blocks, accounts, subnets,
                                            neurons, weights, metagraph)
```

The SDK passes plain decoded values through `Client(substrate=...)`, so Lite never has to deal with SCALE encoding, runtime metadata or WebSockets. We deliberately don't fake a WebSocket node on port 9944: that would cost far more for the same result, and Real mode already gives full fidelity.

## 5. Milestones

| Milestone | Date | Deliverable |
|---|---|---|
| Checkpoint 1 | by 6 Dec | This proposal; spikes, Windows wheel, spec and reference subnet already in the repo |
| Lite chain core | 6–12 Dec | `lnl-state`, the LiteSubstrate client covering all 18 traced methods, `connect()`, `lnl up/down/status`; defaults captured from the official localnet in CI |
| **Checkpoint 2** | 13–22 Dec | The reference subnet running end to end on Lite mode on a 7.9 GB Windows laptop, with `lnl top` and measured RAM; recorded walkthrough |
| Real mode and parity | 22 Dec – 2 Jan | Codespaces devcontainer, `lnl up --real`, `lnl parity` reports |
| Developer experience and release | 2–7 Jan | `lnl new subnet`, docs and quickstart, a PyPI release, published Windows wheels |
| Final submission | by 11 Jan | Demo video, go-to-market pitch, final documentation |

## 6. How it scores against the Track 2 criteria

- **Practical utility and impact (25%):** it removes the hardware barrier at the first step, and makes the SDK installable on Windows at all.
- **Technical execution and reliability (25%):** three-OS CI, a trace-driven spec, measured memory budgets enforced by tests, attested builds.
- **Developer experience and ease of adoption (15%):** one install, one line of integration, a doctor that explains itself.
- **Interoperability and extensibility (15%):** public SDK interfaces only; the official localnet in Real mode; plain scenario files.
- **Problem relevance and significance (10%):** new subnets need new builders, and most of the world's developers use ordinary laptops.
- **Originality and differentiation (10%):** v11 has no offline mode, and we found no existing tool that targets low-spec or Windows machines; older SDKs had an in-process MockSubtensor for unit tests, but v11 removed it. Parity reporting is new.

## 7. Go-to-market

- **First users:** hackathon participants (including future HackQuest cohorts), new subnet teams, Bittensor education programmes, and Windows and low-spec developers worldwide.
- **Channels:** PyPI (`pip install localnet-lite`), GitHub Releases for the Windows wheels, Bittensor developer community channels, and a "zero to running subnet in 10 minutes" walkthrough video.
- **Upstream path:** we have drafted proposals to the SDK maintainers for official Windows wheels (with our workflow as a reference), the `zstd-sys` pin and the `os.fchmod` fix. If they're adopted, every Windows developer benefits, whether or not they use Localnet Lite.
- **Sustainability:** MIT-licensed. The CI trace job flags any SDK release that changes chain calls, so maintenance stays cheap and predictable.

## 8. Risks

| Risk | Mitigation |
|---|---|
| SDK changes between releases | One pinned version; a trace job that detects changed calls on every push |
| Lite behaviour drifting from the real chain | Defaults captured from the official localnet; parity reports; emissions labelled approximate |
| Trust in a third-party Windows wheel | Hash-checked official sdist, `SHA256SUMS`, build-provenance attestation, a full dependency record |
| Codespaces quota | Lite mode never needs it; Real mode documents an alternative remote Docker host |
