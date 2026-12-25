# `lnl why`: why a neuron got what it got

`lnl why <uid>` explains, in plain words, a neuron's incentive, dividends and emission in
one epoch. It answers four questions:
- **Who weighted it, and with how much stake?**
- **What did consensus do to those weights?** It may clip them.
- **What was dropped before consensus, and why?** For example: no validator permit, set
  before the neuron registered, or committed before it registered.
- **Where do its dividends come from?** The bonds behind them.

It also gives the neuron's share of the epoch's emission.

```text
lnl why 21 --netuid 64            # the latest epoch
lnl why 21 --netuid 64 --block B  # one of the last 4 epochs Lite keeps per subnet
lnl why 21 --detail               # every validator and bond, the epoch's parameters
lnl why 21 --json                 # everything, as JSON
lnl why 1 --real                  # an epoch of the Real-mode chain (see below)
```

Without `--netuid`, it explains the newest subnet that has run an epoch.

## Where the answer comes from

- **On Lite**, every epoch keeps the exact inputs it ran with (the last 4 per subnet). `lnl
  why` reruns that epoch through the same code (`lite/yuma.py`) and reads the answer off its
  intermediates: masked and normalized weights, consensus, clipped weights, ranks, bonds,
  dividends. Nothing in the answer is estimated.
- **In Real mode** (`--real`), it reads the epoch's inputs off the chain, read-only (block
  B-1, plus that block's reveals at B), replays them through Lite's Yuma, and says whether
  the replay matches what the chain stored. CI does this on every push on the official
  localnet (`Real mode and parity`, the probes job).
- **On a fork** (`lnl fork`), the first epoch it explains is mainnet's own, captured and
  replayed exactly; after `lnl warp` it explains Lite's epochs on the forked state.

## An example

Subnet 64 forked from mainnet (`lnl fork load tests/fixtures/mainnet/sn64.json.gz`).
Miner uid 21, in mainnet's epoch at block 9,653,803, in a 100-column terminal (`lnl why` lays
its text out to the terminal's width; `--json` is unchanged):

```text
Why uid 21 (5EUtk2...ri6a) on subnet 64 got what it got, epoch at block 9653803
  mainnet's epoch at block 9653803 (captured 2026-12-05T06:08:19Z), replayed through Lite's Yuma:
      the replay matches what mainnet stored

  Incentive 0.2449   Dividends 0.0000   Emission 36.153 alpha (12.2% of the epoch's 295.202 alpha)

  As a miner: 14 validators weighted it; consensus cut 6 of those weights.
    uid 252  stake  28.3%   weight 0.2450   -> 6.9% of all ranks
    uid 1    stake  28.3%   weight 0.2449   -> 6.9% of all ranks
    uid 59   stake  22.6%   weight 0.2450   -> 5.5% of all ranks; consensus trimmed it by 4.6e-06
    uid 46   stake   8.9%   weight 0.2449   -> 2.2% of all ranks
    uid 61   stake   7.7%   weight 0.2450   -> 1.9% of all ranks; consensus trimmed it by 3.7e-06
    ... 9 more (--detail)
  Its incentive is its share of all ranks: 0.2449.

  As a validator: inactive, validator permit, 0.0% of the active stake, trust 0.000.
  Dividends are 0 because it is inactive: it last set weights at block 8085461, more than 5000
      blocks (the activity cutoff) before the epoch.
```

And a validator, uid 1 on the same subnet, after `lnl warp`:

```text
  Incentive 0.0000   Dividends 0.2828   Emission 41.742 alpha (14.1% of the epoch's 295.202 alpha)

  As a validator: active, validator permit, 28.3% of the active stake, trust 1.000.
    Dividends come from its bonds on miners with incentive:
      miner uid 21   bond share  28.3% x incentive 0.2449 -> 0.06926
      miner uid 14   bond share  28.3% x incentive 0.1338 -> 0.03785
      ...
```

## Several mechanisms

10 mainnet subnets run two mechanisms (of 133 on 5 Dec 2026, and of 143 on 25 Dec 2026).
Each mechanism has its own weights and bonds, and scores them on its share of the epoch's
emission. On such a subnet, `lnl why` shows each mechanism's part and what they add up to;
`--mechanism M` explains one in full.
Subnet 68 (split 71.4% / 28.6%) forked from its 5 Dec 2026 capture (runtime 498), validator
uid 5:

```text
  This subnet runs 2 mechanisms; each scores its own weights on its share of the epoch's emission:
    mechanism 0 (71.4% of the emission): incentive 0.0000   dividends 0.6551   emission 62.332 alpha
    mechanism 1 (28.6% of the emission): incentive 0.0000   dividends 0.6551   emission 24.930 alpha

  Paid this epoch: as a miner 0.000 alpha, as a validator 87.263 alpha (the mechanisms' payments added up).
  As the chain stores it: dividends 0.6551, emission 51.647 alpha (each mechanism's value weighted by its share; runtimes before spec 499 weighted each mechanism's emission by its share a second time, so it is below what was paid).
```

The combined values are folded exactly as the runtime does it (`mechanism.rs`
`epoch_per_mechanism_with_budgets`, `lite/mechanisms.py`). From runtime spec 499 the stored
emission is the mechanisms' emissions added up, and Lite's own epochs store it that way; the
25 Dec 2026 capture of the same subnet (spec 602) shows "emission 81.740 alpha (dividends
weighted by each mechanism's share; emission the mechanisms' added up)", equal to what was
paid. An epoch captured before 499 is shown with its own runtime's fold (DECISIONS.md D27).
On every two-mechanism fixture of both captures, the combined view of mainnet's captured
epoch equals what mainnet stored (`tests/test_mechanisms.py`).

## Zero, explained

When incentive or dividends are 0, `lnl why` names the first cause, in the epoch's order:

| It says | What happened |
|---|---|
| `no validator with a permit gave it any weight` | No stored weight from a permitted validator points at it. |
| `every weight it was given was dropped before consensus (...)` | Its weights came from validators without a permit, were set before it last registered, or were committed (commit-reveal) before it last registered. |
| `consensus for it is 0: validators holding more than K% of the active stake gave it no weight` | Kappa's stake-weighted median for it is 0, so every weight on it was clipped to 0. |
| `only validators with no active stake weighted it` | Those validators are inactive, or none of their stake counts. |
| `it has no validator permit, so it holds no bonds` | Dividends need a permit. |
| `it is inactive: it last set weights at block N ...` | A validator that hasn't set weights within the activity cutoff earns no dividends. |
| `it holds no bonds yet` / `its bonds are on miners whose incentive is 0` | Bonds follow weights over epochs; dividends follow bonds and incentive. |

Each of these is a hand-checked test case (`tests/test_why.py`).

## Limits

- Lite keeps the last 4 epochs per subnet; an older one has to be replayed some other way.
- On Lite and on a fork, the epoch's emission is the one Lite computed. On a fork, Lite pays
  with the localnet's emission split (see [FORK.md](FORK.md)); mainnet's own epoch, the first
  one explained, is mainnet's.
- `--real` reads past state, which the official localnet keeps. A node that prunes it can't
  be asked about an old epoch.
