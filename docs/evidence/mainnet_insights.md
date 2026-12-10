# How incentive is distributed on mainnet

**When a mainnet miner earned no incentive, the usual reason (80.3% of cases) was that no validator weighted it at all: the first cause `lnl why` shows for a miner.**

`lnl why`'s engine on every neuron of every subnet and mechanism Localnet Lite replays exactly: 133 subnets, 143 epochs (10 subnets have a second mechanism), 34,159 miners. Each subnet's latest epoch, blocks 9,651,329 to 9,653,969, captured read-only on 2026-12-05 between 05:49 and 06:24 UTC. Everything here is aggregate: no subnet is named.

Reproduce (offline, from the stored epochs): `python scripts/mainnet_insights.py --summary`

## Read the numbers with this context

The data can't separate these, and each one changes what a number means:

- **Winner-takes-all is a common design.** Many subnets pay only their top miners, so a high share of zero-incentive uids, or a few uids paid per epoch, can be exactly what the subnet intends.
- **Owner-hotkey weight is often a burn.** Many subnets direct weight to the owner's hotkey on purpose, to burn or recycle emission when there is no useful work to pay for. This data can't tell that apart from other reasons, and implies no wrongdoing.
- **Idle and newly registered uids count among the zeros.** A uid that has just registered, or doesn't serve, earns nothing until a validator weights it.

![Miners by outcome](mainnet_insights.svg)

## Findings

1. **Why a miner earned nothing:** for 22,291 of the 27,770 miners with zero incentive (80.3%), the first cause is that no validator with a permit weighted them. That is what `lnl why` shows for a single miner, and the first thing to check when a miner on your own subnet earns nothing.
2. **How incentive is spread:** 6,389 of 34,159 miners (18.7%) earned incentive in their subnet's latest epoch, and 27,770 (81.3%) earned none. The count includes idle and newly registered uids, and many subnets pay only their top miners by design (winner-takes-all), so a high share of zeros is often intended.
3. **Concentration:** in 94 of 143 epochs (65.7%), one uid received at least half of the incentive, and in 58 at least 90%. The median epoch paid incentive to 4 of its 256 uids. In a winner-takes-all design, that is the intended outcome.
4. **The owner's hotkey:** in 43 of 143 epochs (30.1%), at least half of the incentive went to the uid holding the subnet owner's hotkey, and some went to it in 58. Subnets often weight the owner's hotkey on purpose, to burn or recycle emission when there is no useful work to pay for. This data can't tell burning apart from other reasons, and it implies no wrongdoing.
5. **Consensus clipping is routine:** 64.2% of the miners that earned (4,104 of 6,389) had at least one validator's weight on them reduced to consensus; 288 were reduced to 0.
6. **The epoch's rules account for the other zeros:** 3,619 under Null consensus (only the top-stake neuron's weights count); 1,289 whose every weight was dropped (963 only by validators without a permit, 326 with weights set or committed before the miner registered); and 283 whose share rounds to 0 at u16 precision.

## Every miner, by outcome

| Outcome (`lnl why`'s first cause) | Miners | Share |
|---|---|---|
| earned incentive | 6,389 | 18.7% |
| no permitted validator weighted it | 22,291 | 65.3% |
| Null consensus: only the top-stake neuron's weights count | 3,619 | 10.6% |
| every weight it got was dropped by the epoch's rules | 1,289 | 3.8% |
| weighted, but consensus clipped every weight to 0 | 288 | 0.8% |
| weighted, but its share rounds to 0 (u16) | 283 | 0.8% |

## How it was computed

- **Data:** the stored mainnet epochs in `tests/fixtures/mainnet` (read-only captures, [mainnet_yuma.md](mainnet_yuma.md)). Before an epoch is used, its replayed incentive is checked equal to what mainnet stored, uid by uid.
- **Values:** only those that don't depend on the epoch's budget (incentive, consensus, weights, validator permits: the 285,908-value group). No emission amounts are used.
- **A miner** is a uid without a validator permit in that epoch. A miner with zero incentive is counted under the first cause `lnl why` gives, in the epoch's order.
- **The owner** is the uid holding the subnet owner's hotkey at capture.
- **Per-epoch counts** (outcomes, top-uid and owner shares), for reproducing these totals, are in [mainnet_insights.json](mainnet_insights.json); this page is aggregate only.

## What this data can't show

- **One epoch per subnet,** all captured within about 35 minutes: a snapshot, not a trend. A miner with zero incentive here may earn in the next epoch.
- **Why validators weighted as they did.** Their scoring is off-chain. A miner no validator weighted may be offline, new, not yet scored, or simply not chosen.
- **Intent behind owner weights.** The data shows the owner's hotkey received the incentive, not why: burning or recycling emission is a common reason.
- **Money.** Emission amounts depend on the epoch's budget, which isn't stored on chain; they are left out.
