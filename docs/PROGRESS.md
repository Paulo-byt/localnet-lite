# Progress log

A new session should be able to resume from this file alone. Newest phase at the bottom.
Rules: [CLAUDE.md](../CLAUDE.md). Decisions: [DECISIONS.md](DECISIONS.md) (D1–D9). CI:
https://github.com/Paulo-byt/localnet-lite/actions

**`docs/PROPOSAL.md` is frozen**: it's the Checkpoint 1 submission (v3, commit `b2140ba`).
Don't edit it.

## Current state (updated with every step)

| | |
|---|---|
| Works now | Lite mode on Windows/macOS/Linux: `lnl up/down/status/top`, `localnet_lite.connect()` (+ `connect_blocking()`), the reference subnet end to end, `lnl doctor`, in-memory dev keys |
| Planned / in progress | Phase 5: Real mode (Codespaces), `lnl parity`, scenario files (see below) |
| Pinned SDK | `bittensor==11.3.7` (`bittensor-core` 0.1.14), the `sdk` extra in `pyproject.toml` (D2, D5) |
| Python | 3.13 only (D6) |
| Windows wheel | https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.14-win_amd64-r5 (attested; install steps in README) |
| Real-chain reference | `src/localnet_lite/defaults/localnet_capture.json`: official localnet image `ghcr.io/raofoundation/subtensor-localnet@sha256:90eaa14c…ffae8`, spec 497 |
| Tests | 126 per OS with the SDK, 97 + 14 skipped without it (CI run 46312077785) |
| Last green CI | https://github.com/Paulo-byt/localnet-lite/actions/runs/46312077785 (`b2140ba`) |
| Open issues | Q1 not fully answered: whether staking (slippage protection off) earns a non-owner a permit; the probe failed with "signature does not match" (D8). `lnl top` has been run in PowerShell/VS Code, not yet in Windows Terminal itself |

## Phase 0: skeleton (29 Nov)

- uv project, MIT, CLAUDE.md rules, `lnl --version`, `lnl doctor` (OS, RAM, ports 9944/9945,
  Docker informational, Lite/Real recommendation), three-OS CI with ruff + pytest.
- Key decisions: D1 (Python 3.12, later superseded by D6), D2 (SDK pin as an optional extra:
  `bittensor-core` has no Windows wheel), D3 (doctor ≈ 36 MB, a 150 MB budget enforced by a test).
- Commits: `e8a1beb` (scaffold) … `4486650` (architecture draft).

## Phase 1: spikes (29 Nov)

- Spike 1, Windows wheel: built `bittensor-core` for win_amd64 in CI from the hash-checked
  PyPI sdist (compiled in 682 s on the 3rd attempt, 19 min of runner time). Findings: the stale
  sdist `Cargo.lock`, vendored OpenSSL needing Strawberry Perl, and the SDK's `os.fchmod` bug on
  Windows below Python 3.13.
- Spike 2, SDK mock: v11 has no mock; the supported seam is `Client(substrate=...)`.
  `import bittensor` costs about 44 MB.
- Spike 3, cross-process state: one asyncio server + two client processes, about 60–75 MB, consistent.
- Details: [SPIKE.md](SPIKE.md); decisions D4, D5. Commits `97ae5a9`…`3176fff`.

## Phase 2: foundations (29 Nov)

- Moved to Python 3.13 (D6), in-memory dev keys (`61cf0f7`), attested Windows wheel releases
  with SHA256SUMS (`580d169`; release run
  https://github.com/Paulo-byt/localnet-lite/actions/runs/46219495847, compiled in 416 s,
  5.9 MiB, published by the user), the v11 reference subnet (`eefa1e4`; no official template works
  with v11), the Lite chain spec (`0b6f3fa`), upstream drafts (not sent), and a history
  rewrite to the noreply email. D7.

## Phase 3: Lite chain core (29 Nov)

- Real-localnet capture in CI (`9f7ebb5`…`1b58df7`; primary run
  https://github.com/Paulo-byt/localnet-lite/actions/runs/46277767386): answers to the four
  spec questions and the defaults (D8).
- `lnl-state` with the pallets' check order and exact error names (`6142245`),
  `LiteSubstrate` + `connect()` (`0653d2b`), `lnl up/down/status` (`b4b9c4e`), multi-process
  e2e (`0dac559`), Windows SDK CI via the published wheel (`68bf669`).
- Surface: 19 Substrate methods; across them 15 storage reads, 1 runtime API, 7 transactions.
  Trace parity with the real localnet: identical apart from clock reads.
- RAM, chain + miner + validator: 168.3 MB laptop, 168.1 Windows CI, 175.1 Linux,
  179.4 macOS (D9). Doctor threshold = 168.3 MB + 0.5 GB ≈ 0.66 GB (`7cf4e66`).
- CI: https://github.com/Paulo-byt/localnet-lite/actions/runs/46282097953

## Phase 4: drift, top, walkthrough, proposal (29 Nov)

- Weekly latest-SDK drift job (`03752ec`; first run
  https://github.com/Paulo-byt/localnet-lite/actions/runs/46309059721 passed: latest == pin,
  call set identical; a unit test proves it detects changes).
- `lnl top` (`1a97e3a`, `03a1872`); [WALKTHROUGH.md](WALKTHROUGH.md), dry-run on the laptop
  (`6f8bcdf`); fixed a Windows `state.json` lock race (`c816fe7`).
- Proposal v3 submitted and frozen (`b2140ba`).

## Phase 5: Real mode, parity, scenarios

_(in progress; each step is logged here as it lands)_
