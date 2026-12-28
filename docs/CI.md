# CI: what runs when, and how failures are counted

Every push to `main` runs seven workflows: **CI**, **Real mode and parity**, **Fresh user**,
**macOS** (CI's and Fresh user's macOS jobs), **Action** (the GitHub Action used as a
project would, on 3 OSes), **Landing page** and **Soak (Lite, Windows)**. Nightly, CI and
Fresh user run their full matrices, and **Upstream watch** tests against the newest upstream
releases ([below](#upstream-watch-the-newest-sdk-and-localnet-image-nightly)). Three manual
ones run on demand: **Mainnet capture**, **Install from the index** and **Pool flake
diagnosis**. The README badges show CI, Real mode and parity, and Fresh user, for push runs.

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

**From 26 Dec 2026 until 0.4.0 was on PyPI** (`DOCS_AS_PUBLISHED_ON_WINDOWS`, now off), Fresh
user's `docs` job, which normally runs the
docs' package install with the wheel built from the commit, ran it on Windows as published
(PyPI's 0.3.4 with release r5), because the docs named r5 and the commit's wheel needs
bittensor-core 0.1.24. The `install` job tested the commit's wheel on Windows with r10
throughout.

**macOS label (from 28 Dec 2026):** every macOS job requests `macos-15`, not `macos-latest`,
which got no runner too often to publish 0.4.0 (DECISIONS.md D30). The jobs are unchanged.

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

## Upstream watch: the newest SDK and localnet image, nightly

`.github/workflows/upstream-watch.yml` runs every night at 04:41 UTC, and on demand, on Linux
and Windows only. It tests Localnet Lite against what's newest upstream, without changing
anything: the newest releases are installed over our pin inside the run, and nothing is
committed, tagged, attested or published. It replaced the weekly Latest-SDK drift job and
keeps its chain-call trace check.

| Job | What it checks |
|---|---|
| `resolve` | The newest bittensor and bittensor-core on PyPI (no pre-releases), the newest official localnet image tag (`vNNN`) and its digest, mainnet's runtime spec version (one read-only call), and our pins (`tools/upstream.py`) |
| `suite (ubuntu-latest)`, `suite (windows-latest)` | The full test suite with the newest bittensor and bittensor-core |
| `core-wheel` | Builds the newest bittensor-core's Windows wheel from its PyPI sdist (sha256 checked against PyPI), with the same steps as the release build (`.github/actions/build-core-wheel`), when no build of that version is cached. It's a workflow artifact only, and the Windows suite uses it. It is never attested or released: only `windows-wheel.yml` does that, by hand |
| `parity / ...` | Real mode and parity's jobs (every scenario, the probes, the remote link) on the newest localnet image with the newest SDK |
| `mainnet / capture` | A read-only replay sample: one mainnet subnet per epoch branch in the newest committed capture (`tests/fixtures/mainnet-2026-12-25`, about 14), captured fresh and replayed through Lite's Yuma with the fold of mainnet's current runtime ([D27](DECISIONS.md#d27-the-emission-fold-across-mechanisms-follows-the-captures-runtime-2026-12-25)); any difference, or any value it can't compare, fails it |
| `trace` | The newest SDK's chain calls against the stored trace, on the image that trace was captured on, so only the SDK varies |
| `report` | Opens or updates the one issue (below) |

**How to read its issue.** When a job really fails (a job GitHub never ran doesn't count, as
[above](#a-job-github-never-ran-is-not-a-failure-a-job-that-failed-is)), `report` opens one
issue titled **"Upstream watch: <what broke>"**, for example "Upstream watch: test suite,
parity". If one is already open, it comments on it with the new run and retitles it. Each
comment lists the newest versions next to our pins, the image tag and digest, mainnet's spec
version, every failed job with its failed steps, and the run link. When a later run passes,
it comments "passed again"; a maintainer closes the issue. Its only write permission is
`issues: write`, on the `report` job.

**Expected failures until the pin moves.** Until the `sdk` extra pins the newest bittensor
and bittensor-core (and Real mode's baseline is the newest image), `suite`, `parity` and
`trace` fail on the newest releases. That's expected: the open issue tracks it in public
until the pin moves. The first run (25 Dec 2026,
[run 51781859543](https://github.com/Paulo-byt/localnet-lite/actions/runs/51781859543),
[issue #2](https://github.com/Paulo-byt/localnet-lite/issues/2)) found:
- `suite (ubuntu-latest)`: 24 of 1,068 tests fail, because Lite's substrate has no
  `reserve_nonce_pair` and registration now goes through `register_limit`.
- `suite (windows-latest)` didn't run its tests: there was no Windows wheel to install.
- `core-wheel`: bittensor-core 0.1.24 doesn't compile on the Windows runner (MSVC 14.52).
  risc0-sys 1.5.1's bundled `poolstl.hpp` fails with C2589 in `std::min`/`std::max`.
- `parity`: on the official image the newest SDK refuses burned registration in the clear
  ("use SubtensorModule.register_limit with limit_price"), so the probes and the remote
  link fail.
- `trace`: the reference workload's calls change, `+reserve_nonce_pair -account_next_index`
  and `+register_limit -burned_register`.
- `mainnet` passes: the sample replays exactly.

That run also showed that a parity report in which both sides stopped with an error said
PARITY. It now says "NOT RUN IN FULL" and fails (`tests/test_parity.py`). No earlier
parity run or committed report had a side that stopped.

## The pool flake on the official localnet

See [evidence/pool_flake.md](evidence/pool_flake.md).
