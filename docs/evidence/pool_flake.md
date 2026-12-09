# The pool flake on the official localnet (U5): investigation

**Symptom.** In CI's "Real mode and parity" probes job, the commit-reveal probe's weight
commit (`SetWeights` on a subnet with commit-reveal on, so a
`commit_timelocked_mechanism_weights` extrinsic) sometimes fails with the SDK message
*"The pool marked the extrinsic invalid after submission."* The probe retried 5 times (to
`bd51688`, 5 Dec), then 10, and twice all tries failed, turning the workflow red.

**What the message means.** It is the SDK's text for the watch status `Invalid` from
`author_submitAndWatchExtrinsic` (`bittensor/error_map.py`). The pool *accepted* the
extrinsic when it was submitted, then marked it invalid when it re-validated it after a
later block. So the cause is something that changes between submission and inclusion.

## Hypotheses, written down before testing (at most 4)

1. **H1: Nonce races across retries.** A retry is signed with a nonce that an earlier,
   still-pending attempt also used, so one of them is invalidated.
   *Test:* log each attempt's nonce and the account's on-chain nonce before and after.
2. **H2: The mortal era is too short at 0.25 s blocks.** The SDK signs with a 128-block era
   (32 s here); if inclusion takes longer, the extrinsic expires in the pool.
   *Test:* log the blocks between submission and the `Invalid` status.
3. **H3: The commit's drand round falls behind the chain's.** The runtime's `CheckWeights`
   rejects a commit whose `reveal_round` is below `Drand.LastStoredRound`
   (`guards/check_weights.rs`, `InvalidRevealRound`). The SDK computes `reveal_round` from
   wall-clock time and the chain's 0.25 s block time, so on the fast localnet a commit
   made close to its reveal epoch gets a round only about one drand round (3 s) ahead. If a
   new pulse is stored between submission and inclusion, re-validation fails.
   *Test:* log, for each attempt, the reveal round the SDK chose, `LastStoredRound` at
   submission and at the `Invalid` status, and the block's place in its epoch.
4. **H4: Container start-up timing.** Right after the localnet container starts, its drand
   offchain worker or block production isn't settled.
   *Test:* compare the flake rate early and late in a run, and across fresh containers.

(The same extrinsic resubmitted identically is not a candidate: each retry re-signs with a
fresh nonce and recomputes the commit, so no two submissions are identical. MEV Shield is
already ruled out: the SDK shields only account registration by default,
`bittensor/shielding.py`.)

## How often, before the fix

- **In CI's history:** of about 48 recent "Real mode and parity" runs whose probe output
  is still available, 6 hit the flake at least once:
  - 3 recovered after one retry (`60c74a5`, `b14c30a`, `50f50e7`);
  - 1 failed on its only try, before the probe retried (`43a9711`);
  - 2 used every retry and turned the workflow red (`bd51688`: 5 tries; `1570d24`: 10).
- **On purpose:** the diagnosis ([`tools/pool_flake_diag.py`](../../tools/pool_flake_diag.py),
  workflow "Pool flake diagnosis", run 48231001243) made 300 commits, 150 on each of two
  fresh official localnets. **132 of 300 failed (44%)**: 122 `Invalid` (the pool message)
  and 10 `InvalidRevealRound` at submission. It commits far more often than the probe, so the
  rate per commit is what matters, not the rate per run.

## What the diagnosis showed

| Check | Failures (132) | Successes (168) |
|---|---|---|
| H1: the nonce moved by other than 1 | 0 | 0 |
| H2: more than 100 blocks to the result | 0 | 0 |
| H3: the reveal round was below the stored round at the result | **132** | 63 |
| H3: a new drand round was stored before the result | 122 | 101 |
| H4: in the container's first 120 s | 7 | 51 |

- **H1, H2 and H4 are ruled out:** no nonce races, no expired eras, and failures are not
  concentrated at start-up (5% of failures against 30% of successes).
- **H3 is the cause.** Every failure had a reveal round below `Drand.LastStoredRound` by the
  time the result came. The SDK's reveal round minus the stored round, at submission, over
  all 300 commits: −1 in 10, 0 in 207, +1 in 83. So on the localnet's 0.25 s blocks the
  commit usually names the round stored *right now*. If the next pulse (every 3 s) is
  stored before the commit is included, the pool re-validates it and drops it.
  - Successes that ended below the stored round were included before the pulse landed;
    the check applies only while the extrinsic is in the pool.
  - The 10 `InvalidRevealRound` failures were already one round behind at submission.

## The fix, in our code

[`drand_timing.commit_moment`](../../src/localnet_lite/drand_timing.py) picks the moment to
submit; the SDK is not patched (D25). Real mode's scenario runner calls it before every
weight commit on a subnet with commit-reveal on, and so does the commit-reveal probe. The
probe keeps its retries as a fallback.

**Step 1, just after a pulse** (`after_drand_pulse`): wait until `Drand.LastStoredRound`
moves, then submit. That leaves almost a whole drand period (3 s, about 12 blocks) before
the next pulse, and inclusion takes 1 to 2 blocks. Diagnosis run 48378002723 (300 commits,
two fresh localnets):

| | Before (run 48231001243) | Just after a pulse (run 48378002723) |
|---|---|---|
| `Invalid` (the pool flake) | 122 of 300 | **0 of 300** |
| `InvalidRevealRound` at submission | 10 of 300 | 65 of 300 |
| Failed in all | 132 of 300 (44.0%) | 65 of 300 (21.7%) |

The pool flake was gone, but a second edge showed. Every one of the 65 rejections came at
2 or 3 blocks before the subnet's next epoch (tempo 10). There, just after a pulse, the
SDK's reveal round is one round behind the round just stored, and the runtime rejects the
commit at once. At every other place in the epoch, 235 of 235 commits made just after a
pulse landed. Before the fix, failures were spread over every place in the epoch.

**Step 2, not just before an epoch:** if the head is 2 or 3 blocks before the next epoch
right after a pulse, wait for the next pulse instead (at most 3 pulses, then submit anyway).

Diagnosis run 48385489579 (steps 1 and 2): **22 of 300 failed (7.3%)**, none of them
`Invalid`. All 22 were `InvalidRevealRound` and landed 2 or 3 blocks before the epoch: the
check ran a block earlier than the commit landed, because the SDK's own reads come between
them. At every other place in the epoch, 278 of 278 landed.

**Step 3, one block of margin:** the guard covers 2 to 4 blocks before the epoch, one block
wider than where the rejections land. With tempo 10, each pulse moves the place in the
epoch by 2 blocks, so 3 pulses always reach a good one.

Diagnosis run 48390729443 (guard 2 to 4): **24 of 300 failed (8.0%)**, none `Invalid`, all
`InvalidRevealRound` built 2 or 3 blocks before the epoch, so the margin wasn't enough. The
same day, a parity run's commit-reveal scenario met the same rejection on Real (run
48390702547). The SDK's reads between the check and the build take 2 blocks or more on
0.25 s blocks.

**Step 4, the lag measured and the guard widened to 2 to 6 blocks,** with 4 pulses to find
a good moment (each pulse moves the place in the epoch by 2 blocks). The diagnostic now logs
where the check decided (`moment_head`), so the lag is measured, not assumed.

## Recovery when it still happens

Both rejections happen before the commit is included: `InvalidRevealRound` is refused at
submission, and `Invalid` is dropped from the pool. So nothing landed, and a retry can't
make a second commit. Real mode's scenario runner retries such a commit up to 3 times, each
time at a fresh moment, and records each rejection in the step's `retry_errors`. `lnl
parity` then notes "Real needed N attempts (retried after: ...)": a **recovered flake**,
reported and not hidden. Any other error is a real failure and isn't retried
(`tests/test_runner_commit_retry.py`). The commit-reveal probe retries the same two
rejections.

Diagnosis run 48398511615 (guard 2 to 6, the lag logged): **14 of 300 failed (4.7%)**, none
`Invalid`. The lag theory was wrong: where `commit_moment` found a moment, the commit was
built at the very block it checked (235 of 235), and every one of those landed. All 14
failures came from the 65 commits where it found no moment in 4 pulses and submitted anyway.
On that runner a drand period (3 s) was about a whole tempo of blocks, so each pulse landed
at the same place in the epoch, and waiting for more pulses couldn't move it.

**Step 5, let the epoch run:** at a bad place right after a pulse, wait for the epoch to run
(`LastEpochBlock` moves), and submit then if the pulse was under 2 s ago. That leaves a
second before the next pulse, and inclusion takes 1 or 2 blocks. Otherwise, wait for the next
pulse (at most 3).

Diagnosis run 48402552306 (step 5): **0 of 300 failed.** A moment was found for every
commit (none gave up), and every commit was built at the block that was checked.

## Results: the failure rate per commit

300 commit-reveal weight commits on two fresh official localnets per run, each submitted as
`SetWeights` submits it:

| Run | What chose the moment | `Invalid` (the pool flake) | `InvalidRevealRound` | Failed |
|---|---|---|---|---|
| 48231001243 | nothing (before) | 122 | 10 | **132 (44.0%)** |
| 48378002723 | just after a pulse | 0 | 65 | 65 (21.7%) |
| 48385489579 | + not 2 to 3 blocks before an epoch | 0 | 22 | 22 (7.3%) |
| 48390729443 | + a guard of 2 to 4 blocks | 0 | 24 | 24 (8.0%) |
| 48398511615 | + 2 to 6 blocks, 4 pulses | 0 | 14 | 14 (4.7%) |
| 48402552306 | + let the epoch run when the pulse keeps landing badly | 0 | 0 | **0 (0.0%)** |

In CI's own Real-mode runs, the same commit is made by the commit-reveal probe and by the
parity `commit_reveal` scenario. Both now use `commit_moment`, and both retry a commit
rejected before inclusion (a recovered flake, reported). The per-run history before the fix
is at the top of this page.
