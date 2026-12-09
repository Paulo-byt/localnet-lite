# Testing a subnet with pytest

Localnet Lite ships a pytest plugin. Install `localnet-lite[sdk]` in your project and your
tests get a Lite chain **inside the test process**: no `lnl up`, no Docker, no socket. The
plugin registers itself (entry point `pytest11`), so you don't need a conftest.

```python
import bittensor as bt


def test_my_miner_earns(lite_chain, lite_client, dev_wallet):
    owner, miner = dev_wallet("charlie"), dev_wallet("bob")
    net = int(lite_client.execute(bt.RegisterSubnet(), owner).data["netuid"])
    lite_client.execute(bt.StartCall(netuid=net), owner).raise_for_failure()
    lite_client.execute(bt.BurnedRegister(netuid=net), miner).raise_for_failure()

    lite_chain.advance(101)  # past the weights rate limit
    lite_client.execute(bt.SetWeights(netuid=net, uids=[1], weights=[1.0]), owner)
    lite_chain.warp(20)  # two epochs, every block run

    assert lite_client.subnets.metagraph(net).neurons[1].incentive == 1.0
    print(lite_chain.why(1, net))  # what `lnl why 1` prints
```

`lnl new subnet` writes a test like this for the subnet it creates:
`tests/test_on_chain.py` runs the owner, the miner and the validator on a `lite_chain`,
and checks that the miner earns after two epochs.

## The fixtures

| Fixture | What it is |
|---|---|
| `lite_chain` | A fresh Lite chain in this process (`LiteChain`), stopped when the fixture ends. |
| `lite_client` | A `bt.Subtensor` on `lite_chain`. Blocking in a plain test; `await lite_client` (or `async with`) in an async one. |
| `dev_wallet` | `dev_wallet("bob")` gives the dev account //Bob (default //Alice). These keys are public; use them on local chains only. |

`lite_chain` helpers:

| Helper | Does |
|---|---|
| `lite_chain.warp(n)` | Fast-forwards `n` blocks, running every block, as `lnl warp n` does. Returns the summary. |
| `lite_chain.why(uid, netuid=None, block=None, mechanism=None)` | Explains the neuron's incentive, dividends and emission in an epoch, as `lnl why` does. Returns the `--json` dict; `str()` of it is the text `lnl why` prints, `.detail()` the `--detail` text. |
| `lite_chain.advance(n)` | Makes `n` blocks now. |
| `lite_chain.head` | The current block. |
| `lite_chain.client()` | An async `bt.Client` on the chain (`async with lite_chain.client() as c:`). |
| `lite_chain.subtensor()` | Another `bt.Subtensor` on the chain. |
| `lite_chain.call(op, **args)` | Any lnl-state operation directly (advanced). |

Several clients can share one chain: a miner's client and a validator's client in the same
test see the same blocks and state.

## Blocks on demand

By default the chain has no clock. Each transaction makes its own block (as Lite always
does), and a wait for a block makes that block at once. So waiting 100 blocks for the
weights rate limit, or two epochs, takes milliseconds, and a test gives the same result on
every run, on every machine.

One thing still runs on real time: the drand beacon behind commit-reveal. With commit-reveal
on, a block waits (up to 30 s) for the drand pulses that pending commits name, so a commit
is revealed at the block it would be on a chain whose beacon keeps up. That needs the
internet, as commit-reveal on Lite always does (LIMITATIONS B6). Offline, the commits are
dropped instead, as on Lite's clock.

To run a clock instead (blocks every `n` seconds, as `lnl up` does):

```ini
# pytest.ini (or [tool.pytest.ini_options] in pyproject.toml)
[pytest]
lite_block_time = 0.25
```

or per test, `@pytest.mark.lite_chain(block_time=0.25)`.

## Scope

`lite_chain` is a new chain per test by default. For a chain shared across a module or the
whole session (faster when tests build on each other, but they then see each other's
state):

```ini
[pytest]
lite_chain_scope = module      # function (default), class, module, package or session
```

## A mainnet subnet in a test

```python
import pytest


@pytest.mark.lite_chain(fork="sn64.json.gz", commit_reveal=False)
def test_on_a_copy_of_subnet_64(lite_chain):
    assert lite_chain.fork_info["replay_exact"]
    print(lite_chain.why(21, 64))
```

`fork=` takes a file from `lnl fork capture` ([FORK.md](FORK.md)); the package ships the
subnet 64 capture as `lnl fork load --sample` uses it.

## Without pytest

The same chain works anywhere:

```python
import localnet_lite

async with localnet_lite.connect(in_process=True) as client:  # a fresh chain
    ...

from localnet_lite.lite.inprocess import LiteChain

with LiteChain() as chain:
    sub = chain.subtensor()
    ...
```

`connect(in_process=True)` ignores `LNL_MODE`. It makes its chain when it connects and
stops it when it closes. `block_time=`, `fork=` and `commit_reveal=` go to that chain, and
`chain=` shares an existing `LiteChain`.

## How it compares with `lnl up`

In-process mode runs the same code as `lnl up`'s server: the server's request handler, on
an event loop of its own on one thread, with the same clock and drand worker. Every request
and result goes through the same wire encoding as over the socket, so your code sees the
same values in both modes.

- **Same results:** CI runs every shipped scenario both ways, on Linux, Windows and macOS,
  and checks that every step and every observed value is equal
  (`tests/test_inprocess.py::test_in_process_equals_server_mode`).
- **Speed and memory:** `tools/inprocess_bench.py` runs each scenario both ways, each
  in a fresh process, and CI prints the table in each OS's job summary ("In-process
  against server mode"). On the laptop (Windows 11, 8 GB):

| | Server mode (`lnl up`) | In-process |
|---|---|---|
| All 6 scenarios | 17.2 s | 7.0 s (2.5x faster) |
| Without commit-reveal (5 scenarios, drand-bound one excluded) | 2.1 to 3.1 s each | 0.5 to 0.7 s each |
| Peak memory (sampled, process tree) | about 112 MB in 2 processes | about 65 MB in 1 process |

The commit-reveal scenario is bound by the drand beacon's 3 s rounds in both modes (5.1 s
against 4.0 s). The times exclude starting Python and importing the SDK.

## What it doesn't do

- Lite's limits apply as they do with `lnl up` ([LIMITATIONS.md](LIMITATIONS.md)).
- `lnl top`, `lnl why` and `lnl warp` on the command line talk to `lnl up`'s chain, not to
  an in-process one; use the helpers above instead.
- Real mode can't be in-process: it is a real node in a codespace.
