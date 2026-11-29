# Localnet Lite

Test a Bittensor subnet on an ordinary laptop, including 8 GB Windows machines, without Docker
and without building the Rust chain locally.

> Status: **Phase 0** (project skeleton). Only `lnl --version` and `lnl doctor` exist so far.
> Built for the 2026 Bittensor Global Hackathon, Developer Tools & Infrastructure track.

## Modes (planned)

| Mode | What runs where | Goal |
|------|-----------------|------|
| **Lite** | A small simulated chain on your laptop, shared by your miner and validator processes | chain + 1 miner + 1 validator under 1.5 GB RAM, starting in under 10 s |
| **Real** | The official local chain (subtensor) in GitHub Codespaces, tunnelled to your laptop | real chain behaviour without running it locally |
| **Parity** | The same scenario run on Lite and Real, with the differences reported | evidence that Lite mode can be trusted |

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design draft and
[docs/DECISIONS.md](docs/DECISIONS.md) for recorded decisions.

## Quick start

Requires [uv](https://docs.astral.sh/uv/). uv installs Python 3.13 for you if you don't have it.

```sh
git clone <this repo> && cd localnet-lite
uv sync
uv run lnl --version
uv run lnl doctor
```

`lnl doctor` reports your OS, Python version, total and available RAM, whether ports 9944 and
9945 are free, and whether Docker is present. It then recommends Lite or Real mode.

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Repository rules for contributors (and for AI assistants) are in [CLAUDE.md](CLAUDE.md).

## License

MIT. See [LICENSE](LICENSE).
