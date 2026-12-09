# Why mainnet miners earned what they did

**81.3% of mainnet miners earned no incentive in their subnet's latest epoch; for 80.3% of them, no validator weighted them at all.**

`lnl why`'s engine on every neuron of every subnet and mechanism Localnet Lite replays exactly: 133 subnets, 143 epochs (10 subnets have a second mechanism), 34,159 miners. Each subnet's latest epoch, blocks 9,651,329 to 9,653,969, captured read-only on 2026-12-05 between 05:49 and 06:24 UTC.

Reproduce (offline, from the stored epochs): `python scripts/mainnet_insights.py --summary`

![Miners by outcome](mainnet_insights.svg)

## Findings

1. **81.3% of miners earned no incentive** (27,770 of 34,159 uids without a validator permit). For 22,291 of them (80.3% of the zeros), the first cause is that no validator with a permit gave them any weight at all.
2. **One uid took at least half of the incentive in 94 of 143 epochs** (65.7%), and at least 90% in 58. The median epoch paid incentive to 4 of its 256 uids.
3. **In 43 of 143 epochs (30.1%), the subnet owner's own hotkey took at least half of the incentive:** validators weighted the owner's uid. It got some incentive in 58.
4. **Consensus clipping touches most earners:** 64.2% of the miners that earned (4,104 of 6,389) had at least one validator's weight on them cut down to consensus. 288 were clipped all the way to 0.
5. **The epoch's rules account for the other zeros:** 3,619 under Null consensus (only the top-stake neuron's weights count); 1,289 whose every weight was dropped (963 only by validators without a permit, 326 with weights set or committed before the miner registered); and 283 whose share rounds to 0 at u16 precision.

## Every miner, by outcome

| Outcome (`lnl why`'s first cause) | Miners | Share |
|---|---|---|
| earned incentive | 6,389 | 18.7% |
| no permitted validator weighted it | 22,291 | 65.3% |
| Null consensus: only the top-stake neuron's weights count | 3,619 | 10.6% |
| every weight it got was dropped (set before it registered, etc.) | 1,289 | 3.8% |
| weighted, but consensus clipped every weight to 0 | 288 | 0.8% |
| weighted, but its share rounds to 0 (u16) | 283 | 0.8% |

## How it was computed

- **Data:** the stored mainnet epochs in `tests/fixtures/mainnet` (read-only captures, [mainnet_yuma.md](mainnet_yuma.md)). Before an epoch is used, its replayed incentive is checked equal to what mainnet stored, uid by uid.
- **Values:** only those that don't depend on the epoch's budget (incentive, consensus, weights, validator permits: the 285,908-value group). No emission amounts are used.
- **A miner** is a uid without a validator permit in that epoch. A miner with zero incentive is counted under the first cause `lnl why` gives, in the epoch's order.
- **The owner** is the uid holding the subnet owner's hotkey at capture.
- **Per-subnet detail** (each epoch's counts, top uid and owner shares) is in [mainnet_insights.json](mainnet_insights.json); this page is aggregate only.

## What this data can't show

- **One epoch per subnet,** all captured within about 35 minutes: a snapshot, not a trend. A miner with zero incentive here may earn in the next epoch.
- **Why validators weighted as they did.** Their scoring is off-chain. A miner no validator weighted may be offline, new, failing the task, or simply not chosen.
- **Intent behind owner weights.** The data shows the owner's hotkey received the incentive, not why validators chose it.
- **Money.** Emission amounts depend on the epoch's budget, which isn't stored on chain; they are left out.
