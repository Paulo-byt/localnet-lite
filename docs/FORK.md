# `lnl fork`: a mainnet subnet on your laptop

`lnl fork --netuid N` reads one mainnet subnet as it stood at its latest epoch, read-only,
and starts the Lite chain from it. Your own miner or validator then registers and runs
against real mainnet state: real validators' stake, weights and bonds, and real miners'
incentive. After that one copy it works offline.

```text
lnl fork --netuid 64              # capture (read-only, about 30 s) and start
lnl fork save sn64.json.gz        # the fork as a file to share (tens of KB)
lnl fork load sn64.json.gz        # start from it again, offline
lnl fork load sn64.json.gz --commit-reveal off   # fully offline (reveals need drand)
lnl down                          # stop it, as for lnl up
```

`lnl fork` starts the chain the way `lnl up` does, and `lnl down` stops it. The capture is
the same read-only fixture the mainnet accuracy test uses
([evidence/mainnet_yuma.md](evidence/mainnet_yuma.md)). Every one of the 143 stored in
`tests/fixtures/mainnet-2026-12-25/` (25 Dec 2026) and the 133 in `tests/fixtures/mainnet/`
(5 Dec 2026) is a fork you can load.

```text
Forked mainnet subnet 64 (256 neurons, Yuma (classic bonds)) at block 9,653,803, captured 2026-12-05T06:08:19Z.
Lite chain up at 127.0.0.1:60594 in 1.0 s; it runs offline from here. Stop it with: lnl down
Mainnet's last epoch replays exactly on Lite's Yuma. Ask about any neuron: lnl why <uid> --netuid 64
Approximated (docs/FORK.md):
  - mainnet neurons are stand-ins: they can't sign; their weights stay as captured
  - stake frozen per neuron (child keys and root TAO x TaoWeight folded in)
  - delegators merged into each hotkey's own position
  - emission split is the localnet's (18/41/41), no root dividends
  - TAO emission share is Lite's (no other subnets, no maturity discount)
  - pool keeps its depth: mainnet's pool liquidity tax isn't applied
  - axons cleared: nothing contacts mainnet machines
  - uncaptured hyperparameters keep the localnet's defaults
  - runtime 498 vs Lite's 602: identical epoch code except the mechanism fold (D27)
Your own miner or validator: LNL_MODE=lite LNL_NETUID=64 with a dev key; registering replaces the lowest-emission stand-in whose immunity has ended.
```

## What comes across exactly

- **The chain's block number.** The head is set to the epoch's block, so registration ages,
  activity, immunity and the epoch schedule line up with mainnet's.
- **Every neuron, at its uid:** hotkey, coldkey, registration block, last update, its
  stored weights and bonds, and the outputs of the captured epoch (incentive, dividends,
  consensus, trust, emission, permits, activity).
- **Each neuron's stake as that epoch used it**, to the I64F64 bit: its alpha with child and
  parent keys applied, plus its TAO x TaoWeight.
- **Every mechanism.** On a subnet with several, each mechanism's weights, bonds, last
  updates and outputs, and the emission split. Lite's epochs then run each mechanism on its
  share and fold them as the runtime does.
- **The subnet's epoch hyperparameters:** tempo, kappa, bonds penalty and moving average,
  activity cutoff, max validators and uids, immunity period, Yuma3, liquid alpha and its
  values, commit-reveal and its period, the stake threshold. Also its pool reserves and
  epoch counter.
- **Its consensus type.** A Null subnet stays Null through `lnl warp`: one elected validator,
  the highest stake, sets incentive, and dividends follow stake. Lite's own epochs run the
  same branch as mainnet's for every kind of subnet in the 25 Dec capture
  (`tests/test_fork_warp_branches.py`).
- **`lnl why`'s first epoch is mainnet's own**, replayed through Lite's Yuma. `lnl fork`
  says whether that replay matches what mainnet stored. All stored fixtures match: 143 of 143
  from 25 Dec 2026 and 133 of 133 from 5 Dec 2026.

## What is approximated

| What | How | Why |
|---|---|---|
| Mainnet neurons | Stand-ins: they keep their weights but can't sign, so they never set new ones. After the activity cutoff they turn inactive and their weights stop counting. | Their keys aren't available, and must not be. |
| Stake | Frozen per neuron at the epoch's value; it changes only by what Lite pays and what you stake. | Lite has no root network or child keys, so root stake and inheritance can't move. |
| Delegators | Each hotkey's stake is one position under its own coldkey. | Per-delegator positions aren't copied. |
| Emission | The localnet's split: 18% owner, 41% validators, 41% miners, with no root dividends. | Mainnet's per-subnet emission weights and root share aren't applied. |
| TAO side | The pool is mainnet's at the epoch. This subnet's share of TAO emission is Lite's, without mainnet's maturity discount, which lowers a subnet's share by how much of its stake hasn't matured ([subnet_emissions.rs](https://github.com/RaoFoundation/subtensor/blob/2b776f21d01eab2c6bab28d8157d764448fa9040/pallets/subtensor/src/coinbase/subnet_emissions.rs)). | The other mainnet subnets aren't on Lite. |
| Pool depth | Lite applies no pool liquidity tax, so a forked pool keeps its reserves through `lnl warp`. Mainnet burns the same fraction of every pool's TAO and alpha each block ([pool_liquidity_tax.rs](https://github.com/RaoFoundation/subtensor/blob/2b776f21d01eab2c6bab28d8157d764448fa9040/pallets/subtensor/src/coinbase/pool_liquidity_tax.rs)): the price doesn't change, but the pool thins, so the same swap slips more on mainnet as time passes. | The runtime's default is no tax, and Lite doesn't model it. |
| Commit-reveal | Pending commits aren't copied; stored weights are. | They're encrypted to future drand rounds. |
| Axons | Cleared. | Nothing on your laptop should contact mainnet machines. |
| Other hyperparameters | WeightsSetRateLimit, MinAllowedWeights, MaxWeightsLimit and the registration burn keep the localnet's defaults. | The capture reads only what the epoch uses. |
| Runtime | Mainnet runs spec 602 (25 Dec 2026; 498 on 5 Dec), and Lite's chain follows the localnet v602 image, spec 602. A 602 capture runs on the same runtime as Lite's chain. A 498 capture has identical epoch code except the two-mechanism emission fold, which changed at 499: a subnet with several mechanisms sums each uid's emission across them. Lite selects the fold by the capture's spec, so a forked 498 epoch is explained with its own runtime's fold, while Lite's own later epochs sum; `lnl fork` says so. What Lite matches on v602: the epoch (`lite/yuma.py`, D12, D24), the emission fold across mechanisms from spec 499 (D27), the coinbase's whole-rao rounding (commits 76adb42 and bc0f14a) and the weights pre-check (a704407); what it doesn't is in [LIMITATIONS.md](LIMITATIONS.md). | DECISIONS.md D24 shows the diff, D27 the fold. |

Mainnet has both on. Read at block 9,806,657 on 26 Dec 2026 (spec 602,
`state_getStorage` on `lite.chain.opentensor.ai`): `SubtensorModule.PoolLiquidityTaxBps` was
1,800 (18% a year) and `FlowPriceMaturityLambda` was 1.0. The runtime's defaults are 0 for
both (off). `lnl warp` repeats the point in one line when the chain holds a fork.

## Your miner and validator on a fork

Use `LNL_MODE=lite`, `LNL_NETUID=<the fork's netuid>` and a dev key. A full subnet (256 of
256) takes a registration by replacing the lowest-emission stand-in whose immunity has
ended, as mainnet does.

A validator needs a permit to set weights, and mainnet's stake threshold applies (1,000 alpha
when this capture was taken). So stake enough first, then wait an epoch (`lnl warp`).

CI does exactly this on every push, on Linux, macOS and Windows (`tools/fork_check.py`):
1. fork a stored subnet;
2. register the reference miner and validator, and stake the validator;
3. warp one tempo for the permit;
4. run them until the validator has set weights;
5. warp again, and ask `lnl why` about both.

The answer is the one mainnet would give a newcomer. Your validator's weight on your miner is
clipped to 0 by consensus, because validators holding more than half the stake don't weight
it:

```text
  As a miner: 1 validator weighted it; consensus cut 1 of those weights.
    uid 120  stake  38.5%   weight 1.0000   -> 0.0% of all ranks; consensus cut it to 0.0000
  Incentive is 0 because consensus for it is 0: validators holding more than 50% of the active stake gave it no weight, so every weight it got was clipped to 0.
```

## Limits

- The capture reads mainnet once, through public endpoints: about 50 reads, paced. It
  never signs or submits anything, and it uses no keys.
- A fork is a snapshot. Mainnet moves on; fork again for newer state.
- What's listed under "approximated" above.
