# Limitations

Every known limitation of Localnet Lite, in one place. Each entry is one of:

- **FIXED**: fixed, with a link to the evidence.
- **UPSTREAM**: it comes from the bittensor SDK, the chain or GitHub, so it's not ours to fix.
  We work around it where we can.
- **BY DESIGN**: a deliberate choice, with the reason given.
- **NOT YET**: fixable in our code, not done yet; the reason and the workaround are given.

_Inventory: 30 Nov 2026 (Phase 6, A0); reviewed entry by entry in the readiness phase, 4 Dec
2026. Sources: the code (`Unsupported`, `_unsupported`), the parity "expected differences"
rules, DECISIONS.md, and REAL_MODE.md's Known issues._

## Fixed

| # | Was | Fixed | Evidence |
|---|---|---|---|
| L1 | Registering a neuron through a remote link (the codespace port forward) failed: 0 of 20 attempts landed. | **FIXED.** MEV Shield's two-block key window and 8-block era on 0.25 s blocks are outlasted by the SDK's round trips over the link. Real mode now registers in the clear (D13). CI runs parity through a 300 ms-RTT proxy on every push: 15 of 15 landed, all on the first try. | [investigation](evidence/registration_investigation.md), [every CI run](evidence/remote_link_ci_history.md), [D13](DECISIONS.md) |
| L2 | Lite's emissions were a simplified model, not Yuma. | **FIXED.** Yuma and the coinbase's alpha side are ported from the runtime the image was built from (D12). Consensus, incentive, dividends, emission (to the rao) and bonds match the official localnet exactly, in CI and live. | [D12](DECISIONS.md), [tests/test_yuma.py](../tests/test_yuma.py), [parity report](evidence/parity_live_basic.txt) |
| L3 | Lite had no staking. | **FIXED.** `add_stake`/`remove_stake` (plus the limit variants) follow the pallet's checks, with a constant-product pool. Stake queries work, and permits are earned by stake. The dividend split after staking still differs (B12). | [D14](DECISIONS.md), [staking.yaml](../scenarios/staking.yaml) |
| L4 | An unsupported SDK call raised `NotImplementedError` from inside `LiteSubstrate`, with a stack trace. | **FIXED.** One `LiteUnsupportedError` names the method and suggests `LNL_MODE=real`; uncaught, it prints one line. | [tests/test_unsupported.py](../tests/test_unsupported.py) |
| L5 | `lnl doctor` didn't warn Windows users on Python 3.12 about the SDK's wallet bug. | **FIXED.** | [tests/test_doctor.py](../tests/test_doctor.py) |
| L6 | `lnl up --real` didn't say that the chain starts from block 0 each time. | **FIXED.** The reset itself is B10. | [tests/test_real.py](../tests/test_real.py) |
| L7 | There was no generator for a new subnet. | **FIXED.** `lnl new subnet <name>`; CI runs scaffold → tests → scenario on 3 OSes. | [tests/test_scaffold.py](../tests/test_scaffold.py) |
| L9 | Windows could drop Lite's local connection during a long wait (`WinError 64`). | **FIXED.** Read-only requests reconnect and resend once; writes never do. | [tests/test_lite_sdk.py](../tests/test_lite_sdk.py) |
| L10 | On Real, a developer's own `client.execute(bt.BurnedRegister(...))` was still MEV-shielded, so it failed through the link (L1's fix covered only our helper). | **FIXED** (readiness A1). The client `connect()` returns in Real mode (and the one inside `connect_blocking()`) registers in the clear through the SDK's public `submit_call(..., shielded=False)`. CI checks a fresh `lnl new subnet` project and a direct SDK call through the 300 ms-RTT proxy. | [REAL_MODE "When MEV Shield is used"](REAL_MODE.md), [D13 amendment](DECISIONS.md) |
| L11 | The README's "Open in GitHub Codespaces" button opened a container without uv, so nothing in the docs worked there. | **FIXED** (A2). The devcontainer installs uv. CI runs QUICKSTART's "Inside a GitHub Codespace" blocks in it, as written: Lite, the reference subnet, the same on the codespace's own localnet, parity. | [QUICKSTART](QUICKSTART.md#inside-a-github-codespace) |
| L12 | Real subnets' validator code used SDK calls Lite refused: `block_info`, `epochs.blocks_until_next_epoch` / `next_epoch_start_block`; and the genesis subnets ran at tempo 10, not the localnet's 100. | **FIXED** (A3). Ported from the runtime, with parity against the official localnet. Desearch's (SN22) validator code runs on Lite with one changed line and no refused call. | [real_subnet_compat.md](evidence/real_subnet_compat.md) |
| L13 | Lite had no commit-reveal weights (was B1). | **FIXED** (A4). Timelocked commits and the per-block reveal are ported from the runtime (D18). Revealing needs the drand beacon, so the internet, on Lite as on the chain. Parity: `scenarios/commit_reveal.yaml` matches the official localnet. Lite still defaults commit-reveal off (B6). | [D18](DECISIONS.md), [tests/test_crv3.py](../tests/test_crv3.py) |
| L14 | Real mode: a link stall in the middle of a long-running command ended it (was U8). | **FIXED** (B2). The SDK's transport reconnects for ever, a link keeper restores a stalled forwarder, and block waits re-subscribe (D19). CI drill: one connection kept going for 120 s while its forwarder was killed and then stalled. | [D19](DECISIONS.md), [investigation](evidence/real_forwarder_investigation.md) |
| L15 | Lite's network lock cost and registration burn were constant, and a new pool always started at price 1 (was B3). | **FIXED** (B3). The burn decays every block and is bumped per registration; the lock cost doubles per registration and decays; a new pool's alpha is lock / the median subnet price; all as the runtime (D20). | [D20](DECISIONS.md), [tests/test_prices.py](../tests/test_prices.py) |
| L16 | `substrate.events(block)` was refused. | **FIXED.** It returns the events Lite recorded for that block. | [tests/test_lite_blocks.py](../tests/test_lite_blocks.py) |

Former **B4** ("Lite doesn't limit registrations per interval") was not a difference: in this
runtime a burned registration has no per-block or per-interval limit (only PoW registration
checks `MaxRegistrationsPerBlock`); demand is priced through the burn (L15).

## Upstream

| # | Limitation | Evidence |
|---|---|---|
| U1 | `bittensor-core` ships no Windows wheel. We build and publish an attested one. | [release](https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.14-win_amd64-r5) |
| U2 | The SDK's `keyfiles.py` calls `os.fchmod`, which Windows lacks before Python 3.13, so wallet files can't be written there. We require 3.13. | [UPSTREAM_ISSUE_FCHMOD.md](UPSTREAM_ISSUE_FCHMOD.md), [D6](DECISIONS.md) |
| U3 | The sdist's `Cargo.lock` is slightly stale, and `zstd-sys` comes from a fork pinned only in the lockfile. | [UPSTREAM_PROPOSAL.md](UPSTREAM_PROPOSAL.md) |
| U4 | Bittensor's guides don't support mining or validating on Windows. Lite runs both for development only; production is still Linux or macOS. | [PROPOSAL.md §1](PROPOSAL.md) |
| U5 | On the official localnet's 0.25 s blocks, an MEV-shielded registration often needs retries, even with a local node: its key window is two blocks. Real mode registers in the clear (L1, L10); Lite never needs to. | [D8 deviation 6](DECISIONS.md) |
| U6 | The chain rejects exactly `127.0.0.1` in `serve_axon`, so local miners publish `127.0.0.2` (or the primary IPv4 on macOS). Lite enforces the same rule. | [D8 deviation 5](DECISIONS.md) |
| U7 | `AddStake` with the SDK's default slippage protection failed with `SlippageTooHigh` on a new subnet. | [D8 Q1](DECISIONS.md) |
| U9 | The official subnet template (archived) targets SDK v10 and can't start on v11: `bt.axon`, `bt.dendrite`, `bt.Synapse` and `bt.logging` are gone. It fails before any chain call, with or without Lite. | [real_subnet_compat.md](evidence/real_subnet_compat.md) |

## By design

| # | Limitation | Why | Evidence |
|---|---|---|---|
| B2 | Lite keeps no historical state: a read pinned to an old block sees the current state (except block timestamps, kept for the last 4096 blocks). | Archive reads would grow memory without bound; Lite's memory is flat by design (A5 soak). Parity pins its Real reads to one block, so comparisons don't depend on it. | [D8 deviation 7](DECISIONS.md), [soak](evidence/soak_lite.md) |
| B5 | Every transaction gets its own block, finalized at once. | Instant inclusion makes local tests fast and deterministic. Block counts therefore differ from Real; parity labels what depends on them (B13). | [LITE_CHAIN_SPEC §6](LITE_CHAIN_SPEC.md) |
| B6 | Lite overrides three localnet defaults: commit-reveal off (a subnet can turn it on, L13), AdminFreezeWindow 0, and every dev account funded. | A quickstart needs no root calls, no transfers, and no internet (a reveal needs the drand beacon). | [D8 overrides](DECISIONS.md) |
| B7 | Lite never decrypts MEV Shield submissions; its ML-KEM key is format-valid only. | Lite's own signer records the inner call, so nothing needs decrypting. | [D8 ML-KEM](DECISIONS.md) |
| B10 | The Real-mode chain starts from block 0 every time the codespace starts. | The official localnet image is a fresh dev chain each time it starts. | [live run](evidence/real_mode_live_2026-11-30.md) |
| B11 | Real mode needs `gh` with the `codespace` scope and uses your Codespaces quota. The same image on any Docker host is the alternative. | It's a hosted service. | [REAL_MODE.md](REAL_MODE.md) |
| B13 | `active` and alpha stake can differ between Lite and Real. | Both chains use the same rules, but a run takes a different number of blocks on each (B5), and stake accumulates every epoch. Parity labels each with its cause. | [D12](DECISIONS.md) |

## Not yet

| # | Limitation | Why not yet, and the workaround | Evidence |
|---|---|---|---|
| B12 | After staking, the split of dividends between two validators differs from Real (CI on a fresh chain: owner 0.840 on Lite, 0.861 on Real). Step outcomes, slippage limits and permits match. | The coinbase's **TAO side** isn't modelled. Each block the runtime gives every emitting subnet a share of 1 TAO (by moving-average price, through an emission gate); what it can't inject as liquidity (capped by root proportion) buys alpha from the pool, raising its price. A lone subnet gets the whole 1 TAO a block, so its price climbs before anyone stakes. Matching it to the u16 needs the moving-price averages, the gate's fixed-point `ln`/`exp`, root proportion and the swap pallet's reservoir ported bit for bit. Measured: [pool probe](evidence/pool_probe_2026-12-03.md). Workaround: Real mode for exact stake amounts. | `parity_known_gap` in [staking.yaml](../scenarios/staking.yaml), [D20](DECISIONS.md) |
| B8 | Lite refuses a few SDK calls: multisig, hashed accounts, out-of-process signing (`prepare`, `submit_signed`, ML-DSA), `estimate_weight`, `storage_exists`, `map_has_entries`, and Commitments-pallet commitments. Each refusal names the call and suggests Real mode. | None is used by the reference workload, `lnl new subnet` projects, or Desearch's validator (A3). Multisig and hashed accounts are whole pallets; commitments need their own storage and timelocked reveals. Workaround: `LNL_MODE=real`. | [client.py](../src/localnet_lite/lite/client.py), [real_subnet_compat.md](evidence/real_subnet_compat.md) |
