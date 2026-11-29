# Architecture (draft, Phase 0, 2026-11-29)

Goal: let a subnet developer on an 8 GB laptop (Windows included) run chain + miner + validator
locally, without Docker and without building Rust. Hard rules are in `CLAUDE.md`; evidence is in
`DECISIONS.md`.

## The three modes

| | **Lite** | **Real** | **Parity** |
|---|---|---|---|
| Chain | Simulated by `lnl-state`, a small Python process | Official subtensor localnet in a GitHub Codespace | Both, one after the other |
| Where | Laptop | Codespace; ports tunnelled to `127.0.0.1:9944/9945` | Laptop drives both |
| Needs | Python 3.12 + uv | GitHub account, Codespaces quota, `gh` CLI | Both |
| Target | ≤ 1.5 GB for chain + 1 miner + 1 validator; up in < 10 s | Behaves exactly like the real chain | A diff report of observable differences |

Docker and Rust are allowed **inside the Codespace** (Real mode), never on the laptop for Lite.

## Lite mode process model

```
 lnl up ─────────────► lnl-state            (only long-lived process; pidfile in .lnl/)
                       ├ chain state: subnets, neurons, stake, weights, commitments
                       ├ block clock (real-time ~12 s, or fast-forward)
                       └ API on 127.0.0.1 (protocol TBD: Q3)
                                ▲                         ▲
                     subtensor calls                subtensor calls
                                │                         │
 lnl run -- python miner.py ─► miner ◄─── axon/dendrite ───► validator ◄─ lnl run -- python validator.py
                              (shim)    (real SDK HTTP,      (shim)
                                         untouched)
 lnl down ───────────► stops lnl-state, removes pidfile; nothing else is left running
```

- **One shared state server, several client processes.** Miners and validators are ordinary
  user processes. Only their *chain* calls are redirected; miner↔validator networking stays
  the real SDK code path.
- **Shim injection** (candidate): `lnl run` sets an env var plus a `sitecustomize` on
  `PYTHONPATH`, which points the SDK's subtensor client at `lnl-state`. User code is unchanged.
- **Lifecycle:** `lnl run` children die with their parent. `lnl up` is the only command
  allowed to leave a process behind (CLAUDE.md rule b).
- **Budget split (to validate):** `lnl-state` ≤ 150 MB; each SDK process ≤ ~600 MB.

## Real mode (outline)

A devcontainer config starts the official localnet image in a Codespace. `lnl real up` runs
`gh codespace ports forward 9944:9944 9945:9945` in the foreground. The SDK points at
`ws://127.0.0.1:9944` exactly as it would for a local node.

## Parity check (outline)

A scenario file (register → serve → set weights → advance N blocks → read metagraph) runs
against Lite, then Real. Both runs record normalised snapshots (metagraph, balances, extrinsic
results), and `lnl parity` diffs them with per-field tolerances.

## Open questions for the Phase 1 spike

1. **Q1. The SDK on native Windows (blocking).** `bittensor` 11.x requires `bittensor-core`,
   which has no Windows wheel (D2). Without one, a Windows user's miner and validator can't
   `import bittensor`. Options: (a) build Windows wheels of `bittensor-core` in our own CI and
   distribute them (a trust and maintenance burden for a crypto/key library); (b) send upstream
   a PR adding a Windows target to `build-core-wheels.yml`; (c) run the SDK processes under
   WSL2 (present on the dev machine, but the VM's memory counts against the budget);
   (d) accept a one-off Rust plus MSVC build for the SDK, which contradicts the pitch.
2. **Q2. What does v11 offer for mocking?** The v11 package has no `mock` module. Its tests use
   `sdk/python/tests/harness/fake_node.py` and `fake_substrate.py`. What layer do they fake,
   and can we reuse them?
3. **Q3. Where should the shim cut in?** (a) At the Python `Subtensor` (sync and async) method
   level, which is a small surface but couples us to SDK internals; or (b) at the WebSocket
   JSON-RPC level, a fake node on :9944, which means zero user-side shim but needs SCALE
   encoding, runtime metadata and runtime-API calls. Does the SDK verify the metadata digest
   (RFC-0078, in `bittensor-core`), which would force us to serve real metadata?
4. **Q4. Can calls be shimmed across processes reliably?** Check sync vs async clients, call
   ordering, block-time semantics and concurrency between miner and validator writes.
5. **Q5. The real memory cost of `import bittensor` in 11.3.7,** measured on Linux/macOS since
   it can't be installed here. This decides whether 1.5 GB is achievable at all.
6. **Q6. Minimum chain features for a useful Lite mode:** registration, serve axon, set or
   commit-reveal weights, metagraph, emissions. Should Yuma consensus be exact or simplified?
7. **Q7. Wallets:** generate throwaway keys at runtime, outside the repo, and never persist
   them in the project tree (rule e).
8. **Q8. Real mode logistics:** `gh` isn't installed on the dev machine; we also need a
   prebuilt localnet image (no Rust build in the Codespace either, for start-up time), plus the
   Codespace machine size, cost and idle timeout.
