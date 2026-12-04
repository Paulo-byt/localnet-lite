# The staking dividend gap (LIMITATIONS B12): hypotheses and evidence

Phase 8, Part A, from 4 Dec 2026. The source is the runtime the official localnet image was
built from: subtensor 24e1fc7b (the same commit as D12). Each hypothesis is written down here
**before** it is tested. Its result is added after the test.

## Starting point

`scenarios/staking.yaml`, real-mode run 47257040908 (Real on a fresh chain):

| | Lite | Real |
|---|---|---|
| owner.dividends | 0.8401 | 0.8627 |
| owner.alpha_stake_rao | 111,739,656,374 | 120,769,645,856 |
| validator.alpha_stake_rao (bought with 20 TAO, plus dividends) | 20,918,428,731 | 18,926,773,038 |
| chain state read at block | 132 | 274 |

The split follows the two stakes almost exactly. Lite: 111.7 / (111.7 + 20.9) = 0.842.
Real: 120.8 / (120.8 + 18.9) = 0.865. So the question is why each stake differs.

## Hypotheses (written before testing)

**H1: block timing.** On Lite every transaction gets its own block (B5). On Real a step takes
as many blocks as its round trips need. The owner's stake grows every block after
`start_call`, so Real's owner holds more when the dividends are split. The validator buys
later on Real too, after more of the price rise in H2.
*Test:* record each step's inclusion block on both chains and compare offsets from the
registration block. *Fix if true:* in `lnl parity`, run Real first, then replay each Lite
step at the same block offset. This controls for B5 without loosening any comparison.

**H2: the coinbase's TAO side.** On a fresh localnet, root holds no TAO, so
`root_proportion` = 0 (`block_step.rs`). The alpha-injection cap in `get_subnet_terms` is
then 0, and the subnet's whole TAO emission becomes excess TAO. `inject_and_maybe_swap`
spends it on alpha with `swap_tao_for_alpha(.., drop_fees = true)` every block, which raises
the pool price. With one emitting subnet its share is 1 (`get_shares_price_ema`). That holds
from the second block after `start_call`: in the first, the moving price is still 0, so the
share is 0/0 → 0, because `update_moving_price` runs after the coinbase. Lite has no TAO side,
so its pool price stays flat.
*Test:* read SubnetTAO and SubnetAlphaIn on both chains at the same block offsets after
`start_call`.

**H3: the swap formula.** With weights at exactly 0.5 the balancer's buy
`∆x = x·(1 − (y/(y+∆y))^(w2/w1))` equals Lite's constant product to the rao. The weights stay
0.5 because no TAO or alpha is injected (H2), only bought. A fee-free protocol buy and a
user's fee-paying buy differ only by the fee.
*Test:* the validator's alpha for 20 TAO at an identical pool state.

**H4: epoch anchoring.** A new subnet's epochs fall at the same offsets from its registration
block on both chains, so aligned steps see aligned epochs.
*Test:* `LastEpochBlock` minus the registration block, on both chains, at the end.

## Results

**H4: false, and a Lite bug.** Read from the source rather than measured: `init_new_network`
(subnet.rs 3.1) sets `LastEpochBlock = now − netuid mod tempo`, a per-netuid stagger. Lite
used the registration block itself, so its epochs fell 2 blocks later for netuid 2 at
tempo 10. Fixed (D21). Tested: `test_a_new_subnets_first_epoch_is_staggered_by_netuid`.

**H2: refined before testing.** Porting `update_moving_price` showed that the moving price is
stored as I96F32, so its first updates truncate to 0. The subnet's TAO share therefore stays
0 for about 16 blocks after `start_call` at price 1, not one block. Unit-tested on Lite
(`test_tao_side_buys_alpha_every_block_from_the_second_emitting_block`, which now waits for
the moving price). The CI comparison of SubnetTAO, SubnetAlphaIn and SubnetMovingPrice at
matching offsets is the test against the chain.

**H3:** within one rao of the exact ratio, by construction, with the runtime's own truncations
(`test_the_runtimes_rounding_steps_are_reproduced`). The chain test is the validator's
stake at matching offsets.

**H1:** the runner now records each step's inclusion block; `lnl parity` replays Lite at
Real's offsets (D21). Tested on Lite: `test_replay_lands_each_step_at_the_given_block_offset`.

## CI results, 4 Dec

**Run 47264105739 (H1 and H2 in place, first try).** The replay landed every step on its
offset, but Lite registered in block 1, where the stagger saturates, so its epochs ran one
block late. **Fixed:** Lite now registers only once past one tempo (`8d281e0`).

**Run 47265709562.** Aligned to the block (`basic` read at offset 159 on both). The moving
price matched to the bit in every scenario (for example 371 = 371), which confirms H2's
I96F32 timing. Staking dividends went from 0.840 / 0.863 to **0.8623 / 0.8627**. The pool
still differed: Real held 0.971 TAO more after one registration (`basic`) and 2.21 TAO more
after two (`staking`).

**H5 (written after that run, before the fix): the registration burn enters the pool.**
Lite simply removed the burn. *Test:* read `collateral.rs pay_registration_with_result`.
*Result: true.* The burn is swapped into the pool with `swap_tao_for_alpha` (fee included),
and the alpha it buys is recycled. Ported (`40191c9`).

**Run 47271297840.** Staking dividends **0.8616 / 0.8616** (equal at four decimals);
emission differs by 39,000 rao in 3.5 TAO. Lite's pool now held slightly *more* TAO: 0.0188
after one registration and 0.0434 after two, about 1.94% of each burn.

**H6 (written before the fix): a new subnet's burn starts at the wrong price.** 1.94% is
about ten blocks of the burn's decay, or the ratio 1.0195 / 1. *Test:* compare Lite's
starting burn with the runtime's. *Result: true.* Lite started from the capture's `Burn`
(1.0195 TAO, one subnet's price after registrations and decay). `init_new_network` uses
`DefaultNeuronBurnCost`, exactly 1 TAO. Fixed.
**Run 47297960615: PARITY.** `staking`, first on the fresh chain, aligned to the block:
dividends, emission and bonds equal on both chains, and the pool equal to the rao
(SubnetTAO 1,145,199,558,624 and SubnetAlphaIn 873,210,256,271 on both; moving price 553 =
553). The fresh-chain `basic` run's pool is identical too (1,097,967,310,603 TAO).

What still differs: stake, by 10 rao (owner) and 2 rao (validator) out of about 120 and 19
alpha, and 11 rao in `basic`.

**H7 (written before checking): stake is held as shares.** *Test:* read
`stake_utils.rs`. *Result: true.* `get_stake_for_hotkey_and_coldkey_on_subnet` reads a
share pool (`share_pool`, with its own `SafeFloat` arithmetic) and truncates the value back.
Lite holds exact rao. **Not ported**: the share pool's float arithmetic is its own, and its
effect is at most a few rao. Parity now allows it explicitly, bounded at 100 rao
(`SHARE_ROUNDING_RAO`); anything larger is a difference.

## Where it stands

- **Exact, verified against the official localnet:** the coinbase's TAO side with one
  emitting subnet (shares, excess-TAO buys, the moving price), the swap and fee to the rao,
  the registration burn through the pool, its 1-TAO starting price, the first-epoch
  stagger; and with them the staking dividend split, emission and the pool.
- **Bounded:** stake read-back, within 100 rao (share-pool rounding, H7).
- **Not exact:** with several subnets emitting at once, the emission gate is computed in
  floating point; and liquidity injection (it needs root stake, which Lite doesn't have) isn't
  modelled. On Real's CI chain, after staking, other scenarios share the emission with
  earlier subnets, so their pool and stake are reported against that chain history rather
  than compared.