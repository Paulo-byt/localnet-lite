# Troubleshooting

Every message Localnet Lite can print, what it means, and the fix. Search this page for the
words in your message. (`tests/test_docs.py` checks that each error the code can raise
appears here.)

## Setup and the SDK

| Message | Meaning | Fix |
|---|---|---|
| `This needs the bittensor SDK: uv sync --extra sdk` | `lnl scenario run`, `lnl parity` and the reference subnet use the SDK, which is an optional extra. | Installed as a package: install `localnet-lite[sdk]`, with the `[sdk]` ([QUICKSTART.md](QUICKSTART.md)). In a clone: `uv sync --extra sdk` on macOS/Linux; on Windows, QUICKSTART's "From a clone" block. |
| `Failed to build bittensor-core`, or `cargo` / `rustc` not found, during an install | The install command lost `--only-binary bittensor-core`, so pip or uv tried to compile the SDK's native part from source. | Run the install exactly as in [QUICKSTART.md](QUICKSTART.md), with `--only-binary bittensor-core`. Localnet Lite never needs Rust. |
| `no wheels with a matching platform tag`, or `Could not find a version that satisfies the requirement bittensor-core` (Windows) | Upstream has no Windows wheel for `bittensor-core` (LIMITATIONS U1), and the command lacks the `--find-links` line that points at this project's. | Add `--find-links https://github.com/Paulo-byt/localnet-lite/releases/expanded_assets/bittensor-core-0.1.24-win_amd64-r10`, as in QUICKSTART. |
| `running scripts is disabled on this system` (PowerShell, at `.venv\Scripts\activate`) | Windows' default execution policy blocks the venv's activation script. | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, once. Or skip activating and prefix each command with `uv run` (it finds the folder's `.venv`). |
| `Error: Localnet Lite on Windows needs Python 3.13, and this is Python 3.12` (from `lnl doctor`), or `Can't run here: Localnet Lite on Windows needs Python 3.13` (any other `lnl` command) | On Windows, Localnet Lite supports Python 3.13 only: before 3.13 the SDK's `keyfiles.py` calls `os.fchmod`, which Windows lacks, so wallet files can't be written (LIMITATIONS U2), and CI tests Windows on 3.13 alone (DECISIONS D23). Linux and macOS support 3.11 to 3.13. | `uv python install 3.13`, then recreate the environment: `uv venv --python 3.13`, and install again. |
| ``Warning: `python` on your PATH is Python 3.12: on Windows the bittensor SDK can't write wallet files before Python 3.13`` | `lnl` itself runs on 3.13, but the `python` a miner or validator would start with is older (same `os.fchmod` reason). | Run your subnet with the venv's Python (activate it, or `uv run`), or put 3.13 first on PATH. |
| `unknown LNL_MODE=...: use 'lite' or 'real', or unset it for the normal SDK client` | `LNL_MODE` has a typo. It never falls back to mainnet silently. | Set `LNL_MODE=lite` or `LNL_MODE=real`, or unset it. |
| `dev keys (//Alice, ...) have public secrets and are only allowed with LNL_MODE=lite or LNL_MODE=real` | `dev_wallet()` refuses outside a local chain, because anyone can sign with these keys. | Set `LNL_MODE=lite` (or `real`). On public networks use a real wallet. |
| `unknown dev account ...; choose one of alice, bob, charlie, dave, eve, ferdie` | Only the standard Substrate dev accounts exist. | Use one of those names. |
| `Recommendation: Lite mode. N GB of N GB RAM is free. Lite uses up to 168 MB (chain + miner + validator), which leaves room for ...` (`lnl doctor`) | At least 0.7 GB is free: Lite plus headroom for the OS and your other apps ([D17](DECISIONS.md)). | Nothing: `uv run lnl up`. |
| `Recommendation: Lite mode, but close apps first. ... so it will run; but with under 0.7 GB free, Windows is near its limit and everything may slow down.` | Lite fits, but little is left for everything else. | Close one of the listed top apps (the last line says whether that is enough to run comfortably), or carry on: Lite will run. |
| `Recommendation: Real mode. Only N MB of N GB RAM is free: less than Lite itself needs.` | Less is free than Lite's own measured peak: up to 168 MB on 0.4.0, the higher of the laptop (160.3 MB) and windows-latest CI (167.7 MB), rounded up ([ram_0.4.0.md](evidence/ram_0.4.0.md)). | Close the listed top apps (the last line says whether that is enough for Lite), or use Real mode: `lnl up --real`. |

## The Lite chain (`lnl up`, `lnl down`, `lnl status`, `lnl top`)

| Message | Meaning | Fix |
|---|---|---|
| `Lite chain not running (no .lnl/state.json): start it with lnl up, or set LNL_LITE_ADDR` | `connect()` in Lite mode found no running chain in this folder's state directory. | Run `uv run lnl up` in the same folder (or set `LNL_HOME` to the folder `lnl up` used). |
| `Lite chain not running at 127.0.0.1:PORT: start it with lnl up` | The chain recorded in `state.json` isn't answering (it stopped, or the machine restarted). | `uv run lnl up` starts a new one. |
| `Lite chain is not running. Start it with: lnl up` / `Lite chain was not running.` | `lnl status` / `lnl down` found nothing to report or stop. | Nothing to fix; `lnl up` starts it. |
| `lnl-state exited with N; see .lnl/lnl-state.log` | The chain process failed at start. | Read `.lnl/lnl-state.log`. A common cause is an incomplete install: in a clone run `uv sync`; otherwise re-run the install command. |
| `lnl-state did not start within 15s` | The chain didn't answer in time; usually a very busy or low-memory machine. | Run `uv run lnl doctor`, close memory-heavy apps, and retry. |
| `commit-reveal: can't reach the drand beacon (...): N weight commits waiting to be revealed` (`lnl status`, `.lnl/lnl-state.log`) | A subnet has commit-reveal on, and Lite can't fetch the drand pulses that reveal its commits (no network, or the beacon is down). Lite keeps producing blocks and retrying. As on the chain, a commit not revealed by the end of its reveal epoch is dropped (the message counts those too). | Reconnect: pending commits then reveal on their own. For offline work, turn commit-reveal off for the subnet (Lite's default). |
| `Lite chain closed the connection (was lnl down run?)` | The chain stopped while your process was using it. | Start it again with `lnl up`. |
| `lost the connection to the Lite chain during 'OP'` | The OS dropped the local connection during a request that changes state (reads are retried automatically). | Check with `lnl status`, then retry the step. |
| `lnl-state error: ...` / `unknown op ...` | The chain received a request it couldn't handle. Usually mismatched versions of the tool and the running chain. | `lnl down`, then `lnl up` from the same environment. |
| `localnet-lite: Lite doesn't support <X> yet. Run it against the real chain instead: LNL_MODE=real` | Your code (or the SDK on its behalf) used a call, storage item or runtime API that Lite doesn't model (LIMITATIONS B8). | Use Real mode for that part, or file an issue with the call's name. |
| `Lite runs spec 602, not N` | Your code signed or submitted with `expected_spec_version=N` (a reviewed proposal pins the runtime it was reviewed on), and Lite's chain reports runtime spec 602, the runtime of the official localnet image it follows (v602; 0.3.x reported 497). | Regenerate the proposal against Lite, or drop `expected_spec_version` for local testing; to test it against the official runtime, use Real mode. |
| `localnet-lite: Real-mode registration sends register_limit through the SDK's private substrate layer, client._substrate (compose, query, submit), and bittensor X changed it (...)` | Real mode registers neurons unshielded, because a shielded registration can't land through the codespace link (DECISIONS.md D13). The SDK has no public way to do that, so Localnet Lite uses its substrate layer, and this bittensor release changed it. | Install the bittensor version `localnet-lite[sdk]` pins (`pip install "localnet-lite[sdk]"` again), or file an issue with the message. |

## Chain errors you'll meet in development

These come from the chain itself, with the pallet's own name. Lite raises the same names in
the same order as the official localnet.

| Error | Meaning | Fix |
|---|---|---|
| `SettingWeightsTooFast` | A neuron may set weights once every `WeightsSetRateLimit` blocks (100 on localnet), counted from registration too. | Wait; the reference validator does this for you (`blocks_until_weights_allowed`). |
| `BadRequest` or `NeuronNoValidatorPermit` when setting weights | Only neurons with a validator permit may set weights. On a new subnet only the owner has one; others earn one through stake, at the next epoch. From 0.4.0, as on the official localnet v602 image, the node refuses such a call at submission with `BadRequest` ("The node rejected the extrinsic as a bad request (unclassified validity failure)."): nothing is included or charged. 0.3.x and older runtimes showed `NeuronNoValidatorPermit` after inclusion. | Validate with the owner's hotkey, or stake first ([staking.yaml](../scenarios/staking.yaml)). |
| `InvalidIpAddress` | The chain rejects exactly `127.0.0.1` in `serve_axon` (LIMITATIONS U6). | Publish `127.0.0.2`, or your machine's IPv4. The reference miner picks one for you. |
| `HotKeyAlreadyRegisteredInSubNet` | That hotkey already has a uid on the subnet. | Nothing to do, or use another hotkey. |
| `AdminActionProhibitedDuringWeightsWindow` | On the official localnet, owner hyperparameter calls are blocked near each epoch (AdminFreezeWindow 10 at tempo 10). Lite uses 0. | Real mode's runner sets it to 0 as root first; for your own code, run `LNL_MODE=real uv run python -m localnet_lite.real_setup` once after `lnl up --real`. |
| `SlippageTooHigh` | A stake would move the pool price beyond the limit (default 5%). A new subnet's pool holds its lock cost in TAO: 1000 TAO for the first one on a fresh chain, more for later ones. | Stake less, raise `rate_tolerance`, or pass `slippage_protection=False`. |
| `SubtokenDisabled` | The subnet hasn't been activated. | The owner calls `start_call` first. |
| `NotEnoughBalanceToStake` / `CannotAffordLockCost` | Not enough free TAO. On Lite every dev account starts with 10,000 TAO; on Real, //Alice has the most. | Fund the account (Real: transfer from //Alice). |
| `BadProof`, `AncientBirthBlock`, `ShieldInnerExpired`, `ShieldKeyExpired`, `ShieldInnerExpiredBeforeBroadcast` on registration through Real mode | MEV-shielded registration can't land through a remote link on 0.25 s blocks ([investigation](evidence/registration_investigation.md)). | Use `localnet_lite.registration.burned_register(client, wallet, netuid)`, which registers in the clear in Real mode (D13). |

## Real mode (`lnl up --real`, `lnl down --real`)

| Message | Meaning | Fix |
|---|---|---|
| `Real mode needs the GitHub CLI: install it from https://cli.github.com, then run gh auth login and gh auth refresh ...` (shown as `Real mode failed: ...`) | `gh` isn't installed or isn't on PATH. | Install it, then `gh auth login`. |
| `your gh token lacks the codespace scope; run: gh auth refresh -h github.com -s codespace` | The token can't manage codespaces. | Run that command (it asks you to approve in a browser). |
| ``` `gh codespace ...` failed: ... ``` / ``` `gh ...` timed out after Ns ``` | `gh` returned an error, such as quota or billing, or a network problem. | Read gh's message. For quota see [REAL_MODE.md](REAL_MODE.md#costs-and-quota). Retry after a network glitch. |
| `GitHub offers no codespace machine types for OWNER/REPO` | Codespaces isn't available for that repository or account. | Use your fork (`LNL_REAL_REPO=you/localnet-lite`) or [any Docker host](REAL_MODE.md#the-alternative-the-same-image-on-any-docker-host). |
| `gh codespace create printed no codespace name` | `gh` changed its output, or creation failed quietly. | Check `gh codespace list`; retry `lnl up --real`. |
| `codespace NAME is Failed` / `still Starting after 900s` | The codespace didn't come up. | Retry. If it repeats, see the codespace's log: `gh codespace logs -c NAME`. |
| `local port(s) 9944 in use (another node or lnl up --real?); free them or pick others with --port` | Something already listens on 9944/9945. | Stop it, or run `lnl up --real --port 19944`. |
| `the localnet didn't answer on ws://127.0.0.1:PORT in 600s` | The codespace is up, but the node never answered through the forward. | `lnl down --real`, then `lnl up --real`. To diagnose, `gh codespace ssh -c NAME` and check the `localnet` container. |
| `No Real-mode node answers at ws://...` (from `lnl parity`); in `lnl down --real`, errors start with `Real mode:` | Parity needs a running Real node. | `lnl up --real`, or `--real-endpoint` for any host running the official image. |
| `--delete only applies to --real.` | `lnl down --delete` without `--real`. | `lnl down --real --delete`. |
| `Note: the Real chain starts from block 0 every time the codespace starts` | Informational: the official image is a fresh dev chain each start (LIMITATIONS B10). | Re-create subnets after `lnl up --real`; scenarios do this themselves. |
| `real_setup only runs with LNL_MODE=real (it uses //Alice, a public dev key)` | `python -m localnet_lite.real_setup` was run in Lite mode or with no mode set. | Lite needs no setup. On Real: `LNL_MODE=real uv run python -m localnet_lite.real_setup`. |
| `Couldn't allow subnet-owner settings at any block (ERROR). Run: lnl up --real` (from `real_setup`; the root call is in `<state dir>/real-setup.log`) | The sudo call that lets owners change settings at any block failed. | Run `lnl up --real` again (it waits until the node answers) and check that it is the official localnet (//Alice is its sudo key). |
| `Real mode ready: subnet owners can change settings at any block, as on Lite ...` | Informational (`real_setup`): root set the localnet's AdminFreezeWindow to 0, as Lite does (D8). | Nothing. |
| `` `gh codespace list` couldn't reach GitHub (3 tries): ...; check your internet connection `` | `gh` hit a network error (such as `TLS handshake timeout`) three times in a row; Real mode retries such errors twice. | Check your connection, then run the command again. |
| `... Stopped codespace NAME again, so it isn't left running.` | `lnl up --real` failed after asking GitHub to resume or create the codespace, so it stopped it again. | Fix the cause in the first part of the message, then `lnl up --real`. |
| `... Couldn't stop codespace NAME (...). Stop it with: lnl down --real (or in the browser at https://github.com/codespaces).` | `lnl up --real` failed after a resume, and stopping the codespace failed too (usually no network). | `lnl down --real` once you're back online, or stop it in the browser. It also stops itself after 30 minutes idle. |
| `Couldn't confirm everything stopped (see the message above).` (scripts/demo.ps1) | `lnl down` failed at the end of the demo, so a codespace may still be running. | `gh codespace list`, then `uv run lnl down --real`. |
| `setup: funding ROLE failed: ...` (parity on Real) | //Alice couldn't top a role up. | Check //Alice's balance on the node; restart the codespace for a fresh chain. |
| `Real mode: no answer on ws://127.0.0.1:PORT (the port forwarder is not responding); restarting it`, then `Real mode: the link answers again after N s` | Informational. The `gh` port forwarder stopped answering (or exited) since `lnl up --real`, and `connect()` replaced it ([investigation](evidence/real_forwarder_investigation.md)). | Nothing: the command carries on. |
| `Real mode: the link stopped answering; restoring it`, then `Real mode: link restored; carrying on` | Informational. The link stalled while a command was connected; the link keeper restored the forwarder, and the command carries on ([D19](DECISIONS.md)). | Nothing. |
| `Lost the link to the codespace: nothing answered on ws://127.0.0.1:PORT for 120 s, even after restarting the port forwarder. Run: lnl up --real` | A new forwarder didn't help, so the codespace itself is probably stopped (it stops after 30 min idle) or unreachable. | `lnl up --real` (it resumes the codespace). |
| `Lost the link to the codespace (...). Run: lnl up --real` | The link dropped while a command was using it. | `lnl up --real`, then run the command again. |
| `another process is restarting the Real-mode port forwarder and hasn't finished. Run: lnl up --real` | Two processes noticed a dead link at once; the other one took more than 150 s. | `lnl up --real`. |
| `LNL_REAL_FORWARD='X': use one of ssh, ports` | `LNL_REAL_FORWARD` has a value Real mode doesn't know. | Unset it (an SSH tunnel is the default), or set `ssh` or `ports`. |
| `Lost the connection to the Lite chain (...). Run: lnl up` | The Lite chain stopped while a command was using it. | `lnl up`, then run the command again. |
| `Full details: <state dir>/lnl-error.log` | Printed under a one-line failure; the full traceback is in that file. | Open it if the one line isn't enough, or attach it to a bug report. |
| `Step N (TITLE) failed: ...` and `Logs kept in .lnl-demo-failed-TIME` (scripts/demo.ps1) | A demo step failed. The demo still stopped everything and kept that run's state and logs. | Read the message above it; the logs are in the folder named. |

## Scenarios, parity and `lnl new subnet`

| Message | Meaning | Fix |
|---|---|---|
| `FILE: invalid scenario` followed by `field: reason` lines | The scenario doesn't validate. The lines name each field. | Fix those fields; `lnl scenario check FILE` re-checks without a chain. |
| `the first step must be register_subnet (the scenario's subnet)` / `only one register_subnet per scenario` | A scenario creates exactly one subnet, first. | Start the steps with `{action: register_subnet, as: owner}`. |
| `add_subnet needs a role other than the owner` | A scenario's `add_subnet` step adds another subnet next to the scenario's own, so it needs its own owner. | Declare another role (with its own dev account) and use it for `add_subnet` and its `start_call`. |
| `unknown role ...; declared roles: ...` / `each role needs its own dev account; shared: ...` | A step uses an undeclared role, or two roles share an account. | Declare the role under `roles:` with a distinct dev account. |
| `not valid YAML` / `expected a mapping with name, roles and steps` | The file isn't a scenario. | Compare with [scenarios/basic.yaml](../scenarios/basic.yaml). |
| `failed: ERROR - UNEXPECTED, expected OUTCOME` next to a step, then `scenario NAME FAILED on Lite` | A step's outcome didn't match its `expect:` (success by default). | Read the error shown on that step. |
| `stopped: ...` | The run hit an error outside the steps (for example the chain stopped). | Read the message; check `lnl status`. |
| `DIFFERENCES FOUND` (from `lnl parity`) | Lite and Real disagree on something that should match: a Lite fidelity bug, or a behaviour Lite doesn't model. | The report lists each difference. Check [LIMITATIONS.md](LIMITATIONS.md) and open an issue with the report. |
| `Known gap (documented in the scenario): ...` | This scenario's differences are a documented limitation (`parity_known_gap`). None of the shipped scenarios declares one now. | Nothing to fix if it's listed in LIMITATIONS.md; otherwise it's a difference to investigate. |
| `invalid subnet name ...` / `... would shadow a Python name` / `... already exists and isn't empty; pick another name or folder` | `lnl new subnet` can't use that name or folder. | Pick another name or `--dir`. |

## The reference subnet (`examples/reference_subnet`, and projects from `lnl new subnet`)

| Message | Meaning | Fix |
|---|---|---|
| `subnet N does not exist (run owner.py first)` | The miner or validator started before the owner created the subnet, or `LNL_NETUID` points at another subnet. | Run the owner first and use the netuid it prints (`LNL_NETUID`). |
| `registered HOTKEY but it is not in the metagraph` | The registration was accepted but the neuron didn't appear (it was pruned, or another subnet). | Check `LNL_NETUID`; re-run the miner. |
| `registration attempt N failed, retrying: ...` | A transient registration error (on the official localnet's fast blocks); it retries up to 10 times. | Nothing, unless it gives up; then see the chain errors above. |
| `no miner has published an ip:port after N s` / `no round set weights: did a miner register and serve?` | The validator found no served miner (it waits up to `--wait-for-miners` seconds, 120 by default); with `--rounds N`, it exits non-zero if no round set weights. | Start the miner first and wait for `miner uid N serving ...`; check that both use the same `LNL_NETUID`. |

## Mainnet capture, `lnl fork`, `lnl why` and `lnl warp`

| Message | Meaning | Fix |
|---|---|---|
| `subnet N: no epoch ran at block B (it was skipped or deferred)` | The block asked for is the subnet's `LastEpochBlock`, but the runtime skipped that epoch (its inputs were inconsistent) or deferred it to a later block, so there's nothing to read. | Ask for an earlier epoch block, or wait for the subnet's next epoch (one tempo later). |
| `lnl why: no subnet has run an epoch yet; wait one tempo, or lnl warp` | No subnet on the Lite chain has reached its first epoch, so there is nothing to explain yet. | Wait one tempo (10 blocks on Lite's default subnets), or `lnl warp` past it. |
| `subnet N has run no epoch yet (one runs every T blocks; lnl warp gets there at once)` | That subnet was created less than one tempo ago. | Wait, or `lnl warp T`. |
| `no epoch of subnet N at block B is kept; Lite keeps the last 4: blocks ...` | `lnl why --block` asked for an epoch older than the last four Lite keeps per subnet. | Use one of the blocks listed, or leave out `--block` for the latest. |
| `uid U is not on subnet N (it has uids 0 to M)` | The uid isn't registered on that subnet. | Check the uid (`lnl top`) and `--netuid`. |
| `no Real-mode node answers at URL; start one with lnl up --real` | `lnl why --real` found no Real-mode node to read the epoch from. | `lnl up --real`, or pass `--real-endpoint`. |
| `lnl warp works on Lite only: a real node makes blocks at its own pace, so Real mode can't be fast-forwarded` | `lnl warp --real`: the official node produces blocks on its own clock; nothing can skip it ahead. | Run the same steps on Lite (`lnl up`, or `lnl fork`) and warp there. |
| `lnl warp needs a positive number of blocks` | `lnl warp 0` or a negative count. | Give the number of blocks to skip, e.g. `lnl warp 5000`. |
| `N weight commits dropped: their drand round wasn't out before their reveal epoch ended` (in the warp summary) | Commit-reveal weights are revealed with a drand pulse, which arrives in real time; a warp moves blocks, not time, so commits made before it can expire unrevealed. As on the chain, an expired commit is dropped. | Warp with commit-reveal off, or let validators commit again after the warp. |
| `lnl fork: couldn't read mainnet: ...` | `lnl fork --netuid N` reads the subnet from mainnet's public endpoints (read-only) once; they didn't answer, or the network is down. | Check the connection and retry; or load a saved fork offline: `lnl fork load FILE`. |
| `lnl fork load: FILE is not a fork file (lnl fork save makes one)` | The file isn't a fork capture (gzipped JSON from `lnl fork save`, or a fixture in `tests/fixtures/mainnet/`). | Use a file `lnl fork save` wrote. |
| `lnl fork save: no fork here yet; make one with lnl fork --netuid N` | This folder's Lite chain wasn't started from a fork. | `lnl fork --netuid N` (or `lnl fork load FILE`) first. |
| `--commit-reveal must be mainnet, on or off.` | `lnl fork --commit-reveal` takes one of three values. | `mainnet` keeps the subnet's own setting; `off` works fully offline (reveals need the drand beacon). |
| `Mainnet's last epoch does NOT replay exactly on Lite's Yuma` (from `lnl fork`) | The captured epoch's replay differs from what mainnet stored: a runtime change Lite hasn't followed yet. The fork still runs, but `lnl why` and Lite's epochs on it may differ from mainnet's. | Check `docs/evidence/mainnet_yuma.md` and the CI's mainnet replay; report it with the fork file (`lnl fork save`). |
| `lnl fork load: give a fork file or --sample (one of them)` | `lnl fork load` needs either a fork file or `--sample` (the subnet 64 capture shipped with the package), not both and not neither. | `lnl fork load FILE`, or `lnl fork load --sample`. |
| `subnet N has no mechanism M (it has K: 0 to K-1)` | `lnl why --mechanism` named a mechanism the subnet doesn't have. | Leave `--mechanism` out for the combined view, or pick one listed. |
| `Lite does not support commit-reveal on mechanism 1 and up (mechanism 0 works) yet` | A timelocked weight commit for mechanism 1 or higher on Lite (LIMITATIONS B8). Plain weights work on every mechanism. | Commit on mechanism 0, set mechanism 1's weights in the clear, or use Real mode. |
| `this in-process Lite chain is closed` | A `LiteChain` (in-process mode, docs/PYTEST.md) was used after `close()` or after its `with` block ended. | Make a new `LiteChain`, or keep the calls inside the `with` block. |
| `LiteChain.call can't be used from the chain's own thread` | Code running on the in-process chain's own thread called back into it, which would wait for itself. | Call `LiteChain` methods from your test or from your own event loop, not from code the chain runs. |
| `lnl scenario report: the base report: ... not a localnet-lite report (version N)` | `--base` named a file that isn't a report written by `lnl scenario report --json` (or one from a newer format). In the GitHub Action: the base branch's artifact isn't a report. | Pass a report written by `lnl scenario report --json`; in the Action, let the base branch's run write one first. |
