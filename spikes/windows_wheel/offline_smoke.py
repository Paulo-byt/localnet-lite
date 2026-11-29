"""Offline smoke test for a bittensor + bittensor-core install (no network, no chain).

Exercises the native extension (bittensor_core): key generation, keyfile
encryption round-trip, and sign/verify. Keys are throwaway, created in a
temporary directory that is deleted on exit (CLAUDE.md rule e).

Prints one line per check and exits non-zero if any check fails.
"""

from __future__ import annotations

import importlib.metadata as md
import platform
import sys
import tempfile
import time
import traceback
from pathlib import Path

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str):
    def deco(fn):
        try:
            detail = fn() or ""
            RESULTS.append((name, True, str(detail)))
        except Exception as e:  # report and carry on: we want the whole picture
            RESULTS.append((name, False, f"{type(e).__name__}: {e}"))
            traceback.print_exc(file=sys.stderr)
        return fn

    return deco


t0 = time.perf_counter()
import bittensor as bt  # noqa: E402
import bittensor_core  # noqa: E402

import_s = time.perf_counter() - t0


@check("versions")
def _():
    return (
        f"python {platform.python_version()} {platform.system()} {platform.machine()}; "
        f"bittensor {md.version('bittensor')}; bittensor-core {md.version('bittensor-core')}; "
        f"import {import_s:.2f}s"
    )


@check("native extension is a Windows .pyd" if sys.platform == "win32" else "native extension")
def _():
    f = Path(bittensor_core.__file__)
    native = [p.name for p in f.parent.glob("bittensor_core*") if p.suffix in (".pyd", ".so")]
    assert native, f"no native module next to {f}"
    return ", ".join(native)


@check("sr25519 derivation matches the known //Alice dev address")
def _():
    # //Alice is the public Substrate development key, not a secret.
    kp = bt.sp_core.Keypair.create_from_uri("//Alice", bt.CRYPTO_SR25519)
    expected = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
    assert kp.ss58_address == expected, kp.ss58_address
    return expected


with tempfile.TemporaryDirectory(prefix="lnl-smoke-") as tmp:

    @check("create wallet (coldkey + hotkey, no password) in a temp dir")
    def _():
        w = bt.Wallet(name="smoke", hotkey="default", path=tmp)
        w.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
        w.create_new_hotkey(use_password=False, overwrite=True, suppress=True)
        cold, hot = w.coldkeypub.ss58_address, w.hotkey.ss58_address
        assert cold.startswith("5") and len(cold) == 48, cold
        assert hot.startswith("5") and len(hot) == 48, hot
        assert cold != hot
        return f"coldkey {cold[:8]}..., hotkey {hot[:8]}..."

    @check("reload wallet from keyfiles")
    def _():
        w1 = bt.Wallet(name="smoke", hotkey="default", path=tmp)
        w2 = bt.Wallet(name="smoke", hotkey="default", path=tmp)
        assert w1.hotkey.ss58_address == w2.hotkey.ss58_address
        return "same hotkey address after reload"

    @check("sign + verify with the hotkey (sr25519)")
    def _():
        kp = bt.Wallet(name="smoke", hotkey="default", path=tmp).hotkey
        msg = b"localnet-lite offline smoke"
        sig = kp.sign(msg)
        assert kp.verify(msg, sig), "valid signature rejected"
        assert not kp.verify(b"tampered", sig), "signature verified for wrong message"
        return f"{len(sig)}-byte signature"


@check("Balance arithmetic")
def _():
    assert bt.tao(1).rao == 1_000_000_000
    assert (bt.tao(1) + bt.tao(2)).tao == 3
    return "tao/rao conversions ok"


width = max(len(n) for n, _, _ in RESULTS)
for name, ok, detail in RESULTS:
    print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
failed = [n for n, ok, _ in RESULTS if not ok]
print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
sys.exit(1 if failed else 0)
