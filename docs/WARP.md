# `lnl warp`: fast-forward the Lite chain

`lnl warp N` moves the Lite chain N blocks ahead, quickly, and every block really runs.
Each one goes through the chain's full block step, as Lite's own clock does:
- registration prices decay;
- commit-reveal weights are revealed when their drand round is in;
- the coinbase pays alpha;
- each subnet runs its epoch (Yuma, bonds, emission paid out) whenever its tempo comes round.

Immunity periods end on their own. A neuron is deregistered only when a registration into a
full subnet replaces it, as on the chain.

```text
lnl warp 5000
```

```text
Warped 5,000 blocks: block 9,653,813 -> 9,658,815 (2 more made by the clock meanwhile)
  63 epochs run, 5,002.000 alpha emitted across 2 subnets
    subnet 1      50 epochs, 0.000 alpha
    subnet 64     13 epochs, 5,002.000 alpha, immunity ended for 1 (uids 105)
  No deregistrations (one needs a registration into a full subnet).
```

(That's a fork of mainnet subnet 64, tempo 360; subnet 1 is the localnet's own, not
started, so it pays nothing.)

## Miners and validators keep working

The blocks are made in chunks of about 0.1 s of work, each one request to `lnl-state`, so
connected processes are answered between chunks. In `tests/test_warp.py`, another client is
answered within 1 s throughout a 20,000-block warp, and its transaction lands mid-warp. CI
also warps a fork while the reference miner is serving on it, after the reference validator
has set weights (`tools/fork_check.py`).

5,000 blocks of the localnet's default subnet (tempo 10, so 500 epochs) take about 0.2 s
in-process. On the 7.9 GB laptop, `lnl warp 5000` on a forked 256-neuron mainnet subnet
took 2.1 s end to end, including starting the CLI.

## Results are the blocks' own

A warp leaves exactly the state the same blocks made one at a time would: every neuron,
weight, bond, stake, pool and counter (`test_a_warp_matches_the_same_blocks_made_one_by_one`).
Two more tests check behaviour over many blocks:
- immunity (5,000 blocks on the localnet) ends at the right block, after which a
  registration replaces the lowest-emission neuron;
- bonds converge over 200 epochs.

## Limits

- **Lite only.** `lnl warp --real` is refused: a real node makes blocks at its own pace, and
  nothing can skip it ahead.
- **Blocks, not wall-clock time.** Block timestamps come from the clock, so they barely move
  during a warp. The drand beacon runs on real time, so a weight commit whose drand round
  isn't out yet can't be revealed in time. Such a commit is dropped at the end of its reveal
  epoch, as on a chain whose beacon was late. The summary counts them. Warp with
  commit-reveal off, or let validators commit again after it.
- **Validators that don't set weights go inactive.** A validator that sets no weights for the
  activity cutoff (`factor x tempo / 1000` blocks; 5,000 at tempo 360) turns inactive, and its
  weights stop counting. A long warp can get there before your validator's next round. That's
  the chain's rule, not a warp artefact. Mainnet stand-ins in a fork never set weights, so
  they all get there.
- **A fork's pool and TAO share follow Lite.** Warping a fork of a mainnet subnet runs Lite's
  coinbase: no pool liquidity tax (the pool keeps its depth) and no maturity discount on the
  subnet's TAO share, both of which mainnet has on. The summary says so in one line; FORK.md
  has the details. The subnet's own epoch does come across: a Null subnet stays Null.
