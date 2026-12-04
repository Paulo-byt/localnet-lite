# Changelog

## 0.1.1 (4 Dec 2026)

A metadata and docs release.

- **Python 3.11 and 3.12 on Linux and macOS**, as well as 3.13. CI runs the full suite and
  the SDK jobs on each. Windows stays on 3.13: `lnl doctor` reports an older Python as an
  error, and other `lnl` commands refuse to run there (the SDK can't write wallet files on
  Windows before 3.13). `lnl new subnet` projects allow the same range.
- **The PyPI page:** the README now leads with the PyPI install, and says that a plain
  `pip install localnet-lite` leaves out the SDK, which the `[sdk]` extra adds.
- **Author:** Paul Adesola, with no email address in the package metadata. Reach the
  author through [GitHub issues](https://github.com/Paulo-byt/localnet-lite/issues).

## 0.1.0 (4 Dec 2026)

First release.

- **Lite mode:** a simulated chain that runs on a small laptop (Windows included) with no
  Docker and no Rust build. It covers registration, weights (commit-reveal included),
  Yuma's consensus, incentive, dividends and bonds, staking, the subnet pools and the
  Commitments pallet. Chain, miner and validator use about 170 MB of RAM together.
- **Real mode:** the official localnet in one GitHub Codespace, reached through a tunnel
  (`lnl up --real`).
- **Parity:** runs one scenario on both chains and reports every difference
  (`lnl parity`). Every scenario in `scenarios/` matches the official localnet on every
  compared field, checked on each push.
- **CLI:** `lnl doctor`, `lnl up` / `down` / `status`, `lnl new subnet` (a project with a
  miner, a validator and tests), `lnl scenario run`.
- Install with the `sdk` extra for the pinned bittensor SDK. On Windows, the install takes
  this project's attested `bittensor-core` wheel through `--find-links`.

Known limits are listed in [LIMITATIONS.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/LIMITATIONS.md).
