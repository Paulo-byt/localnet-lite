# Real mode: first live codespace run (30 Nov 2026)

The laptop is a Windows 11 machine with 7.88 GB RAM. The repo was at `2ec33e0` for the run
and `00a26ab` for the cache fix. The full parity output is in
[parity_live_basic.txt](parity_live_basic.txt).

**Outcome: Real mode starts and the node is reachable, but shielded registration failed
through the codespace link in every attempt (0 of 20 attempts landed). The live parity run
for `basic` therefore shows real differences, which stopped this step (stop rule).**

## Preflight

- `gh auth status` lists the `codespace` scope. No codespace existed for the repo.
- Available RAM was 2.07 GB. Open apps: Chrome 2.46 GB (26 processes), VS Code 1.32 GB,
  Claude desktop 0.36 GB. WSL wasn't running (its `vmmem` and `wslservice` processes were
  present).

## Codespace 1: the original devcontainer (`lnl-real-69g46gx96rxgf564x`)

- It was created on `basicLinux32gb` (2 cores, 8 GB) and was Available after 34.5 s.
- The node was never reachable from the laptop.
  - First, `gh codespace ports forward` exited on the first refused connection.
    `lnl up --real` gave up at once (fixed in `f0d2f14`: the forwarder is restarted).
  - Then it was refused for 10 minutes (52 forwarder restarts).
  - After a stop and resume, the codespace answered `OCI runtime exec failed: exec: "node":
    executable file not found in $PATH`. Codespaces' port forwarding runs `node` in the
    dev container, and `devcontainers/base:ubuntu` has none.
- The devcontainer was fixed (`246bbc1`, `2ec33e0`): the Node feature without apt
  extras, sshd, and the ports published on the VM's loopback. CI builds it in 44 s.
- A codespace can't pick up a new config without being rebuilt from its own files, so this
  one was renamed `lnl-real-old-config` (not deleted) and left **Shutdown**.

## Codespace 2: the fixed devcontainer (`lnl-real-jj5q65pj6494hqx55`, `basicLinux32gb`)

| | Cold (created) | Warm (resumed after Shutdown) |
|---|---|---|
| Codespace Available | 64.7 s | 26.0 s |
| Node answers RPC through the forward | 129.7 s | 83.7 s |
| First finalized block | 134.3 s (block #4) | 87.7 s (block #8) |
| Forwarder restarts | 0 | 0 |
| `gh` forwarder RSS on the laptop | 39.0 MB | 38.2 MB |
| Laptop Available RAM before / during | 1.50 / 1.33 GB | 0.97 / 1.21 GB |

- **The idle timeout works.** The laptop hit "Critical Battery Trigger Met" at 14:56 and
  slept until 21:57. The codespace, last used at 14:40, was Shutdown when it woke.
- **Chain state doesn't survive a stop.** After the resume, the localnet started from
  genesis again: the head was at block 128, a new subnet got netuid 2 again, and
  AdminFreezeWindow was back at 10. The genesis hash is the same each time
  (`0x6360e55b…`).
- **Laptop RAM with the reference subnet running against Real:** `gh` forwarder 38.2 MB,
  owner 62.2 MB, miner 64.8 MB, 103.1 MB at peak concurrently. The lowest Available RAM
  was 1.0 GB.

## Shielded registration through the link (`BurnedRegister`)

| Run | Attempts | BadProof | AncientBirthBlock | Shield flake (pool invalid) | Final error |
|---|---|---|---|---|---|
| Reference subnet, by-hand order (owner activates first), cold | 6 | 2 | 2 | 1 | "decrypted extrinsic … was not included before its era expired" |
| Reference subnet, workload order (register before activation), warm | 10 | 8 | 1 | 1 | BadProof (all 10 used) |
| `lnl parity scenarios/basic.yaml`, warm | 4 | 3 | 0 | 0 | ShieldInnerExpired (not retried) |
| **Total** | **20** | **13** | **3** | **2** | **0 landed** |

The other calls in the same runs worked through the link: subnet creation (4 of 4, counting the run the laptop's sleep interrupted), the
root sudo call, and reads.

In CI, where the node is on the runner itself, the same registrations land within
2–4 attempts (parity runs since 46415243885). The difference here is the round trip from the laptop to the codespace on
0.25 s blocks. **Root cause unresolved** (see REAL_MODE.md, Known issues).

## Shutdown

- `lnl down --real` was run. Both codespaces are **Shutdown**; neither was deleted.
- Locally, no lnl or forwarder process is left, port 9944 is free, and `.lnl/real.json`
  is gone.
- `~/.bittensor/runtime-cache/` had been written by the SDK's RPC backend. The file was
  removed, and its cause fixed in `00a26ab`.
