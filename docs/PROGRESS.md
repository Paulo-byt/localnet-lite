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
| Real-chain reference | `src/localnet_lite/defaults/localnet_capture.json`: official localnet image `ghcr.io/raofoundation/subtensor-localnet@sha256:d927a972…4d82ae` (tag v602), spec 602, capture run 51949666480 (26 Dec 2026; until then `90eaa14c…ffae8`, spec 497) |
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
- **Correction (2 Dec):** that commit also broke `ci.yml`: a lost newline fused two steps,
  and GitHub refused to load the file. So CI didn't run from `faceddd` to `7b2cd8a`, and
  I missed it because the other workflows kept passing. Fixed in `5db7b25`, with a test
  that loads every workflow strictly. The first CI run with the scaffold steps passed on all
  three OSes: https://github.com/Paulo-byt/localnet-lite/actions/runs/46774775135
  (`875f7d3`).

### Part C: docs a stranger can follow

- [QUICKSTART.md](QUICKSTART.md) (Windows first), [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
  (every message the code prints; a test fails if one is missing) and the README (badges,
  3-command quick start, Proof, Limitations, Codespaces button) (`27dc8fa`).
- `fresh-user.yml` extracts the README and QUICKSTART commands and runs them as written on
  3 OSes. The whole quickstart takes 59–111 s per OS.
- It caught a real bug: the validator could exit 0 without setting weights if no miner had
  served yet. It now waits for a miner, and fails if no round set weights (`7d4e786`).
- CI: https://github.com/Paulo-byt/localnet-lite/actions/runs/46768728409 (first green) and
  https://github.com/Paulo-byt/localnet-lite/actions/runs/46774774743 (`875f7d3`).

### Part D: landing page

- `site/`: one static page, with no external scripts, fonts or trackers. The animated
  terminal replays a transcript recorded in CI (`site/transcript.json`, Pages run 46770098722
  at `325b721`). It also has install commands, the Windows wheel SHA256 and
  `gh attestation verify`, an Evidence table where every number links to its proof, and
  links to Limitations, GitHub and Codespaces (`4f2f5cf`, `325b721`, `7b2cd8a`).
- `pages.yml` records a fresh transcript and builds the page on every push. It deploys only
  once Pages is enabled; that setting is left to the owner.
- CI: https://github.com/Paulo-byt/localnet-lite/actions/runs/46770098722 and
  https://github.com/Paulo-byt/localnet-lite/actions/runs/46774774869 (`875f7d3`).

### Part E: demo script

- `scripts/demo.ps1` (`5cfefe5`, `4809a62`) runs: reset → doctor → up → reference subnet
  (registered, weights set) → `lnl top --duration 15` → CI parity summary → down.
- Lite: two runs back to back, both exit 0 (61 s and 57 s). Nothing was left running, and
  there were no personal paths in the output.
- `-Real` (A1 works): one live run, exit 0 in 280 s. The node answered 76 s after resume;
  the miner registered and weights were set; live `lnl parity basic` gave PARITY, 41/0.
  The codespace was Shutdown afterwards
  ([transcript](evidence/demo_real_live_2026-12-02.txt)).
- CI: https://github.com/Paulo-byt/localnet-lite/actions/runs/46774775135.

### Part F: packaging

- `uv build`: sdist 86 KB and wheel 101 KB. Both pass `twine check --strict`. The wheel
  includes the templates and the captured defaults, and works installed in a clean venv
  outside the repo (doctor, new subnet, up, status, down).
- PyPI: `localnet-lite` returned 404 on 2 Dec (free).
- `publish-pypi.yml` (`875f7d3`): trusted publishing, `workflow_dispatch` only, TestPyPI
  by default. **Not run.**

### Part G: audit

- Every action is pinned to a full SHA with a version comment. Top-level permissions are
  read-only, and write scopes exist only on the Pages deploy, PyPI publish and wheel
  attestation/release jobs. `tests/test_workflows.py` enforces all three.
- Lite RAM re-measured (D9): 168.4–169.0 MB laptop, 168.7 Windows CI, 174.3 Linux,
  179.1 macOS. All within 1 MB of Phase 2's numbers.
- SDK drift, run by hand: the latest bittensor on PyPI is still the pinned one, and its
  chain calls match the stored trace:
  https://github.com/Paulo-byt/localnet-lite/actions/runs/46775129918
- Claims sweep: the README parity claim now names the staking exception (B12); the
  architecture diagram had 12 s blocks and "simplified Yuma"; the walkthrough said "under
  170 MB"; the site's emission number now links to the report line that shows it.
- Live codespace use this phase: 3 sessions, about 17 minutes running. lnl-real is Shutdown.

### Fix: `lnl top` in Windows Terminal (2 Dec, after the owner's manual check)

- **Resize garbled the screen:** old frames were left behind and lines ran together. The
  normal-screen redraw moves the cursor up by the last frame's row count, and a resize
  changes that count when the terminal re-wraps the old frame. `lnl top` now draws on the
  alternate screen: each frame fills the window from the top-left corner, and a size
  change redraws at once. On exit (Ctrl+C or `--duration`), the last frame is printed once,
  then `lnl top stopped.` (D15).
- **Symbols read as typos:** subnet titles were italic, so α looked like "a" and β like "8".
  They are now upright, with the symbol in parentheses: `subnet 1 (α)`. A terminal that
  can't show Greek gets `subnet 1 (alpha)`.
- Tests: `tests/test_top_display.py` renders frames at 40×30, 80×24 and 200×50 and through
  resizes in both directions, and covers symbols, the code-page fallback and Ctrl+C.

### Landing page and README polish (2 Dec, after the owner's review of the live page)

- **Transcript:** recorded on the 7.9 GB Windows 11 test laptop at `5a87180` (1.2 GB free;
  doctor recommends Lite) and committed. The Linux runner's 15.6 GB and Docker weren't the
  story. The caption names the machine and commit, says only the waiting is sped up, and
  notes that Docker Desktop happens to be installed but Lite never uses it. The recorder
  refuses a dirty tree and any home path or user name. Pages now builds from the committed
  transcript instead of re-recording on Linux.
- **Order:** `lnl status` now comes before `lnl scenario run`, and the caption says a
  scenario uses its own temporary chain.
- **Registration:** the permanent 300 ms-RTT CI test landed 15 of 15 miner registrations,
  all on the first attempt, across every completed run from 30 Nov to 2 Dec
  ([history](evidence/remote_link_ci_history.md), generated by
  `scripts/remote_link_history.py`).
- `gh attestation verify` is split over lines with PowerShell backticks, and the block wraps
  on narrow screens.
- **Claims linked:** CI against the official localnet (real-mode workflow), the Yuma port
  (D12), the forwarder's 40 MB (live run), and free RAM on 8 GB laptops (measured,
  PROPOSAL section 1).
- **RAM labels:** `lnl status`'s RSS is the chain alone (peaks at about 30–45 MB); about
  170 MB is chain + miner + validator.
- **New evidence row:** the Windows CI job that runs every scenario end to end (5/5).

### Fix: Real mode loses its link after `lnl up --real` (2 Dec, from the owner's rehearsal)

- **Root cause:** the relay behind `gh` stalls now and then for 10 to over 45 s, and the
  SDK gives a WebSocket handshake a fixed 10 s, once. The forwarder process didn't die, and
  idle time alone didn't break the link (four live probes; six hypotheses tested,
  [investigation](evidence/real_forwarder_investigation.md)).
- **Fix (D16):**
  - Real-mode `connect()` and `lnl parity` check the link and restart a dead or stalled
    forwarder (bounded at 120 s), and retry a connect that hits a stall (3 attempts).
  - The forwarder is an SSH tunnel by default: an SDK connect plus one read takes 1.6–2.8 s
    instead of 11–21 s.
  - Failures print one line plus a log path; `demo.ps1` shows one red line and keeps that
    run's logs.
- **Tests:** `tests/test_real_link.py` and `tests/test_failures.py`. The CI drill
  (`tools/real_link_drill.py`, `remote-link` job) kills and stalls the forwarder against the
  official image: all 5 steps recovered, ending with parity PARITY 41/0 (run 46914748167).
- **Live:** `demo.ps1 -Real` three times in a row at `cfa366f`, all exit 0 with PARITY 41/0.
  Ready in 14 s, 75 s and 78 s; run 3 with a 2-minute pause after `lnl up`
  ([transcripts](evidence/demo_real_reliability_2026-12-02.txt)).
- **Codespace use:** 4 sessions (about an hour); lnl-real is Shutdown.

### Polish before the demo recording (3 Dec)

- **Validator:** one readable line per round, e.g. `validator scored miner uid 1: 0.971 ·
  weights set ✓` (from a captured Lite demo run), in place of the raw dict. It falls back to
  plain ASCII marks where the console can't show `·`/`✓`. Same in the `lnl new subnet`
  template; `run_lite.py` counts the new line.
- **real_setup:** prints "Real mode ready: subnet owners can change settings at any block, as
  on Lite ...". The root call (AdminFreezeWindow 10 -> 0) goes to `<state dir>/real-setup.log`.
- **`lnl up --real`:**
  - Once it has asked GitHub to resume or create the codespace, any later failure (Ctrl+C
    included) stops it again and says so, or says how to stop it if that fails too.
  - `gh` network errors (such as a TLS handshake timeout) are retried twice, never for
    `create`/`delete`, then reported with "check your internet connection".
  - `demo.ps1` no longer says "Nothing left running" when `lnl down` failed.
- **LIMITATIONS U8:** a link stall in the middle of a long-running command (D16).
- No codespace used: the stop-on-failure and retries are covered by tests with a fake `gh`
  (`tests/test_polish.py`).

### Fix: doctor's Lite threshold message (3 Dec, D17)

- Doctor said "Lite mode needs about 0.7 GB" and recommended Real at 0.5 GB free, though Lite
  uses about 170 MB and the demo then ran fine. 0.7 GB was Lite plus headroom.
- **Now three levels:**
  - 0.7 GB or more free: "Lite mode." ("... which leaves room for Windows and your other
    apps.")
  - 168 MB to 0.7 GB: "Lite mode, but close apps first." ("... so it will run; but with under
    0.7 GB free, Windows is near its limit and everything may slow down."), with the top
    apps.
  - Under 168 MB, Lite's own measured peak: "Real mode." ("... less than Lite itself
    needs."), with the top apps.
- Amounts under 1 GB print in MB. Tests cover 10 free-RAM levels.
- The landing-page transcript was recaptured on the laptop at `53d4095` (644 MB free: the
  "close apps first" line, then the scenario passes on Lite). WALKTHROUGH, QUICKSTART and
  TROUBLESHOOTING updated.

## Readiness phase (3–4 Dec)

### Part A: verify what had never been tested

- **A1, own-code registration on Real: verified and fixed.**
  - A developer's own `execute(bt.BurnedRegister)` was still MEV-shielded through
    `connect()`. Real mode's client now registers in the clear (D13 amended).
  - CI through the 300 ms-RTT proxy: a fresh `lnl new subnet` project and a direct SDK
    call both register in the clear (`b76503a`; real-mode run 47184825948).
- **A2, the Codespaces button: fixed.**
  - Its container had no uv. The devcontainer now installs it.
  - CI runs the QUICKSTART "Inside a GitHub Codespace" blocks in it, as written, through
    to parity: PARITY 41/0 (`f362e8d`, `effba70`, `2930b51`).
  - It also caught a miner race: the miner now trusts its peers before publishing its
    axon.
- **A3, real subnets: done** ([real_subnet_compat.md](evidence/real_subnet_compat.md)).
  - The official template can't start on SDK v11 (U9).
  - Desearch's (SN22) validator code runs on Lite after one changed line, with no refused
    call. Lite gained `block_info`, the next-epoch API and `LastEpochBlock`.
  - Compat parity then found the genesis subnets' tempo (100), now fixed (`b57874d`,
    `2930b51`).
- **A4, commit-reveal: implemented** (D18, `06f2a42`). `commit_reveal.yaml` reaches PARITY
  against the official localnet, and the probe reveals on both chains.
- **A5, soak: flat** ([soak_lite.md](evidence/soak_lite.md)). 60 minutes on Windows CI,
  no growth in any process. Results and timestamps are now bounded. A 10-minute soak runs
  on every push (`58140d8`).

### Part B: limitations

- Every entry reviewed: [LIMITATIONS.md](LIMITATIONS.md) now has Fixed, Upstream, By design
  and Not yet sections.
- **B2, mid-command link stall: fixed** (D19, `1e4befc`). CI drill step 6: one connection
  carried on for 120 s through a forwarder kill and a stall.
- **B3, lock cost and burn: fixed** (D20, `399c650`). A new pool also starts at the median
  price (`68a948f`).
- **B4:** not a limitation (burned registration has no per-interval limit in this runtime).
- **Events:** supported.
- **B1/B12, staking: not done.**
  - Measured: the remaining gap is the coinbase's TAO side, an emission share with a
    fixed-point gate, root proportion and the swap reservoir
    ([pool probe](evidence/pool_probe_2026-12-03.md)).
  - On a fresh chain, owner dividends are 0.840 on Lite against 0.861 on Real. It stays a
    documented gap.
- **Still refused (B8):** multisig, hashed accounts, out-of-process signing,
  `estimate_weight`, `storage_exists`, `map_has_entries`, commitments. None is used by the
  workloads tested.

### Part C: PyPI (prepared and verified; nothing published)

- **C1, one-command install: verified** (fresh-user run 47235037355, `install` jobs). On a
  clean runner with no checkout, `pip install` and `uv pip install` of the wheel with
  `[sdk]` and `--only-binary bittensor-core` work on Windows, macOS and Linux. So does pip
  with the docs' `git+https` spec: 9 of 9 jobs. Windows adds `--find-links` to our release and gets core
  0.1.14. macOS and Linux get core **0.1.15** from PyPI, a version our lock doesn't test:
  PUBLISHING.md §0 proposes pinning it in the `sdk` extra, your decision.
- **Incident:** a local check without `--only-binary` started a source build of core 0.1.15
  on the laptop. It failed after about 10 minutes with no Rust toolchain; nothing was left
  running and the scratch venv was deleted. Every command in the docs and CI now has
  `--only-binary bittensor-core`, and TROUBLESHOOTING covers the error.
- **C2, docs: done** (`2b28905`, `e5db9a8`). README, QUICKSTART and the landing page lead with
  the package install; cloning is the alternative. The package isn't on PyPI, so the spec is
  `git+https` until the first release. Fresh-user CI runs the docs as written with a wheel
  built from the commit under test in its place, and still runs the clone flow. It caught a
  real bug on the way: the chain must start inside the new project.
- **C3, [PUBLISHING.md](PUBLISHING.md): written.** Pending trusted publishers on TestPyPI and
  PyPI, the reviewer gate, the TestPyPI dry run, and what to change after the first release.

### Part D: final audit

- Read README, QUICKSTART, TROUBLESHOOTING, LIMITATIONS, the landing page and `lnl --help` as
  a new user. Fixed: a stale TROUBLESHOOTING row (commit-reveal is supported now), the new
  install errors, the new-pool size in `SlippageTooHigh`, README's limitation categories (NOT
  YET was missing), a line break in `lnl new --help`. Left as is: Typer 0.29 prints `<bool>`
  beside flags, which is upstream.
- CI had been red since `f751728` on one stale test (`events()` was still expected to be
  refused). Fixed in `7afbfc4`; all five workflows green on it.
- Memory re-measured (D9): 169.9 MB laptop, 169.5 Windows CI, 175.1 Linux, 180.4 macOS;
  doctor 38.9 MB. Doctor's floor follows the laptop peak to 169.9 MB (stricter).
- Claims sweep: every number on the landing page links to its proof (`test_site`), every
  relative link in the docs resolves (`test_docs`), and README's figures match D9 and the
  evidence files.
## Small fix: demo step 6's blank entries (4 Dec)

- `compat`, `crv3-lite` and `crv3-real` showed no result. They aren't scenarios: the
  readiness phase's compat check (A3) and commit-reveal probes (A4) write their reports into
  the same CI artifact, and step 6 only looked for a scenario's `Result:` line.
- `scripts/parity_summary.py` now builds step 6. It lists the scenarios first, then those
  checks with their own verdicts in plain words: "SDK calls used by real subnets: PARITY
  (13 of 13 checks match)", and the commit-reveal probes' reveals (in seconds at first; in
  blocks since the next fix). A report without a verdict says so; no line is blank. Tests
  cover the current artifact, failures and truncated reports.
- The landing page and README don't read this artifact, so they had no blank entries.
## Small fix: commit-reveal reveals reported in blocks; Lite prefetches drand pulses (4 Dec)

- Step 6 said "revealed after 1 s" (Lite) and "0 s" (Real). Those were the probe's own wall
  clock from the SDK call's return to its first look. On Real the SDK returns only after the
  commit is included, so the reveal was already in: "0 s" never meant no waiting.
- The probe now reports blocks: the commit block (its extrinsic id), the reveal block (the
  first block whose state has the weights: polled every block, and narrowed on Real with
  past-state reads), and the block the reveal period made it due at. That is the block ending the commit's epoch, for a period of 1
  epoch of 10 blocks (`due_block`; a commit in a boundary block belongs to the next epoch,
  tested on Lite). Step 6 prints, for example, "committed at block 116, revealed at block 120
  (4 blocks later): due then, at the end of the commit's epoch (reveal period 1 epoch of 10
  blocks)", and a Lite vs Real line.
- **The Lite/Real difference.** Same rule on both. The blocks waited differ only by where in
  its epoch each commit landed (every Lite transaction gets its own block, B5).
- **A real gap found and fixed.** Measuring in blocks showed Lite revealing 3 blocks *after*
  its due block on the laptop (commit 114, due 117, revealed 120). A drand fetch takes about
  1.0–1.2 s from there. The chain's drand pallet stores every pulse as it's published, but
  Lite fetched a round only once a commit needed it. Lite now also prefetches the latest
  round while any subnet has commit-reveal on (still no network use while it's off, B6). Two
  laptop runs after the fix: 116 → 120 and 113 → 117, both in the due block.- **A second gap, found by the first CI run of the new probe.** The probe first took the
  reveal block from `LastUpdate`. On Real that read 1284, the commit's own block, though the
  weights appeared between blocks 1290 and 1294. In the pinned runtime, set-weights writes
  `LastUpdate` only when commit-reveal is off (`weights.rs` step 18); with it on, `LastUpdate`
  is the commit's block. Lite wrote it on the reveal too, and Yuma's activity check reads it.
  Lite now follows the runtime (tested), and the probe no longer uses `LastUpdate`.
## Phase 8 (4 Dec)

### Part A: the staking dividend gap (B12): PARITY

- **Result:** `staking` reaches PARITY against the official localnet (real-mode run
  47297960615). Dividend split, emission and bonds are exact. So is the pool, to the rao:
  SubnetTAO 1,145,199,558,624 on both. It was 0.840 against 0.861.
- **Hypotheses**, each written down before it was tested
  ([staking_gap.md](evidence/staking_gap.md)):
  - H1, block timing: true. `lnl parity` now runs Real first and replays Lite at Real's
    block offsets (D21).
  - H2, the coinbase's TAO side: true, refined by the I96F32 moving price. Ported.
  - H3, the swap formula: the runtime's own truncations, ported to the rao.
  - H4, the epoch anchor: false, and a Lite bug (the netuid stagger). Fixed.
  - H5, the registration burn goes through the pool: true. Ported.
  - H6, a new subnet's burn starts at 1 TAO: true. Fixed.
  - H7, stake is held as pool shares: true, not ported. Parity bounds it at 100 rao (11
    measured).
- **Two more Lite fixes on the way:** replayed registrations wait past one tempo, so the
  stagger doesn't saturate; and `LastUpdate` stays at the commit block with commit-reveal on.
- **Still not exact:** the emission gate with several emitting subnets (floating point), and
  liquidity injection, which needs root stake Lite doesn't have.

### Part B: refused calls (B8)

- **Commitments:** implemented (`lite/commitments.py`).
  - Legacy `set_commitment` and channel `set_commitment_to`, with the pallet's checks and
    error names, field and space limits, timelocked reveals and the bonds-reset hook.
  - The reads, the metagraph's commitments, and two runtime APIs.
  - Tested on the chain state and through the SDK.
  - Commitment burns are not modelled (off by default).
- **`storage_exists` and `map_has_entries`:** answered from Lite's state.
- **`estimate_weight`:** returns the localnet's own reported weight for the 3 calls the
  capture recorded; any other call is refused by name.
- **Multisig, hashed accounts and out-of-process signing:** still refused. Each refusal now
  says why and what to do on Lite instead.
  - Lite's extrinsics aren't SCALE, so an external signer has nothing to verify.
  - Multisig needs benchmarked weights.
  - Hashed accounts need finalized authority snapshots.

### Part C: real subnets, wider

Desearch's miner and Numinous's validator now run on Lite, unedited, in CI, with no refused
calls ([real_subnet_compat.md](evidence/real_subnet_compat.md)).

### Part D: packaging

- **D1:** `bittensor-core==0.1.14` is pinned in the `sdk` extra (D22). The weekly drift job
  reports newer versions; today PyPI has 0.1.15, with no Windows wheel.
- **D2, D3:** see Part F. PUBLISHING.md is updated. Nothing is published.

### Part E: ~/.bittensor

Checked by hand: `lnl up`, then owner, miner and validator as separate processes, with
`LNL_MODE=lite` and no `LNL_HOME`, then `lnl down`. `~/.bittensor` stayed absent.
Fresh-user CI now fails if it exists before or after any documented command, on three OSes.
### Part F: final audit

- **F1, claims sweep.** README's parity claim now covers staking and links its run. The
  Windows scenario claim is 6 of 6 (today's run). WALKTHROUGH's memory range was updated.
  The landing page's numbers each link to their proof (`test_site`).
- **F1, memory.** Laptop 170.4 / 168.8 MB; Windows CI 169.2, macOS 180.9, Linux 184.1. Doctor
  peaks at 39.7 MB; its floor follows to 170.4 MB (D9).
- **F1, soak.** 60 minutes on Windows CI: FLAT (run 47309629289).
- **F1, demo.** `scripts/demo.ps1` (Lite) ran clean end to end. Step 6 shows every scenario
  at PARITY, staking included, and both commit-reveal probes on time.
- **F1, LIMITATIONS.** Final state: L1–L22 fixed; U1–U7 and U9 upstream; seven by design.
  Two NOT YET entries are narrowed to what's left:
  - B12: the multi-subnet gate, liquidity injection, and stake read-back within 100 rao;
  - B8: multisig, hashed accounts, out-of-process signing, uncaptured weights, and commitment
    burns.
- **F2, offline.** README, QUICKSTART and LIMITATIONS say Lite needs no network unless
  commit-reveal is on. Offline with commit-reveal on, `lnl status` and the state log say the
  drand beacon can't be reached, and count the commits waiting and those dropped at the end
  of their reveal epoch (the runtime's rule). Tested.
- **D2.** `uv build` and `twine check --strict` pass (sdist and wheel; their metadata pins
  bittensor 11.3.7 and bittensor-core 0.1.14). The no-checkout installs pass 9 of 9 (pip, uv,
  git+https × 3 OSes), all on core 0.1.14. Nothing is published.
## Phase 8B (4 Dec): closing the remaining gaps

### 1. Parity on a fresh chain for every scenario

Each scenario now gets its own runner and its own fresh official localnet (`real-mode.yml`,
a matrix job). Pool and stake are compared on every scenario; nothing is report-only. The
probes run on their own fresh chain; a final job merges every report for demo step 6.

### 2. Multi-subnet accuracy

- **The gate:** its fixed-point power is ported from substrate-fixed v0.6.0 (I32F32 `ln` and
  `exp`, its constants and rounding).
- **New scenario:** `scenarios/multi_subnet.yaml` has three subnets emitting at once, using
  the new `add_subnet` step.
- **H7 was wrong.** A sole member's share pool reads back exactly. The real cause, H8: each
  dividend is split into the take and the nominators' part, and each is truncated to rao.
  Ported.
- **Result** (run 47331475059): every scenario reaches PARITY with **0 expected
  differences**, `multi_subnet` included (all three pools exact). The 100-rao stake allowance
  is removed.
- **Liquidity injection:** the official localnet refuses root stake (`SubtokenEnabled[0]` is
  false, `SubtokenDisabled`), as Lite does (`tools/root_probe.py`). Root holds 0 TAO, so
  injection can't happen on either chain: not a difference.

### 3. Linux memory

Not a regression. Private memory is identical; the rise is file-backed pages of native
libraries after uv freshly downloaded them when the lock changed (D9, runs 47343403787 and
47343411419).

### 4. estimate_weight

`defaults/weights.json` holds the localnet's declared weights for the 17 calls the reference
subnet, `lnl new subnet` projects and the compat subnets submit (captured in real-mode run
47335025102; one commit message cites 47335128893, which is wrong). CI recaptures it on every
push and fails if the weights change. Other calls are refused by name.

### 5. PUBLISHING security

The TestPyPI check takes only `localnet-lite` from TestPyPI (`--no-deps`, the exact version),
then its dependencies from PyPI alone, on every OS. The publish workflow's own check uses PyPI
only. A test forbids `--extra-index-url` in both.

### 6. Final audit

- **Claims sweep.** README's parity claim now reads: every field, every scenario, 0 expected
  differences (run 47331475059). Windows runs 7 of 7 (run 47337527199). The chain process
  alone measures 30–46 MB.
- **Memory.** Laptop 170.1–171.4 MB over six runs (one unexplained 188.0 MB outlier recorded
  in D9); Windows CI 169.0, macOS 179.1, Linux 184.6 (explained); doctor 39.4 MB; floor 171.4 MB.
- **Demo.** `scripts/demo.ps1` (Lite) ran clean: step 6 shows all six scenarios at PARITY with
  0 expected differences, and both commit-reveal probes on time.
- **LIMITATIONS, final:**
  - **Fixed:** L1–L24.
  - **Upstream:** U1–U7 and U9.
  - **By design:** B2, B5, B6, B7, B10, B11 and B13.
  - **Not yet:** one entry, B8 (multisig, hashed accounts, out-of-process signing, commitment
    burns, `estimate_weight` beyond the 17 calls).
  - Liquidity injection is recorded as no difference.
- CI on `4511325`: all five workflows green.

## PyPI step 1 (4 Dec): TestPyPI dry run

- **Before uploading** (a version can't be re-uploaded): README is the PyPI description, so
  its relative links became absolute GitHub links (with a test). pyproject gained project
  URLs and classifiers, and CHANGELOG.md has the 0.1.0 entry. PUBLISHING.md's Windows venv
  line was `py -3.13`, which can't find uv's Python (the laptop has only that one), so both
  venv lines now use `uv venv --seed --python 3.13`.
- **Published:** 0.1.0 to TestPyPI from `b14c30a`, both jobs green (run 47417095039):
  <https://test.pypi.org/project/localnet-lite/0.1.0/>.
- **Installed as PUBLISHING.md says** (`localnet-lite` alone from TestPyPI with `--no-deps`,
  then its dependencies from PyPI only; the second step reused the installed package):
  - CI, with no checkout (`index-install.yml`, run 47417475487), on Linux (8 s), macOS (12 s)
    and Windows (27 s). Each ran `lnl --version`, `doctor`, `new subnet`, `scenario run` and
    `up`/`status`/`down`, and installed bittensor 11.3.7 with bittensor-core 0.1.14.
  - The Windows laptop, in a throwaway venv: `lnl --version`, `doctor`, `up`/`status`/`down`
    (chain RSS 44.8 MB); the venv was deleted afterwards.
- No code change was needed, so **0.1.0** is the version for PyPI.
- CI on `b14c30a`: all five workflows green. Fresh user's macOS docs job went green on
  attempt 4: attempts 1–3 got no macOS runner (GitHub capacity), so the job never started.
- The post-release doc switch (install from PyPI) is ready on the local branch
  `after-pypi-release`, not pushed.

## After the PyPI release, and 0.1.1 (4–5 Dec)

- **0.1.0 on PyPI** (published by the owner, run 47423288981, an attestation for each file):
  **Install from the index** with index `pypi` passed on all three OSes (run 47425723913).
- **Docs on PyPI:** the `after-pypi-release` branch went to main with a "published on PyPI
  with full provenance" claim in README's Proof table and the landing page evidence
  (`2d00ab2`, all five workflows green). The live landing page and README show
  `"localnet-lite[sdk]"` from PyPI as the main install.
- **0.1.1, a metadata and docs release** (`dffb5bd`, `a7d295e`, `60c74a5`):
  - Python 3.11 to 3.13 on Linux and macOS (D23). CI's suite, the SDK jobs (suite with the
    SDK, scaffold, all 7 scenarios), Fresh user's installs and Install from the index now run
    3.11 and 3.12 there. All passed first time (531 passed with the SDK on each). Windows
    stays 3.13: `lnl doctor` reports an older Python as an error and exits 1, and other
    `lnl` commands refuse to run.
  - Author Paul Adesola, with no email in the package metadata.
  - README (the PyPI page): the PyPI install leads, and a plain `pip install localnet-lite`
    is explained as the tool without the SDK, with the `[sdk]` command and the Windows
    `--find-links` line.
  - CI on `60c74a5`: all five workflows green.
- **TestPyPI dry run for 0.1.1:** published (run 47475895813), then installed from TestPyPI
  on 7 jobs (Linux and macOS × 3.11, 3.12, 3.13; Windows × 3.13), run 47475984918. Ubuntu
  3.11 failed on attempt 1: its TestPyPI index still listed only 0.1.0 for all ten tries (a
  stale index copy; the other six found 0.1.1). It passed on re-run, with no code change, so
  **0.1.1 is the version for PyPI**. The real PyPI publish is left to the owner.
- `lnl-real` is Shutdown; nothing is running.

## 0.1.1 on PyPI (5 Dec)

- `LICENSE` names Paul Adesola (`bd51688`); no file in the package or docs names anyone else
  as author or copyright holder. All five workflows green on `bd51688`; Real mode's probes job
  needed one re-run: the commit-reveal probe's weight commit was rejected 5 times by the
  official localnet's pool (U5).
- The owner published 0.1.1 to PyPI (publish run 47480555265, from `bd51688`; an attestation
  for the wheel and the sdist). **Install from the index** with index `pypi` and 0.1.1 passed
  on all 7 Python/OS jobs (run 47480860855). The two 3.12 jobs needed one re-run: their copy
  of PyPI's index listed only 0.1.0 for all ten tries over 5 minutes, while the other five
  jobs, started at the same moment, found 0.1.1. No code change.

## Phase 8C, Part 0 (5 Dec): housekeeping

- **Install from the index** waits out a stale index copy itself: up to 50 tries, 30 s apart
  (about 25 minutes), with pip's cache off, for PyPI and TestPyPI alike; the job summary says
  on which try the version was found.
- The commit-reveal probe allows 10 SetWeights attempts against the pool flake (U5), up
  from 5, and its report's `set_weights` line logs the retries used; the CI parity summary
  shows them as `[pool retries: N]`.
## Phase 8C, Part A (5 Dec): `lnl why`

- `lnl why <uid> [--netuid N] [--block B] [--detail] [--json] [--real]` explains one neuron's
  incentive, dividends and emission in one epoch (`why.py`, docs/WHY.md). It covers:
  - who weighted it, with how much active stake, and each one's share of the ranks;
  - what consensus cut;
  - what was dropped and why (no permit, outdated, commit-reveal);
  - the bonds that paid its dividends;
  - its share of the epoch's emission;
  - for a zero, the first cause in the epoch's order.
- **Sources:** Lite keeps each subnet's last 4 epochs' exact inputs and reruns them with a
  trace. `--real` reads the epoch off the chain (B-1, plus B's reveals) and replays it.
  CI's probes job checks on every push that the replay matches what the official localnet
  stored (`lnl why on Real, replayed` in the parity summary: incentive, dividends, consensus
  and emission, all equal).
- **Tests** (`tests/test_why.py`), hand-checked:
  - zero incentive;
  - a weight clipped by consensus;
  - a validator that lost its permit, whose weights are then dropped;
  - commit-reveal masking;
  - several subnets at once;
  - the CLI.

## Phase 8C, Part B (5 Dec): `lnl warp`

- **What it does:** `lnl warp N` produces N blocks through the full block step (`warp.py`,
  docs/WARP.md). It works in chunks of about 0.1 s each, so connected clients keep being
  answered, and prints a summary: epochs, alpha emitted, immunity ends, deregistrations and
  dropped commits. `--real` is refused, with the reason.
- **Speed:** 5,000 blocks take 0.2 s in-process on Lite's default subnet, and 2.1 s through
  the CLI on a forked 256-neuron subnet.
- **Tests** (`tests/test_warp.py`):
  - immunity ends after 5,000 blocks, and then a registration deregisters the lowest-emission
    neuron;
  - bonds converge over 200 epochs;
  - a warp equals the same blocks made one by one, field for field;
  - another client is answered within 1 s throughout a warp sized to the machine, and its
    transactions land inside it.
- **CI fix:** fast Linux and macOS runners first finished the 20,000-block warp before three
  probes; the test now sizes the warp to the machine (`76eb218`; corrected 9 Dec, this
  line first said `63fb0d7`, the docs commit pushed with it).

## Phase 8C, Part C (5 Dec): `lnl fork` and mainnet accuracy

- **Runtime:** mainnet runs spec 498, Lite's port is from 497. 498 changes only the version
  (D24), so one port serves both.
- **C1 (capture):** `capture.py` reads one subnet's epoch read-only: its inputs at B-1 (with
  weights and commits at B when commit-reveal is on) and its outputs at B.
- **C2 and C3 (fork):** `lnl fork --netuid N`, `lnl fork load FILE` and `lnl fork save FILE`
  (`lite/fork.py`, docs/FORK.md).
  - The chain starts at mainnet's block. Every neuron is a stand-in that can't sign, and
    axons are cleared.
  - `lnl why` answers at once from the captured epoch.
  - A registration replaces the lowest-emission stand-in whose immunity has ended.
  - Every approximation is printed (LIMITATIONS B14).
- **C4 (mainnet accuracy):** run 47485678579 captured 133 of 133 mainnet subnets (all but
  root) in 35 minutes, on the public endpoints, read-only.
  - The replay matches 364,432 of 364,432 stored values: per mechanism, incentive, consensus,
    bonds and each miner's paid units; per subnet, consensus, dividends, trust, active,
    permits, stake weight and emission.
  - It covers every variant mainnet runs: classic Yuma 86, Yuma3 34, Null 8, Yuma3 with
    liquid alpha 5. 96 subnets have commit-reveal on, and 10 run two mechanisms.
  - The tolerance is none. The one recovered input is the budget, recovered from the chain's
    own outputs.
  - Getting there took three fixes: TaoWeight is a share of u64::MAX; liquid alpha's
    forward-only walk over unsorted rows (two subnets differed before it); and the
    two-mechanism fold, whose budget sits at ΣE / Σw².
  - The fixtures are 3.1 MB and replay on every push on every OS
    (`tests/test_mainnet_yuma.py`). The evidence is docs/evidence/mainnet_yuma.md.
- **C5 (CI):** `tools/fork_check.py` runs on every push on Linux, macOS and Windows:
  1. fork a stored fixture offline;
  2. register the reference miner and validator, and stake the validator;
  3. warp one tempo, so the validator gets its permit;
  4. run them until the validator sets weights;
  5. warp again and ask `lnl why` about both.

  The result is mainnet's own: consensus clips a newcomer validator's weight, and why says
  so. Locally it took 20 s, with nothing left running.

## Phase 8C, Part D (5 Dec): demo, docs, landing page

- **Demo:** `scripts/demo.ps1` adds `lnl warp` and `lnl why` to the Lite flow. `-Fork` loads
  the stored subnet 64 capture offline, asks why about its top miner (mainnet's own epoch),
  warps a tempo, asks why about a mainnet validator (Lite's epoch), and shows the accuracy
  result. Both flows ran clean on the laptop.
- **Docs:** WHY.md, WARP.md and FORK.md, each with real output and its limits.
- **README and landing page:** the "fork a real subnet, warp ahead, ask why" story and the
  133-of-133 result, with evidence rows linked.
- **TROUBLESHOOTING:** every new message, checked by test.
- **LIMITATIONS:** L25 (fixed); B14 to B16 (by design: fork approximations, warp and drand
  time, why's 4 epochs).

## Phase 8C, Part E (5 Dec): 0.2.0 on TestPyPI

- 0.2.0 (`2c5a0d6`, CHANGELOG entry) was published to TestPyPI (run 47511884410): author Paul
  Adesola with no email, Requires-Python `>=3.11, <3.14`.
- Install from the index (run 47511967708) passed all 7 jobs (Linux and macOS × 3.11, 3.12,
  3.13; Windows × 3.13). Each installed bittensor 11.3.7 and bittensor-core 0.1.14.
- Two Ubuntu jobs found 0.2.0 on their second try: the stale-index wait from Part 0 worked
  without a re-run.
- The real PyPI is left to the owner.

## Phase 8C, Part F (5 Dec): final audit

- **Claims sweep:**
  - README, the landing page and the docs now carry the fork, warp and why story and the 133
    of 133 result.
  - LITE_CHAIN_SPEC §7 ("APPROXIMATE: not Yuma") and D12's "not ported" list are marked as
    superseded, and `state.py`'s docstring is corrected.
  - No file names Juwonlo as author or copyright holder.
- **Memory:**
  - Laptop: 170.9, 171.1 and 171.3 MB (chain + miner + validator), unchanged from Phase 8B
    and well inside the 10% budget.
  - A forked 256-neuron subnet's chain process uses 29.8 MB after loading, and peaks at
    30.1 MB after a 5,000-block warp.
- **Soak:** 60 minutes (run 47502622646), FLAT. Weights were set 142 times and nothing was
  left running.
- **Demo:** `demo.ps1` ran twice in a row in both flows (Lite, Fork, Lite, Fork). All four
  exited 0, printed "Done. Nothing left running." and left no process (65, 97, 64 and 79 s).
- **LIMITATIONS, final:**
  - **Fixed:** L1 to L25.
  - **Upstream:** U1 to U7, and U9.
  - **By design:** B2, B5, B6, B7, B10, B11, B13, B14, B15 and B16.
  - **Not yet:** B8.
- **CI:** all five workflows green on every commit pushed in this phase (CI, Real mode and
  parity, Fresh user, Landing page, Soak). The first push of `lnl fork` (`6d98cf0`) went red
  on two tests. One was too fast for Linux and macOS runners; in the other, the console width
  split a message across lines. Both were fixed in `76eb218` (corrected 9 Dec: this line
  first said `63fb0d7`, the docs commit pushed together with the fix).

## Before publishing 0.2.0 (8 Dec): two checks

- **The 133-of-133 claim is now stated so it can't be read as circular.** The epoch's
  emission budget isn't stored on chain; it's recovered from the chain's own outputs.
  README, the landing page, the CHANGELOG, LIMITATIONS L25 and evidence/mainnet_yuma.md
  ("Is it circular?") now split the 364,432 equal values by their dependence on it:
  - **independent of the budget: 285,908** (incentive, consensus, bonds, dividends, trust,
    permits, activity, stake weight);
  - **total taken from the chain's event: 35,596** (each miner's paid units, whose split is
    what's checked);
  - **uses the recovered budget: 42,928** (emission, and on the 10 two-mechanism subnets the
    folded subnet-level values): a consistency check.

  `tools/mainnet_replay.py` classifies each field (`dependence`) and prints the counts.
  `test_the_independent_values_do_not_depend_on_the_budget` runs epochs from every variant
  with a budget of 1 rao and of a million alpha; the independent values are identical.
- **`demo.ps1 -Fork` keeps the stand-ins active.** Subnet 64's activity cutoff is 5,000
  blocks, and its earliest-updated active stand-in validator crosses it 4,758 blocks after
  the captured epoch. The demo's 361-block warp was inside that. But at 0.25 s blocks the
  clock would add the rest in about 18 minutes of recording, so the fork now runs at 1 s
  blocks, giving over an hour. `scripts/fork_margin.py` reads the margin off the running
  chain, shortens the warp if needed, and prints one line on why a longer warp would turn
  the stand-ins inactive. Tests in `tests/test_fork_margin.py` check that every active
  stand-in validator is still active after the demo's warp.

## 0.2.0 on PyPI (9 Dec)

- The owner published 0.2.0 to PyPI (publish run 48226111203, built from `1570d24`), with a
  provenance attestation for the wheel and the sdist from `publish-pypi.yml`; author Paul
  Adesola, no email, Requires-Python `>=3.11, <3.14`.
- **Install from the index** with index `pypi` and 0.2.0 (run 48226444663): all 7 Python/OS
  jobs passed first time, every one finding 0.2.0 on its first try, with no re-runs.

## Phase 8D, Part 0 (9 Dec): CI reliability and housekeeping

- **The pool flake (U5), diagnosed and fixed** ([pool_flake.md](evidence/pool_flake.md)).
  - Four hypotheses were written down before testing. A diagnostic made 300 weight commits
    on fresh official localnets (run 48231001243): 132 failed (44%).
  - Nonce races, era expiry and start-up were ruled out. H3 was confirmed: a drand pulse
    stored before inclusion leaves the SDK's reveal round behind the chain's.
  - The fix is ours, not the SDK's: `drand_timing.commit_moment` (D25). Five more runs took
    failures to 0 of 300 (run 48402552306), and Real mode's runner and probe both use it.
  - **Recovery:** a commit rejected before inclusion is retried up to 3 times. `lnl parity`
    reports it as Real needing N attempts (a recovered flake). Real failures still fail.
- **macOS policy** ([CI.md](CI.md)):
  - Every push runs an essential macOS set in a **macOS** workflow of its own; the full
    matrix runs nightly and inside the publish workflow.
  - A job GitHub never ran is re-run once, and only if no job really failed.
  - CI's and Fresh user's push runs have no macOS jobs, and the badges count push runs, so
    a missing macOS runner can't redden a badge. This was needed because GitHub fails a run
    when a job gets no runner, even with continue-on-error (run 48390702690).
  - On 1f81c08 the macOS workflow needed its one re-run, and everything ended green.
- **Housekeeping:**
  - PROGRESS's fix commit corrected to 76eb218 (0.6);
  - `lnl --help` shows no `<bool>` (tested, 0.7);
  - the 0.2.0 publish entry (0.8);
  - a sample fork ships in the package, and the install jobs run `lnl fork load --sample`,
    `lnl warp` and `lnl why` from the installed wheel on every OS (0.9). The check first
    skipped silently on Linux and macOS, from escape codes and SIGPIPE; it now fails
    instead of skipping.

## Phase 8D, Part A (9 Dec): every mechanism in fork and why

- **Fork copies every mechanism:** each mechanism's weights, bonds, last update, incentive
  and consensus, plus `MechanismCountCurrent` and `MechanismEmissionSplit`. The note "only
  mechanism 0" is gone from fork's approximations.
- **Lite's epoch runs each mechanism on its share of the budget** and folds them as the
  runtime does (`lite/mechanisms.py`: `split_emissions`, the U64F64 weighted sum, floored
  at every step). The mainnet replay uses the same code, so the fold is written once.
- **`lnl why` explains each mechanism** (`--mechanism M`) and shows a combined view when a
  subnet has several: the share of each mechanism, what was paid this epoch, and the value
  the chain stores (which weights each mechanism's emission by its share a second time).
- **Weights on mechanism 1 and up** work on a Lite subnet with `MechanismCountCurrent` set.
  Commit-reveal on mechanism 1 and up is refused with a clear message (LIMITATIONS B8).
- **Tests** (`tests/test_mechanisms.py`):
  - on every two-mechanism mainnet fixture, the fork replays exactly, and for each uid the
    combined view's dividends and emission equal what mainnet stored;
  - the sn68 combined view (71.4% and 28.6%);
  - warp runs both mechanisms and the fold matches the neurons;
  - weights on mechanism 1 of a new Lite subnet;
  - the refusals.
- WHY.md, FORK.md, LIMITATIONS (B8, B14, B16) and TROUBLESHOOTING updated.

## Phase 8D, Part B (9 Dec): in-process mode and pytest fixtures

- **`localnet_lite.connect(in_process=True)`** and **`LiteChain`** (`lite/inprocess.py`):
  a Lite chain inside the caller's process. It runs `lnl up`'s own `Server` on a thread with
  its own event loop, and every value goes through the wire codec, so only the transport
  differs (D26).
- **Blocks on demand** (`block_time` 0; the default in-process, and `lnl-state --block-time
  0`): each transaction makes its block, and each wait makes the blocks it waits for, so
  runs are fast and repeatable. Commit-reveal still waits for the real drand beacon.
- **pytest plugin** (entry point `pytest11`, `pytest_plugin.py`): `lite_chain` (scope from
  the ini option `lite_chain_scope`; `@pytest.mark.lite_chain(block_time=, fork=,
  commit_reveal=)`), `lite_client` (a `bt.Subtensor`, blocking or awaited) and
  `dev_wallet`. Helpers `lite_chain.warp(n)`, `lite_chain.why(uid)`, `advance`, `head`.
  The plugin imports no bittensor until a fixture is used (tested).
- **Same results as server mode:** every shipped scenario is run both ways and compared
  field by field, on Linux, Windows and macOS (`tests/test_inprocess.py`, in the sdk jobs).
- **Speed and memory** (`tools/inprocess_bench.py`, laptop): all 6 scenarios take 17.2 s
  on the server and 7.0 s in-process (2.5x; 3 to 5x without commit-reveal, which waits for
  drand). The peak is about 112 MB in 2 processes against about 65 MB in 1 process. CI
  prints the same table on each OS.
- **`lnl new subnet`** writes `tests/test_on_chain.py`: the owner, the miner and the
  validator on a `lite_chain`, and the miner earning after two epochs. CI runs it.
- docs/PYTEST.md (its first example runs as a test), and a QUICKSTART section.

## Phase 8D, Part C (9 Dec): the GitHub Action

- **`action.yml`** (composite; `uses: Paulo-byt/localnet-lite@vX.Y.Z`):
  - installs `localnet-lite[sdk]` from PyPI into its own venv; on Windows, bittensor-core
    comes from this repository's wheel releases;
  - starts Lite (or a fork), runs the `test-command` with `LNL_MODE=lite`, and stops Lite;
  - reports every scenario, uploads the JSON report, and fails on a failed test or scenario.
  - Inputs: python-version, version, test-command, scenarios, fork, working-directory,
    compare, report-name, package. Every action it uses is pinned by SHA (tested).
- **`lnl scenario report`** (`report.py`) is the report: each scenario on a fresh in-process
  chain with blocks on demand. It gives a table per scenario with each neuron's incentive,
  dividends and emission, and `lnl why` for every neuron with zero incentive, from the same
  epoch. With `--base` it adds the incentive changes. Tests: `tests/test_report.py`.
- **On pull requests**, the action downloads the base branch's report from the latest
  successful push run of the same workflow, and the job summary shows the diff.
- **`.github/workflows/action-test.yml`** uses the action as a project would, on Linux,
  Windows and macOS: a subnet from `lnl new subnet` with its pytest tests, and every scenario.
- **A real pull request** (#1, closed after): it reweights many_miners, and the Action's
  [job summary](https://github.com/Paulo-byt/localnet-lite/actions/runs/48408039989) shows the incentive diff against main on all 3 OSes (m1 0.4 -> 0.5,
  m3 0.2 -> 0.15, m4 0.1 -> 0.05). The base report was found in main's run 48402533212.
- **Version tag:** `publish-pypi.yml` tags `vX.Y.Z` only after X.Y.Z is on the real PyPI,
  so the tag never names a version PyPI doesn't have.
- docs/ACTION.md.

## Phase 8D, Part D (9 Dec): mainnet insights

- `scripts/mainnet_insights.py` runs `lnl why`'s engine on every neuron of every subnet and
  mechanism in the 133 stored epochs: 143 epochs and 34,159 miners. A miner is a uid
  without a validator permit. Each epoch's replayed incentive is checked equal to mainnet's
  before it is used. Only values independent of the budget are used.
- **Headline:** when a mainnet miner earned no incentive, the usual reason (80.3% of
  cases) was that no validator weighted it at all. Reframed on 10 Dec, numbers unchanged:
  neutral wording, with the context the data can't separate (winner-takes-all designs,
  owner-hotkey burns, idle and new uids) stated next to the numbers.
- **Findings** (blocks 9,651,329 to 9,653,969, captured 5 Dec 2026):
  - one uid took at least half of the incentive in 94 of 143 epochs;
  - the owner's own hotkey took at least half in 43;
  - 64.2% of the miners that earned had a weight clipped by consensus;
  - the epoch's rules (Null consensus, dropped weights, u16 rounding) account for the other
    zeros.
- Outputs: `docs/evidence/mainnet_insights.md` (aggregate only, with what the data can't
  show), `.json` (per subnet) and `.svg`. CI regenerates them offline on every push and
  fails if the committed files differ (`--check`). `lnl why`'s explain takes a precomputed
  epoch run, so 34,159 explanations take about 2 minutes.

## Phase 8D, Part E (9 Dec): README and landing page

- README: **Fits your workflow** (pip, the pytest fixtures, the Action, each with a short
  snippet and a link), **How incentive is distributed on mainnet** (the headline and the chart), three new
  Proof rows (insights, in-process equals server, the Action) and `lnl scenario report` in
  the command table. Fork, warp and why stay first.
- Landing page: the same two sections. The chart is inlined from the SVG, so nothing is
  fetched from elsewhere. Two new evidence rows, each linked.

## Phase 8D, Part F (9 to 10 Dec): 0.3.0 on TestPyPI

- 0.3.0 (`5603b7b`, CHANGELOG entry) was published to TestPyPI from `5452c31` (publish run
  48416111277). The run first passes the full CI and Fresh user matrices, macOS 3.11 to
  3.13 included. Two macOS jobs got no runner on the first attempt and were re-run once;
  then everything passed and the wheel and sdist were uploaded. The `tag` job was skipped,
  as it should be: it runs only for the real PyPI.
- **Install from the index** (TestPyPI, 0.3.0, run 48425904183): 7 of 7 jobs passed. Each
  one also ran `lnl fork load --sample`, `lnl why`, `lnl warp` and `lnl why` from the
  installed package, OK on every job. macOS 3.12 got no runner first time and passed on its
  one re-run.
- Stopped before the real PyPI, as asked.

## Phase 8D, Part G (10 Dec): final audit

- **Everything green on `5452c31`:** CI, Real mode and parity, Fresh user, macOS (after
  its one no-runner re-run), Action, Landing page and Soak.
- **Memory:** 7 laptop runs at 170.1 to 170.8 MB (chain, miner and validator), and no
  process was left behind. The 188 MB outlier didn't recur, and it stays unexplained (D9).
- **60-minute soak** (Windows, run 48416118311): passed. The total working set was
  170.2 MB at minute 1 and 65.5 MB at minute 59, and no process grew. 140 weight-setting
  rounds were made.
- **demo.ps1** on the laptop, Lite then `-Fork`, twice in a row: all 4 runs exited 0.
- **Claims sweep:**
  - CI.md: the claim that a no-runner run stays green was wrong, and the policy changed;
  - D25: the cost was understated;
  - insights finding 5: the drop reasons are now counted, not guessed;
  - README: the memory row is re-measured.
- LIMITATIONS: B17 (in-process, blocks on demand) and L26 (the pool flake, fixed).
- Nothing left running on the laptop; the `lnl-real` codespace is Shutdown (not used in
  this phase).

## 0.3.0 on PyPI (10 Dec)

- The owner published 0.3.0 to PyPI (publish run 48490405109, from `c87afce`). The run's
  `tag` job then created `v0.3.0` at that commit, as designed.
- **Install from the index** with index `pypi` and 0.3.0 (run 48492273946): all 7
  Python/OS jobs passed first time. Each one also ran `lnl fork load --sample`, `lnl why`,
  `lnl warp` and `lnl why` from the installed package: 7 OK, none skipped.
- **The released Action by its tag:** `action-release.yml` uses
  `Paulo-byt/localnet-lite@v0.3.0` exactly as docs/ACTION.md shows (run 48492613968). It
  installed 0.3.0 from PyPI, ran a scaffolded subnet's tests and every scenario, and passed on
  Linux, Windows and macOS.

## After 0.3.0 (10 Dec): a shorter landing page, `lnl --help` in two groups

- **The landing page is a short pitch,** about 550 words:
  - the hero;
  - fork, warp and why in three commands;
  - mainnet insights, with the chart as an image file, so its breakdown is no longer in the
    page source twice;
  - "Fits your workflow": pip, pytest and the Action;
  - a proof strip of 6 linked numbers;
  - install, with Windows and macOS/Linux side by side;
  - the footer, with the disclosure.
- **The rest is one click away:**
  - the full evidence table, every row kept, and the first-session replay are on `proof.html`;
  - the Windows wheel's checksum and attestation check are in the QUICKSTART.
- Checked at phone and desktop widths; the site tests check the page's length, section order
  and links.
- **`lnl --help`** lists "Start here" (doctor, up, down, status, top), then "Go further" (fork,
  warp, why, parity, scenario, new), then a line on Real mode (`lnl up --real`). No command
  was removed or renamed (tested). The README's command table and the QUICKSTART use the same
  two groups.

## 0.3.1 on PyPI (10 Dec)

- The owner published 0.3.1 to PyPI (publish run 48498944129, from `aecbfa7`), and the
  run's `tag` job created `v0.3.1` at that commit.
- **Install from the index** with index `pypi` and 0.3.1 (run 48502330680): all 7
  Python/OS jobs passed first time. Each one also ran `lnl fork load --sample`, `lnl why`,
  `lnl warp` and `lnl why` from the installed package: 7 OK, none skipped.
- The Action snippets in the docs stay on `@v0.3.0`: that tag still works, and 0.3.1
  changes only `lnl --help` and docs.

## 0.3.2 (10 Dec): `lnl why` fits the terminal

- `lnl why` (default, `--detail`, `--mechanism`, and the combined view of several
  mechanisms) is laid out to the terminal's width, down to 80 columns. Long lines wrap at
  spaces only, never inside a word or inside a glued phrase such as "-> 5.5% of all ranks",
  and each continuation is indented under its own line. One column is kept free for Windows
  consoles. Wide terminals keep lines whole. `--json` is unchanged.
- A miner row now reads `-> 5.5% of all ranks; consensus trimmed it by 4.6e-06`: the share
  first, then the trim note, so the row breaks there instead of after the arrow.
- `lnl fork load` and `lnl status` print through the same layout (`textfit.fit`): bullets
  get a hanging indent, and commands like `lnl down` never split. `lnl warp`, `lnl top` and
  `lnl doctor` were checked at 80 columns and already fit.
- Tests: every view at 80, 100 and 140 columns, with the same words in the same order as the
  unwrapped text (`tests/test_why_width.py`).

## 0.3.3 (10 Dec): `lnl why` says each reason as one sentence

Wording only; the meaning is the same and `--json` is unchanged (its `zero` reasons keep
their words; only the text view introduces them differently). Every sentence that changed:

| Before | After |
|---|---|
| `Dividends are 0: <reason>.` (e.g. "Dividends are 0: it is inactive: it last set weights at block 8085461, ...") | `Dividends are 0 because <reason>.` ("Dividends are 0 because it is inactive: it last set weights at block 8085461, ...") |
| `Incentive is 0: <reason>.` (e.g. "Incentive is 0: consensus for it is 0: validators holding more than 50% ...") | `Incentive is 0 because <reason>.` ("Incentive is 0 because consensus for it is 0: validators holding more than 50% ...") |
| "Incentive is 0: Null consensus: only the highest-stake neuron (uid N) sets incentive, and it gave this neuron no weight." | "Incentive is 0 because under Null consensus only the highest-stake neuron (uid N) sets incentive, and it gave this neuron no weight." |
| "Dropped: weights from validators without a permit: uid N" (and "set before it last registered", "committed before it last registered") | "Dropped weights from validators without a permit: uid N" ("Dropped weights set before it last registered: uid N", ...) |
| "Dropped: weights self-weights: uid N" | "Dropped self-weights: uid N" |
| "(inactive: no effect)", "(no stake counted: no effect)" | "(no effect: it is inactive)", "(no effect: none of its stake counts)" |
| "It now holds a validator permit (its stake is among the top), from the next epoch." | "It holds a validator permit from the next epoch (its stake is among the top)." |
| "Null consensus: uid N, the highest stake, alone sets incentive; dividends follow stake." | "Null consensus: uid N, which has the highest stake, alone sets incentive; dividends follow stake." |
| "Mechanism M, X% of the subnet's emission; the subnet folds its mechanisms." | "Mechanism M, X% of the subnet's emission; the subnet combines its mechanisms." |

- Checked on a real example of every reason branch in the 133 mainnet epochs (inactive, no
  permit, no bonds, bonds on zero-incentive miners, Null consensus, weights dropped, clipped to
  0, no weight at all, rounding to 0). The two branches mainnet doesn't reach ("only validators
  with no active stake weighted it", "none of its stake counts") are covered by a test that
  renders every reason, at 80, 100 and 140 columns, with at most one colon per sentence.
- WHY.md's example is regenerated from real output at 100 columns. FORK.md's example had
  also kept 0.3.2's old row format; both lines are updated.

## 0.3.3: CI, the replay, and why it isn't on TestPyPI yet (10 Dec)

- **Release commit `413818a`:** CI, Real mode and parity, Fresh user (push), Landing page,
  Soak and macOS passed on the first attempt. The macOS workflow
  ([run 48614680078](https://github.com/Paulo-byt/localnet-lite/actions/runs/48614680078)) ran this commit's macOS suite (3.13), SDK suite
  (3.13), documented commands and pip 3.13 install, all passed.
- **Action on `413818a`** ([run 48614680068](https://github.com/Paulo-byt/localnet-lite/actions/runs/48614680068)): its macOS job got no runner
  on attempts 1 to 3, then got one on attempt 4 (about an hour later) and passed. The run is
  green.
- **Landing page:** the hero replay was re-recorded at `413818a` on the laptop and
  committed as `272573f`; every workflow on `272573f` is green, and Pages deployed it
  ([run 48632712573](https://github.com/Paulo-byt/localnet-lite/actions/runs/48632712573)). The live page shows the new width and wording.
  proof.html shows no `lnl why` output.
- **macOS jobs that never got a runner (GitHub capacity), not passed:**
  - Publish to PyPI (TestPyPI), `full-ci / sdk-extra (macos-latest, 3.13)`
    ([run 48632634480](https://github.com/Paulo-byt/localnet-lite/actions/runs/48632634480)), on both attempts, an hour apart: no runner (GitHub
    capacity), covered by macOS workflow run 48614680078 on the same commit. Because the
    publish workflow builds only after every job passes, nothing was built or uploaded:
    **0.3.3 is not on TestPyPI**, and the install check was not run.
  - Nightly Fresh user, `install (macos-latest, uv, 3.13)`
    ([run 48621018766](https://github.com/Paulo-byt/localnet-lite/actions/runs/48621018766)), attempts 1 to 3: no runner (GitHub capacity). The
    macOS workflow doesn't run this job; the same job on the same commit passed in the
    publish run above (attempt 2).
  - Nightly CI #149, `test (macos-latest, 3.11)` ([run 48611889635](https://github.com/Paulo-byt/localnet-lite/actions/runs/48611889635)), on
    the previous commit `5266099`, attempts 1 to 3: no runner (GitHub capacity). The same
    job passed on `413818a` in the publish run above (attempt 2).
- GitHub's status page showed Actions as operational throughout. No workflow was changed to
  skip or bypass macOS.

## 0.3.3 on TestPyPI (11 Dec)

- A new TestPyPI publish from `4d387f7`, whose package is identical to `413818a` (since
  then only `docs/PROGRESS.md` and `site/transcript-fork.json` changed):
  [run 48671246428](https://github.com/Paulo-byt/localnet-lite/actions/runs/48671246428). On attempt 1, `full-fresh-user / install
  (macos-latest, uv, 3.13)` got no runner (GitHub capacity). About an hour later only the
  failed jobs were re-run (attempt 2): that job got a runner and passed, every job passed,
  and the wheel and sdist were uploaded. The `tag` job was skipped, as it is for TestPyPI.
- **Install from the index** (TestPyPI, 0.3.3, [run 48735555036](https://github.com/Paulo-byt/localnet-lite/actions/runs/48735555036)): 7 of 7
  passed on the first attempt. Each one also ran `lnl fork load --sample`, `lnl why`,
  `lnl warp` and `lnl why` from the installed package: 7 OK, none skipped.
- Stopped before the real PyPI.

## 0.3.3 on PyPI (11 to 15 Dec)

- The owner published 0.3.3 to PyPI from `d8eee38` ([run 48740427716](https://github.com/Paulo-byt/localnet-lite/actions/runs/48740427716)),
  whose package is identical to the release commit `413818a`. It took 3 attempts:
  - attempts 1 and 2 (11 Dec) failed in the `publish` job while signing the attestations.
    Sigstore's transparency log answered `500 Internal Server Error` for
    `https://rekor.sigstore.dev/api/v1/log/entries` (Rekor's incident that day), before
    anything was uploaded;
  - attempt 3 published the wheel and sdist, and its `tag` job created `v0.3.3` at
    `d8eee38`.
- **pypi.org** lists 0.3.3 as the latest version. Both files carry provenance (PyPI's
  Integrity API: one attestation bundle each), published from `Paulo-byt/localnet-lite`'s
  `publish-pypi.yml` through the `pypi` environment.
- **No GitHub release** is made for package versions: the publish workflow creates only the
  tag. The repository's one release is the Windows `bittensor-core` wheel.
- **Install from the index** (PyPI, 0.3.3, [run 49638113914](https://github.com/Paulo-byt/localnet-lite/actions/runs/49638113914)): 7 of 7 passed
  on the first attempt, macOS included. Each one also ran `lnl fork load --sample`, `lnl
  why`, `lnl warp` and `lnl why` from the installed package: 7 OK, none skipped.

## 0.3.4 (15 Dec): no console window on Windows

- **Found** while recording the demo video: on Windows, after a QUICKSTART install into a
  venv, `lnl up` opened an empty `python.exe` console window with its own taskbar button.
- **Reproduced** in a real Windows Terminal window with 0.3.3 from PyPI, counting the visible
  top-level windows (EnumWindows) before `lnl up`, after it, and after `lnl down`:

  | Install | 0.3.3 | 0.3.4 (the fix) |
  |---|---|---|
  | new venv, `python -m venv` + pip | 12 → **13** → 12 (a `ConsoleWindowClass` window titled `...\venv\Scripts\python.exe`) | 12 → 12 → 12 |
  | new venv, `uv venv` + `uv pip` | 12 → **13** → 12 (the same window) | 12 → 12 → 12 |
  | the global interpreter (uv's managed CPython 3.13, no venv) | 12 → 12 → 12 | 12 → 12 → 12 |

- **Cause:** the chain (`lnl up`, `lnl fork load`) and Real mode's `gh` forwarder were
  started with DETACHED_PROCESS, so with no console. In a venv, `sys.executable` is the venv's
  `python.exe` redirector, which starts the real interpreter as a child (traced: `lnl.exe` →
  venv `python.exe` → base `python.exe` → a new `conhost.exe`). A console program started
  by a process with no console gets a brand-new console, and that console is the window. The
  global interpreter has no redirector, which is why it showed no window even with 0.3.3.
- **Fix** (`winproc.py`): every process `lnl` starts uses CREATE_NO_WINDOW and its own
  process group (and the forwarder still breaks away from the parent's job where allowed).
  The process gets a console with no window, inherited by its children. Short helpers (`gh`
  calls, doctor's `python` check) get CREATE_NO_WINDOW too. Linux and macOS are unchanged.
  The examples, tools and `demo.ps1` already shared their caller's console (`-NoNewWindow`)
  and needed nothing.
- **Behaviour kept:** started from a Windows Terminal window that then closed, the chain was
  still running 23 s later; `lnl status` and `lnl top` saw it, its log was written, and
  `lnl down` stopped it with nothing left behind.
- **Tests:** `tests/test_winproc.py` checks the flags of every spawn and that no module
  uses DETACHED_PROCESS. `tools/windows_window_check.py` runs on CI's Windows job: a control
  with the old flags must open a window (or the check fails as inconclusive), then `lnl
  up`/`status`/`down`, the fork, warp and why flow, and the reference subnet's chain, miner
  and validator must open none. On the laptop the control opened one window and every step
  opened none.

## 0.3.4 on TestPyPI (16 to 17 Dec)

- **Release commit `769551d`:** CI ([run 49662431127](https://github.com/Paulo-byt/localnet-lite/actions/runs/49662431127)), Real mode and
  parity, Fresh user, Landing page, Soak and macOS
  ([run 49662431167](https://github.com/Paulo-byt/localnet-lite/actions/runs/49662431167)) passed on the first attempt. Action
  ([run 49662431213](https://github.com/Paulo-byt/localnet-lite/actions/runs/49662431213)): its macOS job got no runner on attempts 1 and 2
  and passed on attempt 3.
- **The window check on CI** (CI's Windows job,
  [job 152964380588](https://github.com/Paulo-byt/localnet-lite/actions/runs/49662431127/job/152964380588)): the control opened 1 window; `lnl
  up`/`status`/`down`, the fork, warp and why flow, and the reference subnet opened 0.
- **Nightly CI on `769551d`** ([run 49669080278](https://github.com/Paulo-byt/localnet-lite/actions/runs/49669080278)): `sdk-extra (macos-latest,
  3.11)` got no runner (GitHub capacity) on all 4 attempts, an hour or more apart; every
  other job passed. The macOS workflow runs only 3.13, so it didn't cover this job. The same
  job on the same commit passed in the publish run below
  ([job 153900560128](https://github.com/Paulo-byt/localnet-lite/actions/runs/49917513502/job/153900560128)).
- **Publish to PyPI** (TestPyPI, [run 49917513502](https://github.com/Paulo-byt/localnet-lite/actions/runs/49917513502)): on attempt 1, four
  macOS jobs got no runner (`sdk-extra` and `test` on 3.11, `install` pip and pip-git on
  3.13), so nothing was built. An hour later only the failed jobs were re-run (attempt 2):
  every job passed, and the wheel and sdist were uploaded. The `tag` job was skipped, as it
  is for TestPyPI.
- **Install from the index** (TestPyPI, 0.3.4, [run 49989698301](https://github.com/Paulo-byt/localnet-lite/actions/runs/49989698301)): 7 of 7
  passed on the first attempt, macOS included. Each one also ran `lnl fork load --sample`,
  `lnl why`, `lnl warp` and `lnl why` from the installed package: 7 OK, none skipped.
- **The laptop check, again, with the TestPyPI wheel** (its sha256 matches TestPyPI's),
  each in a new Windows Terminal window, visible top-level windows before `lnl up`, after it,
  and after `lnl down`: new venv with pip 9 → 9 → 9, new venv with uv 9 → 9 → 9, the global
  interpreter 9 → 9 → 9, with no server left. (Fewer windows were open on the desktop than
  on 15 Dec, hence 9 rather than 12.)
- Stopped before the real PyPI.

## 0.3.4 on PyPI (17 Dec)

- The owner published 0.3.4 to PyPI from `fe56330` ([run 49994181605](https://github.com/Paulo-byt/localnet-lite/actions/runs/49994181605)),
  whose package is identical to the release commit `769551d` (only `docs/PROGRESS.md`
  changed). Every job passed on the first attempt, macOS included, and the `tag` job created
  `v0.3.4` at `fe56330`.
- **pypi.org** lists 0.3.4 as the latest version. Both files carry provenance (PyPI's
  Integrity API: one attestation bundle each), published from `Paulo-byt/localnet-lite`'s
  `publish-pypi.yml` through the `pypi` environment. The wheel's sha256 (`5dce234a...`) is the
  same as the TestPyPI wheel used for the laptop window check above.
- **No GitHub release** is made for package versions: the publish workflow creates only the
  tag.
- **Install from the index** (PyPI, 0.3.4, [run 49997069336](https://github.com/Paulo-byt/localnet-lite/actions/runs/49997069336)): 7 of 7 passed
  on the first attempt, macOS included. Each one also ran `lnl fork load --sample`, `lnl
  why`, `lnl warp` and `lnl why` from the installed package: 7 OK, none skipped.

## 0.4.0, step 1: mainnet on spec 602, and the emission fold (25 Dec)

- **Capture** ([run 51749335865](https://github.com/Paulo-byt/localnet-lite/actions/runs/51749335865),
  read-only, 25 Dec 2026, 07:42 to 08:21 UTC, chain head 9,798,341, runtime spec 602):
  143 of 143 subnets captured. The run's own replay reported 142 of 143. Subnet 70 differed
  by 1 in 7 subnet-level u16 values, and on subnets 68, 89, 93 and 107 the subnet-level values
  went uncompared because no budget fit the fold.
- **Cause:** RaoFoundation/subtensor 5b97d152 (release v499). From spec 499, a two-mechanism
  subnet's per-uid emission is the mechanisms' sum, not weighted by budget share. The fold now
  follows the capture's runtime version, and Lite's own chain sums (D27).
- **Offline replay with the fix:**
  - 25 Dec (spec 602): 143 of 143, 387,071 of 387,071 values. 303,825 are independent of the
    budget, 37,957 take their total from the event, and 45,289 use the recovered budget. The
    run's 382,339 counted only the 4,732 values fewer that it could compare.
  - 5 Dec (spec 498): 133 of 133, 364,432 values, 285,908 independent, unchanged.
- **Fixtures:** the 25 Dec capture is kept in `tests/fixtures/mainnet-2026-12-25/`, beside the
  5 Dec one. CI replays both on every push.
- **The replay's verdict:** an epoch whose values couldn't all be compared is no longer
  counted as exact.
- **Docs:** evidence, D24 (update) and D27, README, site, FORK, WHY, LIMITATIONS L25 and
  LITE_CHAIN_SPEC now lead with the 25 Dec result and keep 5 Dec as dated history. The
  insights page stays on the 5 Dec capture and says so.

## 0.4.0, step 2: Upstream watch (25 Dec)

- `upstream-watch.yml` replaces the weekly SDK drift job and keeps its chain-call trace
  check (`a41e520`, `ee3cade`; every workflow green on `ee3cade`). The replay sample comes
  from the newest capture (25 Dec, 14 subnets, one per epoch branch).
- **First run by hand** ([run 51781859543](https://github.com/Paulo-byt/localnet-lite/actions/runs/51781859543))
  used bittensor 11.3.17, bittensor-core 0.1.24, image v602 and mainnet spec 602. It opened
  [issue #2](https://github.com/Paulo-byt/localnet-lite/issues/2).
  - mainnet sample: passed.
  - suite (Linux): 24 failed, 1,044 passed, the same 24 as the Phase A check.
  - core-wheel: failed. bittensor-core 0.1.24 doesn't compile on the Windows runner (risc0-sys
    1.5.1's `poolstl.hpp`, MSVC C2589), so the Windows suite had no wheel to install.
  - parity: the probes and remote link failed because the newest SDK refuses burned
    registration in the clear on v602.
  - trace: the calls changed, `+reserve_nonce_pair -account_next_index`,
    `+register_limit -burned_register`.
- **Found by that run:** all six parity scenario jobs passed, although both sides stopped
  at step 2. `parity.compare` counted only differences. Fixed: a side that stopped or failed
  its setup makes the report "NOT RUN IN FULL" and exit 1. The pinned parity jobs on
  `ee3cade` had no stopped side, and neither has any committed report.

## 0.4.0, B1, B3 and the fork/warp check (26 Dec)

- **B3, shielded registration over the link** ([run 51890580662](https://github.com/Paulo-byt/localnet-lite/actions/runs/51890580662);
  SDK 11.3.17, core 0.1.24, image v602): 4 of 4 at 0 ms, 0 of 4 at 50, 100, 150 and 250 ms
  each way (ShieldKeyExpired, ShieldInnerExpiredBeforeBroadcast), as D13 found on the old SDK.
  SDK 11.3.17's `submit_call` refuses unshielded registration of either call. Unshielded
  `register_limit` sent through the SDK's substrate layer
  ([run 51903634243](https://github.com/Paulo-byt/localnet-lite/actions/runs/51903634243)):
  4 of 4 at 150 ms and 4 of 4 at 250 ms, each on its first attempt. Approved: Real mode
  registers that way (D13 update lands with the pin move).
- **B1, bittensor-core 0.1.24 for Windows.** The full build fails on MSVC: risc0-sys's
  poolSTL min/max (C2589), then risc0-circuit-keccak's unescaped paths
  ([run 51892055260](https://github.com/Paulo-byt/localnet-lite/actions/runs/51892055260)).
  Without `pq-prover` it compiles but doesn't link (`sys_alloc_aligned`,
  [run 51903357848](https://github.com/Paulo-byt/localnet-lite/actions/runs/51903357848)).
  Approved option 3a, no prover plus one manifest line, built and passed the workflow's
  tests ([run 51924077543](https://github.com/Paulo-byt/localnet-lite/actions/runs/51924077543));
  the draft release waits for the local proof and the maintainer. Drafted, not filed:
  `docs/UPSTREAM_ISSUE_RISC0_SYS_MINMAX.md`, `UPSTREAM_ISSUE_RISC0_KECCAK_PATHS.md`,
  `UPSTREAM_ISSUE_CORE_NO_PROVER_LINK.md`.
- **Fork/warp check.** A forked Null subnet ran Yuma after `lnl warp`; fixed (L28). Mainnet
  has the pool liquidity tax (1,800 bps a year) and the maturity discount (lambda 1.0) on,
  read at block 9,806,657; Lite models neither, so `lnl fork` and `lnl warp` now say so
  (FORK.md, WARP.md, B14).
- **Flakes, re-run once each:** Fresh user's Windows install got HTTP 503 from
  raw.githubusercontent.com on `b8e5c70` and on `fa563b8`; both passed on re-run.

## 0.4.0, B2 to B4 and B7: SDK 11.3.17 and the v602 baseline (26 Dec)

Worked on the throwaway branch `b4-v602-capture`; it lands on main when everything passes.

- **B2, the pin** (D28): `bittensor==11.3.17`, `bittensor-core==0.1.24`. Lite answers
  `register_limit`, `reserve_nonce_pair`, the shield key's expiry and the new signing
  arguments; bond reset follows v602 on every mechanism. The 24 failing tests pass.
- **B3, Real-mode registration** (D13 amended, LIMITATIONS B20): `register_limit`,
  unshielded, through the SDK's private substrate layer, with tripwire tests.
- **B4, Real's baseline is the official localnet v602**
  ([capture run 51949666480](https://github.com/Paulo-byt/localnet-lite/actions/runs/51949666480),
  digest `d927a972…4d82ae`); Lite reports spec 602. Parity runs, in order:

  | Run | Commit | Result | Ported after it |
  |---|---|---|---|
  | [51950221317](https://github.com/Paulo-byt/localnet-lite/actions/runs/51950221317) | 8890910 | stake and pools 10 rao an epoch off; no-permit weights `BadRequest` on v602 | the per-block emission split (76adb42), v602's weight pre-check (a704407) |
  | [51969775382](https://github.com/Paulo-byt/localnet-lite/actions/runs/51969775382) | 0b83a03 | emissions match; the owner's stake 8 to 11 rao short; staking one block late after a refusal | the dividend take split (bc0f14a); a refused call produces no block (b6c36be) |
  | [51971800190](https://github.com/Paulo-byt/localnet-lite/actions/runs/51971800190) | b6c36be | PARITY in all but staking: the owner's stake 6 rao off, the validator's 4 | the validator budget across validators (29afec7) |
  | [51974022609](https://github.com/Paulo-byt/localnet-lite/actions/runs/51974022609) | 29afec7 | **PARITY everywhere**, 0 expected differences: basic 45, commit_reveal 45, many_miners 86, multi_subnet 54, no_permit_validator 58, staking 63, remote link 45 | |

  Not ported, listed in LIMITATIONS: the drand reveal-round check (B18) and the staking,
  serving and delegate-take guards (B19).
- **Memory, re-measured on 0.4.0** (laptop, two runs): 160.3 and 159.8 MB for chain, miner
  and validator (sum of each process's peak), lnl-state 28.8 and 28.6 MB
  ([ram_0.4.0.md](evidence/ram_0.4.0.md)). README says "about 160 MB".
- **Install commands:** README, QUICKSTART and the site keep core 0.1.14 (r5) until 0.4.0 is
  on PyPI; Fresh user and Install from the index use r10.
- **B7 docs:** D13, D22, D23, D24 updated; D28 (the pin) and D29 (the Windows wheel) added;
  CHANGELOG.

## 0.4.0 on main, and the memory figures everywhere (26 Dec)

- **b0d9ad7 on main** (the 17 commits of `b4-v602-capture`, fast-forwarded): CI
  ([run 51981652490](https://github.com/Paulo-byt/localnet-lite/actions/runs/51981652490)),
  Real mode and parity, and Landing page passed. Fresh user
  ([run 51981652554](https://github.com/Paulo-byt/localnet-lite/actions/runs/51981652554))
  failed two jobs: `install (windows-latest, uv, 3.13)` got HTTP 503 from
  raw.githubusercontent.com (the known flake), and `docs (windows-latest)` failed for real:
  the README's Windows install names r5 (core 0.1.14, for the 0.3.4 on PyPI), and this
  commit's wheel needs 0.1.24. The QUICKSTART clone steps had the same mismatch, which broke a
  Windows clone of main for users too. Fixed in the next commits: the clone steps use r10
  (with a test that they fetch the pinned core), and until the publish step, Fresh user runs
  the Windows package-install blocks as published (docs/CI.md).
- **Windows CI RAM on 0.4.0** (`sdk-windows`, run 51981652490): 167.7 MB (lnl-state 30.8,
  miner 66.1, validator 70.7), no process left behind. Doctor's floor follows to 168 MB (D17
  amended); README, site, QUICKSTART, TROUBLESHOOTING and WALKTHROUGH say about 160 MB, or
  doctor's "up to 168 MB" where they quote it.

## 0.4.0 release commit (26 Dec)

- `version = "0.4.0"`; CHANGELOG headed 0.4.0. The public install commands stay on r5 until
  the owner publishes 0.4.0 to PyPI.

## 0.4.0 on TestPyPI (26 to 27 Dec)

- **Release commit `91494c6`:** CI ([run 51987145842](https://github.com/Paulo-byt/localnet-lite/actions/runs/51987145842)), Real mode and parity
  ([run 51987145841](https://github.com/Paulo-byt/localnet-lite/actions/runs/51987145841)), Fresh user, Action, macOS, Soak and Landing page
  passed on the first attempt. Fresh user's Windows `docs` job ran the package install as
  published (PyPI's 0.3.4 with r5), as docs/CI.md says; Linux and macOS installed the
  commit's 0.4.0 wheel.
- **Nightly on `91494c6`:** CI ([run 52093226521](https://github.com/Paulo-byt/localnet-lite/actions/runs/52093226521)) passed on attempt 3
  (`test (macos-latest, 3.11)` got no runner on attempts 1 and 2). Fresh user
  ([run 52096269483](https://github.com/Paulo-byt/localnet-lite/actions/runs/52096269483)) passed on attempt 3: `install (ubuntu-latest, pip, 3.12)`
  got HTTP 503 from raw.githubusercontent.com on attempt 1, and macOS jobs got no runner on
  attempts 1 and 2. Upstream watch ([run 52101380049](https://github.com/Paulo-byt/localnet-lite/actions/runs/52101380049)) passed.
- **Earlier, on `b0d9ad7`:** Action's macOS job got no runner on attempts 1 and 2 (the
  commit was superseded by `91494c6`, whose Action passed, macOS included).
- **Publish to PyPI** (TestPyPI, [run 51989897765](https://github.com/Paulo-byt/localnet-lite/actions/runs/51989897765)): attempt 1,
  `sdk-mock-probe` got HTTP 503 fetching upstream's FakeSubstrate (its pinned sha256 still
  matches) and 8 macOS jobs got no runner, so nothing was built. Attempt 2 (only the failed
  jobs, 13:22 UTC 27 Dec): 2 macOS jobs got no runner. Attempt 3 (14:25 UTC): every job
  passed, and the wheel (sha256 `6b381acc…`) and sdist were uploaded. The `tag` job was
  skipped, as it is for TestPyPI.
- **Install from the index** (TestPyPI, 0.4.0, [run 52123398922](https://github.com/Paulo-byt/localnet-lite/actions/runs/52123398922)): 5 of 7 on
  attempt 1; the two macOS jobs (3.11, 3.12) got no runner and passed on attempt 2. All 7 got
  localnet-lite 0.4.0, bittensor 11.3.17 and bittensor-core 0.1.24, and each ran `lnl fork
  load --sample`, `lnl why`, `lnl warp` and `lnl why` from the installed package: 7 OK, none
  skipped.
- **The laptop, with the TestPyPI wheel** (its sha256 matches TestPyPI's): a new venv,
  binary-only with r10: `lnl --version` 0.4.0, `lnl doctor` ("Lite uses up to 168 MB"), the
  same fork, warp and why check (OK), `lnl up`, `status` (lnl-state 28.4 MB), `down`, and no
  process left from the venv.
- **The public docs switch** for the publish step is ready (PUBLISHING.md section 0), not
  pushed.
- Stopped before the real PyPI.
- **`34f6a8e`** (the README's disclosure fix and this record): every workflow passed; Action's
  macOS job got no runner on attempts 1 and 2 and passed on attempt 3
  ([run 52145033180](https://github.com/Paulo-byt/localnet-lite/actions/runs/52145033180)).

## 0.4.0 to PyPI: the docs switch

- README, QUICKSTART and the landing page move to the r10 Windows wheel, and Fresh user's
  interim rule is off (PUBLISHING.md section 0). README is the package's PyPI page, and the
  `pypi` environment publishes only from `main`, so this commit goes to `main` first and 0.4.0
  is published from it.

## 0.4.0 to PyPI: macOS 15 and the 1-rao parity fix (28 Dec)

- **The first PyPI publish** ([run 52169070444](https://github.com/Paulo-byt/localnet-lite/actions/runs/52169070444), on `04b5f95`)
  never got runners for all its macOS jobs (attempts 1 to 4). It was cancelled with nothing
  uploaded; PyPI still has 0.3.4. macOS jobs now request `macos-15` (`d13a423`, D30).
- **On `d13a423`:** CI, Fresh user, Soak and Landing page passed.
  - Action ([run 52270100705](https://github.com/Paulo-byt/localnet-lite/actions/runs/52270100705)):
    `action (macos-15)` got no runner on attempts 1 and 2 and passed on attempt 3.
  - Real mode and parity ([run 52270100685](https://github.com/Paulo-byt/localnet-lite/actions/runs/52270100685)) failed in
    `parity (multi_subnet)`: 52 matching, 2 differing. Pool `alpha_in` was 947385847948 on Lite
    and 947385847949 on Real; pool `tao_in` was 1055536138953 on Lite and 1055536138952 on Real.
- **The diagnosis** (D31). A throwaway branch ran `multi_subnet` six times and recorded each
  block's pool on both sides
  ([run 52278253078](https://github.com/Paulo-byt/localnet-lite/actions/runs/52278253078)).
  Reps 1, 3, 4 and 6 gave PARITY. Rep 2 gave the same two differences as 52270100685. Rep 5
  differed in `tao_in` only: 1053411378987 on Lite, 1053411378986 on Real. The traces put the
  cause on one block, where Lite gave the scenario subnet 802163044 rao of excess TAO and
  v602 gave 802163043. Lite renormalized the subnets' TAO shares a second time, and v602
  doesn't. Real's side was checked too: no root stake, empty balancer reservoirs and weights
  of 0.5 on every block.
- **The fix** removes the second renormalization. A test uses that block's exact values.
  Replaying the seven recorded runs on Lite with the fix gives 54 matching and 0 differing in
  each. With the old code, 52270100685's replay gives its two differences exactly.
- **Parity on the fix:** `multi_subnet` six times
  ([run 52283230173](https://github.com/Paulo-byt/localnet-lite/actions/runs/52283230173)):
  6 of 6 PARITY, 54 matching and 0 differing each.
- **TestPyPI's 0.4.0** (26 Dec, wheel sha256 `6b381acc…`) was built before D31 and differs
  from the 0.4.0 that goes to PyPI. Install from the index against PyPI, after the publish,
  is the check of the fixed build.

## 0.4.0 on PyPI (28 to 30 Dec)

- **`96a9521` on main** (the D31 fix and the docs): CI, Fresh user, Action, Soak, Landing
  page and macOS passed. Real mode and parity
  ([run 52284548292](https://github.com/Paulo-byt/localnet-lite/actions/runs/52284548292))
  gave PARITY in every scenario with 0 differing: basic 45, commit_reveal 45, many_miners 86,
  multi_subnet 54, no_permit_validator 58, staking 63 and the remote link 45. macOS
  ([run 52284548410](https://github.com/Paulo-byt/localnet-lite/actions/runs/52284548410))
  passed on attempt 6: its macOS jobs had no runner on attempts 1 to 5.
- **Scheduled runs on `96a9521`:**
  - **Superseded and not re-run:**
    - CI on 28 Dec ([52284744615](https://github.com/Paulo-byt/localnet-lite/actions/runs/52284744615))
      is left cancelled, with only `sdk-extra (macos-15, 3.13)` outstanding.
    - Fresh user on 29 Dec ([52511565237](https://github.com/Paulo-byt/localnet-lite/actions/runs/52511565237))
      failed only on macOS jobs that got no runner (0 steps).
  - **Fully green, on the same commit:**
    - CI on 30 Dec ([52732940961](https://github.com/Paulo-byt/localnet-lite/actions/runs/52732940961)).
    - Fresh user on 30 Dec ([52737840094](https://github.com/Paulo-byt/localnet-lite/actions/runs/52737840094)).
    - Every macOS job ran and passed in both. CI on 29 Dec
      ([52505282509](https://github.com/Paulo-byt/localnet-lite/actions/runs/52505282509))
      and Fresh user on 28 Dec ([52293466510](https://github.com/Paulo-byt/localnet-lite/actions/runs/52293466510))
      passed too, after re-runs.
- **A lesson from the re-runs.** Every scheduled CI run on main shares one concurrency
  group (`ci--schedule-refs/heads/main`), and it cancels runs in progress. Re-running two of
  them within a minute therefore cancels the first, and a job cancelled while queued shows
  0 steps, just like a job that got no runner. The job's annotation tells them apart:
  "Canceling since a higher priority waiting request … exists" against "The job was not
  acquired by Runner". Re-run one run per concurrency group at a time.
- **Corrected reports for 52284744615.** Tries 1 to 3 (attempts 2 to 4) really got no
  runner. Tries 4 to 9 (attempts 5 to 10, 11:04 to 17:46 UTC on 29 Dec) were reported as no
  runner, but each was cancelled because 52505282509 was re-run right after it. Try 10
  (attempt 11, 18:49 UTC) got a runner: setup, `uv sync` and the bittensor import passed,
  then pytest was cancelled 36 s in for the same reason. It was not a test failure. The
  same clash cancelled 52505282509's attempt 1. No job on `96a9521` ran and failed.
- **Publish to PyPI** ([run 52507304520](https://github.com/Paulo-byt/localnet-lite/actions/runs/52507304520), on `96a9521`):
  - macOS jobs got no runner on attempts 1 to 4. On attempt 5 every job passed, and the run
    waited for the `pypi` approval from about 16:47 UTC on 29 Dec.
  - It was approved on 30 Dec.
  - The `publish` job uploaded the wheel (sha256 `4f318a71…1a3da3`) and the sdist (sha256
    `ce86558f…55a981`) to PyPI at 16:32 UTC on 30 Dec. `tag` tagged `v0.4.0` on `96a9521`.
    PyPI's latest is 0.4.0.
- **Install from the index** (PyPI, 0.4.0,
  [run 52793149350](https://github.com/Paulo-byt/localnet-lite/actions/runs/52793149350)):
  - On attempt 1, the ubuntu (3.11, 3.12, 3.13) and Windows (3.13) jobs passed, and the
    three macOS jobs got no runner.
  - On attempt 2 (17:36 UTC), macOS 3.12 and 3.13 passed, and 3.11 got no runner.
  - On attempt 3 (18:37 UTC), 3.11 again got no runner. It passed on attempt 4 (19:38 UTC).
  - All 7 jobs got localnet-lite 0.4.0, bittensor 11.3.17 and bittensor-core 0.1.24, and each
    ran `lnl fork load --sample`, `lnl why`, `lnl warp` and `lnl why` from the installed
    package: 7 OK, none skipped. This is the check of the fixed build (D31).
