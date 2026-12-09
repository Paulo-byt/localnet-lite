# Limitations

Every known limitation of Localnet Lite, in one place. Each entry is one of:

- **FIXED**: fixed, with a link to the evidence.
- **UPSTREAM**: it comes from the bittensor SDK, the chain or GitHub, so it's not ours to fix.
  We work around it where we can.
- **BY DESIGN**: a deliberate choice, with the reason given.
- **NOT YET**: fixable in our code, not done yet; the reason and the workaround are given.

_Inventory: 30 Nov 2026 (Phase 6, A0); reviewed entry by entry in the readiness phase and again
at the end of Phase 8 and Phase 8B, 4 Dec 2026, and Phase 8C (fork, warp, why), 5 Dec 2026. Sources: the code (`Unsupported`, `_unsupported`), the parity "expected differences"
rules, DECISIONS.md, and REAL_MODE.md's Known issues._

## Fixed

| # | Was | Fixed | Evidence |
|---|---|---|---|
| L1 | Registering a neuron through a remote link (the codespace port forward) failed: 0 of 20 attempts landed. | **FIXED.** MEV Shield's two-block key window and 8-block era on 0.25 s blocks are outlasted by the SDK's round trips over the link. Real mode now registers in the clear (D13). CI runs parity through a 300 ms-RTT proxy on every push: 15 of 15 landed, all on the first try. | [investigation](evidence/registration_investigation.md), [every CI run](evidence/remote_link_ci_history.md), [D13](DECISIONS.md) |
| L2 | Lite's emissions were a simplified model, not Yuma. | **FIXED.** Yuma and the coinbase's alpha side are ported from the runtime the image was built from (D12). Consensus, incentive, dividends, emission (to the rao) and bonds match the official localnet exactly, in CI and live. | [D12](DECISIONS.md), [tests/test_yuma.py](../tests/test_yuma.py), [parity report](evidence/parity_live_basic.txt) |
| L3 | Lite had no staking. | **FIXED.** `add_stake`/`remove_stake` (plus the limit variants) follow the pallet's checks, with a constant-product pool. Stake queries work, and permits are earned by stake. The dividend split after staking now matches too (L17). | [D14](DECISIONS.md), [staking.yaml](../scenarios/staking.yaml) |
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
| L17 | After staking, the split of dividends between two validators differed from Real (owner 0.840 on Lite, 0.861 on Real; was B12). | **FIXED** (Phase 8 A). Ported to the rao: the coinbase's TAO side, the moving price, the swap and fee, the registration burn through the pool, its 1-TAO starting price, and the first-epoch stagger. `lnl parity` replays Lite at Real's block offsets (D21). `staking` reaches PARITY: dividends, emission, bonds and the pool exact. | [staking_gap.md](evidence/staking_gap.md), [D21](DECISIONS.md) |
| L18 | Lite refused the Commitments pallet, `storage_exists`, `map_has_entries` and `estimate_weight` (was part of B8). | **FIXED** (Phase 8 B). Legacy and channel commitments, plaintext and timelocked, with the pallet's checks and reads. `storage_exists` and `map_has_entries` answer from Lite's state. `estimate_weight` returns the localnet's own weights for the calls the capture recorded (others: B8). | [tests/test_commitments.py](../tests/test_commitments.py), [tests/test_lite_sdk.py](../tests/test_lite_sdk.py) |
| L19 | With commit-reveal on, a reveal moved the neuron's `LastUpdate` to the reveal block; the runtime keeps the commit's block. | **FIXED** (Phase 8, found by the commit-reveal probe on the official localnet). | [tests/test_crv3.py](../tests/test_crv3.py) |
| L20 | Over a slow link, Lite revealed commits up to 3 blocks after their due block. | **FIXED.** Lite prefetches each drand pulse as it's published, as the chain's drand pallet does, while commit-reveal is on. CI's probe reports reveals in blocks: on time on both chains. | [D18 amendment](DECISIONS.md) |
| L21 | Offline with commit-reveal on, nothing said why commits weren't revealed. | **FIXED.** `lnl status` and the state log say the drand beacon can't be reached, and count the commits waiting and dropped. | [tests/test_crv3.py](../tests/test_crv3.py), [TROUBLESHOOTING](TROUBLESHOOTING.md) |
| L22 | Real subnets' code was shown running on Lite only for Desearch's validator. | **FIXED** (Phase 8 C). Desearch's miner and Numinous's validator also run on Lite, unedited, in CI, with no refused call. | [real_subnet_compat.md](evidence/real_subnet_compat.md) |
| L23 | With several subnets emitting at once, the emission gate was floating point; stake read back differed by up to 11 rao; parity compared pool and stake only on CI's first scenario (was B12). | **FIXED** (Phase 8B). The gate's I32F32 `ln`/`exp` are ported from substrate-fixed; the dividend take split (H8) is ported; every CI scenario runs on its own fresh localnet. All six scenarios, `multi_subnet` (three subnets) included, reach PARITY with 0 expected differences: every field compared, stake and all pools exact. | [staking_gap.md](evidence/staking_gap.md), run 47331475059 |
| L24 | `estimate_weight` knew 3 calls. | **FIXED** (Phase 8B). It knows the official localnet's declared weight for all 17 calls the reference subnet, `lnl new subnet` projects and the compat subnets submit (`defaults/weights.json`, recaptured and checked in CI). Others: B8. | [tools/capture_weights.py](../tools/capture_weights.py) |
| L25 | Lite's Yuma covered only the branches localnet subnets reach: no commit-reveal mask, liquid alpha, Null consensus, or the stake mainnet's epochs use (inherited alpha plus TAO x TaoWeight). | **FIXED** (Phase 8C). Each is ported, including the runtime's forward-only walk over unsorted rows. Every mainnet subnet's latest epoch, 133 of 133, replays exactly: 364,432 of 364,432 stored values, in all four variants mainnet runs. 285,908 of them don't depend on the epoch's budget, which isn't stored on chain and is recovered from the chain's own outputs. Emission and two-mechanism folds (42,928) use the recovered budget, a consistency check. Lite's own subnets now apply the commit-reveal mask too. | [mainnet_yuma.md](evidence/mainnet_yuma.md), [D24](DECISIONS.md) |

Former **B4** ("Lite doesn't limit registrations per interval") was not a difference: in this
runtime a burned registration has no per-block or per-interval limit (only PoW registration
checks `MaxRegistrationsPerBlock`); demand is priced through the burn (L15).

## Upstream

| # | Limitation | Evidence |
|---|---|---|
| U1 | `bittensor-core` ships no Windows wheel. We build and publish an attested one. | [release](https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.14-win_amd64-r5) |
| U2 | The SDK's `keyfiles.py` calls `os.fchmod`, which Windows lacks before Python 3.13, so wallet files can't be written there. We require 3.13 on Windows (`lnl doctor` and `lnl` enforce it); Linux and macOS support 3.11 to 3.13. | [UPSTREAM_ISSUE_FCHMOD.md](UPSTREAM_ISSUE_FCHMOD.md), [D6](DECISIONS.md), [D23](DECISIONS.md) |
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
| B6 | Lite overrides three localnet defaults: commit-reveal off (a subnet can turn it on, L13), AdminFreezeWindow 0, and every dev account funded. | A quickstart needs no root calls, no transfers, and no internet. With commit-reveal on, Lite fetches drand pulses from the internet, as the chain does; offline it says so (L21), and an unrevealed commit expires at the end of its reveal epoch, as on the chain. | [D8 overrides](DECISIONS.md), [D18](DECISIONS.md) |
| B7 | Lite never decrypts MEV Shield submissions; its ML-KEM key is format-valid only. | Lite's own signer records the inner call, so nothing needs decrypting. | [D8 ML-KEM](DECISIONS.md) |
| B10 | The Real-mode chain starts from block 0 every time the codespace starts. | The official localnet image is a fresh dev chain each time it starts. | [live run](evidence/real_mode_live_2026-11-30.md) |
| B11 | Real mode needs `gh` with the `codespace` scope and uses your Codespaces quota. The same image on any Docker host is the alternative. | It's a hosted service. | [REAL_MODE.md](REAL_MODE.md) |
| B13 | With `lnl parity --no-align`, or against a Real chain that has already run other subnets, `active`, stake and the pool can differ from Lite. | Without alignment a run takes a different number of blocks on each chain (B5). On a used chain, earlier subnets share each block's TAO, which Lite's private chain can't reproduce. Parity names the cause. CI runs every scenario aligned on its own fresh localnet, where everything is compared exactly (L23). | [D21](DECISIONS.md) |

| B14 | `lnl fork` approximates what Lite can't hold: mainnet neurons are stand-ins that can't sign; stake is frozen per neuron (child keys and root TAO x TaoWeight folded in); delegators are merged into each hotkey's position; emission uses the localnet's split with no root dividends; the TAO share is Lite's; pending commits aren't copied; axons are cleared; uncaptured hyperparameters keep localnet defaults. `lnl fork` prints each one. | Mainnet's keys aren't (and mustn't be) available, and Lite has no root network, child keys or other mainnet subnets. The captured epoch itself replays exactly (L25). | [FORK.md](FORK.md) |
| B15 | `lnl warp` moves blocks, not wall-clock time: a commit-reveal commit whose drand round isn't out yet can't be revealed during a warp, and is dropped at the end of its reveal epoch. The summary counts them. Real mode can't warp. | The drand beacon runs on real time; a real node makes blocks at its own pace. | [WARP.md](WARP.md) |
| B16 | `lnl why` explains the last 4 epochs per subnet on Lite. | Keeping more epochs would grow memory on long runs. `--real` replays any epoch a node still has state for. | [WHY.md](WHY.md) |
| B17 | In-process mode (`connect(in_process=True)`, the pytest fixtures, the GitHub Action's report) makes blocks on demand by default: no clock, so blocks don't follow wall-clock time, and a block waits up to 30 s for drand pulses that pending commits name. `lnl status`, `lnl top`, `lnl why` and `lnl warp` on the command line reach `lnl up`'s chain, not an in-process one; the `LiteChain` helpers do the same in code. | Tests are fast and give the same result on every run; the drand beacon runs on real time. A clock is one option away (`block_time`). | [PYTEST.md](PYTEST.md), [D26](DECISIONS.md) |

## Not yet

| # | Limitation | Why not yet, and the workaround | Evidence |
|---|---|---|---|
| B8 | Lite refuses multisig, hashed accounts, out-of-process signing (`prepare`, `submit_signed`, ML-DSA), commitment burns, commit-reveal on mechanism 1 and up (mechanism 0 works; plain weights work on every mechanism), and `estimate_weight` for calls outside the table (L24). Each refusal says why and what to do on Lite instead. | Out-of-process signing needs real SCALE extrinsics an external signer can verify; Lite's wire is its own. Multisig needs each inner call's benchmarked weight. Hashed accounts authorize through MEV Shield against finalized authority snapshots Lite doesn't keep. Commitment burns are off unless an owner enables them. Workaround: `LNL_MODE=real`. | [client.py](../src/localnet_lite/lite/client.py) |

Not a limitation: **liquidity injection.** The coinbase injects TAO and alpha into a pool only
in proportion to root's TAO. The official localnet refuses root stake (`SubtokenEnabled[0]` is
false), and so does Lite, so root holds 0 TAO and injection happens on neither chain
(`tools/root_probe.py`, run 47331475059).