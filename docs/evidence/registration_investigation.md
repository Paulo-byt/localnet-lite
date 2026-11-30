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

_(filled in as each test runs)_
