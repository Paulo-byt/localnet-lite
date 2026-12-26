# Lite chain specification (draft, 2026-11-29)

Status: **implemented in Phase 3** (`src/localnet_lite/lite/`, `localnet_lite.connect()`,
`lnl up/down/status`). The real-chain capture changed some numbers below. The workload now
sends **7** transactions, reads **15** storage items and calls **19** `Substrate` methods
(adding `start_call`, the commit-reveal toggle, `SubnetLocked` and `decode_scale`). Several
error names were corrected from the pallet source. See **DECISIONS.md D8** for every
deviation and its evidence. Sections below are kept as the original design. Versions are written `<SDK>` / `<CORE>`; their values are in DECISIONS.md D5
(CLAUDE.md rule c). Background: ARCHITECTURE.md, SPIKE.md.

**Evidence.** The SDK surface below is not guessed. `examples/reference_subnet/trace_surface.py`
*(exists)* runs the reference owner, miner and validator through a recording `Substrate` and
logs every call. CI runs it on every push (`sdk-mock-probe` job). The local Windows trace
(3.13) and the CI Linux trace are identical: 58 (method, target, role) rows, 18 distinct
methods.

---

## 1. Reference workload

**No official subnet template works with the pinned SDK.** The only one,
`RaoFoundation/bittensor-subnet-template`, is archived (2026-07-10), and its README says it
*"targets the legacy Bittensor SDK (v10) and its Axon/Dendrite/Synapse networking stack, which
was removed in Bittensor 11. It will not work with current releases."* The SDK monorepo ships
no v11 miner or validator. Third-party "v11 templates" exist (e.g. a 1-star repo updated
2026-11-25) but aren't official and weren't evaluated.

**Decision: our own minimal subnet is the reference workload**
(`examples/reference_subnet/`, *exists*). It follows upstream's v11 guidance (the migration
guide and "Signed requests" guide): plain HTTP, btauth/1 signed requests, and discovery from
the metagraph.

| Role | Dev key | Does |
|---|---|---|
| owner | `//Charlie` | `RegisterSubnet` |
| miner | `//Bob` | `BurnedRegister` → `ServeAxon(ip, port)` → serves `POST /sort` (stdlib HTTP) to btauth/1-signed requests from hotkeys registered on the subnet; refreshes its trust list from the metagraph every block |
| validator | `//Alice` | `BurnedRegister` → each round: metagraph → signed `POST /sort` to every miner with an endpoint → score (correctness × latency) → `SetWeights` → wait N blocks |

Tests *(exist)*: scoring, a real signed HTTP exchange, rejection of an unregistered sender,
a wrong receiver and a tampered body (401/403). These run with the SDK on Linux, macOS and
Windows CI.

---

## 2. The one-line plug-in: `localnet_lite.connect()` (design only)

```python
import localnet_lite

client = localnet_lite.connect()  # instead of: bt.Client("finney")
async with client:
    ...
sub = localnet_lite.connect_blocking()  # instead of: bt.Subtensor("finney")
```

| `LNL_MODE` | `connect(network=None, **kw)` returns | Notes |
|---|---|---|
| unset or empty | `bt.Client(network, **kw)` if `network` is given, else `bt.Client(**kw)` | **Byte-for-byte the SDK's own behaviour.** No Localnet Lite code runs after the env check, so the line is safe to leave in production code. |
| `lite` | `bt.Client(LITE_LABEL, substrate=LiteSubstrate(addr), **kw)` | `addr` comes from `LNL_LITE_ADDR`, else `.lnl/state.json` written by `lnl up`. `network` is ignored (logged once at INFO). |
| `real` | `bt.Client(LNL_REAL_ENDPOINT or "ws://127.0.0.1:9944", fallback_endpoints=[], archive_endpoints=[], **kw)` | The Codespace node forwarded by `lnl real up`, with no public fallback pools. |
| anything else | raises `ValueError` | Fail closed: a typo must never silently fall through to finney. |

`connect_blocking()` is the same, built on `bt.Subtensor(...)`. `SyncClient`/`Subtensor`
accept `substrate=` too (verified), so this uses only public parameters.

**Never patching SDK internals.** Only documented constructor parameters
(`network`, `substrate`, `fallback_endpoints`, `archive_endpoints`) are used.

**`LITE_LABEL`** is a distinct `ws://` label, not `"local"`. The SDK caches per-network data on
disk (it writes `~/.bittensor/btcli_token_symbols.json` on connect, with a 7-day TTL), so Lite
must never share a cache key with a real local node. The trace hit exactly this problem; it
now sets `BTCLI_TOKEN_SYMBOLS_CACHE` to a temp file.

Dev keys *(exist)*: `localnet_lite.dev_keys.dev_wallet("alice")` returns an in-memory
`KeyedWallet`, and refuses unless `LNL_MODE` is `lite` or `real`.

---

## 3. State model (`lnl-state`)

One asyncio process, as in Spike 3. All state lives in memory and is optionally snapshotted to
`.lnl/state.json` on `lnl down`. Amounts are integers in rao (1 TAO = 10⁹ rao). **Defaults
come from golden values captured from the official localnet (§8, P0), not invented**; until
then the values below are placeholders.

| Entity | Fields |
|---|---|
| **Chain** | `head` (block number), `finalized = head` (instant finality, §6), `block_hash(n)` = deterministic `0x` + sha256(`lnl` + n), `spec_version` (from golden), `genesis_hash` (fixed, distinct from finney's) |
| **Clock** | `block_time` 12 s (`--fast`: 0.25 s), plus `advance(n)` on demand (tests and `lnl advance`); each block runs the epoch step for subnets whose tempo is due |
| **Accounts** | `free`, `reserved` per ss58. Dev accounts //Alice … //Ferdie pre-funded (amount from golden). `nonce` per account (`account_next_index`). |
| **Subnets** | `netuid` (next free, `0` = root reserved), `owner_coldkey`, `owner_hotkey`, `name`, `symbol` (`TokenSymbol`), `registered_at`, `tempo`, `last_step`, `max_uids`, `burn` (registration cost), `collateral_lock_share` = 0, `min_allowed_weights`, `max_weights_limit`, `weights_set_rate_limit`, `serving_rate_limit`, `commit_reveal_enabled = False` (v1), `mechanism_count = 1`, `epoch_consensus` ("Yuma"), `tao_in`, `alpha_in` |
| **Neurons** | per subnet, dense `uid` 0..n-1: `hotkey`, `coldkey`, `registered_at`, `active`, `validator_permit`, `last_update` (block of last weights), `axon` = `{ip:int, port, ip_type, protocol, version, block}` or None, `alpha_stake`, `tao_stake`, scores `rank/trust/consensus/incentive/dividends/pruning_score` (u16, PerU16), `emission` |
| **Weights** | `weights[netuid][src_uid] = {dst_uid: u16}`, stored **max-upscaled** (largest = 65535), as the pallet does |
| **Commitments** | empty in v1 (`CommitmentOf` / `RevealedCommitments` return no rows) |
| **MEV Shield** | `next_key`: an ML-KEM-768 public key `lnl-state` generates at start (see §5.3) |
| **Results** | `extrinsics[block_hash][ext_hash] → ExtrinsicResult`, kept for `find_extrinsic` |

**Metagraph** (`SubnetInfoRuntimeApi.get_metagraph`) is *computed* from the state above, as a
decoded dict with exactly the keys the SDK's `metagraph._build` reads: `netuid, name, symbol`
(u8 lists), `block, tempo, last_step, blocks_since_last_step, owner_hotkey, owner_coldkey,
network_registered_at, num_uids, max_uids`; per-uid columns `hotkeys, coldkeys, identities,
axons, active, validator_permit, last_update, block_at_registration, rank, trust, consensus,
incentives, dividends, pruning_score` (PerU16 ints), `emission, alpha_stake, tao_stake,
total_stake` (rao); and `tao_in, alpha_in, moving_price {bits}, identity`. Collateral columns
are omitted (the SDK then reports `None`).

---

## 4. `LiteSubstrate`: the methods it must handle

`LiteSubstrate` implements the SDK's `Substrate` protocol by forwarding to `lnl-state` (Spike 3
protocol: newline JSON over 127.0.0.1). The rows below are **all 18 methods the reference
workload calls** (trace), with what each must return.

| Method | Called by | Must return / do |
|---|---|---|
| `connect` / `close` | all | open/close the IPC connection; idempotent |
| `block_number` | all | `head` |
| `finalized_block_number` | miner, validator | `head` (instant finality) |
| `block_hash(n=None)` | miner, validator | hash of `n` (default head); `None`/falsy for `n > head`, which the shielded-inclusion poll relies on |
| `block_time` | miner, validator | the clock's seconds per block |
| `blocks(finalized=False)` | validator (`wait_for_block`) | **infinite** async stream of `{"header": {"number", "parentHash"}}`, one per produced block (the fake's 3-item stream isn't enough) |
| `query(module, item, params, block_hash)` | miner, validator | decoded value or `None`; see the read table below |
| `query_map(module, item, params, block_hash)` | miner, validator | list of `(key, value)` pairs |
| `runtime_call(api, method, params, block_hash)` | miner, validator | `SubnetInfoRuntimeApi.get_metagraph [netuid]` → metagraph dict (§3), `None` if no subnet |
| `compose(call)` | all | a composed-call object exposing `module`, `function`, `params`, `call_hash`, `data` |
| `estimate_fee(call, keypair, period=)` | all | `Balance`: a fixed nominal fee (from golden) |
| `estimate_shielded_carrier_fee(call, keypair, period=)` | miner, validator | `Balance`: same nominal fee |
| `account_next_index(address)` | miner, validator | the account nonce |
| `mev_next_key()` | miner, validator | the ML-KEM-768 public key bytes (never `None`, or registration fails) |
| `sign_extrinsic(call, keypair, nonce=, period=, …)` | miner, validator | `(bytes, hash)`; also records `hash → (call, signer)` in-process (§5.3) |
| `submit(call, keypair, …)` | all | apply via `lnl-state`, produce a block (instant inclusion), return `ExtrinsicResult` (§5–6) |
| `find_extrinsic(ext_hash, block_hash)` | miner, validator | the stored `ExtrinsicResult` for a shielded inner extrinsic, or `None` |
| `token_symbols` (attribute) / `balance(rao, netuid)` | SDK | per-netuid symbol map; `Balance` factory |

**Reads the workload makes** (all `SubtensorModule` unless noted; decoded types from the SDK's
generated catalog):

| Item | Type | Used for | Lite source |
|---|---|---|---|
| `TokenSymbol` (map) | `Vec<u8>` | symbols at connect | `subnet.symbol` |
| `Burn [netuid]` | `TaoBalance` | registration cost | `subnet.burn` |
| `CollateralLockShare [netuid]` | `u16` | burn/lock split | `0` |
| `Uids [netuid, hotkey]` | `u16` | registration preflight | `uid` or `None` |
| `SubnetworkN [netuid]` | `u16` | `SetWeights` conform | `len(neurons)` |
| `MechanismCountCurrent [netuid]` | `MechId` | `SetWeights` | `1` |
| `CommitRevealWeightsEnabled [netuid]` | `bool` | plain vs commit-reveal | `False` (v1) |
| `MaxWeightsLimit [netuid]` | `u16` | max-weight clip | from golden |
| `MinAllowedWeights [netuid]` | `u16` | minimum weight count | from golden |
| `WeightsSetRateLimit [netuid]` | `u64` | rate-limit preflight | from golden |
| `LastUpdate [netuid]` | `Vec<u64>` | rate-limit preflight | per-uid `last_update` |
| `SubnetEpochConsensus [netuid]` | `EpochConsensus` | Yuma vs Null rules | decoded shape from golden |
| `Commitments.CommitmentOf [netuid]` (map) | `Registration` | metagraph commitments | no rows (v1) |
| `Commitments.RevealedCommitments [netuid]` (map) | `Vec<(Vec<u8>, u64)>` | metagraph commitments | no rows (v1) |

**Not used by the reference workload** (`query_batch, storage_exists, map_has_entries,
get_block, events, spec_version, constant, decode_scale, decode_commitment_registration,
estimate_weight, prepare, prepare_mldsa, submit_signature, submit_signed,
prepare_hashed_snapshot, release_nonce_reservation, multisig_account, submit_multisig`). v1
raises `NotImplementedError("LiteSubstrate does not support <method> yet")`. The trace
conformance test (§8) fails if the workload ever starts needing one.

---

## 5. Calls (writes)

### 5.1 The five calls the workload submits

| Call | Signer | Params | Effect | Errors (exact chain names) |
|---|---|---|---|---|
| `SubtensorModule.register_network` | coldkey | `hotkey` | new subnet, owner = signer/hotkey, cost burned from coldkey; event `NetworkAdded(netuid, …)` | insufficient balance (`BalanceWithdrawalError` or `NotEnoughBalanceToStake`: exact name pinned by P1), `NetworkTxRateLimitExceeded` |
| `SubtensorModule.burned_register` (via MEV Shield) | coldkey | `netuid, hotkey` | append neuron, `uid = n`; when full, evict the non-immune neuron with the **lowest emission** (ties: older registration block, then lower uid), as the SDK documents; burn `Burn[netuid]` | `SubnetNotExists`, `HotKeyAlreadyRegisteredInSubNet`, `SubNetRegistrationDisabled`, insufficient balance (name pinned by P2) |
| `SubtensorModule.serve_axon` | hotkey | `netuid, version, ip (u128), port, ip_type, protocol, placeholder1/2` | set `neuron.axon` | `NotRegistered`, `InvalidIpType`, `InvalidIpAddress`, `ServingRateLimitExceeded` |
| `SubtensorModule.set_mechanism_weights` | hotkey | `netuid, mecid, dests, weights (u16), version_key` | store max-upscaled row; `last_update[uid] = head` | `MechanismDoesNotExist`, `NotRegistered`, `WeightVecNotEqualSize`, `DuplicateUids`, `UidsLengthExceedUidsInSubNet`, `UidVecContainInvalidOne`, `WeightVecLengthIsLow`, `MaxWeightExceeded`, `SettingWeightsTooFast`, plus the two rules the SDK says it doesn't preflight: `NeuronNoValidatorPermit` and `NotEnoughStakeToSetWeights`. Since 0.4.0 (localnet v602) the weights guard runs first, at submission: a call that fails it is refused before inclusion, with no block, fee or events, under its pool code (`BadRequest` for a missing permit, `RateLimitExceeded` for `SettingWeightsTooFast`, `StakeAmountTooLow` for `NotEnoughStakeToSetWeights`, `HotKeyNotRegisteredInSubNet`; DECISIONS.md D24) |
| `MevShield.submit_encrypted` | coldkey | `ciphertext` | carrier for the shielded `burned_register` (§5.3) | n/a (the inner result is what counts) |

Error names and messages come from the SDK's own generated error catalog (looked up by name).
So `ChainError(message, name)` yields the same `.code`, `.remediation` and `.description` a
user would see against the real chain.

### 5.2 Validation order

Lite checks in the pallet's order: origin/registration → shape → limits → rate limit → state
change. The first failure wins. Where the order is unclear, it's pinned by a parity test (P4).

### 5.3 MEV Shield, without decryption

`BurnedRegister` is `mev_shield_required` in `<SDK>`, so `shielded=False` is ignored. The SDK
signs the **inner** extrinsic with `Substrate.sign_extrinsic` (ours), encrypts it to
`mev_next_key()`, and submits `MevShield.submit_encrypted`. It then polls `block_hash(b)` /
`find_extrinsic(inner_hash, b)` and waits for `finalized_block_number() >= b`. Lite:

1. `mev_next_key()` returns a real ML-KEM-768 public key (`lnl-state` generates one at start;
   `bittensor-core` exposes `encrypt_mlkem768` but not keygen, so Lite uses a small vetted
   implementation, decided in Phase 1).
2. `sign_extrinsic` records `inner_hash → (call, signer)` inside `LiteSubstrate`.
3. On `submit(MevShield.submit_encrypted)`, `LiteSubstrate` sends `lnl-state` the recorded
   *inner* call for the hash it signed most recently for that signer. The ciphertext is never
   decrypted or trusted.
4. `find_extrinsic(inner_hash, block)` returns the inner call's `ExtrinsicResult` from the
   block it was applied in.

Consequence: a ciphertext produced outside this `LiteSubstrate` instance can't be applied. That's
fine for Lite (each process signs its own) and documented as a known limitation.

---

## 6. Error semantics and instant finality

- **Inclusion and finality are instant.** Each `submit` produces exactly one new block holding
  that extrinsic, and `finalized = head` at all times. So `wait_for_inclusion` and
  `wait_for_finalization` return as soon as the call is applied, with no forks or reorgs.
  Concurrent submits from several processes are serialised by `lnl-state`'s single event loop
  (Spike 3), one block each. The background clock also produces empty blocks every
  `block_time`.
- **Reads** raise `ChainError` only where the real chain would (e.g. unknown storage item, so
  callers see the same behaviour); a missing key returns `None` or the item's default, as the
  RPC backend decodes it.
- **Writes never raise for dispatch failures.** They return
  `ExtrinsicResult(success=False, message=<docs>, error=ChainError(<docs>, <Name>),
  block_hash=…, extrinsic_id=…)`, matching the contract in `bittensor/_substrate.py`: *"a
  failed write is reported through the result, not an exception."* A failed extrinsic still
  produces its block and bumps the nonce, as on chain.
- **Transport failures** (`lnl-state` not running) raise `bt.RpcConnectionError`, with the
  message "Lite chain not running: start it with `lnl up`".
- **Events.** Successful results carry decoded events (`NetworkAdded`, `NeuronRegistered`,
  `AxonServed`, `WeightsSet`) shaped like the RPC backend's, because the executor reads
  `NetworkAdded` to learn the new netuid.

---

## 7. Emission model (APPROXIMATE: not Yuma)

> **Superseded.** This was the v1 plan. Lite now runs Yuma ported from the runtime
> (DECISIONS.md D12), with the coinbase and pools ported too (D21), and the branches mainnet
> uses (D24). It matches the official localnet field for field (parity CI), and every
> mainnet subnet's epoch, 143 of 143 on 25 Dec 2026 and 133 of 133 on 5 Dec 2026
> ([mainnet_yuma.md](evidence/mainnet_yuma.md)). The
> original plan follows, for the record.

> **This is a deliberately simplified approximation for local development. It is not
> Yuma consensus, and numbers will differ from the real chain. Parity mode reports the
> difference; never use Lite emissions to tune economics.**

At each subnet's epoch (`head - last_step >= tempo`):

1. **Emission pool:** `E = alpha_per_block × tempo` (alpha_per_block from golden), split
   **18 % owner / 41 % miners / 41 % validators**.
2. **Validator permits:** the top `max_validators` uids by stake (ties broken by lower uid)
   get `validator_permit`. Only permit holders' weights count.
3. **Incentive:** with `W[i][j]` each permitted validator's row normalised to sum 1 and
   `S[i]` its stake share, `incentive[j] = Σᵢ S[i]·W[i][j]`, normalised over j. No consensus
   clipping, no bonds, no EMA: these are the main departures from Yuma.
4. **Dividends:** validators share their 41 % pro rata by stake.
5. **Emission** per uid is added to `alpha_stake`; `rank = trust = consensus = incentive`
   (reported for display only), and `pruning_score = incentive`.
6. `last_step = head`.

---

## 8. Test plan

| Level | What | Where |
|---|---|---|
| **Unit** | state transitions and every error in §5.1, emission maths (§7) on hand-computed cases, the deterministic clock | `tests/`, all OSes, no SDK |
| **Contract** | `LiteSubstrate` against the SDK: every row of §4 driven through `bt.Client` (reads decode, writes return `ExtrinsicResult`, errors carry the right `ChainError.name` / `.code`) | sdk-extra jobs (Linux, macOS) + Windows wheel workflow |
| **Trace conformance** | run `trace_surface.py` against `LiteSubstrate` instead of the fake. Fails if the workload calls any method or target not implemented, or if the workload doesn't complete (miner served, weights set) | CI |
| **Process model** | `lnl up`, then miner and validator as separate processes, `lnl down`; assert consistent state and **no process left running** (rule b), reusing Spike 3's harness | all OSes |
| **Budgets** | chain + 1 miner + 1 validator peak RSS < **1.5 GB** (estimate ≈ 185 MB); `lnl up` ready < **10 s**; doctor < 150 MB *(exists)* | all OSes |
| **Parity vs Real** | the same scenario through `connect()` with `LNL_MODE=lite` and `LNL_MODE=real`; diff normalised snapshots | Real-mode workflow (Codespace) |

**Parity checks** (Real = the official localnet in a Codespace):

| # | Check | Compare |
|---|---|---|
| P0 | **Golden capture**: for every read in §4, record Real's decoded value and type shape on a fresh subnet; Lite's defaults and shapes are generated from this file | file checked in, refreshed when the pin changes |
| P1 | create subnet | netuid assignment, owner fields, `NetworkAdded` event fields, cost charged |
| P2 | register miner and validator (shielded) | uids, `block_at_registration`, burn charged, `NeuronRegistered` |
| P3 | serve axon | metagraph `axon` string; `ServingRateLimitExceeded` on a too-fast re-serve |
| P4 | set weights: valid, too fast, bad uids, duplicate uids, without a permit | stored row (max-upscaled), `last_update`, exact `ChainError.name` for each failure |
| P5 | metagraph after one tempo | every lifted `Metagraph` field: exact for identities, axons, uids, hotkeys and counts; **reported, not asserted**, for incentive, dividends and emission (§7 is approximate) |
| P6 | reference workload end to end (3 rounds) | it completes on both; scores and weights identical in shape |

Normalisation: block numbers are compared relative to subnet creation, hashes and timestamps
are ignored, and amounts are compared after subtracting fees.

---

## 9. Open items for the build phase

1. ML-KEM-768 keygen for `mev_next_key` (§5.3): pick a vetted implementation and audit it.
2. Does the official localnet need `AddStake` before a validator may `SetWeights` (minimum
   stake, permit)? If so, the reference validator stakes first. P0/P4 answer this.
3. Subnet `start_call` (the SDK reads `InitialStartCallDelay`): whether emissions need it on
   localnet, and whether Lite models it.
4. `SubnetEpochConsensus` decoded shape and Null-mechanism rules (P0).
