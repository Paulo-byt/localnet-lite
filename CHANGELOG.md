# Changelog

## 0.4.0 (28 Dec 2026)

TestPyPI's 0.4.0 (26 Dec) was built before the TAO-share fix below (D31), so it differs from
PyPI's 0.4.0. PyPI's 0.4.0 is the one to install.

- **bittensor 11.3.17 and bittensor-core 0.1.24** (the `sdk` extra). Lite answers what the
  new SDK sends: `register_limit` (what `BurnedRegister` now sends, refused above its price
  limit), the nonce pair and shield-key expiry of a shielded submission, and the new signing
  arguments. On Windows, the bittensor-core 0.1.24 wheel is built without the local PQ prover,
  which only the SDK's seed-migration commands use ([D28, D29](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md)).
- **Real mode registers with `register_limit`, unshielded,** through the SDK's private
  substrate layer: SDK 11.3.17 refuses unshielded registration, and shielded registration
  still fails over a delayed link (0 of 4 at 50 to 250 ms). A test fails loudly if the SDK
  changes that layer ([D13](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md), [LIMITATIONS B20](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/LIMITATIONS.md)).
- **Real's baseline is the official localnet v602 image, and Lite reports runtime spec 602.**
  Lite now matches v602's whole-rao coinbase (each block's emission split, the validator budget
  across validators, the dividend take) and its weight pre-check. All six parity scenarios
  reach PARITY with 0 expected differences on v602. For `multi_subnet`, that holds every time
  only with the TAO-share fix below ([LIMITATIONS L29](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/LIMITATIONS.md)).
- **Each subnet's TAO share is its moving price over the total, as on v602, with no second
  renormalization.** The second renormalization made Lite give a subnet 1 rao more TAO on
  some blocks when several subnets emit. It showed as a 1-rao difference in `multi_subnet`'s
  pool in Real mode runs [52270100685](https://github.com/Paulo-byt/localnet-lite/actions/runs/52270100685)
  and [52278253078](https://github.com/Paulo-byt/localnet-lite/actions/runs/52278253078) (2 of 6).
  On the fix, `multi_subnet` reached PARITY 6 of 6
  ([run 52283230173](https://github.com/Paulo-byt/localnet-lite/actions/runs/52283230173); [D31](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md)).
- **A weight call that v602 refuses at submission is refused at submission on Lite too,** with
  no block, fee or events (too little stake, set too fast, no validator permit, and v602's
  other weight checks). Without a permit it reads `BadRequest`, as on v602; it used to be
  included and fail with `NeuronNoValidatorPermit`.
- **Bond reset follows v602:** a `ResetBondsFlag` commitment clears the bonds to that hotkey on
  every mechanism, and removes a row left empty.
- **Smaller footprint:** chain, miner and validator use about 160 MB together (sum of each
  process's peak; about 170 MB on 0.3.x), and lnl-state about 28 MB
  ([ram_0.4.0.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/ram_0.4.0.md)).
- **`lnl doctor` says "Lite uses up to 168 MB"** (was "about 170 MB"): 0.4.0's measured peak,
  the higher of the laptop and windows-latest CI (167.7 MB), rounded up. Lite fits from
  168 MB free (was 171.4 MB). Free amounts under 1 GB print rounded down, so just under that
  doctor never prints the same number as the need ([D17](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/DECISIONS.md)).
- **Windows, from a clone:** QUICKSTART's clone steps download bittensor-core 0.1.24 (release
  r10), the version the checkout pins.
- **Mainnet replay on runtime spec 602.** A new read-only capture on 25 Dec 2026 (143
  subnets) replays exactly: 143 of 143, 387,071 of 387,071 stored values. The 5 Dec 2026
  capture (spec 498) still replays 133 of 133. Both are replayed on every push
  ([mainnet_yuma.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_yuma.md)).
- **Emission across mechanisms.** From spec 499 the runtime stores a uid's emission on a
  subnet with several mechanisms as the mechanisms' sum, not weighted by budget share. Lite's
  own epochs now sum it. The replay, `lnl why --real` and a forked epoch use the fold of the
  capture's runtime. `lnl why`'s combined view says which fold it shows (D27).
- **The replay no longer counts an epoch as exact when some of its values couldn't be
  compared.** The table says "NOT COMPARED" instead.
- **`lnl parity` no longer says PARITY when a side stopped with an error or failed its
  setup.** If both sides stopped at the same step, nothing differed and it reported PARITY.
  It now reports "NOT RUN IN FULL" and exits 1.
- **CI:** a nightly Upstream watch replaces the weekly SDK drift job (docs/CI.md).
- **`lnl fork` then `lnl warp` keeps a Null subnet Null.** The fork stored no consensus type,
  so Lite's epochs ran Yuma on a forked Null subnet. Each epoch branch in the 25 Dec capture
  is now forked, warped and explained by `lnl why` in a test.
- **`lnl fork` and `lnl warp` name what mainnet now does that Lite doesn't:** the pool
  liquidity tax (a forked pool keeps its depth) and the maturity discount on a subnet's TAO
  share. Both are on on mainnet (read 26 Dec 2026) and off on the localnet's runtime defaults.

## 0.3.4 (15 Dec 2026)

- **Windows: no more empty `python.exe` window.** In a virtual environment (as QUICKSTART
  installs it), `lnl up` and `lnl fork load` opened an empty console window with its own
  taskbar button until `lnl down`. Every process `lnl` starts now uses CREATE_NO_WINDOW
  instead of DETACHED_PROCESS, so nothing is shown. The chain still keeps running after its
  terminal closes, and `lnl down` and `lnl top` work as before. Linux and macOS are
  unchanged ([LIMITATIONS L27](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/LIMITATIONS.md)).

## 0.3.3 (10 Dec 2026)

Wording only: `lnl why` says each reason as one sentence. `--json` is unchanged.

- "Dividends are 0: it is inactive: it last set weights at block ..." now reads "Dividends are
  0 because it is inactive: it last set weights at block ...", and every other reason follows
  the same pattern ("Incentive is 0 because ...", "Dividends are 0 because ...").
- Under Null consensus: "Incentive is 0 because under Null consensus only the highest-stake
  neuron (uid N) sets incentive, ...".
- Dropped weights: "Dropped weights from validators without a permit: uid N" (it was
  "Dropped: weights from validators without a permit: uid N").
- A weight that counts for nothing: "(no effect: it is inactive)" (it was "(inactive: no
  effect)").
- A new permit: "It holds a validator permit from the next epoch (its stake is among the
  top)."

## 0.3.2 (10 Dec 2026)

- **`lnl why` fits your terminal,** down to 80 columns, in every view (`--detail`,
  `--mechanism`, several mechanisms). Long lines wrap at spaces, never inside a word, and
  continue indented under themselves. Wide terminals keep them whole. `--json` is unchanged.
  A miner row now shows its share of the ranks first, then any consensus trim.
- `lnl fork load` and `lnl status` wrap the same way at narrow widths.

## 0.3.1 (10 Dec 2026)

A small release: the simple path first.

- **`lnl --help` in two groups:** "Start here" (`doctor`, `up`, `down`, `status`, `top`),
  then "Go further" (`fork`, `warp`, `why`, `parity`, `scenario`, `new`), and a line on Real
  mode (`lnl up --real`). No command was removed or renamed.
- The README and the QUICKSTART list the commands in the same two groups. The QUICKSTART
  shows how to verify the Windows `bittensor-core` wheel (checksum and build attestation).

## 0.3.0 (9 Dec 2026)

Fits your workflow: pytest fixtures, a GitHub Action, every mechanism, and how incentive is
distributed on mainnet.

- **pytest fixtures:** `lite_chain`, `lite_client` and `dev_wallet` put a Lite chain inside
  the test process (entry point `pytest11`, no conftest). Blocks come on demand, so two
  epochs take milliseconds and every run gives the same result. `lite_chain.warp(n)` and
  `lite_chain.why(uid)` work as `lnl warp` and `lnl why` do. `lnl new subnet` projects get a
  test that runs the whole subnet this way ([PYTEST.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/PYTEST.md)).
- **In-process mode:** `localnet_lite.connect(in_process=True)` and `LiteChain`. It runs
  the same server code as `lnl up` and gives the same result on every scenario, on Linux,
  Windows and macOS.
- **A GitHub Action** (`uses: Paulo-byt/localnet-lite@v0.3.0`): your tests and scenarios on
  Lite, each neuron's incentive, dividends and emission in the job summary with `lnl why`
  for every zero, and the incentive changes against your base branch on pull requests
  ([ACTION.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/ACTION.md)). `lnl scenario report` is the same report on the command
  line.
- **Every mechanism:** `lnl fork` copies each mechanism of a multi-mechanism subnet, Lite's
  epoch runs and folds them as the runtime does, and `lnl why --mechanism M` explains one
  (a combined view without it).
- **`lnl fork load --sample`:** a mainnet subnet 64 capture ships in the package, so fork,
  warp and why work right after `pip install`, offline.
- **How incentive is distributed on mainnet:** `lnl why`'s engine on every neuron of the
  133 stored mainnet epochs. When a miner earned no incentive, the usual reason (80.3% of
  cases) was that no validator weighted it at all. Aggregate only, with the context the data
  can't separate: winner-takes-all designs, owner-hotkey burns, idle and new uids
  ([mainnet_insights.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_insights.md)).
- **Real mode:** weight commits are timed after a drand pulse, and not 2 or 3 blocks before
  an epoch. This fixes the official localnet's "pool marked the extrinsic invalid" flake
  ([pool_flake.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/pool_flake.md)).
- `lnl --help` no longer shows `<bool>` beside flags.

## 0.2.0 (5 Dec 2026)

Fork a real subnet, warp ahead, ask why.

- **`lnl fork --netuid N`** captures a mainnet subnet at its latest epoch (read-only, once)
  and starts Lite from it. Every neuron is a stand-in with its stake, weights and bonds, and
  your own miner or validator registers and runs against it. `lnl fork save` and `lnl fork
  load` share forks as files; a loaded fork works offline. Each approximation is printed
  ([FORK.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/FORK.md)).
- **`lnl warp N`** fast-forwards Lite N blocks. Every block runs (epochs, emission,
  immunity), and connected miners and validators keep working
  ([WARP.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WARP.md)).
- **`lnl why <uid>`** explains a neuron's incentive, dividends and emission in an epoch, in
  plain words: on Lite, on a fork, or on a Real-mode chain with `--real`
  ([WHY.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/WHY.md)).
- **Mainnet accuracy:** every mainnet subnet's latest epoch, 133 of 133, replays through
  Lite's Yuma exactly: 364,432 of 364,432 stored values, in all four consensus variants
  mainnet runs. The epoch's emission budget isn't stored on chain, so it's recovered from
  the chain's own outputs. 285,908 of the values (incentive, consensus, bonds, dividends,
  trust, permits, activity, stake weight) are independent of it. 35,596 miner payouts take
  their total from the chain's event. The 42,928 that use it (emission, and two-mechanism
  subnets' folded values) are a consistency check
  ([evidence](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/evidence/mainnet_yuma.md#is-it-circular)).
  Lite's Yuma now ports the commit-reveal mask, liquid alpha, Null consensus and mainnet's
  exact stake vector.

## 0.1.1 (4 Dec 2026)

A metadata and docs release.

- **Python 3.11 and 3.12 on Linux and macOS**, as well as 3.13. CI runs the full suite and
  the SDK jobs on each. Windows stays on 3.13: `lnl doctor` reports an older Python as an
  error, and other `lnl` commands refuse to run there (the SDK can't write wallet files on
  Windows before 3.13). `lnl new subnet` projects allow the same range.
- **The PyPI page:** the README now leads with the PyPI install, and says that a plain
  `pip install localnet-lite` leaves out the SDK, which the `[sdk]` extra adds.
- **Author:** Paul Adesola, with no email address in the package metadata. Reach the
  author through [GitHub issues](https://github.com/Paulo-byt/localnet-lite/issues).

## 0.1.0 (4 Dec 2026)

First release.

- **Lite mode:** a simulated chain that runs on a small laptop (Windows included) with no
  Docker and no Rust build. It covers registration, weights (commit-reveal included),
  Yuma's consensus, incentive, dividends and bonds, staking, the subnet pools and the
  Commitments pallet. Chain, miner and validator use about 170 MB of RAM together.
- **Real mode:** the official localnet in one GitHub Codespace, reached through a tunnel
  (`lnl up --real`).
- **Parity:** runs one scenario on both chains and reports every difference
  (`lnl parity`). Every scenario in `scenarios/` matches the official localnet on every
  compared field, checked on each push.
- **CLI:** `lnl doctor`, `lnl up` / `down` / `status`, `lnl new subnet` (a project with a
  miner, a validator and tests), `lnl scenario run`.
- Install with the `sdk` extra for the pinned bittensor SDK. On Windows, the install takes
  this project's attested `bittensor-core` wheel through `--find-links`.

Known limits are listed in [LIMITATIONS.md](https://github.com/Paulo-byt/localnet-lite/blob/main/docs/LIMITATIONS.md).
