# Limitations

Every known limitation of Localnet Lite, in one place. Each entry is one of:

- **FIXED**: fixed in Phase 6, with a link to the evidence.
- **UPSTREAM**: it comes from the bittensor SDK, the chain or GitHub, so it's not ours to fix.
  We work around it where we can.
- **BY DESIGN**: a deliberate choice, with the reason given.

_Inventory: 30 Nov 2026 (Phase 6, A0); final state: 2 Dec 2026. Sources: the code (`Unsupported`, `_unsupported`), the
parity "expected differences" rules, DECISIONS.md D8–D11, and REAL_MODE.md's Known issues._

## Fixed in Phase 6

| # | Was | Fixed | Evidence |
|---|---|---|---|
| L1 | Registering a neuron through a remote link (the codespace port forward) failed: 0 of 20 attempts landed. | **FIXED.** The root cause was MEV Shield's two-block key window and 8-block era on 0.25 s blocks, which the SDK's round trips over the link outlast. Real mode now registers in the clear (D13). Live: the reference subnet ran end to end, and `lnl parity basic` reached PARITY on the codespace. CI runs parity through a 300 ms-RTT proxy on every push. | [investigation](evidence/registration_investigation.md), [live](evidence/real_mode_live_2026-12-01.md), [parity report](evidence/parity_live_basic.txt), [D13](DECISIONS.md) |
| L2 | Lite's emissions were a simplified model, not Yuma. | **FIXED.** Yuma and the coinbase are ported from the runtime the image was built from (D12). Consensus, incentive, dividends, emission (to the rao) and bonds are compared exactly and match the official localnet in CI and live. | [D12](DECISIONS.md), [tests/test_yuma.py](../tests/test_yuma.py), [parity report](evidence/parity_live_basic.txt) |
| L3 | Lite had no staking. | **FIXED.** `add_stake`/`remove_stake` (plus the limit variants) follow the pallet's checks, with a constant-product pool. Stake queries work, and permits are earned by stake. `scenarios/staking.yaml` matches Real step for step, permits included (the split of dividends doesn't; see B12). | [tests/test_lite_state.py](../tests/test_lite_state.py), [staking.yaml](../scenarios/staking.yaml), [D14](DECISIONS.md) |
| L4 | An unsupported SDK call raised `NotImplementedError` from inside `LiteSubstrate`, with a stack trace. | **FIXED.** One `LiteUnsupportedError` names the method and suggests `LNL_MODE=real`; uncaught, it prints one line. | [tests/test_unsupported.py](../tests/test_unsupported.py) |
| L5 | `lnl doctor` didn't warn Windows users on Python 3.12 about the SDK's wallet bug. | **FIXED.** It warns about this Python and the `python` on PATH, with a one-line fix. | [tests/test_doctor.py](../tests/test_doctor.py) |
| L6 | `lnl up --real` didn't say that the chain starts from block 0 each time. | **FIXED.** It prints one line saying so; the reset itself is B10. | [tests/test_real.py](../tests/test_real.py) |
| L7 | There was no generator for a new subnet. | **FIXED.** `lnl new subnet <name>` scaffolds the reference subnet; CI runs scaffold → tests → scenario on 3 OSes. | [tests/test_scaffold.py](../tests/test_scaffold.py), [CI run 46774775135](https://github.com/Paulo-byt/localnet-lite/actions/runs/46774775135) |
| L9 | Windows could drop Lite's local connection during a long wait (`WinError 64`, live run). | **FIXED.** Read-only requests reconnect and resend once; writes never do. | [tests/test_lite_sdk.py](../tests/test_lite_sdk.py) |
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
| U8 | Real mode: the link to the codespace (the relay behind `gh`) stalls now and then for 10 to over 45 s, and the SDK allows a WebSocket handshake a fixed 10 s, once. Connecting is protected: `connect()` checks the link, restarts a stalled forwarder and retries. But a stall in the middle of a long-running command, after it has connected (a miner serving for an hour, say), ends that command with the one-line message (`Lost the link to the codespace ... Run: lnl up --real`); the next command restores the link. | [D16](DECISIONS.md), [investigation](evidence/real_forwarder_investigation.md) |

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
| B10 | The Real-mode chain starts from block 0 every time the codespace starts. | The official localnet image is a fresh dev chain each time it starts. | [live run](evidence/real_mode_live_2026-11-30.md) |
| B12 | Lite's pool doesn't receive the runtime's per-block TAO/alpha liquidity injection, so alpha bought by staking differs from Real. With two validators, the dividend split (which follows stake) differs too. | The injection depends on network-wide TAO emission flows and prices, which a single local chain doesn't have. Step outcomes, slippage limits and permits match Real; use Real mode for exact stake amounts. | [staking parity in CI](../scenarios/staking.yaml) (`parity_known_gap`), [D14](DECISIONS.md) |
| B13 | `active` and alpha stake can differ between Lite and Real. | Both chains use the same rules, but a run takes a different number of blocks on each, and stake accumulates every epoch. Parity labels each with its cause. | [D12](DECISIONS.md) |
| B11 | Real mode needs `gh` with the `codespace` scope and uses your Codespaces quota. The same image on any Docker host is the alternative. | It's a hosted service. | [REAL_MODE.md](REAL_MODE.md) |
