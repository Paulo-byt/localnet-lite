# Real mode: live check of the registration fix (1 Dec 2026)

The live codespace is `lnl-real` (`basicLinux32gb`, 2 cores, 8 GB), resumed from Shutdown each
time, on the Windows 11 laptop with 7.88 GB of RAM. Fix under test:
[D13](../DECISIONS.md) (`a74fff9`), with parity pinned and timed (`8629b3b`, `06df185`).

## Session 1 (01:15:41–01:23:21, about 8 min)

| Check | Result |
|---|---|
| Resume to RPC / first finalized block | 82.1 s / 83.1 s; `gh` forwarder 38.2 MB |
| Link RTT, laptop → codespace node (`chain_getHeader`, 30 calls, keep-alive) | median **218 ms**, p90 266 ms, min 208, max 361 |
| Finality lag on the node | median 5 blocks (4–8) |
| `NextKey` rotation | changed in 11 of 12 blocks |
| One **shielded** registration (SDK default), 5 attempts | **0/1**: BadProof ×3, Invalid ×2 |
| One **unshielded** registration (`submit_call(..., shielded=False)`) | **1/1, first attempt** |
| Reference subnet, by-hand order (`owner.py`, `miner.py`, `validator.py`), `LNL_MODE=real` | **passed**: miner uid 1 registered first time, served; validator scored it (0.93) and `set_weights: True`; 0 retries; 104 s |
| Laptop RAM while running it | forwarder 40.7 MB, owner 62.3, miner 64.5, validator 65.7; **170.7 MB at peak concurrently** |
| `lnl parity scenarios/basic.yaml` | every Real step OK. The *Lite* side lost its local connection (`WinError 64`, with 0.25 GB of RAM free), so the run was inconclusive. Fixed in `3f849ab` (reads reconnect) |

## Session 2 (23:17:50–23:21:39, about 4 min)

| Check | Result |
|---|---|
| Resume to RPC / first finalized block | 75.7 s / 78.4 s; forwarder 38.0 MB |
| `lnl parity scenarios/basic.yaml` | **PARITY: 41 matching, 0 differing.** Every Real step on its first attempt, registration included. Bonds 12451 on both; emission 4,100,022,880 on both; Real reports `Yuma3On: true`, `LiquidAlphaOn: false`, `BondsPenalty: 65535`. The one expected difference is the owner's stake (block timing) |
| Full report | [parity_live_basic.txt](parity_live_basic.txt) |

Both sessions ended with `lnl down --real`, and the codespace was confirmed **Shutdown**. Live
codespace time this phase was about 12 minutes over 2 sessions (budget: 3 sessions, 3 hours).
