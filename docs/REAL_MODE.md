# Real mode

Real mode runs the **official subtensor localnet** (the real chain runtime, not Lite's
simulation) in a GitHub Codespace and forwards its ports to your laptop. Your miner and
validator still run on the laptop, unchanged:

```
LNL_MODE=real   +   client = localnet_lite.connect()
```

Use it to confirm against the real runtime something Lite only approximates, mainly
emissions (Yuma); to run `lnl parity`; or when you need chain behaviour Lite doesn't model
yet. Day-to-day development is cheaper and faster on Lite.

> **Status, first live run (30 Nov 2026,** [evidence](evidence/real_mode_live_2026-11-30.md)**):**
> `lnl up --real` creates and resumes the codespace, and the node is reachable from the laptop:
>
> | | Cold (created) | Warm (resumed) |
> |---|---|---|
> | Node answers RPC | 130 s | 84 s |
> | First finalized block | 134 s | 88 s |
>
> - **Machine:** `basicLinux32gb` (2 cores, 8 GB).
> - **Laptop RAM:** the `gh` forwarder uses 38–39 MB. With an owner and a miner also
>   running, the laptop side peaked at 103 MB.
> - **Not working yet: registering a neuron through the codespace link.** All 20 shielded
>   registration attempts failed (BadProof ×13, AncientBirthBlock ×3, shield flake ×2, era
>   expired ×2). So neither the reference subnet nor `lnl parity` has completed on a live
>   codespace (see [Known issues](#known-issues)).
> - **Where it does work:** against the same image on a CI runner, where the node is local,
>   the scenarios complete and `lnl parity` reports PARITY.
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
| `lnl up --real` | Finds your codespace named `lnl-real` for this repository and resumes it if it's stopped. If there is none, creates **one** on the smallest machine type GitHub offers for the repository (fewest cores, then least memory; 2 cores for personal accounts today) with a **30-minute idle timeout**. Then runs `gh codespace ports forward 9944:9944 9945:9945` in the background and waits until the node answers RPC. |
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
          ├─ connect() ── ws://127.0.0.1:9944 ══ gh port forward ══ :9944 / :9945
validator ┘   (LNL_MODE=real)            compose: workspace (shares localnet's network)
```

- [`.devcontainer/devcontainer.json`](../.devcontainer/devcontainer.json) uses
  [`compose.yaml`](../.devcontainer/compose.yaml). The `localnet` service runs
  `ghcr.io/raofoundation/subtensor-localnet@sha256:90eaa14c…ffae8` with the image's own
  entrypoint. This is the image Lite's defaults were captured from
  (`localnet_capture.json`), with the same defaults: 0.25 s blocks and tempo 10. A test
  fails if the two digests ever diverge.
- The `workspace` service is a small Ubuntu shell sharing the localnet's network, so
  `localhost:9944` inside the codespace is the node. It has Node.js, because Codespaces'
  port forwarding runs `node` inside the dev container, and sshd, so `gh codespace ssh` and
  `gh codespace logs` work. The localnet's ports are also published on the codespace VM's
  loopback (127.0.0.1 only).
- If the node is still starting when `lnl up --real` begins forwarding, the forwarder exits
  on the first refused connection. `lnl up --real` restarts it until the node answers.
- **The chain starts from genesis every time the codespace starts.** Subnets, registrations
  and weights don't survive `lnl down --real`, an idle timeout, or a resume.
- On the laptop, the only process `lnl up --real` leaves running is the `gh` port
  forwarder. Its pid is in `.lnl/real.json`, and `lnl down --real` kills it.

### Differences from Lite you'll notice

- **Funding:** //Alice holds 1,000,000 TAO. In the parity runs, //Charlie and //Bob
  already held enough to create a subnet and register, so no top-up was needed. The
  scenario runner checks each role's balance and tops it up from //Alice only if it's
  short; the report lists what it found.
- **AdminFreezeWindow is 10** with tempo 10, so an owner's hyperparameter call (such as
  turning commit-reveal off) is rejected in every block except the epoch block. The
  scenario runner has root (//Alice, the localnet sudo key) set it to 0 first. Lite
  already uses 0 (DECISIONS.md D8).
- **Registration is shielded (MEV Shield)** and on 0.25 s blocks it sometimes doesn't
  land. Both the reference subnet and the scenario runner retry it up to 10 times. Through
  a live codespace it hasn't landed at all yet (Known issues).

## Known issues

- **Shielded registration (`BurnedRegister`) fails through the codespace link. Unresolved.**
  On the first live run (30 Nov), 0 of 20 attempts landed: BadProof ("the signature does not
  match the extrinsic payload") ×13, AncientBirthBlock ×3, a shield flake ("the pool marked
  the extrinsic invalid") ×2, and the inner extrinsic expiring (era expired or
  ShieldInnerExpired) ×2. Against the same image on a CI runner, where the node is local,
  the same registrations land in 2–4 attempts, with occasional BadProof or
  AncientBirthBlock retries (DECISIONS.md D10). The difference is the round trip between
  the laptop and the codespace on 0.25 s blocks. The cause isn't established, and retries
  don't overcome it. Calls that aren't shielded (subnet creation, sudo, reads) work through
  the link.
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
  ghcr.io/raofoundation/subtensor-localnet@sha256:90eaa14cfa40ce0d5cf383ee8377acc91defdaf6b5d3982a7db1cf04148ffae8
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
- **Differences**: anything that should be identical and isn't (step outcomes, neuron
  uids, hotkeys, axons, validator permits, stored weights rows, commit-reveal state);
- **Expected differences**: fields Lite approximates on purpose: incentive, dividends,
  rank, trust, consensus, emission and stake. Lite's emissions are a simplified model, not
  Yuma, so these are shown side by side but never count as differences;
- **Notes**: the netuid (it depends on the chain's history), Real's registration retries,
  and the Real-only setup.

The exit code is 1 if there's any difference. `--json out.json` saves everything.
