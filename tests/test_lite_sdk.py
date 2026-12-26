"""LiteSubstrate through the real SDK, connect(), and trace parity with the real localnet.

Needs the `sdk` extra (skipped without it). Runs in CI's sdk jobs (Linux, macOS) and on
Windows with our published bittensor-core wheel.
"""

from __future__ import annotations

import asyncio
import json
import os

import pytest

bt = pytest.importorskip("bittensor")

from examples.reference_subnet.recording import RecordingSubstrate  # noqa: E402
from examples.reference_subnet.workload import completed, run_workload  # noqa: E402
from localnet_lite import _connect  # noqa: E402
from localnet_lite.dev_keys import dev_wallet  # noqa: E402
from localnet_lite.lite import service  # noqa: E402
from localnet_lite.lite.client import LiteCallBytes, LiteSubstrate  # noqa: E402
from localnet_lite.lite.defaults import load_defaults  # noqa: E402
from localnet_lite.lite.mlkem import is_format_valid  # noqa: E402
from localnet_lite.lite.server import LITE_NETWORK  # noqa: E402

S = bt.storage.SubtensorModule


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    home = tmp_path_factory.mktemp("lnl")
    run, _ = service.up(home, block_time=0.02)
    yield run, home
    service.down(home)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path, chain):
    """Dev keys allowed; any SDK cache write goes to a temp file, never ~/.bittensor."""
    monkeypatch.setenv("LNL_MODE", "lite")
    monkeypatch.setenv("LNL_HOME", str(chain[1]))
    monkeypatch.setenv("BTCLI_TOKEN_SYMBOLS_CACHE", str(tmp_path / "symbols.json"))


def lite(chain) -> LiteSubstrate:
    run, _ = chain
    return LiteSubstrate(run.host, run.port)


def go(coro):
    return asyncio.run(coro)


# --- the reads ---------------------------------------------------------------------------


def test_connect_clock_and_hashes(chain) -> None:
    async def body():
        sub = lite(chain)
        await sub.connect()
        await sub.connect()  # idempotent
        head = await sub.block_number()
        assert await sub.finalized_block_number() >= head  # instant finality
        assert (await sub.block_hash(head)).startswith("0x")
        assert await sub.block_hash(head + 10_000) is None
        assert await sub.block_time() == 0.02
        assert await sub.spec_version() == load_defaults().spec_version
        await sub.close()

    go(body())


def test_a_dropped_connection_is_retried_for_reads_only(chain) -> None:
    """Live run (30 Nov): Windows dropped the local lnl-state connection mid-wait
    ("WinError 64"). Reads reconnect and resend once; a write might already have been
    applied, so it raises instead of resending."""

    async def body():
        sub = lite(chain)
        await sub.connect()
        head = await sub.block_number()
        sub._rw[1].transport.abort()  # the OS drops the connection
        assert await sub.block_number() >= head  # read: reconnected transparently
        sub._rw[1].transport.abort()
        with pytest.raises(bt.RpcConnectionError, match=r"lost the connection.*'advance'"):
            await sub._call("advance", n=1)
        assert await sub.block_number() >= head  # and it recovers afterwards
        await sub.close()

    go(body())


def test_blocks_stream_is_endless(chain) -> None:
    async def body():
        sub = lite(chain)
        seen = []
        async for h in sub.blocks():
            seen.append(h["header"]["number"])
            if len(seen) == 4:
                break
        assert seen == sorted(seen) and len(set(seen)) == 4
        await sub.close()

    go(body())


def test_reads_through_the_client(chain) -> None:
    async def body():
        async with bt.Client(LITE_NETWORK, substrate=lite(chain)) as c:
            # the genesis subnet runs at 100, as on the official localnet (GENESIS_SUBNET_PARAMS)
            assert await c.query(S.Tempo, [1]) == 100
            assert await c.query(S.Tempo, [99]) == load_defaults().subnet["Tempo"]  # default
            assert await c.query(S.SubnetEpochConsensus, [1]) == "Yuma"
            assert dict(await c.query_map(S.TokenSymbol))[1] == "\N{GREEK SMALL LETTER ALPHA}"
            mg = await c.subnets.metagraph(1)
            assert isinstance(mg, bt.Metagraph) and mg.netuid == 1 and len(mg) == 1
            cost = await c.runtime(
                bt.runtime_api.SubnetRegistrationRuntimeApi.get_network_registration_cost, []
            )
            assert cost == load_defaults().network_lock_cost_rao

    go(body())


# --- compose, decode, fees, keys, signing -------------------------------------------------


def test_compose_is_bytes_only_and_decodes(chain) -> None:
    async def body():
        sub = lite(chain)
        call = await sub.compose(bt.calls.SubtensorModule.start_call(netuid=2))
        assert isinstance(call, LiteCallBytes) and not hasattr(call, "module")
        assert len(call.call_hash) == 32
        decoded = await sub.decode_scale("Call", call.data)
        assert decoded["call_module"] == "SubtensorModule"
        assert decoded["call_args"] == [{"name": "netuid", "value": 2}]
        with pytest.raises(NotImplementedError):
            await sub.decode_scale("AccountId", b"x")
        fee = await sub.estimate_fee(bt.calls.SubtensorModule.register_network(hotkey="x"), None)
        assert fee.rao == load_defaults().fees["SubtensorModule.register_network"]
        await sub.close()

    go(body())


def test_mev_key_is_accepted_by_the_sdks_own_mlkem(chain) -> None:
    import bittensor_core

    async def body():
        sub = lite(chain)
        # SDK 11.3.17: (key, the block the key expires at), which the executor checks
        # against the inner extrinsic's era before it signs
        key, expires_at = await sub.mev_next_key()
        assert is_format_valid(key)
        assert expires_at == await sub.block_number() + 2
        assert len(bittensor_core.encrypt_mlkem768(key, b"inner extrinsic")) > 0
        await sub.close()

    go(body())


def test_sign_extrinsic_signs_for_real_and_records(chain) -> None:
    async def body():
        sub = lite(chain)
        kp = dev_wallet("bob").coldkey
        call = bt.calls.SubtensorModule.start_call(netuid=2)
        raw, ext_hash = await sub.sign_extrinsic(call, kp, nonce=3, period=64)
        payload, sig = raw[:-64], raw[-64:]
        assert kp.verify(payload, sig)
        assert sub._signed[ext_hash]["function"] == "start_call"
        assert await sub.account_next_index(kp.ss58_address) >= 0
        await sub.close()

    go(body())


# --- writes: results, exact errors, shield -----------------------------------------------


def test_execute_maps_chain_errors_exactly(chain) -> None:
    async def body():
        owner, miner = dev_wallet("charlie"), dev_wallet("bob")
        async with bt.Client(LITE_NETWORK, substrate=lite(chain)) as c:
            r = await c.execute(bt.RegisterSubnet(), owner)
            assert r.success and r.data["netuid"] >= 2  # executor read NetworkAdded
            netuid = r.data["netuid"]
            r = await c.execute(bt.BurnedRegister(netuid=netuid), miner)  # MEV Shield path
            assert r.success
            mg = await c.subnets.metagraph(netuid)
            assert mg.by_hotkey(miner.hotkey.ss58_address) is not None
            r = await c.execute(bt.ServeAxon(netuid=netuid, ip="127.0.0.1", port=8091), miner)
            assert not r.success and r.error.name == "InvalidIpAddress"
            # the chain's own text, as captured from the official localnet
            assert r.message == "An invalid IP address is passed to the serve function."
            r = await c.execute(bt.ServeAxon(netuid=netuid, ip="127.0.0.2", port=8091), miner)
            assert r.success
            assert (await c.subnets.metagraph(netuid)).by_hotkey(
                miner.hotkey.ss58_address
            ).axon == "127.0.0.2:8091"

    go(body())


def test_unsupported_and_offline(chain) -> None:
    async def body():
        sub = lite(chain)
        with pytest.raises(NotImplementedError, match="sign in-process"):
            await sub.submit_signed(b"")  # LIMITATIONS B8: says what to do instead
        with pytest.raises(NotImplementedError, match="each signer's inner call"):
            sub.multisig_account(["a", "b"], 2)
        with pytest.raises(NotImplementedError):
            await sub.query("SubtensorModule", "NoSuchItem", [1])
        await sub.close()
        dead = LiteSubstrate("127.0.0.1", 1)
        with pytest.raises(bt.RpcConnectionError, match="lnl up"):
            await dead.connect()

    go(body())


# --- connect() -----------------------------------------------------------------------------


def test_connect_unset_is_the_plain_sdk_client(monkeypatch) -> None:
    monkeypatch.delenv("LNL_MODE")
    c = _connect.connect("finney")
    ref = bt.Client("finney")
    assert type(c) is bt.Client and (c.network, c.endpoint) == (ref.network, ref.endpoint)
    assert type(c._substrate) is type(ref._substrate)  # the SDK's own RPC backend
    assert type(_connect.connect()) is bt.Client and _connect.connect().network == ref.network
    assert isinstance(_connect.connect_blocking("finney"), bt.Subtensor)


def test_connect_lite_real_and_unknown(monkeypatch, chain) -> None:
    c = _connect.connect("finney")  # LNL_MODE=lite wins over the argument
    assert isinstance(c._substrate, LiteSubstrate) and c.network == LITE_NETWORK != "local"
    assert c._substrate.port == chain[0].port
    assert isinstance(_connect.connect_blocking(), bt.Subtensor)
    monkeypatch.setenv("LNL_MODE", "real")
    monkeypatch.setenv("LNL_REAL_ENDPOINT", "ws://127.0.0.1:9955")
    r = _connect.connect()
    assert r.endpoint == "ws://127.0.0.1:9955"
    monkeypatch.setenv("LNL_MODE", "lit")
    with pytest.raises(ValueError, match="unknown LNL_MODE"):
        _connect.connect()


def test_connect_lite_without_a_running_chain(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LNL_HOME", str(tmp_path / "nowhere"))
    with pytest.raises(RuntimeError, match="lnl up"):
        _connect.connect()


# --- trace parity with the official localnet ---------------------------------------------

CLOCK = {"blocks", "block_number"}  # pure clock reads: their count depends on timing


def normalise(seq) -> list[str]:
    return [" | ".join(x) for x in seq if x[0] not in CLOCK]


def test_trace_parity_with_the_real_localnet(chain) -> None:
    """The reference workload's Substrate calls on Lite equal the official localnet's.

    Reference: the sequence capture_localnet.py recorded against the official image
    (src/localnet_lite/defaults/localnet_capture.json). Only clock reads are dropped,
    because how often the SDK reads the head depends on block timing.
    """
    real = json.loads(_real_capture_path().read_text(encoding="utf-8"))
    assert real["workload"]["completed"]

    async def body():
        rec = RecordingSubstrate(lite(chain))
        client = bt.Client(LITE_NETWORK, substrate=rec)
        owner, miner = dev_wallet("charlie"), dev_wallet("bob")
        async with client:
            out = await run_workload(
                client, owner=owner, miner_w=miner, validator_w=owner, recorder=rec
            )
            rec.recording = False  # the capture stops recording before close, too
        return out, rec

    out, rec = go(body())
    assert completed(out), out
    lite_seq, real_seq = normalise(rec.sequence), normalise(real["workload"]["sequence"])
    if lite_seq != real_seq:
        import difflib

        diff = "\n".join(difflib.unified_diff(real_seq, lite_seq, "real", "lite", lineterm=""))
        pytest.fail(f"Lite's call sequence differs from the official localnet's:\n{diff}")


def _real_capture_path():
    from importlib import resources

    return resources.files("localnet_lite") / "defaults" / "localnet_capture.json"


def test_connect_lite_keeps_the_sdk_cache_out_of_home(monkeypatch, chain) -> None:
    """Without an explicit setting, Lite mode points the SDK's token-symbol cache into
    the state dir, so Client.connect never writes ~/.bittensor."""
    monkeypatch.delenv("BTCLI_TOKEN_SYMBOLS_CACHE")
    _connect.connect()
    path = os.environ["BTCLI_TOKEN_SYMBOLS_CACHE"]
    assert os.path.dirname(path) == str(chain[1].resolve())


def test_commitments_through_the_sdk(chain) -> None:
    """Phase 8 B: a subnet's miner publishes a commitment (legacy, hotkey-signed, as SDK v10
    subnets do; and a channel commitment, coldkey-signed, the v11 intent), and validators
    read them back through the SDK's own reads and metagraph."""

    async def body():
        owner, miner = dev_wallet("dave"), dev_wallet("bob")  # each test pays a doubled lock
        async with bt.Client(LITE_NETWORK, substrate=lite(chain)) as c:
            netuid = (await c.execute(bt.RegisterSubnet(), owner)).data["netuid"]
            assert (await c.execute(bt.BurnedRegister(netuid=netuid), miner)).success
            hot = miner.hotkey.ss58_address
            info = {"fields": [{"Raw13": b"model-v1@8091"}]}
            call = bt.calls.Commitments.set_commitment(netuid, info)
            r = await c.submit_call(call, miner, signer="hotkey", shielded=False)
            assert r.success, r.message
            got = await c.identity.commitment(netuid, hot)
            assert got.data == "model-v1@8091"
            every = await c.subnets.commitments(netuid)
            assert every[hot].data == "model-v1@8091"
            r = await c.execute(bt.SetChannelCommitment(netuid=netuid, channel=3, data="ep"), miner)
            assert r.success, r.message
            chan = await c.identity.channel_commitment(netuid, 0, 3, hot)
            assert chan.data == "ep"
            assert await c.identity.commit_burn(netuid, 0, 3) is None  # no burn configured
            r = await c.submit_call(
                bt.calls.Commitments.set_commitment(netuid, info), owner, signer="hotkey"
            )
            assert r.success  # the owner hotkey is registered (uid 0) too

    go(body())


def test_storage_exists_map_has_entries_and_estimate_weight(chain) -> None:
    """Phase 8 B: answered from Lite's state, and weights from the official localnet."""

    async def body():
        owner = dev_wallet("ferdie")
        sub = lite(chain)
        async with bt.Client(LITE_NETWORK, substrate=sub) as c:
            netuid = (await c.execute(bt.RegisterSubnet(), owner)).data["netuid"]
            hot = owner.hotkey.ss58_address
            assert await sub.storage_exists("SubtensorModule", "Owner", [hot])
            nobody = "5Hpm9fq3W3dQgwWpAwDS2ZHKAdnk86QRCu7iX4GnmDxycrte"  # never registered here
            assert not await sub.storage_exists("SubtensorModule", "Owner", [nobody])
            assert await sub.storage_exists("SubtensorModule", "Tempo", [netuid])
            assert not await sub.storage_exists("SubtensorModule", "Tempo", [4000])
            assert not await sub.map_has_entries(
                "SubtensorModule", "TimelockedWeightCommits", [netuid]
            )
            assert await sub.map_has_entries("SubtensorModule", "Uids", [netuid])
            w = await c.estimate_weight(bt.calls.SubtensorModule.start_call(netuid), address=hot)
            assert w["ref_time"] > 0 and w["proof_size"] > 0  # as the localnet reported it
            for call in (  # every call Lite's users submit has the localnet's declared weight
                bt.calls.SubtensorModule.serve_axon(netuid, 0, 0, 0, 4, 0, 0, 0),
                bt.calls.SubtensorModule.set_mechanism_weights(netuid, 0, [0], [65535], 0),
                bt.calls.Commitments.set_commitment(netuid, {"fields": []}),
            ):
                w = await c.estimate_weight(call, address=hot)
                assert w["ref_time"] > 0 and w["proof_size"] > 0
            with pytest.raises(NotImplementedError, match=r"weights\.json"):
                await c.estimate_weight(bt.calls.Balances.transfer_all(hot, False), address=hot)
        await sub.close()

    go(body())


def test_a_pool_refusal_reads_as_the_captured_one() -> None:
    """Lite's pool refusal goes through the SDK's own parser and matches what localnet v602
    answered a weights call from a neuron without a permit (capture, q1_weights_and_stake)."""
    from importlib.resources import files

    from localnet_lite.lite.client import pool_error

    capture = json.loads(
        files("localnet_lite.defaults").joinpath("localnet_capture.json").read_text("utf-8")
    )
    captured = capture["questions"]["q1_weights_and_stake"]["no_stake"]
    err = pool_error(255, "NeuronNoValidatorPermit")
    assert err.name == captured["error_name"] == "BadRequest"
    assert str(err.code) == captured["error_code"] and err.message == captured["message"]
    r = bt.ExtrinsicResult(success=False, message=err.message, error=err)
    assert r.fee is None and list(r.events or []) == captured["events"] == []
