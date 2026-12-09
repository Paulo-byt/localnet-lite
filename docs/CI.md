# CI: what runs when, and how failures are counted

Every push to `main` runs six workflows: **CI**, **Real mode and parity**, **Fresh user**,
**Action** (the GitHub Action used as a project would, on 3 OSes), **Landing page** and
**Soak (Lite, Windows)**. Three manual ones run on demand: **Mainnet
capture**, **Install from the index** and **Pool flake diagnosis**. The README badges show
CI, Real mode and parity, and Fresh user.

## macOS: an essential set on every push, the full matrix nightly and before releases

GitHub-hosted macOS runners are scarce. A job can wait for one and then be cancelled before
any step runs ("The job was not acquired by Runner ... even after multiple attempts"). One
Fresh user job needed five attempts in December 2026. So the matrices
(`.github/ci_matrix.json`, chosen by `scripts/ci_plan.py`) are split in two:

| | On every push and pull request | Full (nightly, `workflow_dispatch` with `full`, before every PyPI publish) |
|---|---|---|
| CI `test` | Linux 3.11, 3.12, 3.13; Windows 3.13; **macOS 3.13** | adds macOS 3.11, 3.12 |
| CI `sdk-extra` (the suite with the SDK, every scenario, the fork check) | Linux 3.11, 3.12, 3.13; **macOS 3.13** | adds macOS 3.11, 3.12 |
| Fresh user `docs` | Linux, Windows, **macOS** | the same |
| Fresh user `install` | Linux (pip, uv, git; 3.11 to 3.13), Windows (pip, uv, git), **macOS pip 3.13** | adds macOS uv, git, 3.11, 3.12 |

macOS is covered on every push: the suite, the SDK suite with every scenario and the fork
check, the documented commands, and a package install. The full matrix runs nightly (CI at
03:17 UTC, Fresh user at 03:37 UTC). It also runs inside the **Publish to PyPI** workflow,
which runs it and must pass it before it builds anything.

## A job GitHub never ran is not a failure; a job that failed is

A job cancelled for want of a runner has a clear record: no runner (`runner_id` 0, empty
`runner_name`) and no steps. A job that ran and failed always has steps.
`scripts/ci_capacity.py` uses that record:

- **The gate job.** Each of CI, Fresh user and Action ends with a `gate` job. It fails the run if
  any job really failed, on any OS. A job that never got a runner is a warning in the
  summary, not a failure. The macOS jobs are marked `continue-on-error`, so it is the gate,
  not GitHub's raw job status, that decides the run's result. A real macOS failure still
  fails the run.
- **One automatic re-run.** The **Re-run jobs that got no runner** workflow watches the
  push workflows (the Action's included). When a run's first attempt has a job that never
  got a runner, and no job really failed, it re-runs those jobs, once. If any job ran and
  failed, nothing is re-run: a real failure stays red.

So the badges show real failures only. If GitHub has no macOS runner even on the re-run,
the run is still green and its summary says which jobs never ran. That macOS coverage then
waits for the next push or the nightly run.

## The pool flake on the official localnet

See [evidence/pool_flake.md](evidence/pool_flake.md).
