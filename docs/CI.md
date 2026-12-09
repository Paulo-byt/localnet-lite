# CI: what runs when, and how failures are counted

Every push to `main` runs seven workflows: **CI**, **Real mode and parity**, **Fresh user**,
**macOS** (CI's and Fresh user's macOS jobs), **Action** (the GitHub Action used as a
project would, on 3 OSes), **Landing page** and **Soak (Lite, Windows)**. Three manual ones
run on demand: **Mainnet capture**, **Install from the index** and **Pool flake diagnosis**.
The README badges show CI, Real mode and parity, and Fresh user, for push runs.

## macOS: an essential set on every push, in a workflow of its own; everything nightly

GitHub-hosted macOS runners are scarce. A job can wait for one and then be cancelled before
any step runs ("The job was not acquired by Runner ... even after multiple attempts"). One
Fresh user job needed five attempts in December 2026. And such a job fails the run it is in,
even with `continue-on-error` (run 48390702690: every job that ran passed, one macOS job
never got a runner, and the run was marked failed). So the matrices
(`.github/ci_matrix.json`, chosen by `scripts/ci_plan.py`) come in three sets:

| | CI and Fresh user, on every push and pull request | **macOS** workflow, on every push | Full (nightly, `workflow_dispatch` with `full`, before every PyPI publish) |
|---|---|---|---|
| CI `test` | Linux 3.11, 3.12, 3.13; Windows 3.13 | macOS 3.13 | all of these, plus macOS 3.11, 3.12 |
| CI `sdk-extra` (the suite with the SDK, every scenario, the fork check) | Linux 3.11, 3.12, 3.13 | macOS 3.13 | all of these, plus macOS 3.11, 3.12 |
| Fresh user `docs` | Linux, Windows | macOS | all three |
| Fresh user `install` | Linux (pip, uv, git; 3.11 to 3.13), Windows (pip, uv, git) | macOS pip 3.13 | all of these, plus macOS uv, git, 3.11, 3.12 |

macOS is covered on every push: the suite, the SDK suite with every scenario and the fork
check, the documented commands, and a package install. The **macOS** workflow runs them by
calling CI and Fresh user with `set: macos`. The full matrix runs nightly (CI at 03:17 UTC,
Fresh user at 03:37 UTC), and inside the **Publish to PyPI** workflow, which must pass it
before it builds anything.

## A job GitHub never ran is not a failure; a job that failed is

A job cancelled for want of a runner has a clear record: no runner (`runner_id` 0, empty
`runner_name`) and no steps. A job that ran and failed always has steps.
`scripts/ci_capacity.py` uses that record:

- **The gate job.** Each of CI, Fresh user and Action ends with a `gate` job. It fails the
  run if any job really failed, on any OS, and lists each job that never got a runner as a
  warning.
- **One automatic re-run.** The **Re-run jobs that got no runner** workflow watches the
  push workflows. When a run's first attempt has a job that never got a runner, and no job
  really failed, it re-runs those jobs, once. If any job ran and failed, nothing is re-run:
  a real failure stays red.

So the badges show real failures only: CI's and Fresh user's push runs have no macOS jobs,
and the badges count push runs, not the nightly ones. A real macOS failure turns the
**macOS** run red. If GitHub still has no macOS runner after the re-run, the macOS run is
red too, and its gate's summary says "no real failures" and names the jobs that never ran.

## The pool flake on the official localnet

See [evidence/pool_flake.md](evidence/pool_flake.md).
