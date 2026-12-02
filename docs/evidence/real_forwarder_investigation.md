# Real mode lost its link after `lnl up --real` (2 Dec)

## The failure

The owner's rehearsal of `scripts/demo.ps1 -Real` at `e960ef3`, on the 7.9 GB Windows laptop
(0.9 GB free), in Windows Terminal:

- `lnl up --real` succeeded: resumed in 19 s, and RPC answered after 79 s.
- The next step, `python -m localnet_lite.real_setup`, failed in `connect()` with
  `RpcConnectionError` / `MaxRetriesExceeded`: "no response during the WebSocket handshake
  with ws://127.0.0.1:9944 after 10s". It printed a full traceback, then a PowerShell
  RuntimeException.
- Cleanup worked: the codespace stopped and nothing was left running.
- The forwarder's log from that run is gone: `demo.ps1` deleted `.lnl-demo` on every exit.
  Now a failed run keeps it (see the fix).

**What the message says.** The SDK raises it when its `websockets` handshake times out after
its fixed 10 s (`_HANDSHAKE_TIMEOUT`, `bittensor/_transport/rpc.py`). A timeout, not a refusal:
something accepted the TCP connection on 9944 and then didn't complete the upgrade in 10 s. A
dead forwarder gives `ConnectionRefusedError` (WinError 1225) at once, which is what the SSH
tunnel gave when it had exited (session 2, below).

## Hypotheses, written down before testing

| | Hypothesis | Test |
|---|---|---|
| H1 | The forwarder dies when `lnl up --real` exits: process group, console or Windows job ownership. | Start a process exactly as the forwarder is started, under `uv run python` and under a uv console-script launcher, then let the parent exit; live, check the forwarder pid at every checkpoint. |
| H2 | An idle link is dropped while the user waits at the prompt. | Live: check after 0, 60, 120, 300 and 600 s with no traffic; and an open WebSocket left idle for 120 s. |
| H3 | `gh codespace ports forward` keeps listening after its tunnel drops, but forwards nothing and never reconnects. | Live: same checkpoints; restart the forwarder and time its first answer. |
| H4 | The client's handshake is slow, not the link: `websockets` looks up the Windows proxy settings on every connect. | Local: handshake to a local WebSocket server with and without the proxy lookup. |
| H5 | The relay behind `gh` stalls now and then; a stall during a connect outlasts the SDK's 10 s handshake. | Live: time HTTP, the raw upgrade, WebSocket messages and SDK connects, repeatedly, through `gh codespace ports forward` and through an SSH tunnel (`gh codespace ssh -- -L`). |
| H6 | The forwarder, not the node, is slow: the same node answers differently through two forwarders. | Same measurements as H5, compared between the two forwarders. |

## Results

Raw probe output: [real_forwarder_probes_2026-12-02.txt](real_forwarder_probes_2026-12-02.txt).
Tools: `tools/forwarder_probe.py` and `tools/link_latency.py`.

**H1: rejected.**
- Locally, a child started with the forwarder's flags (`DETACHED_PROCESS |
  CREATE_NEW_PROCESS_GROUP`) outlived both `uv run python` and a uv console-script launcher
  exiting. It sat in a Windows job, but one that doesn't kill on close.
- Live (session 1), the forwarder started by `uv run lnl up --real` was the same live pid,
  listening on 9944, at every checkpoint over 21 minutes.
- Its error signature would also be a refusal, not a handshake timeout.
- Kept as insurance anyway: the forwarder now also asks to leave its parent's job
  (`CREATE_BREAKAWAY_FROM_JOB`, used only where the job allows it).

**H2: not reproduced.**
- After 0, 60, 120, 300 and 600 s of idle, the HTTP RPC answered in 0.45–0.74 s every
  time, and the WebSocket and SDK checks succeeded.
- An open WebSocket idle for 120 s answered its next request in 0.3 s.
- Idle time alone doesn't break the link.

**H3: not the mechanism, but a restart is the cure.**
- The forwarder never stopped answering in session 1.
- After a kill, a new `gh codespace ports forward` answered in 6.7 s.

**H4: rejected.** The local handshake took 4–8 ms with or without the proxy lookup
(`getproxies()` is empty on this laptop).

**H5: confirmed.** In session 2, within the same few minutes, through `gh codespace ports
forward`:
- one WebSocket handshake took **28.2 s** (the SDK gives up at 10 s: this is the reported
  failure);
- one message took 7.2 s, and SDK reads took 10.3 and 11.1 s.

Earlier in the same session the same requests took 0.2–0.9 s. The SSH tunnel to the same
codespace went through the same stall and exited: "Timeout, server localhost not responding"
(no keep-alive reply for 3 × 15 s). `gh codespace ssh` relays through `gh`'s connection to the
codespace just as the port forward does. So the stall is in that shared relay, not in either
forwarder or in the node.

**H6: confirmed as a difference; its mechanism is unknown.** With the relay healthy (session 2,
minutes apart):

| Through | Full 101 response | WebSocket message | 819 KB metadata | SDK connect + one read |
|---|---|---|---|---|
| `gh codespace ports forward` | 0.53–0.58 s | 0.22–0.32 s | 1.5–2.7 s | **11.2–20.7 s** (6 runs) |
| SSH tunnel (`gh codespace ssh`) | 0.46–0.59 s | 0.21–0.31 s | 0.3–1.1 s | **1.6–2.8 s** (3 runs) |

Raw bytes move at the same speed on both, yet the SDK's own connect-and-read takes about 10 s
longer through the Codespaces port-forwarding service. That service runs a `node` relay per
connection inside the codespace (found on 30 Nov). We didn't identify what in the SDK's
traffic it delays. About 10 s of every SDK connect sat right at the edge of the SDK's 10 s
handshake limit, so even a short extra stall tips it over.

## Root cause

The link to the codespace goes through `gh`'s relay, and that relay **stalls now and then for
10 to more than 45 seconds**. The SDK allows a fixed 10 s for a WebSocket handshake and makes
one attempt per connect. So a `connect()` that lands in a stall fails, and Localnet Lite
neither checked the link nor retried. On top of that, the `gh codespace ports forward` path
adds about 10 s to every SDK connect, leaving no margin.

The owner's run (0.9 GB free, a pause at the prompt) is consistent with a stall at the moment
`real_setup` connected. Whether low memory makes stalls more likely wasn't tested.

## The fix (D16)

1. **Check before connecting.** Real-mode `connect()` (and `lnl parity`) first sends one RPC
   through the forwarded port: about 0.5 s. No answer within 5 s means the forwarder is dead
   or stalled. It is then killed and restarted under a lock (a miner and a validator may
   notice at once), with up to 120 s for the node to answer again; a forwarder that exits
   meanwhile is restarted. If the node still doesn't answer: "Lost the link to the codespace:
   ... Run: lnl up --real".
2. **Retry a connect that hits a stall.** Real mode hands out a `bt.Client` subclass whose
   `connect()` closes, checks the link (step 1) and tries again, up to 3 attempts. It uses
   only the public `connect()` and `close()`; the SDK is untouched, and its pin is unchanged.
3. **An SSH tunnel by default** (`gh codespace ssh -- -N -L 9944:127.0.0.1:9944 ...`, with
   keep-alives). SDK connects take 1.6–2.8 s instead of about 11 s. When the relay stalls,
   the tunnel exits on its own, so the next check sees it dead and restarts it.
   `LNL_REAL_FORWARD=ports` keeps the old forwarder.
4. **Plain failures.** `lnl`, `real_setup` and Real/Lite-mode `connect()` print one line with
   the next step and write the traceback to `<state dir>/lnl-error.log`, whose path is
   printed. `demo.ps1` prints the failed step in one red line, with no PowerShell error
   record, and keeps that run's state and logs in `.lnl-demo-failed-<time>`.
5. **The forwarder outlives its starter**, as before, and now also leaves its parent's job
   where the job allows it.
6. The MEV-shield fix (D13, unshielded registration in Real mode) is unchanged.

## Proof

**Without a codespace, on every push.**
- `tests/test_real_link.py` (all 3 OSes) uses the delay proxy as the forwarder: a dead one
  is restarted, a stalled (suspended) one is replaced, two processes noticing at once
  restart it once, a hopeless link gives up with the plain message, and the forwarder
  outlives its starter.
- `tools/real_link_drill.py` runs in the CI `remote-link` job against the official image,
  through a 150 ms-each-way proxy. CI run 46914748167 at `cfa366f`:

```
1. connect and read through the forwarder: ok in 3.9 s (block 315, forwarder restarts so far: 0)
2. forwarder killed: connect and read: ok in 2.8 s (block 325, forwarder restarts so far: 1)
3. forwarder stalled: connect and read: ok in 12.8 s (block 366, forwarder restarts so far: 2)
4. forwarder killed: python -m localnet_lite.real_setup: ok in 3.3 s (AdminFreezeWindow is already 0; forwarder restarts so far: 3)
5. forwarder stalled: lnl parity basic: ok in 98.3 s (Result: 41 matching, 0 differing, 1 expected differences -> PARITY; forwarder restarts so far: 4)
```

**Live: `scripts/demo.ps1 -Real`, three times in a row at `cfa366f`**
([transcripts](demo_real_reliability_2026-12-02.txt)):

| Run | Start | Ready (RPC answered) | Pause after `lnl up` | Parity | Exit |
|---|---|---|---|---|---|
| 1 | codespace already running (after the diagnostics) | 14 s | none | PARITY, 41 / 0 | 0, 188 s |
| 2 | from Shutdown | 75 s | none | PARITY, 41 / 0 | 0, 260 s |
| 3 | from Shutdown | 78 s | **120 s** | PARITY, 41 / 0 | 0, 367 s |

After each run the codespace was Shutdown and no local process was left. None of the three
runs hit a stall, so no live run needed a retry or a forwarder restart: that path is proven
by the tests and the CI drill above, not live.

**Codespace use:** 4 sessions (the budget), about an hour running in total. Session 1 was the
probe (24 min); session 2 was the diagnostics plus run 1 (about 28 min); runs 2 and 3 took
about 5 and 6 min.

## What's left

- **A stall in the middle of a long command,** after it has connected (say, a miner serving
  for an hour), still ends that command. The SDK's own reconnect gives up after one 10 s
  handshake. It ends with the plain message, and the next command restores the link.
- **First use of the SSH tunnel:** `gh codespace ssh` creates a key pair,
  `~/.ssh/codespaces.auto`, on the laptop, as `gh` does for any codespace SSH session.
  `LNL_REAL_FORWARD=ports` avoids it.
