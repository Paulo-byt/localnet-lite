# Mainnet accuracy: every mainnet subnet's epoch, replayed through Lite's Yuma

**Latest result, 25 Dec 2026 (runtime spec 602): 143 of 143 mainnet subnets' epochs replay
exactly. 387,071 of 387,071 stored values are equal, with no tolerance.** All four consensus
variants mainnet runs are covered: classic Yuma (84 subnets), Yuma3 (42), Null (11) and Yuma3
with liquid alpha (6). So are commit-reveal subnets (102) and subnets running two mechanisms
(10). 35,513 neurons in all.

**Earlier result, 5 Dec 2026 (runtime spec 498): 133 of 133, 364,432 of 364,432 values**
([below](#5-dec-2026-runtime-498-133-of-133)). Both captures are kept and replayed on every
push.

**One input isn't stored on chain: the epoch's emission budget.** It's recovered from the
chain's own outputs. So the values fall into three groups ([below](#is-it-circular)):

| Group | 25 Dec 2026 (spec 602) | 5 Dec 2026 (spec 498) | Fields | Depends on the recovered budget? |
|---|---|---|---|---|
| Independent | **303,825** | **285,908** | incentive, consensus, bonds, dividends, validator trust, validator permits, activity, stake weight | No. They are computed without it, and a test shows they don't change when the budget does. |
| Event total | **37,957** | **35,596** | each miner's paid units | Their total comes from the chain's event, so only their split across uids is checked. |
| Recovered budget | **45,289** | **42,928** | emission (35,513 and 33,152); on the 10 two-mechanism subnets, the subnet-level consensus, dividends, trust and stake weight (9,776 in each) | Yes. These are a consistency check, not independent evidence. |
| All | **387,071** | **364,432** | | |

- **Captures:**
  - [Mainnet capture run 51749335865](https://github.com/Paulo-byt/localnet-lite/actions/runs/51749335865),
    25 Dec 2026, 07:42 to 08:21 UTC, runtime spec 602, chain head 9,798,341. Each subnet is
    read at its latest epoch, between blocks 9,795,329 and 9,798,511.
  - [Mainnet capture run 47485678579](https://github.com/Paulo-byt/localnet-lite/actions/runs/47485678579),
    5 Dec 2026, 05:49 to 06:24 UTC, runtime spec 498. Each subnet is read at its latest
    epoch, between blocks 9,651,329 and 9,653,969.

  Both were read-only, on the public endpoints (finney, and the archive node for past
  state), with a pause between reads.
- **Fixtures:** `tests/fixtures/mainnet-2026-12-25/` (25 Dec) and `tests/fixtures/mainnet/`
  (5 Dec), 3.1 MB each, one gzipped JSON per subnet; each `capture.json` records when and
  where they were captured.
- **Replayed on every push**, offline, on Linux, Windows and macOS
  (`tests/test_mainnet_yuma.py`). The tables below are `tools/mainnet_replay.py`, which CI's
  Linux job also writes to its run summary for both captures.

## Runtime versions

On 25 Dec 2026 mainnet runs runtime spec **602**; on 5 Dec 2026 it ran **498**. Lite's Yuma
was first ported from the official localnet image at spec **497** (subtensor 24e1fc7b); since
26 Dec 2026 Lite's chain follows the localnet **v602** image (spec 602), matching the epoch (`lite/yuma.py`, D12, D24), the emission fold across mechanisms from spec 499 (D27), the coinbase's whole-rao rounding (commits 76adb42 and bc0f14a) and the weights pre-check (a704407).
What it doesn't match is in [LIMITATIONS.md](../LIMITATIONS.md). The epoch code differs
across these specs only as below.

- **498** (d0263cbc3f) is one commit after 24e1fc7b and changes only the version number: its
  release notes say there are no new calls, migrations or parameter changes, and the diff
  touches no pallet file (DECISIONS.md D24).
- **499 to 602**: one change reaches the stored epoch outputs. From spec 499, a subnet with
  several mechanisms stores each uid's emission as the plain **sum** of its mechanisms'
  emissions; before, each was weighted by the mechanism's share of the budget, like the u16
  values (RaoFoundation/subtensor
  [5b97d152](https://github.com/RaoFoundation/subtensor/commit/5b97d15254bdedb42036d087158446232e54bd32),
  "fix: sum stored emission across subnet mechanisms", in
  [release v499](https://github.com/RaoFoundation/subtensor/releases/tag/v499)). The other
  epoch changes between 24e1fc7b and v602 compute the same numbers: the Null stake function
  merged into `get_stake_weights_for_network`, the liquid-alpha bond update rewritten, and
  speed-ups in math.rs. Empty bond rows are now removed instead of stored empty, which the
  replay already treated as the same.

So the replay picks the emission fold by each capture's runtime version: weighted before 499,
summed from 499 on. The u16 values are weighted on both. Lite's own chain sums, as the current
runtime does (DECISIONS.md D27).

### How the 25 Dec capture first came out

The capture run itself replayed with the weighted fold only, and reported 142 of 143.
- Subnet 70 differed by 1 in 7 of its 512 subnet-level u16 values: consensus for uid 0;
  validator trust for uids 0, 1, 2 and 15; and dividends and stake weight for uid 2.
  Through the weighted fold, the budget it recovered was 434.1 alpha instead of 295.2 (the
  usual tempo-360 budget, which the sum recovers). That moved the mechanisms' budget
  shares, which weight the u16 values, in their last digits.
- On subnets 68, 89, 93 and 107 (also two mechanisms), no budget reproduced the stored
  emissions through the weighted fold. So their 4,732 subnet-level values weren't compared,
  yet the subnet still counted as exact.

With the fold picked by runtime version, all 143 replay exactly. An epoch whose values can't
all be compared now counts as not exact, and the table says "NOT COMPARED". The capture's
run summary is kept as it was.

## What is compared

For every subnet, at its epoch block B, every value the epoch stored:

| Per mechanism | Per subnet |
|---|---|
| incentive; the mechanism's consensus; every bond row; each miner's paid units (the chain's `IncentiveAlphaEmittedToMiners` event) | consensus; dividends; validator trust; active; validator permits; stake weight; emission |

Inputs are read as the runtime's order makes the epoch see them:
- the state at B-1;
- weights at B when commit-reveal is on, since that block's reveals land before the epoch;
- the commit queue at B, after those reveals.

Stake is the metagraph runtime API's inherited alpha and TAO per uid, combined as
`get_stake_weights_for_network` does: alpha + TAO x TaoWeight in I64F64, where TaoWeight is
a u64 share of u64::MAX. A neuron registered by an extrinsic in block B itself isn't
compared, because its outputs at B are a fresh neuron's; no fixture in this capture has one.

### Is it circular?

The coinbase drains an epoch's budget from pending storage in the same block, so nothing
stores it afterwards. It is recovered from the chain's own outputs:
- **Miners' budget:** the sum of the miner-emission event.
- **Whole budget:** the one integer that reproduces every uid's stored emission from Lite's
  emission shares. A fixture where no such integer exists fails.
- **Two mechanisms:** from runtime 499 the stored emission is the mechanisms' sum, so the
  search is centred on the sum of stored emissions. Before 499 each mechanism's emission
  was weighted again by its share of the budget, so the search is centred on
  (sum of stored emissions) / Σ(share²). A fixture where no budget fits through its
  runtime's fold is not counted as exact.
- **Null subnets:** each mechanism's validator budget is found the same way.

**What that means for each group of compared values** (`dependence` in `tools/mainnet_replay.py`; the table
printed by `tools/mainnet_replay.py` counts each group; values are 25 Dec, with 5 Dec in
brackets):

| Group | What it proves | Values |
|---|---|---|
| **Independent of the budget**: incentive and consensus (per mechanism), bonds, and on single-mechanism subnets consensus, dividends and validator trust; plus validator permits, activity and stake weight | Lite's Yuma computes them from the captured inputs alone. The budget only scales emission. `test_the_independent_values_do_not_depend_on_the_budget` runs the same epochs with a budget of 1 rao and of a million alpha, on fixtures from every variant: every one of these values comes out identical. Their exact match is direct evidence. | 303,825 (285,908) |
| **Total taken from the chain's event**: each miner's paid units | Their sum *is* the miners' budget, so it can't disagree. What's checked is how that total splits across uids, which comes from Lite's incentive at full I32F32 precision, not the u16 that's stored. | 37,957 (35,596) |
| **Uses the recovered budget**: emission, and on the 10 two-mechanism subnets the subnet-level consensus, dividends, validator trust and stake weight (folded by each mechanism's share of the budget) | The budget was chosen to fit the stored emissions, so these show consistency, not independent agreement: one integer reproduces every uid's stored value at once (up to 1,000 values for one unknown), and it equals the subnet's tempo times its per-block alpha (examples below). | 45,289 (42,928) |

In every fixture of both captures one budget reproduces all stored emissions. Each recovered
budget is the subnet's tempo times the alpha its participants receive per block. Examples, the
same on both dates unless noted:
- subnet 1 (tempo 99): 81.2 alpha;
- most tempo-360 subnets: 295.2 alpha (0.82 per block);
- other tempo-360 subnets: 180 to 360 alpha on 25 Dec (226.8 to 360 on 5 Dec), depending on
  their emission split;
- subnet 19 (tempo 7,200): 5,904 alpha;
- subnet 109 emitted nothing that epoch (on 25 Dec, neither did 3 other tempo-360 subnets).

## What it took to get exact

- **TaoWeight** is a u64 share of u64::MAX, not fixed-point bits. Getting that wrong made
  stake, and everything after it, differ.
- **Liquid alpha's per-bond rates.** The runtime reads each weight and bond row with a
  forward-only walk that assumes ascending columns. Stored weights keep the order the
  validator sent them, and with BondsPenalty at 1 (every subnet in both captures) the clipped weights
  that feed the bonds keep that order too. So every entry after the first out-of-order
  column reads as 0. Lite now does the same; before, two of the five liquid-alpha subnets
  differed (one bond entry, a few dividends by 1).
- **Two mechanisms:** the subnet-level u16 values are folded as
  `epoch_per_mechanism_with_budgets` does: in mechanism order, U64F64, truncated at each
  step. Each uid's emission is folded the same way before runtime 499 and summed from 499
  on (see [Runtime versions](#runtime-versions); found when the 25 Dec capture first
  replayed 142 of 143).

## Every subnet

### 25 Dec 2026, runtime 602: 143 of 143

**143 of 143 mainnet epochs replay exactly** (387,071 of 387,071 stored values equal; runtime spec 602)

Variants: Null 11, Yuma (classic bonds) 84, Yuma3 42, Yuma3 + liquid alpha 6

The budget (not stored after an epoch) is recovered from the chain's own outputs; what each value depends on:

- independent of the budget: 303,825 of 303,825 equal
- uses the recovered budget: 45,289 of 45,289 equal
- total taken from the chain's event: 37,957 of 37,957 equal

| netuid | epoch block | variant | uids | commit-reveal | result |
|---|---|---|---|---|---|
| 1 | 9798254 | Yuma (classic bonds) | 256 | on | exact |
| 2 | 9798225 | Yuma3 + liquid alpha | 256 | on | exact |
| 3 | 9798224 | Null | 1329 | off | exact |
| 4 | 9798223 | Yuma (classic bonds) | 256 | on | exact |
| 5 | 9798222 | Yuma (classic bonds) | 256 | on | exact |
| 6 | 9798221 | Yuma (classic bonds) | 256 | on | exact |
| 7 | 9797992 | Yuma3 | 256 | on | exact |
| 8 | 9798219 | Yuma (classic bonds) | 256 | on | exact |
| 9 | 9798218 | Yuma (classic bonds) | 256 | off | exact |
| 10 | 9798217 | Yuma (classic bonds) | 256 | off | exact |
| 11 | 9798216 | Yuma (classic bonds) | 256 | on | exact |
| 12 | 9798215 | Yuma3 (2 mechanisms) | 64 | on | exact |
| 13 | 9798214 | Yuma (classic bonds) | 256 | on | exact |
| 14 | 9798213 | Yuma3 | 256 | on | exact |
| 15 | 9798212 | Yuma3 + liquid alpha | 256 | on | exact |
| 16 | 9798207 | Yuma3 | 84 | on | exact |
| 17 | 9798210 | Yuma (classic bonds) | 256 | on | exact |
| 18 | 9797613 | Yuma (classic bonds) | 257 | on | exact |
| 19 | 9795329 | Yuma (classic bonds) | 256 | off | exact |
| 20 | 9798208 | Yuma (classic bonds) | 256 | on | exact |
| 21 | 9798206 | Yuma (classic bonds) | 256 | on | exact |
| 22 | 9798205 | Yuma (classic bonds) | 256 | on | exact |
| 23 | 9798204 | Null | 256 | off | exact |
| 24 | 9798203 | Null | 1024 | off | exact |
| 25 | 9798202 | Yuma (classic bonds) | 256 | on | exact |
| 26 | 9798311 | Yuma3 | 228 | on | exact |
| 27 | 9798200 | Yuma3 | 256 | on | exact |
| 28 | 9798199 | Yuma (classic bonds) | 256 | on | exact |
| 29 | 9798198 | Yuma (classic bonds) | 256 | on | exact |
| 30 | 9798197 | Yuma (classic bonds) | 70 | off | exact |
| 31 | 9798196 | Yuma (classic bonds) | 256 | off | exact |
| 32 | 9798195 | Yuma (classic bonds) | 256 | on | exact |
| 33 | 9798194 | Yuma (classic bonds) | 256 | off | exact |
| 34 | 9798193 | Yuma (classic bonds) | 256 | on | exact |
| 35 | 9798326 | Yuma3 | 256 | on | exact |
| 36 | 9798163 | Yuma3 | 87 | on | exact |
| 37 | 9798190 | Null | 256 | on | exact |
| 38 | 9797904 | Yuma (classic bonds) | 256 | off | exact |
| 39 | 9798188 | Yuma (classic bonds) | 256 | off | exact |
| 40 | 9798187 | Yuma3 | 256 | off | exact |
| 41 | 9798186 | Yuma (classic bonds) | 256 | on | exact |
| 42 | 9798185 | Null | 440 | off | exact |
| 43 | 9798184 | Yuma (classic bonds) | 256 | on | exact |
| 44 | 9798183 | Yuma (classic bonds) (2 mechanisms) | 256 | off | exact |
| 45 | 9798182 | Yuma (classic bonds) | 256 | off | exact |
| 46 | 9798181 | Null | 256 | off | exact |
| 47 | 9798313 | Yuma3 | 256 | on | exact |
| 48 | 9798179 | Yuma (classic bonds) | 256 | on | exact |
| 49 | 9798178 | Yuma (classic bonds) | 256 | on | exact |
| 50 | 9798177 | Yuma (classic bonds) | 256 | off | exact |
| 51 | 9798176 | Yuma (classic bonds) | 256 | on | exact |
| 52 | 9798175 | Yuma (classic bonds) | 256 | off | exact |
| 53 | 9798174 | Yuma (classic bonds) | 256 | on | exact |
| 54 | 9798173 | Yuma (classic bonds) | 256 | on | exact |
| 55 | 9798172 | Yuma (classic bonds) | 256 | off | exact |
| 56 | 9798171 | Yuma (classic bonds) | 256 | off | exact |
| 57 | 9798302 | Null | 10 | off | exact |
| 58 | 9798319 | Null | 585 | off | exact |
| 59 | 9798392 | Yuma3 | 256 | on | exact |
| 60 | 9798167 | Yuma (classic bonds) | 256 | on | exact |
| 61 | 9798166 | Yuma (classic bonds) | 256 | on | exact |
| 62 | 9798165 | Yuma (classic bonds) | 256 | off | exact |
| 63 | 9798164 | Yuma (classic bonds) | 256 | on | exact |
| 64 | 9798163 | Yuma (classic bonds) | 256 | off | exact |
| 65 | 9798162 | Yuma (classic bonds) | 256 | on | exact |
| 66 | 9798161 | Yuma (classic bonds) | 256 | off | exact |
| 67 | 9798160 | Yuma (classic bonds) | 256 | on | exact |
| 68 | 9798159 | Yuma (classic bonds) (2 mechanisms) | 64 | on | exact |
| 69 | 9798158 | Yuma3 | 256 | on | exact |
| 70 | 9798393 | Yuma3 (2 mechanisms) | 128 | on | exact |
| 71 | 9798156 | Yuma3 | 256 | on | exact |
| 72 | 9798155 | Yuma (classic bonds) | 256 | on | exact |
| 73 | 9798154 | Yuma (classic bonds) | 256 | on | exact |
| 74 | 9798153 | Yuma (classic bonds) | 256 | on | exact |
| 75 | 9798152 | Yuma (classic bonds) | 256 | off | exact |
| 76 | 9798288 | Yuma3 | 256 | on | exact |
| 77 | 9798150 | Yuma (classic bonds) | 256 | off | exact |
| 78 | 9798286 | Yuma3 | 256 | on | exact |
| 79 | 9798148 | Yuma (classic bonds) | 256 | on | exact |
| 80 | 9798147 | Yuma (classic bonds) | 256 | on | exact |
| 81 | 9798146 | Yuma (classic bonds) | 256 | on | exact |
| 82 | 9798138 | Yuma3 | 82 | off | exact |
| 83 | 9798144 | Yuma (classic bonds) | 256 | off | exact |
| 84 | 9798279 | Yuma3 | 256 | on | exact |
| 85 | 9798142 | Yuma (classic bonds) | 256 | on | exact |
| 86 | 9798273 | Yuma3 | 11 | on | exact |
| 87 | 9798140 | Yuma (classic bonds) (2 mechanisms) | 256 | on | exact |
| 88 | 9798139 | Yuma (classic bonds) | 256 | on | exact |
| 89 | 9798139 | Yuma (classic bonds) (2 mechanisms) | 256 | on | exact |
| 90 | 9798300 | Yuma3 | 165 | off | exact |
| 91 | 9798136 | Yuma (classic bonds) | 256 | on | exact |
| 92 | 9798168 | Yuma3 | 256 | on | exact |
| 93 | 9798134 | Yuma (classic bonds) (2 mechanisms) | 256 | on | exact |
| 94 | 9798133 | Yuma (classic bonds) | 256 | on | exact |
| 95 | 9798132 | Yuma (classic bonds) | 256 | on | exact |
| 96 | 9798131 | Yuma3 + liquid alpha | 256 | on | exact |
| 97 | 9798130 | Yuma (classic bonds) | 256 | off | exact |
| 98 | 9798129 | Yuma (classic bonds) | 256 | on | exact |
| 99 | 9798121 | Yuma3 | 256 | on | exact |
| 100 | 9798127 | Yuma (classic bonds) | 256 | on | exact |
| 101 | 9798126 | Yuma (classic bonds) | 256 | on | exact |
| 102 | 9798125 | Yuma (classic bonds) | 256 | off | exact |
| 103 | 9798127 | Yuma3 | 256 | on | exact |
| 104 | 9798483 | Yuma (classic bonds) (2 mechanisms) | 64 | on | exact |
| 105 | 9798482 | Yuma (classic bonds) | 256 | on | exact |
| 106 | 9798481 | Yuma3 + liquid alpha | 256 | on | exact |
| 107 | 9798480 | Yuma (classic bonds) (2 mechanisms) | 100 | on | exact |
| 108 | 9798385 | Yuma3 | 256 | on | exact |
| 109 | 9798257 | Yuma3 | 256 | on | exact |
| 110 | 9798477 | Yuma (classic bonds) | 256 | off | exact |
| 111 | 9798476 | Yuma (classic bonds) | 256 | on | exact |
| 112 | 9798475 | Yuma (classic bonds) | 256 | on | exact |
| 113 | 9798249 | Yuma3 | 256 | off | exact |
| 114 | 9798473 | Yuma (classic bonds) | 256 | off | exact |
| 115 | 9798472 | Yuma3 | 256 | on | exact |
| 116 | 9798396 | Null | 512 | on | exact |
| 117 | 9798470 | Yuma3 + liquid alpha | 209 | on | exact |
| 118 | 9798469 | Yuma (classic bonds) | 256 | on | exact |
| 119 | 9798468 | Yuma3 | 256 | on | exact |
| 120 | 9798467 | Null (2 mechanisms) | 1000 | off | exact |
| 121 | 9798466 | Yuma (classic bonds) | 256 | off | exact |
| 122 | 9798465 | Yuma3 | 103 | on | exact |
| 123 | 9798464 | Yuma (classic bonds) | 256 | on | exact |
| 124 | 9798463 | Yuma (classic bonds) | 256 | on | exact |
| 125 | 9798462 | Yuma (classic bonds) | 256 | on | exact |
| 126 | 9798461 | Yuma (classic bonds) | 256 | on | exact |
| 127 | 9798460 | Yuma (classic bonds) | 256 | off | exact |
| 128 | 9798459 | Yuma (classic bonds) | 256 | off | exact |
| 129 | 9798450 | Yuma3 | 244 | on | exact |
| 130 | 9798329 | Yuma3 | 256 | on | exact |
| 131 | 9798511 | Yuma3 | 13 | on | exact |
| 132 | 9798327 | Yuma3 | 256 | on | exact |
| 133 | 9798463 | Yuma3 + liquid alpha | 41 | on | exact |
| 134 | 9798333 | Yuma3 | 256 | on | exact |
| 135 | 9798412 | Null | 6 | off | exact |
| 136 | 9798353 | Yuma3 | 43 | on | exact |
| 137 | 9798336 | Yuma3 | 113 | on | exact |
| 138 | 9798177 | Yuma3 | 213 | on | exact |
| 139 | 9798397 | Yuma3 | 50 | off | exact |
| 140 | 9798371 | Yuma3 | 31 | on | exact |
| 141 | 9798323 | Yuma3 | 4 | on | exact |
| 142 | 9798409 | Yuma3 | 195 | on | exact |
| 143 | 9798355 | Yuma3 | 40 | on | exact |

### 5 Dec 2026, runtime 498: 133 of 133

**133 of 133 mainnet epochs replay exactly** (364,432 of 364,432 stored values equal; runtime spec 498)

Variants: Null 8, Yuma (classic bonds) 86, Yuma3 34, Yuma3 + liquid alpha 5

The budget (not stored after an epoch) is recovered from the chain's own outputs; what each value depends on:

- independent of the budget: 285,908 of 285,908 equal
- uses the recovered budget: 42,928 of 42,928 equal
- total taken from the chain's event: 35,596 of 35,596 equal

| netuid | epoch block | variant | uids | commit-reveal | result |
|---|---|---|---|---|---|
| 1 | 9653709 | Yuma (classic bonds) | 256 | on | exact |
| 2 | 9653505 | Yuma3 + liquid alpha | 256 | on | exact |
| 3 | 9653504 | Yuma (classic bonds) | 256 | on | exact |
| 4 | 9653503 | Yuma (classic bonds) | 256 | on | exact |
| 5 | 9653502 | Yuma (classic bonds) | 256 | on | exact |
| 6 | 9653501 | Yuma (classic bonds) | 256 | on | exact |
| 7 | 9653632 | Yuma3 | 256 | on | exact |
| 8 | 9653499 | Yuma (classic bonds) | 256 | on | exact |
| 9 | 9653498 | Yuma (classic bonds) | 256 | off | exact |
| 10 | 9653497 | Yuma (classic bonds) | 256 | off | exact |
| 11 | 9653496 | Yuma (classic bonds) | 256 | on | exact |
| 12 | 9653495 | Yuma3 (2 mechanisms) | 64 | on | exact |
| 13 | 9653494 | Yuma (classic bonds) | 256 | on | exact |
| 14 | 9653493 | Yuma3 | 256 | on | exact |
| 15 | 9653492 | Yuma3 + liquid alpha | 256 | on | exact |
| 16 | 9653487 | Yuma3 | 84 | on | exact |
| 17 | 9653490 | Yuma (classic bonds) | 256 | on | exact |
| 18 | 9653613 | Yuma (classic bonds) | 257 | on | exact |
| 19 | 9651329 | Yuma (classic bonds) | 256 | off | exact |
| 20 | 9653487 | Yuma (classic bonds) | 256 | on | exact |
| 21 | 9653486 | Yuma (classic bonds) | 256 | on | exact |
| 22 | 9653485 | Yuma (classic bonds) | 256 | on | exact |
| 23 | 9653484 | Yuma (classic bonds) | 256 | off | exact |
| 24 | 9653843 | Null | 1024 | off | exact |
| 25 | 9653842 | Yuma (classic bonds) | 256 | on | exact |
| 26 | 9653591 | Yuma3 | 224 | on | exact |
| 27 | 9653840 | Yuma3 | 256 | on | exact |
| 28 | 9653839 | Yuma (classic bonds) | 256 | on | exact |
| 29 | 9653838 | Yuma (classic bonds) | 256 | on | exact |
| 30 | 9653837 | Yuma (classic bonds) | 65 | off | exact |
| 31 | 9653836 | Yuma (classic bonds) | 256 | off | exact |
| 32 | 9653835 | Yuma (classic bonds) | 256 | on | exact |
| 33 | 9653834 | Yuma (classic bonds) | 256 | off | exact |
| 34 | 9653833 | Yuma (classic bonds) | 256 | on | exact |
| 35 | 9653606 | Yuma3 | 256 | on | exact |
| 36 | 9653803 | Yuma3 | 87 | on | exact |
| 37 | 9653830 | Null | 256 | on | exact |
| 38 | 9652464 | Yuma (classic bonds) | 256 | off | exact |
| 39 | 9653828 | Yuma (classic bonds) | 256 | off | exact |
| 40 | 9653827 | Yuma3 | 256 | off | exact |
| 41 | 9653826 | Yuma (classic bonds) | 256 | on | exact |
| 42 | 9653825 | Null | 413 | off | exact |
| 43 | 9653824 | Yuma (classic bonds) | 256 | on | exact |
| 44 | 9653823 | Yuma (classic bonds) (2 mechanisms) | 256 | off | exact |
| 45 | 9653822 | Yuma (classic bonds) | 256 | off | exact |
| 46 | 9653821 | Null | 256 | off | exact |
| 47 | 9653593 | Yuma3 | 219 | on | exact |
| 48 | 9653819 | Yuma (classic bonds) | 256 | on | exact |
| 49 | 9653818 | Yuma (classic bonds) | 256 | on | exact |
| 50 | 9653817 | Yuma (classic bonds) | 256 | off | exact |
| 51 | 9653816 | Yuma (classic bonds) | 256 | on | exact |
| 52 | 9653815 | Yuma (classic bonds) | 256 | off | exact |
| 53 | 9653814 | Yuma (classic bonds) | 256 | on | exact |
| 54 | 9653813 | Yuma (classic bonds) | 256 | on | exact |
| 55 | 9653812 | Yuma (classic bonds) | 256 | off | exact |
| 56 | 9653811 | Yuma (classic bonds) | 256 | off | exact |
| 57 | 9653582 | Null | 10 | off | exact |
| 58 | 9653599 | Null | 537 | off | exact |
| 59 | 9653672 | Yuma3 | 256 | on | exact |
| 60 | 9653807 | Yuma (classic bonds) | 256 | on | exact |
| 61 | 9653806 | Yuma (classic bonds) | 256 | on | exact |
| 62 | 9653805 | Yuma (classic bonds) | 256 | off | exact |
| 63 | 9653804 | Yuma (classic bonds) | 256 | on | exact |
| 64 | 9653803 | Yuma (classic bonds) | 256 | off | exact |
| 65 | 9653802 | Yuma (classic bonds) | 256 | on | exact |
| 66 | 9653801 | Yuma (classic bonds) | 256 | off | exact |
| 67 | 9653800 | Yuma (classic bonds) | 256 | on | exact |
| 68 | 9653799 | Yuma (classic bonds) (2 mechanisms) | 64 | on | exact |
| 69 | 9653798 | Yuma3 | 256 | on | exact |
| 70 | 9653673 | Yuma3 (2 mechanisms) | 128 | on | exact |
| 71 | 9653796 | Yuma3 | 256 | on | exact |
| 72 | 9653795 | Yuma (classic bonds) | 256 | on | exact |
| 73 | 9653794 | Yuma (classic bonds) | 256 | on | exact |
| 74 | 9653793 | Yuma (classic bonds) | 256 | on | exact |
| 75 | 9653792 | Yuma (classic bonds) | 256 | off | exact |
| 76 | 9653568 | Yuma3 | 256 | on | exact |
| 77 | 9653790 | Yuma (classic bonds) | 256 | off | exact |
| 78 | 9653566 | Yuma3 | 256 | on | exact |
| 79 | 9653788 | Yuma (classic bonds) | 256 | on | exact |
| 80 | 9653787 | Yuma (classic bonds) | 256 | on | exact |
| 81 | 9653786 | Yuma (classic bonds) | 256 | on | exact |
| 82 | 9653778 | Yuma3 | 81 | off | exact |
| 83 | 9653784 | Yuma (classic bonds) | 256 | off | exact |
| 84 | 9653559 | Yuma3 | 256 | on | exact |
| 85 | 9653782 | Yuma (classic bonds) | 256 | on | exact |
| 86 | 9653913 | Yuma3 | 8 | on | exact |
| 87 | 9653780 | Yuma (classic bonds) (2 mechanisms) | 256 | on | exact |
| 88 | 9653779 | Yuma (classic bonds) | 256 | on | exact |
| 89 | 9653779 | Yuma (classic bonds) (2 mechanisms) | 256 | on | exact |
| 90 | 9653580 | Yuma3 | 165 | off | exact |
| 91 | 9653776 | Yuma (classic bonds) | 256 | on | exact |
| 92 | 9653808 | Yuma3 | 256 | on | exact |
| 93 | 9653774 | Yuma (classic bonds) (2 mechanisms) | 256 | on | exact |
| 94 | 9653773 | Yuma (classic bonds) | 256 | on | exact |
| 95 | 9653772 | Yuma (classic bonds) | 256 | on | exact |
| 96 | 9653771 | Yuma3 + liquid alpha | 256 | on | exact |
| 97 | 9653770 | Yuma (classic bonds) | 256 | off | exact |
| 98 | 9653769 | Yuma (classic bonds) | 256 | on | exact |
| 99 | 9653761 | Yuma3 | 256 | on | exact |
| 100 | 9653767 | Yuma (classic bonds) | 256 | on | exact |
| 101 | 9653766 | Yuma (classic bonds) | 256 | on | exact |
| 102 | 9653765 | Yuma (classic bonds) | 256 | off | exact |
| 103 | 9653766 | Yuma3 | 256 | on | exact |
| 104 | 9653763 | Yuma (classic bonds) (2 mechanisms) | 64 | on | exact |
| 105 | 9653762 | Yuma (classic bonds) | 256 | on | exact |
| 106 | 9653761 | Yuma3 + liquid alpha | 256 | on | exact |
| 107 | 9653760 | Yuma (classic bonds) (2 mechanisms) | 100 | on | exact |
| 108 | 9653665 | Yuma3 | 216 | on | exact |
| 109 | 9653897 | Yuma3 | 256 | on | exact |
| 110 | 9653757 | Yuma (classic bonds) | 256 | off | exact |
| 111 | 9653756 | Yuma (classic bonds) | 256 | on | exact |
| 112 | 9653755 | Yuma (classic bonds) | 256 | on | exact |
| 113 | 9653889 | Yuma3 | 256 | off | exact |
| 114 | 9653753 | Yuma (classic bonds) | 256 | off | exact |
| 115 | 9653752 | Yuma3 | 256 | on | exact |
| 116 | 9653676 | Null | 512 | on | exact |
| 117 | 9653750 | Yuma3 + liquid alpha | 208 | on | exact |
| 118 | 9653749 | Yuma (classic bonds) | 256 | on | exact |
| 119 | 9653748 | Yuma3 | 256 | on | exact |
| 120 | 9653747 | Null (2 mechanisms) | 1000 | on | exact |
| 121 | 9653746 | Yuma (classic bonds) | 256 | off | exact |
| 122 | 9653745 | Yuma3 | 102 | on | exact |
| 123 | 9653744 | Yuma (classic bonds) | 256 | on | exact |
| 124 | 9653743 | Yuma (classic bonds) | 256 | on | exact |
| 125 | 9653742 | Yuma (classic bonds) | 256 | on | exact |
| 126 | 9653741 | Yuma (classic bonds) | 256 | on | exact |
| 127 | 9653740 | Yuma (classic bonds) | 256 | off | exact |
| 128 | 9653739 | Yuma (classic bonds) | 256 | off | exact |
| 129 | 9653730 | Yuma3 | 206 | on | exact |
| 130 | 9653969 | Yuma3 | 256 | on | exact |
| 131 | 9653791 | Yuma3 | 7 | on | exact |
| 132 | 9653967 | Yuma3 | 161 | on | exact |
| 133 | 9653743 | Yuma3 | 10 | on | exact |
