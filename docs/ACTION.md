# The GitHub Action

Run your subnet's tests and scenarios on a Lite chain in GitHub Actions. You get a report per
neuron in the job summary and, on pull requests, the incentive changes against your base
branch.

```yaml
name: Subnet
on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read
  actions: read                  # the base branch's report, for the diff on pull requests

jobs:
  lite:
    runs-on: ubuntu-latest       # windows-latest and macos-latest work too
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: Paulo-byt/localnet-lite@v0.3.0
        with:
          test-command: pip install -e . pytest && python -m pytest
          scenarios: scenarios/*.yaml
```

## What it does

1. **Installs** `localnet-lite[sdk]` from PyPI into a virtual environment of its own (on
   `PATH` for the steps after it). The tag picks the version: `@v0.3.0` installs 0.3.0.
   The publish workflow makes each `vX.Y.Z` tag only after X.Y.Z is on PyPI. On
   Windows, `bittensor-core` comes from this repository's attested wheel releases, as
   [QUICKSTART](QUICKSTART.md) installs it, because PyPI has no Windows wheel for it.
2. **Starts Lite** (`lnl up`, or `lnl fork load` with `fork:`), sets `LNL_MODE=lite`, runs
   your `test-command`, and stops the chain afterwards. Tests that use the pytest fixtures
   ([PYTEST.md](PYTEST.md)) don't need the chain; they make their own.
3. **Runs each scenario** on a fresh in-process chain with blocks on demand, so the numbers
   are the same on every run, and writes the report:
   - a table per scenario with each neuron's incentive, dividends and emission;
   - for every neuron that earned no incentive, `lnl why`'s explanation from the same epoch;
   - on a pull request, a table of every neuron whose incentive changed against the base
     branch.
4. **Uploads** the report as an artifact (`localnet-lite-report-<OS>`, JSON).
5. **Fails** when a test fails or a scenario doesn't go as its file expects. The report is
   still written and uploaded first.

## Inputs

| Input | Default | What it does |
|---|---|---|
| `python-version` | `3.13` | Python for localnet-lite: 3.11 to 3.13 on Linux and macOS, 3.13 on Windows. |
| `version` | the tag's | A localnet-lite version from PyPI. Without a version tag, the latest. |
| `test-command` | (none) | Your tests, run in `working-directory` with Lite up and `LNL_MODE=lite`. |
| `scenarios` | (none) | Scenario files, separated by spaces or new lines; globs allowed. A pattern that matches nothing is an error. |
| `fork` | (none) | A fork file (`lnl fork save`), the chain the tests and each scenario start from (commit-reveal off, so it runs offline). |
| `working-directory` | `.` | Where the tests run and paths are resolved. |
| `compare` | `true` | On pull requests, diff incentives against the base branch's report. |
| `report-name` | `localnet-lite-report-<OS>` | The artifact's name. In a matrix, make it unique per job. |
| `package` | (none) | Advanced: a pip requirement to install instead of PyPI's (a path such as `.[sdk]`, or a URL). |
| `github-token` | the job's token | Reads the base branch's report. |

Output: `report`, the JSON report's path.

## The diff on pull requests

On a pull request, the action looks for the latest successful **push** run of the same
workflow on the base branch and downloads its report artifact (same `report-name`). So the
workflow must run on pushes to the base branch too, and the job needs `actions: read`. If
there is no such run yet, the summary has no diff, and a notice says why. The pull request
still runs.

Each scenario's numbers come from blocks on demand, with no wall-clock timing. So a change
in the table is a change your pull request made (to the scenario, or to code it runs), not
noise.

## Evidence

- **A real pull request** ([#1](https://github.com/Paulo-byt/localnet-lite/pull/1),
  closed): it reweights `scenarios/many_miners.yaml`. Its [job summary](https://github.com/Paulo-byt/localnet-lite/actions/runs/48408039989) shows the
  incentive changes against main's latest report, on Linux, Windows and macOS: m1
  0.4000 -> 0.5000, m3 0.2000 -> 0.1500, m4 0.1000 -> 0.0500, and m2 unchanged.
- `.github/workflows/action-test.yml` uses the action as a project would, on Linux, Windows
  and macOS. It installs from the checkout (`package: .[sdk]`), runs a subnet made with
  `lnl new subnet` and its pytest tests, and reports every shipped scenario. Each push to
  main uploads the reports that pull requests are compared with.
- `lnl scenario report` is the command behind the report; you can run it locally too:
  `lnl scenario report scenarios/*.yaml --base main-report.json`.
- Tests: `tests/test_report.py` (the report, the explanations, the diff, a failed
  scenario) and `tests/test_workflows.py` (every action the Action uses is pinned to a
  full commit SHA).

## Limits

- The action runs Lite only. Real mode needs a codespace
  ([REAL_MODE.md](REAL_MODE.md)), which a workflow can't start for you.
- Lite's limits apply ([LIMITATIONS.md](LIMITATIONS.md)). Commit-reveal scenarios need
  the drand beacon over the internet, which GitHub's runners have.
