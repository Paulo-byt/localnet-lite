# Architecture (draft, updated after the Phase 1 spikes, 2026-11-29)

Goal: let a subnet developer on an 8 GB laptop (Windows included) run chain + miner + validator
locally, without Docker and without building Rust. Hard rules are in `CLAUDE.md`, decisions in
`DECISIONS.md`, and spike evidence in `SPIKE.md`.

## The three modes

| | **Lite** | **Real** | **Parity** |
|---|---|---|---|
| Chain | Simulated by `lnl-state`, a small Python process | Official subtensor localnet in a GitHub Codespace | Both, one after the other |
| Where | Laptop | Codespace; ports tunnelled to `127.0.0.1:9944/9945` | Laptop drives both |
| SDK backend | `LiteSubstrate`, injected via `Client(substrate=...)` | the SDK's own `RpcSubstrate` (WebSocket) | both |
| Target | ≤ 1.5 GB for chain + 1 miner + 1 validator; up in < 10 s | Behaves exactly like the real chain | A diff report of observable differences |

Docker and Rust are allowed **inside the Codespace** (Real mode), never on the laptop for Lite.

## What the spikes established (details in SPIKE.md)

1. **The v11 SDK has a supported chain seam.** `bittensor.Client(network, substrate=...)`
   accepts any implementation of the `Substrate` protocol (`bittensor/_substrate.py`). Reads
   return *plain decoded values* keyed by pallet/storage name; writes take a composed call and
   return an `ExtrinsicResult`. **Lite never has to deal with SCALE, runtime metadata or
   WebSockets.**
2. **There's no mock to build on.** `MockSubtensor` was removed in v11. Upstream's
   `FakeSubstrate` (a test harness) accepts every write but applies none, and the metagraph
   comes back empty. Lite mode has to *own* the state model.
3. **v11 has no axon/dendrite.** Miners publish ip:port with `ServeAxon`, and miner↔validator
   traffic is the developer's own HTTP (`bittensor.http_auth` signs it). Lite only has to
   simulate the chain.
4. **Registration requires MEV Shield** (`BurnedRegister.mev_shield_required = True`). A backend
   must give out a Shield key (`mev_next_key`) and keep its finalized head up with the chain;
   with both, the SDK's encrypted registration path completes against a fake.
5. **The process model is cheap and correct.** One asyncio state server (~25–29 MB) serving two
   separate client processes (~19–23 MB each) stays consistent under real interleaving, starts
   in under 0.1 s on CI, and leaves nothing running, on Windows, Linux and macOS.
6. **The SDK is cheap too.** `import bittensor` adds about 44 MB; a client process is about
   77 MB. Estimated **chain + miner + validator ≈ 185 MB** before user code, against a 1.5 GB
   budget.
7. **Windows can be served without local Rust,** by a `bittensor-core` wheel built in our CI.
   But the SDK's wallet *file* writes need **Python 3.13 on Windows** (`os.fchmod`).

## Recommended Lite chain architecture

```
 lnl up ───────────► lnl-state  (one process, asyncio, stdlib; pidfile in .lnl/)
                     ├ state: block/finalized head, subnets, neurons (uid, hotkey, coldkey),
                     │        axons, weights / commitments, bonds, stake & balances, alpha pool
                     ├ block clock (0.25 s, as the official localnet) + epoch step
                     │        (Yuma3 and the coinbase ported from the runtime, D12)
                     ├ "calls":  register_network, burned_register, serve_axon, add/remove_stake,
                     │           set_mechanism_weights, commit/reveal, MevShield.submit_encrypted
                     └ "reads":  storage items + runtime APIs the SDK uses
                                 (get_metagraph, …), constants, events
                               ▲  newline-JSON over 127.0.0.1 (Spike 3 protocol)
             ┌─────────────────┴─────────────────┐
 miner process (user code)              validator process (user code)
   bittensor SDK                          bittensor SDK
   └ Client(substrate=LiteSubstrate())    └ Client(substrate=LiteSubstrate())
        decoded reads / composed calls  →  lnl-state;  miner↔validator HTTP is the user's own
```

- **`LiteSubstrate`** (in-process, about 2 MB): implements the `Substrate` protocol by
  forwarding decoded reads and composed calls to `lnl-state`. Its `sign_extrinsic`/`submit`
  are ours, so a Shield "carrier" can be resolved without decrypting anything: the inner call
  is recorded before encryption and applied when the carrier lands. Finality is instant.
- **`lnl-state` owns semantics:** errors use the chain's names (`HotKeyNotRegisteredInSubNet`
  and so on), and `get_metagraph` is computed from real state. Parity mode measures how far
  each field is from Real mode.
- **Injection:** one explicit line, `localnet_lite.connect()` (decided; LITE_CHAIN_SPEC.md §2).
- **Why not a fake WebSocket node on :9944?** It would need SCALE encoding, real runtime
  metadata and RFC-0078 metadata digests just to reach the same decoded values the `Substrate`
  seam gives us directly. It's the higher-fidelity route, but far costlier, and Real mode
  already covers fidelity.
- **Lifecycle:** `lnl up` / `lnl down` own the only long-lived process (rule b).

## Real mode (built; details in REAL_MODE.md)

A compose devcontainer runs the **prebuilt** official localnet image in a Codespace, pinned
to the digest Lite's defaults were captured from. `lnl up --real` creates or resumes one
codespace and runs `gh codespace ports forward 9944:9944 9945:9945` in the background (the
only process it leaves running). `lnl down --real` stops both. The SDK uses its normal
`RpcSubstrate` on the forwarded port. The real localnet has MEV Shield active, so
`BurnedRegister` is shielded. First live run (30 Nov): the node is reachable through the
forward, but shielded registration through the link fails (REAL_MODE.md, Known issues).

## Parity check (built)

A scenario file (`scenarios/*.yaml`) runs through the *same* SDK calls against
`LiteSubstrate` and against `RpcSubstrate` (Real). `lnl parity` then compares each step's
outcome and the resulting chain state: neurons, axons, permits, activity and weights rows.
Emission fields are listed as expected differences (DECISIONS.md D10).

## Decisions since the spikes, and what's still open

Decided (DECISIONS.md D6, D7):
1. **Python 3.13**, so Windows users can create real wallets. In-memory dev keys
   (`localnet_lite.dev_keys`) make the quickstart file-free.
2. **Windows wheel:** published by our CI on GitHub Releases (draft first), with the sdist
   hash check, `SHA256SUMS` and build-provenance attestations. Upstream isn't contacted yet;
   the drafts are `UPSTREAM_PROPOSAL.md` and `UPSTREAM_ISSUE_FCHMOD.md`, plus three for the
   bittensor-core 0.1.24 Windows build: `UPSTREAM_ISSUE_RISC0_SYS_MINMAX.md`,
   `UPSTREAM_ISSUE_RISC0_KECCAK_PATHS.md` and `UPSTREAM_ISSUE_CORE_NO_PROVER_LINK.md`.
3. **Injection:** explicit and one line, `localnet_lite.connect()`, which never patches SDK
   internals. With `LNL_MODE` unset it is the plain SDK client. Design in
   `LITE_CHAIN_SPEC.md` §2.
4. **Read surface:** measured, not guessed. The reference workload's exact `Substrate` calls
   are traced in CI (`LITE_CHAIN_SPEC.md` §4).

Still open: emission fidelity (Lite uses a labelled approximation; Parity reports the gap),
the real per-client cost of `LiteSubstrate` + IPC, and the items in `LITE_CHAIN_SPEC.md` §9.