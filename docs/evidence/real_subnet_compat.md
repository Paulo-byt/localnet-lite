# Real subnets on Lite (readiness A3, 3 Dec)

What happens when an existing open-source subnet's own code runs on Lite through
`localnet_lite.connect()`, changing as little of it as possible. Both checks run on every
push (CI job `subnet-compat` in `.github/workflows/ci.yml`), at pinned commits.

## 1. The official subnet template: can't start on SDK v11, with or without Lite

- **Repository:** `RaoFoundation/bittensor-subnet-template` (formerly `opentensor/`),
  archived, pinned at `539b77c30d60dea236ab1c48a3bde7f495caf516`.
- **Its README:** "This template targets the legacy Bittensor SDK (v10) and its
  Axon/Dendrite/Synapse networking stack, which was removed in Bittensor 11. It will not
  work with current releases."
- **Checked against the SDK this repository pins (11.3.7)**, by `tools/compat/template_on_v11.py`.
  Every `bt.*` name the template uses:

| `bt.` name | In v11? | Used in |
|---|---|---|
| `axon`, `dendrite`, `Synapse`, `StreamingSynapse` | missing | its miner, validator and protocol base classes |
| `logging`, `defaults` | missing | config and logging |
| `MockSubtensor`, `MockWallet`, `AxonInfo`, `NeuronInfo`, `TerminalInfo` | missing | its mocks and tests |
| `subtensor`, `metagraph`, `wallet`, `config` | present | |

- **Result:** `import template.protocol` raises the SDK's own `AttributeError`:
  "bittensor.Synapse was removed in v11 — v11 has no miner/validator networking stack
  (axon/dendrite/synapse) ...". The template fails before any chain call, so there is
  nothing Lite could do. Running it would mean rewriting its networking layer on v11's
  `ServeAxon` and signed HTTP, which is what `lnl new subnet` already gives you.

## 2. Desearch (SN22): its validator's chain code runs on Lite

- **Repository:** `Desearch-ai/subnet-22`, a mainnet subnet on SDK v11 (it pins
  `bittensor==11.1.0`; this repository pins 11.3.7, so it runs on 11.3.7). Pinned at
  `dfc0af5a58c5743ab08e305dda5c3c77bf6b6eff`.
- **Its miners never call the chain:** they only sign requests with their `Keypair` (static
  scan of all 101 Python files). Its validator does.
- **The harness** (`tools/compat/desearch_on_lite.py`) changes one line of theirs, in a
  temporary copy:

```diff
-        self.subtensor = await bt.Subtensor(network)
+        self.subtensor = await __import__('localnet_lite').connect_blocking(network)
```

It builds their `Validator()` from its own argparse config, with a throwaway wallet
generated at run time in a temporary folder (deleted afterwards), registered as the
subnet's owner, plus two miners. Then it runs their own methods.

**What their code needed that Lite didn't have (found by running it, before the fix):**

| SDK call their validator makes | Lite before | Now |
|---|---|---|
| `client.block_info(block)` (they seed a sample from a block hash) | refused: `get_block` | added: `chain_getBlock` as the SDK decodes it, header with hash plus the `Timestamp.set` inherent (`b57874d`) |
| `client.epochs.blocks_until_next_epoch(netuid)` | refused: runtime API `SubnetInfoRuntimeApi.get_next_epoch_start_block` | added, ported from `run_coinbase.rs` at 24e1fc7b: `LastEpochBlock + tempo` (`b57874d`) |
| storage `LastEpochBlock`, and storage defaults for a subnet that doesn't exist | missing | added (`b57874d`) |

**Result on Lite** (CI run 47203508821, job `subnet-compat`):

```
ok   setup (ours): subnet 2: their validator is the owner; 2 miners
ok   their initialize(): uid 0, metagraph of 3
ok   their check_registered(): registered
ok   their blocks_until_next_epoch(): 1 blocks
ok   their seed_for(block): block 166 -> seed e29d9956f66ea547...
ok   their set_weights(): stored row for uid 0: [[1, 65535], [2, 21845]]

SDK calls Lite refused: none
```

Lite operations their code triggered: metagraph, `get_next_epoch_start_block`, blocks and
block hashes, `Uids`, `Weights`, `LastUpdate`, `MinAllowedWeights`, `MaxWeightsLimit`,
`WeightsSetRateLimit`, `CommitRevealWeightsEnabled`, and three submissions. The full table
is in the job summary.

**Not run:** the parts of their validator that call Desearch's own services (their task
API, embedding API, ScrapingDog and wandb). Those aren't chain calls, and they need
Desearch's keys.

## Parity for the added calls

`tools/compat_parity.py` runs against the official localnet in the real-mode parity job:
- `block_info` has the same header fields, and the `Timestamp.set` inherent first, whose
  time equals `Timestamp.Now`;
- `get_next_epoch_start_block` equals `LastEpochBlock + Tempo` on both chains, for subnets
  0 and 1 and a missing subnet.

It found one real difference, now fixed: the localnet's genesis subnets 0 and 1 run at
tempo 100, not the new-subnet 10 Lite had given them (`2930b51`; CI run 47203508912 then
matched).
