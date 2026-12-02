# Registration through a 300 ms-RTT link: every CI run

The permanent CI test (`remote-link` job in `.github/workflows/real-mode.yml`) runs
`lnl parity basic` against the official localnet through `tools/delay_proxy.py`
(150 ms each way). Generated from the Actions history by
`scripts/remote_link_history.py`; cancelled runs upload no report and aren't listed.

**Miner registrations landed: 15 of 15, 15 on the first attempt, across 15 runs.** Before the fix, 0 of 20 shielded registrations landed
through the codespace link ([investigation](registration_investigation.md)).

| Run | Date | Commit | Registration | Attempts | Parity | Job |
|---|---|---|---|---|---|---|
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46870637531/job/143423563675) | 2026-12-02 | `b7ed2f4` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46777973769/job/143108346179) | 2026-12-02 | `9d6dc7d` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46774774671/job/143097285925) | 2026-12-01 | `875f7d3` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46773717238/job/143093596869) | 2026-12-01 | `5cfefe5` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46770399751/job/143082261238) | 2026-12-01 | `7b2cd8a` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46769442433/job/143078896183) | 2026-12-01 | `4f2f5cf` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46768728223/job/143076416359) | 2026-12-01 | `27dc8fa` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46767930949/job/143073522458) | 2026-12-01 | `d4e5bd7` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46766996695/job/143070253626) | 2026-12-01 | `faceddd` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46765135703/job/143063719551) | 2026-12-01 | `5ab97c7` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46760108923/job/143046154468) | 2026-12-01 | `ff352d0` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46758131907/job/143039211607) | 2026-12-01 | `3f849ab` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46543017979/job/142286350105) | 2026-12-01 | `06df185` | 1/1 | 1 | PARITY | success |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46541931979/job/142282575887) | 2026-12-01 | `8629b3b` | 1/1 | 1 | DIFFERENCES FOUND | failure |
| [run](https://github.com/Paulo-byt/localnet-lite/actions/runs/46539182203/job/142273079074) | 2026-11-30 | `a74fff9` | 1/1 | 1 | DIFFERENCES FOUND | success |

Runs where parity found a difference:
- `8629b3b` (job failure): registration 1/1; differences: bonds of owner (u16)
- `a74fff9` (job success): registration 1/1; differences: bonds of owner (u16)

Until `8629b3b` the job piped parity into `tee` without `pipefail`, so it passed
even when parity found a difference. `8629b3b` added `pipefail`, and `06df185`
fixed the bonds difference (observation reads pinned to one block).
