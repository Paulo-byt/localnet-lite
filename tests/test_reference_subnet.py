"""Reference subnet: scoring (no SDK) and the miner/validator btauth/1 HTTP exchange (SDK).

The HTTP tests run a real MinerServer on localhost with in-memory dev keys; no chain.
"""

from __future__ import annotations

import json
import random
import urllib.error
import urllib.request

import pytest

from examples.reference_subnet import protocol

# --- protocol (no SDK) -------------------------------------------------------------------


def test_score_correct_fast_slow_wrong() -> None:
    c = [3, 1, 2]
    assert protocol.score(c, [1, 2, 3], 0.0) == 1.0
    assert protocol.score(c, [1, 2, 3], protocol.TIMEOUT_S * 10) == 0.1
    assert protocol.score(c, [3, 2, 1], 0.0) == 0.0
    assert protocol.score(c, None, 0.0) == 0.0


def test_challenge_is_deterministic_per_seed() -> None:
    a = protocol.make_challenge(random.Random(1))
    assert a == protocol.make_challenge(random.Random(1))
    assert len(a) == protocol.CHALLENGE_LEN


# --- HTTP + btauth/1 (needs the SDK) -----------------------------------------------------


@pytest.fixture
def env(monkeypatch, tmp_path):
    bt = pytest.importorskip("bittensor")
    monkeypatch.setenv("LNL_MODE", "lite")
    monkeypatch.setenv("BTCLI_TOKEN_SYMBOLS_CACHE", str(tmp_path / "symbols.json"))
    from examples.reference_subnet import miner, validator
    from localnet_lite.dev_keys import dev_wallet

    alice, bob, charlie = dev_wallet("alice"), dev_wallet("bob"), dev_wallet("charlie")
    server = miner.MinerServer(bob.hotkey.ss58_address).start()
    server.trust({alice.hotkey.ss58_address})
    yield {
        "bt": bt,
        "validator": validator,
        "server": server,
        "alice": alice,
        "bob": bob,
        "charlie": charlie,
    }
    server.stop()


def post(env, signer, receiver: str, body: bytes, sign_body: bytes | None = None) -> int:
    headers = env["bt"].http_auth.sign(
        signer, method="POST", path=protocol.PATH, body=sign_body or body, receiver_ss58=receiver
    )
    req = urllib.request.Request(
        f"http://127.0.0.1:{env['server'].port}{protocol.PATH}",
        data=body,
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_validator_query_gets_sorted_answer(env) -> None:
    bob = env["bob"].hotkey.ss58_address
    values = [5, -2, 9, 0]
    answer, latency = env["validator"].query(
        env["alice"], f"127.0.0.1:{env['server'].port}", bob, values
    )
    assert answer == sorted(values)
    assert protocol.score(values, answer, latency) > 0.1
    assert env["server"].served == 1


def test_unregistered_sender_rejected(env) -> None:
    body = protocol.encode({"values": [2, 1]})
    # charlie isn't trusted: verification can't pick a scheme for it -> 401
    assert post(env, env["charlie"], env["bob"].hotkey.ss58_address, body) == 401
    assert env["server"].served == 0


def test_request_for_another_receiver_rejected(env) -> None:
    body = protocol.encode({"values": [2, 1]})
    assert post(env, env["alice"], env["charlie"].hotkey.ss58_address, body) == 401


def test_tampered_body_rejected(env) -> None:
    signed = protocol.encode({"values": [2, 1]})
    sent = protocol.encode({"values": [9, 9]})
    assert post(env, env["alice"], env["bob"].hotkey.ss58_address, sent, sign_body=signed) == 401


def test_trusted_but_not_registered_is_403(env) -> None:
    # Signature valid (charlie trusted for verification) but not on the allow-list.
    env["bt"].http_auth.configure_verifier(
        env["bob"].hotkey.ss58_address,
        trusted_sender_schemes={
            env["alice"].hotkey.ss58_address: env["bt"].CRYPTO_SR25519,
            env["charlie"].hotkey.ss58_address: env["bt"].CRYPTO_SR25519,
        },
    )
    body = protocol.encode({"values": [2, 1]})
    assert post(env, env["charlie"], env["bob"].hotkey.ss58_address, body) == 403
    assert json.loads(body)["values"] == [2, 1]
