# Limitations

Every known limitation of Localnet Lite, in one place. Each entry is one of:

- **FIX THIS PHASE**: we're fixing it in Phase 6. The entry changes to **FIXED** with a link
  once it lands.
- **UPSTREAM**: it comes from the bittensor SDK, the chain or GitHub, so it's not ours to fix.
  We work around it where we can.
- **BY DESIGN**: a deliberate choice, with the reason given.

_Inventory: 30 Nov 2026 (Phase 6, A0). Sources: the code (`Unsupported`, `_unsupported`), the
parity "expected differences" rules, DECISIONS.md D8–D11, and REAL_MODE.md's Known issues._

## Fix this phase

| # | Limitation | Evidence |
|---|---|---|
| L1 | Registering a neuron through a remote link (the codespace port forward) fails: 0 of 20 attempts landed, while a local node takes 2–4. | [live run](evidence/real_mode_live_2026-11-30.md), [parity output](evidence/parity_live_basic.txt) |
| L2 | Lite's emissions are a simplified model, not Yuma. Incentive, dividends, rank, trust, consensus, emission and stake are only "expected differences" in parity. | [state.py `_epoch`](../src/localnet_lite/lite/state.py), [LITE_CHAIN_SPEC §7](LITE_CHAIN_SPEC.md), [parity.py `APPROX_REASON`](../src/localnet_lite/parity.py) |
| L3 | Lite has no staking: `add_stake` and `remove_stake` are refused, so permits can't be earned by stake as on the real chain. | [state.py: no `_tx_SubtensorModule_add_stake`](../src/localnet_lite/lite/state.py), [D8 Q1](DECISIONS.md) |
| L4 | An SDK call Lite doesn't support raises `NotImplementedError` from inside `LiteSubstrate`, with a stack trace and no pointer to Real mode. | [client.py `_unsupported`](../src/localnet_lite/lite/client.py) |
| L5 | `lnl doctor` doesn't warn Windows users on Python 3.12 that the SDK can't write wallet files there. | [UPSTREAM_ISSUE_FCHMOD.md](UPSTREAM_ISSUE_FCHMOD.md), [doctor.py](../src/localnet_lite/doctor.py) |
| L6 | `lnl up --real` doesn't say that the chain starts from block 0 each time the codespace starts, so subnets and registrations from earlier sessions are gone. | [live run, "Chain state doesn't survive a stop"](evidence/real_mode_live_2026-11-30.md) |
| L7 | There's no generator for a new subnet; you copy `examples/reference_subnet/` by hand. | [examples/reference_subnet/](../examples/reference_subnet/) |

## Upstream

| # | Limitation | Evidence |
|---|---|---|
| U1 | `bittensor-core` ships no Windows wheel. We build and publish an attested one. | [release](https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.14-win_amd64-r5), [SPIKE.md](SPIKE.md) |
| U2 | The SDK's `keyfiles.py` calls `os.fchmod`, which doesn't exist on Windows before Python 3.13, so wallet files can't be written there. We require 3.13. | [UPSTREAM_ISSUE_FCHMOD.md](UPSTREAM_ISSUE_FCHMOD.md), [D6](DECISIONS.md) |
| U3 | The sdist's `Cargo.lock` is slightly stale, and `zstd-sys` comes from a fork pinned only in the lockfile. | [UPSTREAM_PROPOSAL.md](UPSTREAM_PROPOSAL.md) |
| U4 | Bittensor's guides don't support mining or validating on Windows. Lite runs both for development only; production is still Linux or macOS. | [PROPOSAL.md §1](PROPOSAL.md) |
| U5 | On the official localnet's 0.25 s blocks, shielded registration (MEV Shield) often needs retries, even with a local node. | [D8 deviation 6](DECISIONS.md), [D10 finding 3](DECISIONS.md) |
| U6 | The chain rejects exactly `127.0.0.1` in `serve_axon`, so local miners publish `127.0.0.2` (or the primary IPv4 on macOS). Lite enforces the same rule. | [D8 deviation 5](DECISIONS.md) |
| U7 | `AddStake` with the SDK's default slippage protection failed with `SlippageTooHigh` on a new subnet. | [D8 Q1](DECISIONS.md) |

## By design

| # | Limitation | Why | Evidence |
|---|---|---|---|
| B1 | Lite has no commit-reveal weights; asking for them is refused with a clear error. | The SDK timelock-encrypts weights to a drand round, and Lite can't decrypt them. Real mode has them. | [D8 overrides](DECISIONS.md) |
| B2 | Lite keeps no historical state: a read pinned to an old block sees the current state. | Local development doesn't need archive reads, and keeping them would cost memory. | [D8 deviation 7](DECISIONS.md) |
| B3 | Lite's network lock cost and burn are constant; the real chain adjusts both over time. | It keeps a run reproducible. | [D8 deviation 9](DECISIONS.md) |
| B4 | Lite doesn't limit how many registrations happen per interval. | The real chain accepted every registration our scenarios make. | [many_miners.yaml](../scenarios/many_miners.yaml) |
| B5 | Every transaction gets its own block, finalized at once. | Instant inclusion makes local tests fast and deterministic. | [LITE_CHAIN_SPEC §6](LITE_CHAIN_SPEC.md) |
| B6 | Lite overrides three localnet defaults: commit-reveal off, AdminFreezeWindow 0, and every dev account funded. | A quickstart needs no root calls or transfers. | [D8 overrides](DECISIONS.md) |
| B7 | Lite never decrypts MEV Shield submissions; its ML-KEM key is format-valid only. | Lite's own signer records the inner call, so nothing needs decrypting. | [D8 ML-KEM](DECISIONS.md) |
| B8 | Lite supports the SDK surface the reference workload uses (19 methods). Others are refused: multisig, hashed accounts, out-of-process signing, events, `get_block`, `estimate_weight`, commitments. | The surface is traced, not guessed. Real mode covers the rest. | [LITE_CHAIN_SPEC §4](LITE_CHAIN_SPEC.md), [client.py](../src/localnet_lite/lite/client.py) |
| B9 | A neuron's `active` flag can differ between Lite and Real. | Both use the same rule (138 blocks at tempo 10), but Real spends more blocks on each step. | [D10](DECISIONS.md) |
| B10 | The Real-mode chain starts from block 0 every time the codespace starts. | The official localnet image is a fresh dev chain each time it starts. | [live run](evidence/real_mode_live_2026-11-30.md) |
| B11 | Real mode needs `gh` with the `codespace` scope and uses your Codespaces quota. The same image on any Docker host is the alternative. | It's a hosted service. | [REAL_MODE.md](REAL_MODE.md) |
