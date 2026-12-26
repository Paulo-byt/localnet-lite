# DRAFT issue (not sent): risc0-circuit-keccak doesn't build on Windows

> Status: draft for review; not filed.
> Target: [`risc0/risc0`](https://github.com/risc0/risc0/issues/new) (the `repository` that
> `risc0-circuit-keccak` 4.1.0 declares), `risc0/circuit/keccak/build.rs`.

**Title:** risc0-circuit-keccak 4.1.0: `build.rs` writes unescaped Windows paths into
`include_bytes!`

**What happens.** Building bittensor-core 0.1.24 (which enables risc0-zkvm's `prove` feature)
on GitHub's `windows-latest` runner fails with 40 errors in the generated `zkr_table.rs`:

```
error: unknown character escape: `C`
 --> ...\out/zkr_table.rs:2:22
  |
2 | (include_bytes!("\\?\C:\Users\runneradmin\.cargo\registry\src\...\keccak_lift_14.zkr.xz"), 18207076),
```

**Cause.** `build.rs` canonicalises each `src/prove/keccak_lift_{14..18}.zkr.xz` path and writes
it into a Rust string literal with `Display`:

```rust
writeln!(&mut output, "(include_bytes!(\"{}\"), {size}),", zkr_path.display())
```

On Windows, `std::fs::canonicalize` returns a verbatim path (`\\?\C:\...`), and its backslashes
become string escapes in the generated code.

**Reproduced.** [Windows wheel run 51892055260](https://github.com/Paulo-byt/localnet-lite/actions/runs/51892055260)
(after the min/max workaround in [UPSTREAM_ISSUE_RISC0_SYS_MINMAX.md](UPSTREAM_ISSUE_RISC0_SYS_MINMAX.md)).

**Suggested fix.** Emit the path as a Rust literal with `Debug`, which escapes backslashes:

```rust
writeln!(&mut output, "(include_bytes!({:?}), {size}),", zkr_path)
```
