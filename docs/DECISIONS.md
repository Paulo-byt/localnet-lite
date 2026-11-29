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

## D4. `lnl doctor` recommendation rule (2026-11-29, provisional)

**Rule.** Recommend **Lite** if available RAM is at least 2.0 GiB (the 1.5 GiB Lite budget
plus 0.5 GiB headroom); otherwise recommend **Real**. Ports and Docker are reported but don't
change the recommendation. Busy ports print a note.

**Observed.** On the dev machine, with Chrome and VS Code open, available RAM was 1.7 GB, so
doctor recommends Real. Needs a decision (see the Phase 0 report): either keep the headroom,
or treat the OS's "available" figure as already including headroom and use 1.5 GiB.

**Port check.** Bind-only probe on 127.0.0.1. On Windows it uses `SO_EXCLUSIVEADDRUSE` so a
wildcard listener elsewhere is detected. It never calls `listen()`, so there's no firewall
prompt. IPv6-only listeners aren't detected yet.

**Docker.** Detected with `shutil.which("docker")` only, without running Docker. On the dev
machine, a Docker Desktop install from March 2024 is present with its service stopped; doctor
reports the CLI path for information only.
