# DRAFT issue (not sent): bittensor-core without `pq-prover` doesn't link on Windows

> Status: draft for review; not filed.
> Target: [`RaoFoundation/subtensor`](https://github.com/RaoFoundation/subtensor/issues/new)
> (the repository bittensor-core's PyPI page lists), `sdk/bittensor-core-py`.

**Title:** bittensor-core 0.1.24 built without the `pq-prover` feature fails to link on Windows
(unresolved `sys_alloc_aligned`)

**What happens.** Building the 0.1.24 sdist with `--no-default-features --features ledger` (no
local PQ seed-migration prover) on GitHub's `windows-latest` runner (MSVC 14.52, rustc 1.100.1)
compiles, then fails to link:

```
LNK2019: unresolved external symbol sys_alloc_aligned
LNK1120: 1 unresolved externals
```

**Cause.** `risc0-zkvm-platform` 2.2.3, pulled in through `risc0-binfmt` and
`risc0-zkos-v1compat`, declares `sys_alloc_aligned` as an `extern` unless its `export-syscalls`
feature is on. With `pq-prover`, `risc0-zkvm` turns that feature on (through `rust-runtime`),
which defines a host stub. Without `pq-prover` nothing does. Linux linkers drop the unused
reference; MSVC's doesn't.

**Reproduced.** [Windows wheel run 51903357848](https://github.com/Paulo-byt/localnet-lite/actions/runs/51903357848).

**Suggested fix.** Have bittensor-core turn the feature on itself, for example under `host`:

```toml
risc0-zkvm-platform = { version = "2.2.3", features = ["export-syscalls"] }
```

Then a build without `pq-prover` links on Windows. The SDK already handles such a build: its
migration commands report "this bittensor-core build has no local PQ prover".
