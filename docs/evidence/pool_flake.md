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
