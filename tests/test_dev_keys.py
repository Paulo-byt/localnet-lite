"""In-memory dev keys. The guard tests run everywhere; key tests need the `sdk` extra
and are skipped without it (they run in CI's sdk jobs and in the Windows wheel workflow).
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from localnet_lite import dev_keys
from localnet_lite.dev_keys import DevKeysNotAllowed, dev_uri, dev_wallet

ALICE = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"  # public Substrate dev account
BOB = "5FHneW46xGXgs5mUiveU4sbTyGBzmstUspZC92UhjJM694ty"


# --- guard and naming (no SDK needed) -------------------------------------------------


@pytest.mark.parametrize("mode", [None, "", "finney", "prod"])
def test_refuses_outside_lite_or_real(monkeypatch, mode) -> None:
    if mode is None:
        monkeypatch.delenv("LNL_MODE", raising=False)
    else:
        monkeypatch.setenv("LNL_MODE", mode)
    with pytest.raises(DevKeysNotAllowed, match="LNL_MODE=lite or LNL_MODE=real"):
        dev_wallet("alice")


def test_refusal_happens_before_importing_the_sdk(monkeypatch) -> None:
    monkeypatch.delenv("LNL_MODE", raising=False)
    monkeypatch.setitem(sys.modules, "bittensor", None)  # any import would now fail
    with pytest.raises(DevKeysNotAllowed):
        dev_wallet("bob")


@pytest.mark.parametrize(("name", "uri"), [("alice", "//Alice"), (" Bob ", "//Bob")])
def test_dev_uri(name, uri) -> None:
    assert dev_uri(name) == uri


def test_unknown_name_rejected() -> None:
    with pytest.raises(ValueError, match="unknown dev account"):
        dev_uri("mallory")


# --- keys (need the SDK) ---------------------------------------------------------------


@pytest.fixture
def sdk(monkeypatch, tmp_path):
    bt = pytest.importorskip("bittensor")
    monkeypatch.setenv("LNL_MODE", "lite")
    # Point every place a wallet could be written at an empty temp dir.
    for var in ("HOME", "USERPROFILE", "BT_WALLET_PATH"):
        monkeypatch.setenv(var, str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return bt


def test_known_dev_addresses(sdk) -> None:
    assert dev_wallet("alice").coldkey.ss58_address == ALICE
    assert dev_wallet("bob").coldkey.ss58_address == BOB


def test_hotkey_is_distinct_and_deterministic(sdk) -> None:
    a1, a2 = dev_wallet("alice"), dev_wallet("alice")
    assert a1.hotkey.ss58_address == a2.hotkey.ss58_address
    assert a1.hotkey.ss58_address != a1.coldkey.ss58_address
    assert a1.coldkeypub.ss58_address == ALICE


def test_is_an_sdk_keyed_wallet_and_signs(sdk) -> None:
    w = dev_wallet("alice")
    assert isinstance(w, sdk.KeyedWallet)
    signer = sdk.resolve_signer(w, "hotkey")
    msg = b"localnet-lite dev keys"
    sig = signer.sign(msg)
    assert w.hotkey.verify(msg, sig)


def test_no_files_written(sdk, tmp_path) -> None:
    w = dev_wallet("charlie")
    w.hotkey.sign(b"x")
    repr(w)
    assert os.listdir(tmp_path) == []


def test_repr_has_no_secrets(sdk) -> None:
    r = repr(dev_wallet("alice"))
    assert ALICE in r
    assert "seed" not in r.lower() and "private" not in r.lower()


def test_allow_any_network_escape_hatch(sdk, monkeypatch) -> None:
    monkeypatch.delenv("LNL_MODE", raising=False)
    assert dev_wallet("alice", allow_any_network=True).coldkey.ss58_address == ALICE


def test_module_does_not_import_sdk_at_import_time() -> None:
    code = "import sys, localnet_lite.dev_keys; print('bittensor' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
    assert dev_keys.DEV_NAMES[0] == "alice"
