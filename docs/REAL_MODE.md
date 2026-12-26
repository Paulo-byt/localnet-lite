# Real mode

Real mode runs the **official subtensor localnet** (the real chain runtime, not Lite's
simulation) in a GitHub Codespace and forwards its ports to your laptop. Your miner and
validator still run on the laptop, unchanged:

```
LNL_MODE=real   +   client = localnet_lite.connect()
```

Use it to confirm behaviour against the real runtime, to run `lnl parity`, or when you need
chain behaviour Lite doesn't model yet ([LIMITATIONS.md](LIMITATIONS.md)). Day-to-day development is cheaper and faster on Lite.

> **Status (1 Dec 2026):** Real mode works end to end on a live codespace
> ([evidence](evidence/real_mode_live_2026-12-01.md)).
>
> | | Cold (created) | Warm (resumed) |
> |---|---|---|
> | Node answers RPC | 130 s | 76–84 s |
> | First finalized block | 134 s | 78–88 s |
>
> - **Machine:** `basicLinux32gb` (2 cores, 8 GB).
> - **Link RTT, laptop to node:** 218 ms median.
> - **Laptop RAM:** the `gh` forwarder uses 38–41 MB. The reference subnet's owner, miner and
>   validator plus the forwarder peaked at 171 MB together.
> - **The reference subnet** (`LNL_MODE=real`) registers, serves and sets weights, with no
>   retries.
> - **`lnl parity scenarios/basic.yaml` reports PARITY** on the live codespace: 41 fields
>   match, including Yuma consensus, incentive, dividends, emission and bonds.
>
> Neuron registration works through the link because Real mode registers in the clear
> ([D13](DECISIONS.md)). The first live run (30 Nov) failed 0 of 20 times with Shield
> ([evidence](evidence/real_mode_live_2026-11-30.md),
> [investigation](evidence/registration_investigation.md)).
## Before you start

1. Install the GitHub CLI (`gh`) and log in: `gh auth login`.
2. Give the token the Codespaces scope (this opens a browser to approve it):

   ```
   gh auth refresh -h github.com -s codespace
   ```

   Without it, `lnl up --real` stops with that exact command.
3. The SDK on the laptop: `uv sync --extra sdk` (on Windows, the README's install
   section). Real mode needs no Docker and no Rust on the laptop.

## Commands

| Command | What it does |
|---|---|
| `lnl up --real` | Finds your codespace named `lnl-real` for this repository and resumes it if it's stopped. If there is none, creates **one** on the smallest machine type GitHub offers for the repository (fewest cores, then least memory; 2 cores for personal accounts today) with a **30-minute idle timeout**. Then forwards ports 9944/9945 in the background through an SSH tunnel (`gh codespace ssh -- -N -L 9944:127.0.0.1:9944 ...`; `LNL_REAL_FORWARD=ports` uses `gh codespace ports forward` instead, [D16](DECISIONS.md)) and waits until the node answers RPC. |
| `lnl up --real --port 19944` | Same, forwarding to local ports 19944/19945 (if 9944 is taken). |
| `lnl down --real` | Stops the port forwarder and the codespace. The codespace keeps its disk, so the next `lnl up --real` resumes it. |
| `lnl down --real --delete` | Stops the forwarder and **deletes** the codespace (asks first; `--yes` skips the prompt). |
| `lnl parity <scenario>` | Runs a scenario on Lite and on Real and reports the differences ([below](#parity)). |

`LNL_REAL_REPO=owner/repo` creates the codespace from your fork instead of
`Paulo-byt/localnet-lite`.

`connect()` with `LNL_MODE=real` finds the node in this order: `$LNL_REAL_ENDPOINT`, then
the port `lnl up --real` forwarded (`.lnl/real.json`), then `ws://127.0.0.1:9944`. It never
falls back to a public endpoint.

## How it works

```
laptop                                   GitHub Codespace (2 cores)
──────                                   ──────────────────────────
miner.py ─┐                              compose: localnet  ← official image, pinned digest
          ├─ connect() ── ws://127.0.0.1:9944 ══ gh codespace ssh tunnel ══ :9944 / :9945
validator ┘   (LNL_MODE=real)            compose: workspace (shares localnet's network)
```

- [`.devcontainer/devcontainer.json`](../.devcontainer/devcontainer.json) uses
  [`compose.yaml`](../.devcontainer/compose.yaml). The `localnet` service runs
  `ghcr.io/raofoundation/subtensor-localnet@sha256:d927a972…d82ae` with the image's own
  entrypoint. This is the image Lite's defaults were captured from
  (`localnet_capture.json`), with the same defaults: 0.25 s blocks and tempo 10. A test
  fails if the two digests ever diverge.
- The `workspace` service is a small Ubuntu shell sharing the localnet's network, so
  `localhost:9944` inside the codespace is the node. It has Node.js, because Codespaces'
  port forwarding runs `node` inside the dev container, and sshd, so `gh codespace ssh` and
  `gh codespace logs` work. The localnet's ports are also published on the codespace VM's
  loopback (127.0.0.1 only).
- If the node is still starting when `lnl up --real` begins forwarding, the forwarder may
  exit. `lnl up --real` restarts it until the node answers.
- **The link to the codespace stalls now and then** (10 to over 45 s; the relay behind
  `gh`, [investigation](evidence/real_forwarder_investigation.md)). Real-mode `connect()`
  and `lnl parity` therefore check the link first, and restart a dead or stalled forwarder
  (up to 120 s). A connect that still lands in a stall is retried, up to 3 attempts. If
  nothing helps you get one line: `Lost the link to the codespace ... Run: lnl up --real`.
  A stall in the middle of a long-running command (a miner serving for an hour) no longer
  ends it: the client keeps reconnecting, a link keeper restores the forwarder within about
  10 s, and block waits pick up where they were ([D19](DECISIONS.md)).
- The SSH tunnel needs a key: on first use `gh` creates `~/.ssh/codespaces.auto` on your
  laptop, as it does for any `gh codespace ssh`.
- **The chain starts from genesis every time the codespace starts.** Subnets, registrations
  and weights don't survive `lnl down --real`, an idle timeout, or a resume.
- On the laptop, the only process `lnl up --real` leaves running is the port forwarder
  (`gh`, with its `ssh` child). Its pid and command are in `.lnl/real.json`, and
  `lnl down --real` kills it, including one that `connect()` restarted.

### Differences from Lite you'll notice

- **Funding:** //Alice holds 1,000,000 TAO. In the parity runs, //Charlie and //Bob
  already held enough to create a subnet and register, so no top-up was needed. The
  scenario runner checks each role's balance and tops it up from //Alice only if it's
  short; the report lists what it found.
- **AdminFreezeWindow is 10** with tempo 10, so an owner's hyperparameter call (such as
  turning commit-reveal off) is rejected in every block except the epoch block. The
  scenario runner has root (//Alice, the localnet sudo key) set it to 0 first. Lite
  already uses 0 (DECISIONS.md D8). To run your own owner code (such as the reference
  subnet) on Real, do the same once after each `lnl up --real`:
  `LNL_MODE=real uv run python -m localnet_lite.real_setup`. It refuses to run unless
  `LNL_MODE=real`, because it signs with a public dev key.
- **Registration is shielded (MEV Shield)** by the SDK, and on 0.25 s blocks through a
  link it doesn't land. Real mode therefore registers unshielded, with `register_limit`
  through the SDK's private substrate layer (below); Lite keeps the SDK default.

### When MEV Shield is used

The SDK MEV-shields neuron registration (`bt.BurnedRegister`) always, and the collateral
AMM buy (`bt.AddCollateral`) always. On the official localnet's 0.25 s blocks, a shielded
submission must reach the node within about two blocks of reading the rotating shield key,
inside an 8-block era that starts 4–6 blocks behind the head. Through a link with about
100 ms or more of round trip, the SDK's own round trips take longer. With Shield, the first
live run landed 0 of 20 registrations, and CI 0 of 4 at 100–500 ms RTT
([investigation](evidence/registration_investigation.md)). With bittensor 11.3.17 it still
fails: 0 of 4 at each of 50, 100, 150 and 250 ms one-way delay, 4 of 4 at 0 ms
([run 51890580662](https://github.com/Paulo-byt/localnet-lite/actions/runs/51890580662)).

That SDK also removed the public opt-out: `submit_call` refuses `burned_register`, and
refuses `register_limit` unless it is shielded. So Real mode sends `register_limit`
unshielded through the SDK's private substrate layer (`client._substrate`), with the price
capped at Burn x 1.05 (the SDK's default tolerance), signed by the same coldkey. Through the
same link that landed 4 of 4 at 301 ms and 4 of 4 at 502 ms RTT, all on the first attempt
([probe run 51903634243](https://github.com/Paulo-byt/localnet-lite/actions/runs/51903634243)).
It's safe here because the official localnet in your codespace is private, its accounts are
public dev keys, and there is nothing to front-run; the chain applies the same call either
way. It's used only in Real mode's registration path, and a test fails loudly if the SDK
changes that private layer ([D13](DECISIONS.md)).

| Your code, on Real | Shielded? |
|---|---|
| `client = localnet_lite.connect()`, then `await client.execute(bt.BurnedRegister(netuid=n), wallet)` | **No.** The client `connect()` returns in Real mode sends the `register_limit` call `BurnedRegister` wraps, unshielded, through the SDK's private substrate layer: the same call and price cap, signed by the same coldkey. |
| `localnet_lite.connect_blocking()`, then `sub.execute(bt.BurnedRegister(...), wallet)` | **No**, the same way. |
| `client.submit_call(bt.calls.SubtensorModule.burned_register(...), wallet)`, or `register_limit` with `shielded=False` | **Refused by the SDK** (bittensor 11.3.17): use `execute(bt.BurnedRegister(...))` or the helper below. |
| `localnet_lite.registration.burned_register(client, wallet, netuid)` | **No**: the helper the reference subnet and `lnl new subnet` projects use. |
| `execute(bt.BurnedRegister(...), wallet, shielded=True)`, `client.submit_shielded(...)`, `proxy_for=...`, or a client `Policy` that refuses raw calls | **Yes**, as you asked or as the SDK requires. Through a codespace link it may not land. |
| `bt.AddCollateral` | **Yes**, always (the SDK never sends an AMM buy in the clear). |
| A plain `bt.Client(...)` you build yourself, not through `connect()` | **Yes**, the SDK default. |
| Lite mode (`LNL_MODE=lite`), any of the above | As the SDK decides: Lite accepts shielded submissions and applies the inner call (LIMITATIONS B7). |

CI checks the first two rows through a 300 ms-RTT link on every push. A fresh `lnl new
subnet` project and a script calling `execute(bt.BurnedRegister)` directly both register
on the official localnet, with no MevShield event (`remote-link` job,
`tools/own_code_registration.py`).

## Known issues

- **Chain state is lost when the codespace stops** (see "How it works").

## Costs and quota

Codespaces is billed to the GitHub account that creates the codespace. The figures below
are from [GitHub's Codespaces billing docs](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces)
as of 30 Nov 2026; check there for current numbers.

| | GitHub Free | GitHub Pro |
|---|---|---|
| Included compute per month | 120 core-hours (60 hours on a 2-core machine) | 180 core-hours (90 hours) |
| Included storage per month | 15 GB-month | 20 GB-month |
| After the quota, 2-core machine | $0.18 per hour | $0.18 per hour |
| After the quota, storage | $0.07 per GB-month | $0.07 per GB-month |

Without a payment method, Codespaces is blocked once the quota is used up rather than
billed. What `lnl` does to keep usage low:

- **One** codespace, on the **smallest** machine type, with a **30-minute idle timeout**:
  if you forget `lnl down --real`, it stops itself after 30 idle minutes.
- `lnl down --real` stops it at once. A stopped codespace uses no compute but still uses
  storage, so `--delete` when you're done for a while.

## The alternative: the same image on any Docker host

Real mode only needs a reachable node running the official image. If you have no
Codespaces quota, or prefer your own machine, run the same image anywhere Docker runs (a
Linux server, a cloud VM, a desktop; not required on the laptop):

```
docker run -d --name local_chain -p 9944:9944 -p 9945:9945 \
  ghcr.io/raofoundation/subtensor-localnet@sha256:d927a972081cda2797091aa59dcc7034543223af6c358b801e119d46724d82ae
```

Then point the laptop at it, through an SSH tunnel
(`ssh -N -L 9944:127.0.0.1:9944 you@host`) or directly on a trusted network:

```
LNL_MODE=real LNL_REAL_ENDPOINT=ws://<host>:9944
lnl parity scenarios/basic.yaml --real-endpoint ws://<host>:9944
```

This is exactly what the CI parity job does (Docker on a GitHub runner). Don't expose
port 9944 to the internet: the dev accounts' keys are public, and the node is a dev
chain.

## Parity

`lnl parity scenarios/basic.yaml` runs one [scenario](../scenarios/) twice: on a private
Lite chain started for the run and stopped afterwards, and on the Real node. Then it
prints:

- **Steps**: each step's chain call with the outcome on each side (`ok`, or the chain
  error name), and whether they match;
- **Differences**: anything that should be identical and isn't. That covers step
  outcomes, uids, hotkeys, axons, validator permits, Yuma's consensus, incentive and
  dividends, emission (rao), stored weights and bonds rows, and the subnet's Yuma settings.
  Lite ports Yuma from the runtime ([D12](DECISIONS.md)), so these are compared exactly;
- **Expected differences**: only fields that depend on block timing, each with its cause,
  summarised one line per cause at the top of the report:
  - `active` (same rule, different block counts);
  - alpha stake (it accumulates every epoch);
  - an emission difference of at most one fixed-point unit of the epoch budget, and only
    when that neuron's stake already differs;
- **Notes**: the netuid (it depends on the chain's history), Real's registration retries,
  and the Real-only setup.

The exit code is 1 if there's any difference. `--json out.json` saves everything.
