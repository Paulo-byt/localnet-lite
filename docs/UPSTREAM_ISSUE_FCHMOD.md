# DRAFT issue (not sent): wallet keyfiles can't be written on Windows before Python 3.13

> Status: draft for review; not filed. Replace `<SDK>` with the version in DECISIONS.md D5.
> Target: `RaoFoundation/subtensor`, `sdk/python/bittensor/keyfiles.py`.

**Title:** `Keyfile` writes fail on Windows with Python 3.10–3.12: `os.fchmod` doesn't exist

**What happens.** On Windows with CPython 3.12, `bittensor==<SDK>`, creating any wallet fails:

```python
import bittensor as bt

w = bt.Wallet(name="w", hotkey="h", path=tmpdir)
w.create_new_coldkey(use_password=False, suppress=True)
# AttributeError: module 'os' has no attribute 'fchmod'
```

**Cause.** `Keyfile._stage_data` (`keyfiles.py:172`) calls `os.fchmod(fd, 0o600)`
unconditionally. CPython added `os.fchmod` on Windows only in 3.13, so every keyfile write
raises on Windows with 3.10–3.12, versions the package declares as supported
(`requires-python >=3.10`).

**Reproduced.** On `windows-latest`, with the same `bittensor-core` wheel: Python 3.12 fails as
above; Python 3.13 passes wallet create, reload and sign/verify.

**Suggested fix.**

```python
if hasattr(os, "fchmod"):
    os.fchmod(fd, 0o600)
# else: Windows before Python 3.13. POSIX mode bits don't apply; the file is created by
# mkstemp (O_EXCL) in the wallet directory and inherits that directory's ACL.
```

Whether Windows keyfiles should instead get an explicit owner-only ACL is a security decision
for the maintainers. The guard only restores the behaviour 3.13+ already gets. A
`windows-latest` + Python 3.12 test that creates a wallet would catch regressions.
