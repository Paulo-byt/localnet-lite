# DRAFT (not sent): Proposal to RaoFoundation/subtensor

> Status: draft for review. Nobody upstream has been contacted, and no issue or PR exists.
> Before sending, replace `<SDK>` and `<CORE>` with the versions in DECISIONS.md D5 (kept out
> of this file by CLAUDE.md rule c). The `os.fchmod` bug is a separate, smaller issue:
> [UPSTREAM_ISSUE_FCHMOD.md](UPSTREAM_ISSUE_FCHMOD.md).
> Target: `RaoFoundation/subtensor` (`.github/workflows/build-core-wheels.yml`, the release
> train that builds the `bittensor-core` sdist, and the workspace `Cargo.toml`).

## Title

Publish `win_amd64` wheels for `bittensor-core`, and make its sdist reproducibly buildable

## Summary

`bittensor` 11.x supports CPython 3.10–3.14, but Windows users can't install it without a
local Rust + MSVC toolchain: no `bittensor-core` release has ever shipped a Windows wheel.
`build-core-wheels.yml` builds manylinux and macOS, plus *"an sdist fallback for everything
else (requires a Rust toolchain to build)"*. We build `<CORE>` for Windows from your published
PyPI sdist on GitHub-hosted `windows-latest`, so there is a working reference to copy (below).
Along the way we hit two small issues in the sdist itself (b, c) that affect anyone building
from source on any platform.

## (a) Windows wheels

### Reference implementation

Our public workflow `.github/workflows/windows-wheel.yml` in Paulo-byt/localnet-lite builds,
tests and attests the wheel:

| Step | What it does |
|---|---|
| Fetch | Downloads the PyPI sdist and refuses to build unless its sha256 matches both our lockfile and PyPI's JSON API |
| Build | `uv build --wheel` (PEP 517 → maturin 1.16.0, `--locked`), stable MSVC Rust, on GitHub-hosted `windows-latest` |
| Test | Installs with `--only-binary :all:` next to `bittensor==<SDK>` on CPython 3.13, then runs an offline smoke test: `.pyd` loads, `//Alice` → `5GrwvaEF…utQY` known-answer sr25519 check, wallet create/reload, sign/verify |
| Attest | `actions/attest-build-provenance` on the wheel; `gh attestation verify` in the test job |

Results: `bittensor_core-<CORE>-cp310-abi3-win_amd64.whl`, 5.9 MiB, **682 s** cold build (no
cache), all smoke checks passing on 3.13. One abi3 wheel covers every supported CPython, as on
your other platforms. The `ledger` default feature built without changes.

### What it takes in `build-core-wheels.yml`

One Windows-specific setting is needed: **vendored OpenSSL needs a native Perl.**
`openssl-src`'s `Configure` fails under Git Bash's MSYS Perl (`Can't locate
Locale/Maketext/Simple.pm`). The runner's Strawberry Perl works:
`OPENSSL_SRC_PERL: C:/Strawberry/perl/bin/perl.exe` (or run the step under `pwsh`, where
Strawberry Perl comes first on `PATH`). The self-hosted fireactions fleet is Linux-only, so
this job would use GitHub-hosted `windows-latest`, like your macOS job.

```yaml
  windows:
    name: Windows x86_64
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@<sha>
      - name: Install pinned toolchain
        run: rustup show   # honours rust-toolchain.toml
      - uses: PyO3/maturin-action@<sha>
        env:
          OPENSSL_SRC_PERL: C:/Strawberry/perl/bin/perl.exe
        with:
          target: x86_64-pc-windows-msvc
          args: --release --locked -m sdk/bittensor-core-py/Cargo.toml --out dist
      - uses: actions/upload-artifact@<sha>
        with:
          name: ${{ inputs.artifact-prefix }}-windows-x86_64
          path: dist/*.whl
```

## (b) The sdist's `Cargo.lock` drifts from its `Cargo.toml`

`cargo build --locked` against the published `<CORE>` sdist fails:

```
error: cannot update the lock file .../bittensor_core-<CORE>/Cargo.lock because --locked was passed
```

What cargo wants to change is cosmetic: one `[[patch.unused]]` entry (`sc-informant
0.50.0`) moves position, with no version or commit changes (full diff available). But the
consequence isn't cosmetic: nobody can do a reproducible, `--locked` build from the sdist
without first letting cargo rewrite the lockfile, which is exactly the step `--locked` exists
to forbid. Running `cargo metadata --locked --manifest-path sdk/bittensor-core-py/Cargo.toml`
in the release train, before packaging the sdist, would catch this; re-running `cargo
metadata` and committing the result fixes it.

## (c) The `zstd-sys` fork isn't pinned to a commit

The workspace `Cargo.toml` patches crates.io with two forks on a personal account:

```toml
[patch.crates-io]
zstd-sys = { git = "https://github.com/gztensor/zstd-sys" }                                     # no rev
zstd-safe = { git = "https://github.com/gztensor/zstd-safe", rev = "42cc34ef6abe5d35d982f6afefb5d7e4e69f5f18" }
```

`bittensor-core` doesn't compile either (both appear only under `[[patch.unused]]`), but
cargo **fetches** both during resolution, and `zstd-sys` follows whatever that fork's default
branch points at. Only `Cargo.lock` pins it (to `01e299b6ce8d08af5a3429f7ceb956f8355cf1aa`), so
any lock regeneration, including the one forced by (b), resolves against a moving branch on
an account outside the org. Adding `rev = "01e299b6…"`, as the neighbouring `zstd-safe` patch
already has, keeps resolution reproducible.

## What we can offer

We can send a PR for (a), and for (b) a CI check, if you'd like one.
