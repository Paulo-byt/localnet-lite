# Lite soak test on Windows: 60 minutes, memory flat (readiness A5)

`tools/soak.py --minutes 60` on a GitHub `windows-latest` runner (workflow "Soak (Lite,
Windows)", run [47214870949](https://github.com/Paulo-byt/localnet-lite/actions/runs/47214870949),
commit `06f2a42`, 3 Dec). The Lite chain (0.25 s blocks), the reference owner, miner, and a
validator that runs until stopped, as separate processes; each process tree's RSS sampled
every minute. The test fails on growth over 5 MB after the 2-minute warm-up, a slope over
6 MB/h, a validator that stopped setting weights, or anything left running.

**Reading the numbers.** RSS on Windows is the working set. Windows trims the working set of
processes that mostly wait, so all three fall over the hour, from about 62–66 MB to about
19 MB for the miner and validator. That is trimming, not a leak. The test's question is
whether anything *grows*, and nothing does: every slope is negative, and the chain process
stays between 25 and 38 MB.

A 10-minute version runs on every push to main (`.github/workflows/soak.yml`).

**Re-run at the end of Phase 8** (4 Dec, commit `50f50e7`, run
[47309629289](https://github.com/Paulo-byt/localnet-lite/actions/runs/47309629289)), with the
coinbase's TAO side, commitments and the pool in Lite: **FLAT** again. Weights were set 140
times (12 in the last 5 minutes), and nothing was left running.

| Process | after warm-up | at the end | growth | slope | min / max |
|---|---|---|---|---|---|
| lnl-state | 27.2 MB | 26.1 MB | -1.1 MB | -1.36 MB/h | 26.1 / 37.8 MB |
| miner | 37.3 MB | 20.0 MB | -17.3 MB | -4.31 MB/h | 19.7 / 60.0 MB |
| validator | 40.1 MB | 19.9 MB | -20.2 MB | -7.27 MB/h | 19.8 / 63.9 MB |

**Re-run at the end of Phase 8C** (5 Dec, commit `69d5d13`, run
[47502622646](https://github.com/Paulo-byt/localnet-lite/actions/runs/47502622646)), with
`lnl why`'s epoch log, the commit-reveal mask, liquid alpha and fork support in Lite:
**FLAT** again. Weights were set 142 times (12 in the last 5 minutes), and nothing was left
running.

| Process | after warm-up | at the end | growth | slope | min / max |
|---|---|---|---|---|---|
| lnl-state | 26.5 MB | 25.7 MB | -0.8 MB | -0.85 MB/h | 25.2 / 35.4 MB |
| miner | 35.5 MB | 19.7 MB | -15.8 MB | -3.77 MB/h | 19.7 / 56.0 MB |
| validator | 38.1 MB | 19.9 MB | -18.2 MB | -6.65 MB/h | 19.9 / 59.8 MB |

The 3 Dec run's full minute-by-minute report follows.

What changed to keep it flat (A3): Lite now keeps block timestamps and transaction results
for the last 4096 only (before, results grew by one per transaction).

---
Soak: 60.0 min on Windows 2025Server, Python 3.13.17, 0.25 s blocks; sampled every 60 s; warm-up 2 min.

**FLAT.** Weights set 140 times (12 in the last 5 minutes); left running: nothing.

| Process | after warm-up | at the end | growth | slope | min / max |
|---|---|---|---|---|---|
| lnl-state | 26.8 MB | 26.0 MB | -0.8 MB | -0.84 MB/h | 25.2 / 37.7 MB |
| miner | 38.2 MB | 19.9 MB | -18.3 MB | -3.66 MB/h | 18.6 / 61.0 MB |
| validator | 41.3 MB | 19.1 MB | -22.2 MB | -7.75 MB/h | 18.5 / 65.5 MB |

| Minute | lnl-state | miner | validator | total | weights set so far |
|---|---|---|---|---|---|
| 0.1 | 38.8 | 62.2 | 7.6 | 108.6 | 0 |
| 1.1 | 38.8 | 62.5 | 66.9 | 168.2 | 2 |
| 2.1 | 37.7 | 61.0 | 65.5 | 164.2 | 4 |
| 3.1 | 26.8 | 38.2 | 41.3 | 106.3 | 7 |
| 4.1 | 26.1 | 24.1 | 26.6 | 76.8 | 9 |
| 5.1 | 26.1 | 20.1 | 20.3 | 66.5 | 11 |
| 6.1 | 26.2 | 20.3 | 20.1 | 66.6 | 14 |
| 7.1 | 26.2 | 20.0 | 20.1 | 66.3 | 16 |
| 8.1 | 25.3 | 18.8 | 18.6 | 62.7 | 18 |
| 9.1 | 25.3 | 18.7 | 18.6 | 62.6 | 21 |
| 10.1 | 25.4 | 18.8 | 18.6 | 62.8 | 23 |
| 11.1 | 25.5 | 18.8 | 18.7 | 63.0 | 25 |
| 12.1 | 25.4 | 18.8 | 18.7 | 62.9 | 28 |
| 13.1 | 25.3 | 18.7 | 18.6 | 62.6 | 30 |
| 14.1 | 25.2 | 18.6 | 18.5 | 62.3 | 32 |
| 15.1 | 25.3 | 18.6 | 18.5 | 62.4 | 35 |
| 16.1 | 25.2 | 18.7 | 18.5 | 62.4 | 37 |
| 17.1 | 25.3 | 18.7 | 18.5 | 62.5 | 39 |
| 18.1 | 25.3 | 18.7 | 18.5 | 62.5 | 42 |
| 19.1 | 25.3 | 18.7 | 18.6 | 62.6 | 44 |
| 20.1 | 26.0 | 18.7 | 18.6 | 63.3 | 46 |
| 21.1 | 26.0 | 18.7 | 18.6 | 63.3 | 49 |
| 22.1 | 26.0 | 18.7 | 18.6 | 63.3 | 51 |
| 23.1 | 26.0 | 18.7 | 18.6 | 63.3 | 53 |
| 24.1 | 26.0 | 18.7 | 18.6 | 63.3 | 56 |
| 25.1 | 26.0 | 18.7 | 18.6 | 63.3 | 58 |
| 26.1 | 26.0 | 18.7 | 18.6 | 63.3 | 60 |
| 27.1 | 26.0 | 18.7 | 18.6 | 63.3 | 63 |
| 28.1 | 26.0 | 18.7 | 18.6 | 63.3 | 65 |
| 29.1 | 26.0 | 18.7 | 18.6 | 63.3 | 67 |
| 30.1 | 26.0 | 18.7 | 18.7 | 63.4 | 70 |
| 31.1 | 26.1 | 18.7 | 18.9 | 63.7 | 72 |
| 32.1 | 26.1 | 18.7 | 18.9 | 63.7 | 74 |
| 33.1 | 26.1 | 18.7 | 18.9 | 63.7 | 77 |
| 34.1 | 25.9 | 18.7 | 18.9 | 63.5 | 79 |
| 35.1 | 26.0 | 18.7 | 18.9 | 63.6 | 81 |
| 36.1 | 26.0 | 18.7 | 18.9 | 63.6 | 84 |
| 37.1 | 26.0 | 18.7 | 18.9 | 63.6 | 86 |
| 38.1 | 26.0 | 44.2 | 18.9 | 89.1 | 89 |
| 39.1 | 26.0 | 44.2 | 18.9 | 89.1 | 91 |
| 40.1 | 26.0 | 32.3 | 18.9 | 77.2 | 93 |
| 41.1 | 26.0 | 20.1 | 19.0 | 65.1 | 96 |
| 42.1 | 26.0 | 20.1 | 19.0 | 65.1 | 98 |
| 43.1 | 26.0 | 20.1 | 19.0 | 65.1 | 100 |
| 44.1 | 26.0 | 20.1 | 19.0 | 65.1 | 103 |
| 45.1 | 26.0 | 19.9 | 19.0 | 64.9 | 105 |
| 46.1 | 26.0 | 19.9 | 19.0 | 64.9 | 107 |
| 47.1 | 26.0 | 19.9 | 19.0 | 64.9 | 110 |
| 48.1 | 26.0 | 19.9 | 19.0 | 64.9 | 112 |
| 49.1 | 26.0 | 19.9 | 19.0 | 64.9 | 114 |
| 50.1 | 26.0 | 19.9 | 19.1 | 65.0 | 117 |
| 51.1 | 26.0 | 19.9 | 19.1 | 65.0 | 119 |
| 52.1 | 26.0 | 20.0 | 19.1 | 65.1 | 121 |
| 53.1 | 26.0 | 20.0 | 19.1 | 65.1 | 124 |
| 54.1 | 26.0 | 20.0 | 19.1 | 65.1 | 126 |
| 55.1 | 26.1 | 20.0 | 19.1 | 65.2 | 128 |
| 56.1 | 26.1 | 20.0 | 19.1 | 65.2 | 131 |
| 57.1 | 26.1 | 20.0 | 19.1 | 65.2 | 133 |
| 58.1 | 26.0 | 19.9 | 19.1 | 65.0 | 135 |
| 59.1 | 25.9 | 19.8 | 19.0 | 64.7 | 138 |
