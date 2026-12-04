# CLAUDE.md: standing rules for Localnet Lite

Localnet Lite is a developer tool for testing Bittensor subnets on small laptops
(8 GB RAM, Windows included). It has three modes: **Lite** (simulated chain),
**Real** (official subtensor in GitHub Codespaces, tunnelled) and **Parity**
(the same scenario on both, with the differences reported).
See `docs/ARCHITECTURE.md` and `docs/DECISIONS.md`.

## Rules (non-negotiable)

a) **Lite mode never requires Docker or a local Rust build.** Nothing that Lite mode
   imports or installs may need `docker`, `cargo` or a compiler on the user's machine.
   Docker may be *detected* (for example by `lnl doctor`) but never *required*.
   Anything that needs a native build belongs behind an optional extra and must
   never be on Lite mode's import path.

b) **Small footprint.** No background processes may still be running after a command
   exits, unless the user started a service with `lnl up`. Every subprocess,
   thread and socket a command opens must be closed before it returns, including on
   error and Ctrl-C. Tests must not leak processes either.

c) **The bittensor SDK version is pinned in exactly one place:** the `sdk` extra in
   `pyproject.toml` (`bittensor==X.Y.Z`). Don't repeat the version anywhere else
   (code, CI, docs other than `docs/DECISIONS.md`, or scripts). Code that needs it
   reads it from installed package metadata. Changing the pin requires a new entry
   in `docs/DECISIONS.md`.

d) **Every feature lands with tests.** A feature isn't done until it has tests that
   pass on Linux, Windows and macOS CI. Mock the environment (psutil, sockets,
   `shutil.which`, the clock) so the tests are deterministic.

e) **Never commit wallets, keys, mnemonics or `.env` files.** This includes test
   fixtures: generate throwaway keys at test time instead. `.gitignore` covers the
   usual paths, but check `git status` before every commit anyway.

## Working conventions

- Develop on Python 3.13 (`.python-version`). The package supports 3.11 to 3.13 on Linux
  and macOS and 3.13 only on Windows (`requires-python`, `pyversion.py`; DECISIONS.md D6, D23).
  Use uv for everything: `uv sync`, `uv run lnl ...`, `uv run pytest`,
  `uv run ruff check .`, `uv run ruff format .`.
- Make small, focused commits with conventional prefixes (`feat:`, `fix:`, `docs:`,
  `test:`, `ci:`, `build:`, `chore:`). Only work built during the hackathon is
  judged, so keep the history clean and honest.
- Record decisions in `docs/DECISIONS.md`: what was decided, when, and why.
- Keep `lnl doctor` lightweight. Its peak RSS budget is 150 MB, so don't import
  heavy modules (bittensor, numpy and the like) on the CLI's startup path.
