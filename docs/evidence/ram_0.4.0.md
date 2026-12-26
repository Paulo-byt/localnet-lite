# Lite's RAM on 0.4.0 (26 Dec 2026)

**What is measured.** The peak resident memory (RSS) of each process while the reference
subnet runs on Lite: the chain (`lnl-state`), one miner and one validator, two validator
rounds with weights set, at the official localnet's 0.25 s blocks. The headline number is
the **sum of the three peaks** (each process's own peak, whenever it happened); the
concurrent peak (all three sampled at the same moment) is lower. The command is the one CI
runs on `windows-latest` (`.github/workflows/ci.yml`, "RAM of lnl-state + miner + validator"):

```
python -m examples.reference_subnet.run_lite --rounds 2 --block-time 0.25 --json ram.json
```

**Where.** A Windows 11 laptop with 7.9 GB of RAM, Python 3.13.18, bittensor 11.3.17 and
bittensor-core 0.1.24 (this project's Windows wheel, release
[bittensor-core-0.1.24-win_amd64-r10](https://github.com/Paulo-byt/localnet-lite/releases/tag/bittensor-core-0.1.24-win_amd64-r10)),
at commit `29afec7`.

| Run | lnl-state | miner | validator | Sum of peaks | Concurrent peak | Rounds with weights set | Processes left behind |
|---|---|---|---|---|---|---|---|
| 1 | 28.8 MB | 65.2 MB | 66.4 MB | **160.3 MB** | 158.6 MB | 2 | none |
| 2 | 28.6 MB | 65.3 MB | 65.9 MB | **159.8 MB** | 158.2 MB | 2 | none |

Two earlier runs the same day, on the 0.4.0 branch before the v602 parity fixes, gave the same
picture: sums of 159.4 and 159.1 MB, lnl-state 28.4 and 28.5 MB.

**On CI.** The same command on `windows-latest` (Python 3.13.17), at commit `b0d9ad7`
([CI run 51981652490](https://github.com/Paulo-byt/localnet-lite/actions/runs/51981652490), job
`sdk-windows`, artifact `lite-ram-windows`):

| lnl-state | miner | validator | Sum of peaks | Concurrent peak | Rounds with weights set | Processes left behind |
|---|---|---|---|---|---|---|
| 30.8 MB | 66.1 MB | 70.7 MB | **167.7 MB** | 165.3 MB | 2 | none |

`lnl doctor` takes the higher of the laptop and CI, 167.7 MB, rounded up to a whole 168 MB, as
the least free memory Lite fits in ([DECISIONS.md D17](../DECISIONS.md)).

**So:** chain, miner and validator together use about 160 MB on the laptop (167.7 MB on CI); the chain process alone (the
memory `lnl status` shows) peaks at 28 to 29 MB. Neither run wrote to the home folder.

**Before.** 0.3.x measured about 170 MB (170.1 to 170.8 MB over 7 runs on 9 Dec 2026) and
30 to 46 MB for the chain alone ([DECISIONS.md D9](../DECISIONS.md)).
