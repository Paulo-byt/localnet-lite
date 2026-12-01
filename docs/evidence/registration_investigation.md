# Investigation: registration through a remote link (Phase 6, A1)

**Problem.** On the live codespace, 0 of 20 shielded registrations (`BurnedRegister`)
landed: 13 BadProof, 3 AncientBirthBlock, 2 shield flakes, 2 expired
([live run](real_mode_live_2026-11-30.md)). Against the same image with a local node (CI),
they land in 2–4 attempts. Subnet creation, the root call and reads all work through the
link.

**What the SDK does** (the pinned release; read from `bittensor/executor.py`,
`_substrate.py` and `_transport/interface.py`; nothing patched):

- A shielded inner extrinsic is signed with a mortal era of `MEV_SHIELD_ERA_PERIOD = 8`
  blocks. The runtime rejects longer shielded eras (`MAX_SHIELD_ERA_PERIOD`). At 0.25 s
  blocks, that's a 2 s window.
- The era is anchored at the **finalized** head: `_normalize_era` reads
  `get_finalized_block_number()` and signs over `block_hash(birth)`.
- Between reading that anchor and the carrier reaching the node, the SDK makes several
  sequential RPC calls: the MEV key, the nonce, the finalized number, the runtime check, the
  birth block hash, composing, and submitting. Each costs a full round trip over the link.
- When a mortal era has expired, Substrate's `CheckMortality` derives the birth block from
  the current block, which gives the *next* block with the same phase. Its hash isn't the
  one that was signed, so validation reports **BadProof**, not "expired". If the derived
  block is out of the hash window, it reports **AncientBirthBlock**.

## Hypotheses (written before testing; at most 6)

| # | Hypothesis | Predicts | Test |
|---|---|---|---|
| H1 | The SDK's cache from the run that wrote `~/.bittensor` carries stale chain data across chain resets, so payloads are signed against the wrong chain. | Failures only with a cache from an earlier chain. Clearing it makes registration succeed. | CI: register on a fresh node, restart the node (new chain, same image), then register again with the cache kept and with it cleared. Also read what the cache holds. |
| H2 | The 8-block shielded era is too short once link latency is added: the SDK's round trips between anchoring and submitting take longer than 2 s. | With a local node plus added per-message delay, failures (BadProof, AncientBirthBlock, expired) rise with the delay, and the error mix matches the live run. | CI: a delay proxy between the client and the local node; the same registrations at 0 ms and at the measured link delay. |
| H3 | The MEV Shield key (`NextKey`) or the block reference goes stale between fetch and submit, so the inner extrinsic can't be decrypted and included (ShieldInnerExpired). | `NextKey` changes faster than the client's fetch-to-submit time, and ShieldInnerExpired dominates under delay. | Read `NextKey` at consecutive blocks; count error kinds under the proxy. |
| H4 | Diagnostic: the chain in the codespace is fine, and the link is the problem. | A client running inside the codespace (`gh codespace ssh`) registers within normal retries. | Live session: run the same probe inside the codespace. |
| H5 | Diagnostic: with slower blocks, the 8-block era lasts long enough to cover the link. | If the official image has a non-fast-blocks mode, registration through the link succeeds there. | Read the image's entrypoint for a block-time switch; try it only if it exists. |
| H6 | Finality lag eats the window: the era is anchored at the finalized head, which trails the best head by k blocks. Only 8 − k blocks are left for the round trips. | k > 0 on the localnet, and the failure rate depends on k + latency. | Sample best minus finalized on the node, locally and through the link. |

## Results

All CI runs use the official image at the captured digest on a GitHub runner, with the
delay proxy (`tools/delay_proxy.py`) between the client and the node. Each probe creates a
subnet, then registers 4 dev hotkeys with up to 10 attempts each.

**Sweep, shielded (SDK default):** run
[46526167881](https://github.com/Paulo-byt/localnet-lite/actions/runs/46526167881).

| One-way delay | RTT median | Finality lag (blocks) | Landed | Attempts | Errors |
|---|---|---|---|---|---|
| 0 ms | 0.2 ms | 6 | **4/4** | 11 | Invalid 2, AncientBirthBlock 1, BadProof 1, unnamed 3 |
| 50 ms | 101 ms | 6 | **0/4** | 40 | AncientBirthBlock 14, Invalid 13, BadProof 13 |
| 100 ms | 201 ms | 5.5 | 2/4 | 24 | BadProof 12, Invalid 4, AncientBirthBlock 3, ShieldInnerExpired 3 |
| 150 ms | 302 ms | 5 | **0/4** | 40 | BadProof 27, AncientBirthBlock 10, Invalid 3 |
| 250 ms | 502 ms | 4.5 | **0/4** | 40 | BadProof 40 |

`NextKey` changed in 11 of 12 consecutive blocks.

**Unshielded:** first run
[46532829665](https://github.com/Paulo-byt/localnet-lite/actions/runs/46532829665) didn't test
what it meant to. `BurnedRegister` sets `mev_shield_required`, so `execute(...,
shielded=False)` still shielded it, with the same results as above. The corrected run
[46536587387](https://github.com/Paulo-byt/localnet-lite/actions/runs/46536587387) uses
`client.submit_call(burned_register, shielded=False)`:

| One-way delay | RTT median | Landed | Attempts | Errors |
|---|---|---|---|---|
| 0 ms | 0.2 ms | **4/4** | 4 | none |
| 150 ms | 302 ms | **4/4** | 4 | none |
| 250 ms | 502 ms | **4/4** | 4 | none |

**Slow blocks (H5):** run
[46532836546](https://github.com/Paulo-byt/localnet-lite/actions/runs/46532836546), the image's
non-fast runtime (`False`), shielded, 150 ms each way (301 ms RTT): **2/2 landed, 2
attempts, no errors.**

### Verdicts

| # | Verdict | Evidence |
|---|---|---|
| H1 stale SDK cache | **Refuted.** A new chain (same image) with the old cache kept: 2/2, no errors. The cache holds only runtime metadata keyed by genesis and spec, and the genesis is the same on every start. | sweep run, H1 step |
| H2 era too short for the link | **Confirmed.** Adding RTT alone turns 4/4 into 0/4, with the live run's error mix (BadProof, AncientBirthBlock, shield flakes, expiry). An expired mortal era makes `CheckMortality` derive a later birth block, so it shows up as BadProof. | sweep |
| H3 shield key goes stale | **Confirmed as a second, independent limit.** `NextKey` rotates every block, and the pallet keeps a key usable for about two blocks (0.5 s at 0.25 s blocks; pallet-shield README). | sweep NextKey sampling; pallet-shield README |
| H4 client inside the codespace | **Not needed.** H2, H3 and H5 already separate the link from the chain in CI. | — |
| H5 slower blocks | **Confirmed (diagnostic).** With 12 s blocks, shielded registration through a 301 ms RTT link lands first time. The image ships both runtimes (Dockerfile-localnet), but the non-fast one has mainnet-like parameters, so it isn't a parity target. | slow-blocks run |
| H6 finality lag | **Confirmed.** The finalized head trails the best head by 4–6 blocks, and the 8-block shielded era is anchored at the finalized head (`_normalize_era`). | sweep |

### Root cause

On the official localnet's 0.25 s blocks, an MEV-shielded registration must reach the node
within about two blocks (0.5 s) of reading the shield key. It must also arrive within an
8-block era that starts 4–6 blocks behind the head. Between those reads and the submission,
the SDK makes several sequential RPC calls, so through a link with about 100 ms of RTT or
more the windows close first. The chain itself is fine. Nothing here is a bug in the SDK,
the chain or Localnet Lite: Shield is designed for 12 s blocks.

### Fix (in code we own; the SDK is not patched)

In Real mode, `localnet_lite.registration.burned_register()` registers in the clear through
the SDK's public escape hatch, `client.submit_call(..., shielded=False)`. That means a normal
128-block era and no shield key. A private localnet with public dev keys has nothing to
front-run. The scenario runner and the reference subnet both use it; Lite mode keeps the SDK
default. CI keeps a permanent test: `lnl parity scenarios/basic.yaml` through a 150 ms
(each way) delay proxy (`real-mode.yml`, job `remote-link`). DECISIONS.md D13.

### Live confirmation (1 Dec 2026)

[real_mode_live_2026-12-01.md](real_mode_live_2026-12-01.md). The live link measured 218 ms
median RTT, so CI's 150 ms each-way proxy (302 ms RTT) is a stricter test than the real link.

| Over the live link | Result |
|---|---|
| Shielded registration | 0/1 (BadProof ×3, Invalid ×2) |
| Unshielded registration | 1/1, first attempt |
| Reference subnet (`LNL_MODE=real`) | end to end, weights set, 0 retries |
| `lnl parity scenarios/basic.yaml` | **PARITY** (41 matching, 0 differing) |

**A1 is fixed.**