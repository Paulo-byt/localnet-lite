# DRAFT (not sent): Proposal to RaoFoundation/subtensor

> Before sending: replace `<SDK>` and `<CORE>` with the versions in DECISIONS.md D5
> (kept out of this file by CLAUDE.md rule c).
> Status: draft for review. Nobody upstream has been contacted, and no issue or PR exists.
> Target: `RaoFoundation/subtensor` (`sdk/bittensor-core-py`, `sdk/python`,
> `.github/workflows/build-core-wheels.yml`).

## Title

Publish `win_amd64` wheels for `bittensor-core`, and fix wallet writes on Windows with Python < 3.13

## Summary

`bittensor` 11.x supports Python 3.10–3.14, but on Windows it can't be installed without a
local Rust + MSVC toolchain. No `bittensor-core` release has ever shipped a Windows wheel
(every release up to `<CORE>`), and `build-core-wheels.yml` builds only manylinux and macOS, with *"an
sdist fallback for everything else (requires a Rust toolchain to build)"*. We built `<CORE>`
for Windows from your PyPI sdist on a GitHub-hosted `windows-latest` runner. It needed two
small build settings, and the result passes an offline smoke test. We also found one
pure-Python Windows bug that blocks wallet creation on Python ≤ 3.12.

## Evidence

- Source: the PyPI sdist `bittensor_core-<CORE>.tar.gz`, sha256 `a7b85e2f…5c07` (checked
  against PyPI), built `--locked` with maturin 1.16.0 on `windows-latest`, stable MSVC Rust.
- Result: `bittensor_core-<CORE>-cp310-abi3-win_amd64.whl`, 5.9 MiB, in a **682 s** cold build
  with no cache.
- Installed with `--only-binary :all:` next to `bittensor==<SDK>` on Windows:
  - Python 3.13: 7/7 checks pass. They cover import, the `.pyd` loading, the
    `//Alice` → `5GrwvaEF…utQY` sr25519 known answer, wallet create and reload without a
    password, sign/verify, and `Balance` arithmetic.
  - Python 3.12: native code passes; wallet creation fails (see change 2).
- The workflow and logs are public: <links to the localnet-lite spike runs>.

## Proposed changes

### 1. Add a Windows job to `build-core-wheels.yml`

Two Windows-specific settings were needed:

- **Vendored OpenSSL needs a native Perl.** `openssl-src`'s `Configure` fails under Git Bash's
  MSYS Perl (`Can't locate Locale/Maketext/Simple.pm`). The runner's Strawberry Perl works:
  `OPENSSL_SRC_PERL: C:/Strawberry/perl/bin/perl.exe` (or run the step under `pwsh`, where
  Strawberry Perl comes first on `PATH`).
- **Run on GitHub-hosted `windows-latest`,** like the existing macOS job. The self-hosted
  fireactions fleet is Linux-only.

Sketch (mirroring the macOS job's style):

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

Because the crate is `abi3-py310`, one wheel covers every supported CPython, as on the other
platforms. The `ledger` default feature built without changes (hidapi's Windows backend).

### 2. Don't call `os.fchmod` where it doesn't exist (`sdk/python/bittensor/keyfiles.py`)

`Keyfile._stage_data` calls `os.fchmod(fd, 0o600)` unconditionally. CPython has `os.fchmod`
on Windows only from **3.13**, so on Windows with Python 3.10–3.12, every keyfile write raises
`AttributeError` and no wallet can be created or saved. Minimal fix:

```python
if hasattr(os, "fchmod"):
    os.fchmod(fd, 0o600)
# else: Windows before Python 3.13. POSIX mode bits don't apply there; the file is
# created by mkstemp (O_EXCL) in the wallet directory and inherits that directory's ACL.
```

How keyfiles should be protected on Windows (relying on the user-profile ACL, or setting an
explicit owner-only ACL) is a security decision for the maintainers. The guard above only
restores the behaviour Python 3.13+ already gets. A test that runs wallet creation on a
`windows-latest` + Python 3.12 runner would catch regressions.

### 3. Ship an sdist whose `Cargo.lock` is already resolved

`cargo build --locked` against the published `<CORE>` sdist fails: *"cannot update the lock
file … because --locked was passed"*. The change cargo makes is cosmetic (one
`[[patch.unused]]` entry, `sc-informant`, changes position), but it stops anyone from doing
a reproducible `--locked` build from the sdist. Running `cargo metadata --locked` for
`sdk/bittensor-core-py` in the release train, before `maturin sdist`, would catch this.

### 4. Pin the `zstd-sys` patch to a commit

The workspace `Cargo.toml` has
`zstd-sys = { git = "https://github.com/gztensor/zstd-sys" }` under `[patch.crates-io]`, with
no `rev`. `bittensor-core` doesn't compile it (`[[patch.unused]]`), but cargo fetches it
during resolution, and only `Cargo.lock` pins it (to `01e299b6…`). Adding a `rev`, as the
neighbouring `zstd-safe` patch already has, keeps resolution reproducible even when the lock
is regenerated.

## What we can offer

We have a working Windows build-and-test workflow and can send a PR for change 1 (and a
test for change 2) if you'd like one.
