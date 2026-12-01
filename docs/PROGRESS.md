# Progress log

A new session should be able to resume from this file alone. Newest phase at the bottom.
Rules: [CLAUDE.md](../CLAUDE.md). Decisions: [DECISIONS.md](DECISIONS.md) (D1–D9). CI:
https://github.com/Paulo-byt/localnet-lite/actions

**`docs/PROPOSAL.md` is frozen**: it's the Checkpoint 1 submission (v3, commit `b2140ba`).
Don't edit it.

## Current state (updated with every step)

| | |
|---|---|
| Works now | Lite mode on Windows/macOS/Linux: `lnl up/down/status/top`, `localnet_lite.connect()` (+ `connect_blocking()`), the reference subnet end to end, `lnl doctor`, in-memory dev keys. Scenario files + `lnl scenario check/run` (Lite, 3 OSes). `lnl parity` (CI against the official image: all 3 scenarios PARITY) |
| Real mode, live (30 Nov) | `lnl up --real` creates or resumes the codespace, and the node is reachable (RPC 130 s cold, 84 s warm; forwarder 38–39 MB). **Shielded registration through the link fails (0/20)**, so the reference subnet and live parity haven't completed: an open issue, and the step that stopped Phase 5's live run |
| Pinned SDK | the `sdk` extra in `pyproject.toml`, the only place the version is written (rule c; D2, D5) |
| Python | 3.13 only (D6) |
| Windows wheel | https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.14-win_amd64-r5 (attested; install steps in README) |
| Real-chain reference | `src/localnet_lite/defaults/localnet_capture.json`: official localnet image `ghcr.io/raofoundation/subtensor-localnet@sha256:90eaa14c…ffae8`, spec 497 |
| Tests | 178 per OS with the SDK, 143 + 15 skipped without it (CI run 46415243862) |
| Last green CI | https://github.com/Paulo-byt/localnet-lite/actions/runs/46312077785 (`b2140ba`) |
| Open issues | **Live Real mode:** shielded registration fails through the codespace link (BadProof/AncientBirthBlock/era expiry, 0 of 20; REAL_MODE.md Known issues). Two codespaces exist, both Shutdown: `lnl-real` (fixed config) and `lnl-real-old-config` (unusable, original config; delete or keep is the user's call). Root cause of retried shielded registrations failing with `BadProof`/`AncientBirthBlock` on Real (now retried; D10), probably the same "signature does not match" that stopped the Q1 probe (D8). `lnl top` has been run in PowerShell/VS Code, not yet in Windows Terminal itself |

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

- **Blocker (needs the user): the gh token has no `codespace` scope.** `gh codespace list`
  fails with `HTTP 403 … needs the "codespace" scope`. Fix (browser approval, so the user
  must run it): `gh auth refresh -h github.com -s codespace`. Until then nothing can create,
  start or stop a codespace from this laptop, so the live Real-mode run (time to ready,
  laptop RAM) is pending. Everything else in Phase 5 continues; the Real side of
  `lnl parity` is exercised in CI against the same official image (Docker on the runner,
  never on the laptop).
- **5.1 Real mode** (`ed7f29f`):
  - `.devcontainer/` is a compose devcontainer: the official image pinned to the capture
    digest (a test enforces it) next to a workspace container, with 9944/9945 forwarded.
  - `lnl up --real` creates or resumes ONE codespace on the smallest machine with a 30 m
    idle timeout, then forwards the ports in the background. `lnl down --real [--delete]`.
  - `connect()` with `LNL_MODE=real` finds the forwarded endpoint (`.lnl/real.json`).
  - Tests fake gh.
  - CI builds the devcontainer with the Dev Containers CLI: up in 20 s, the node answered
    26 s later, digest checked (job `devcontainer`, run 46415243885). Not the same as a
    codespace, but it's the same config.
  - [REAL_MODE.md](REAL_MODE.md) covers how it works, costs and quota, and any Docker host.
  - Pydantic and PyYAML were added first (`05f2921`).
- **5.2/5.3 Scenarios and parity** (`9757546`):
  - `scenarios/basic.yaml`, `many_miners.yaml` and `no_permit_validator.yaml`, validated by
    pydantic.
  - `lnl scenario check|run` (run uses a private Lite chain, stopped afterwards).
  - `lnl parity` reports steps, differences, expected differences (emissions; `active` when
    timing differs) and notes.
  - CI (`03cc11b`): the SDK jobs run every scenario on 3 OSes; `real-mode.yml` runs parity
    against the official image.
- **What parity found, and the fixes** (D10):
  - `active` was always True in Lite. The runtime's cutoff is factor x tempo / 1000 = 138
    blocks, applied at epochs. Lite now models it (`06b34e2`), and timing-dependent
    mismatches are labelled (`aa0f407`).
  - Retried shielded registrations on Real fail with `AncientBirthBlock`/`BadProof`; both are
    now retried (`a67c8f7`, `198a643`). The root cause is open. A young-chain hypothesis was
    tested and refuted.
  - D8's "only Alice is pre-funded" was wrong: Bob and Charlie hold 1,000,000 TAO; Dave,
    Eve and Ferdie hold 2,000.
  - Result: **all three scenarios PARITY**
    (https://github.com/Paulo-byt/localnet-lite/actions/runs/46415243885).
- **Check and fix:**
  - A Spike 3 test flaked on Windows (empty weights row when no miner was seen yet); fixed
    (`3680074`).
  - Scenario errors no longer wrap on Linux (`32cdca2`).
  - This file repeated the SDK version (rule c); removed.
  - REAL_MODE/ARCHITECTURE/README wording checked against what ran (`2c01236`).

### Phase 5, final step: live Real-mode run (30 Nov 2026), stopped by a stop rule

- Preflight: the scope was granted, no codespace existed, and 2.07 GB RAM was available
  (Chrome 2.46 GB, VS Code 1.32 GB, Claude 0.36 GB).
- Fixes found by running live, each in its own commit:
  - `651b937`: `gh codespace create` gets a 20-minute timeout.
  - `7b1595e`: retries are recorded by error type.
  - `f0d2f14`: the forwarder is restarted while the node starts.
  - `246bbc1` and `2ec33e0`: the devcontainer gets Node.js and sshd, and publishes the
    ports on the VM's loopback.
  - `00a26ab`: the SDK's runtime-metadata cache is kept out of ~/.bittensor.
- Codespace 1 (original config) never served the node; it was renamed
  `lnl-real-old-config`. Codespace 2 (fixed config): cold, RPC answered at 130 s and the
  first finalized block came at 134 s; warm, 84 s and 88 s. The forwarder used 38–39 MB,
  and the laptop side peaked at 103 MB with an owner and a miner running.
- **Stopped:** registration through the link failed in all 20 attempts (BadProof ×13,
  AncientBirthBlock ×3, shield flake ×2, era expired ×2). `lnl parity scenarios/basic.yaml`
  on the live codespace therefore shows differences
  ([evidence/parity_live_basic.txt](evidence/parity_live_basic.txt)). That's a stop rule, so
  the reference subnet and live parity weren't forced through.
- Both codespaces are Shutdown, nothing is running locally, and ~/.bittensor is clean.
- Evidence: [evidence/real_mode_live_2026-11-30.md](evidence/real_mode_live_2026-11-30.md).
- CI on `2ec33e0`: https://github.com/Paulo-byt/localnet-lite/actions/runs/46429623901
  (CI) and https://github.com/Paulo-byt/localnet-lite/actions/runs/46429623841 (Real
  mode and parity).

## Phase 6: limitations, new subnet, docs, landing page, demo, audit (1–2 Dec)

### Part A: limitations

- **A0** Inventory in [LIMITATIONS.md](LIMITATIONS.md) (`25a905c`).
- **A1 Registration through a remote link: fixed.**
  - Reproduced in CI with a delay proxy (`a47d423`, run
    https://github.com/Paulo-byt/localnet-lite/actions/runs/46526167881).
  - Six hypotheses tested ([investigation](evidence/registration_investigation.md)). Root
    cause: Shield's two-block key window and an 8-block era starting 4–6 blocks behind the
    head, outlasted by the SDK's round trips over the link.
  - Fix (`a74fff9`, D13): Real mode registers through `submit_call(..., shielded=False)`.
  - Kept as a permanent test: the CI job `remote-link` runs parity through 300 ms RTT.
  - Live check, 2 sessions, about 12 min, Shutdown after each:
    - reference subnet end to end;
    - `lnl parity basic`: PARITY, 41 matching, 0 differing
      ([live](evidence/real_mode_live_2026-12-01.md)).
  - Found and fixed on the way:
    - parity pins its reads to one block (`06df185`), and `wait_epochs` counts from the
      weights block (`8629b3b`);
    - Lite reconnects after a dropped connection (`3f849ab`).
- **A2 Yuma: ported from the runtime** (`64e43df`, `db912c9`; D12).
  - Consensus, incentive, dividends, rank, trust, emission (to the rao) and bonds match the
    official localnet exactly, in CI on all scenarios but staking, and live.
  - Yuma3 is on for localnet subnets; Real confirms `Yuma3On: true`.
  - The emission bound is one I32F32 unit of the budget (2 rao), only when stake already
    differs by timing (`8629b3b`).
- **A3 Staking** (`5ab97c7`; D14).
  - add/remove stake, stake queries, permits by stake, and `staking.yaml`.
  - On Real, steps and permits match. The two-validator dividend split differs (Lite's pool
    omits the per-block liquidity injection): documented as B12 and flagged with
    `parity_known_gap`.
- **A4** Clear unsupported-call error, and the doctor wallet warning (`84a2d0b`).
- **A5** `lnl up --real` prints the chain-reset line (`84a2d0b`).
- CI: https://github.com/Paulo-byt/localnet-lite/actions/runs/46765135634 (CI, `5ab97c7`) and
  https://github.com/Paulo-byt/localnet-lite/actions/runs/46765135703 (Real mode; parity failed
  only on staking, now marked as a documented gap).

### Part B: `lnl new subnet`

- Scaffolds the reference subnet (package, scenario, README, tests). A drift test keeps it
  identical to `examples/reference_subnet`. CI runs scaffold → tests → scenario on 3 OSes
  (`faceddd`).