"""Windows: nothing `lnl` starts opens a visible console window (LIMITATIONS L27).

    python tools/windows_window_check.py [--json out.json]

Counts the visible top-level windows (EnumWindows) that belong to processes this check
started, or to their descendants, at each step:

1. **Control:** the old way, DETACHED_PROCESS on the venv's python.exe (a redirector that
   starts the real interpreter). That must open a console window; if it doesn't, this
   machine can't show one and the check proves nothing, so it fails as inconclusive.
2. `lnl up`, `lnl status`, `lnl down`.
3. The fork flow: `lnl fork load --sample`, `lnl why`, `lnl warp`, `lnl why`, `lnl down`.
4. The reference subnet on Lite (examples/reference_subnet/run_lite.py: chain, miner,
   validator).

Exits 1 if any step opens a window, or if the control doesn't. Windows only.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def visible_windows() -> dict[int, tuple[int, str, str]]:
    """{hwnd: (pid, class, title)} for every visible, unowned top-level window."""
    user32 = ctypes.windll.user32
    found: dict[int, tuple[int, str, str]] = {}
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):  # GW_OWNER
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            title = ctypes.create_unicode_buffer(256)
            cls = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title, 256)
            user32.GetClassNameW(hwnd, cls, 256)
            found[int(hwnd)] = (pid.value, cls.value, title.value)
        return True

    user32.EnumWindows(proc(each), 0)
    return found


def tree(roots: set[int]) -> set[int]:
    """The pids in `roots` and every descendant still running."""
    out = set(roots)
    for pid in roots:
        with contextlib.suppress(psutil.Error):
            out |= {c.pid for c in psutil.Process(pid).children(recursive=True)}
    return out


class Watch:
    """New visible windows owned by processes we started (or their descendants)."""

    def __init__(self) -> None:
        self.before = set(visible_windows())
        self.ours: set[int] = set()
        self.seen: dict[int, tuple[int, str, str]] = {}

    def note(self) -> None:
        self.ours |= tree(self.ours | {os.getpid()})
        for hwnd, (pid, cls, title) in visible_windows().items():
            if hwnd not in self.before and (pid in self.ours or "python" in title.lower()):
                self.seen[hwnd] = (pid, cls, title)


def run(watch: Watch, args: list[str], env: dict, cwd: Path) -> str:
    p = subprocess.Popen(args, env=env, cwd=cwd, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)  # fmt: skip
    watch.ours.add(p.pid)
    while p.poll() is None:  # watch while it runs: a window may come and go
        watch.note()
        time.sleep(0.25)
    watch.note()
    out = p.stdout.read() if p.stdout else ""
    if p.returncode != 0:
        raise SystemExit(f"{' '.join(args)} exited {p.returncode}:\n{out[-2000:]}")
    return out


def step(name: str, fn) -> dict:
    watch = Watch()
    fn(watch)
    time.sleep(2)  # a window opened by a detached process may take a moment
    watch.note()
    windows = [f"{cls} '{title}' (pid {pid})" for pid, cls, title in watch.seen.values()]
    print(f"{name}: {len(windows)} new window(s) {windows}", flush=True)
    return {"step": name, "new_windows": windows}


def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("windows_window_check.py runs on Windows only")
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=Path, default=None)
    a = ap.parse_args()
    lnl = [sys.executable, "-m", "localnet_lite.cli"]
    home = Path(tempfile.mkdtemp(prefix="lnl-window-check-"))
    env = {**os.environ, "LNL_HOME": str(home / "lnl"), "NO_COLOR": "1",
           "BTCLI_TOKEN_SYMBOLS_CACHE": str(home / "symbols.json")}  # fmt: skip
    results = []

    def control(w: Watch) -> None:
        p = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(6)"],
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        w.ours.add(p.pid)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            w.note()
            time.sleep(0.25)
        for pid in tree({p.pid}):
            with contextlib.suppress(psutil.Error):
                psutil.Process(pid).kill()

    results.append(step("control: DETACHED_PROCESS on this python (the old flags)", control))
    if not results[0]["new_windows"]:
        print("INCONCLUSIVE: the control opened no window, so this machine can't show one")
        verdict = 1
    else:

        def up(w: Watch) -> None:
            for c in (["up"], ["status"], ["down"]):
                run(w, [*lnl, *c], env, home)

        def fork(w: Watch) -> None:
            for c in (["fork", "load", "--sample", "--commit-reveal", "off"],
                      ["why", "21", "--netuid", "64"], ["warp", "361"],
                      ["why", "1", "--netuid", "64"], ["down"]):  # fmt: skip
                run(w, [*lnl, *c], env, home)

        def subnet(w: Watch) -> None:
            run(w, [sys.executable, "-m", "examples.reference_subnet.run_lite", "--rounds",
                    "1", "--block-time", "0.25"], env, ROOT)  # fmt: skip

        results.append(step("lnl up, status, down", up))
        results.append(step("lnl fork load --sample, why, warp, why, down", fork))
        results.append(step("reference subnet on Lite (chain, miner, validator)", subnet))
        bad = [r for r in results[1:] if r["new_windows"]]
        verdict = 1 if bad else 0
        print("PASS: no new visible window" if not bad else "FAIL: a window opened")
    if a.json:
        a.json.write_text(json.dumps({"python": sys.executable, "steps": results}, indent=1))
    return verdict


if __name__ == "__main__":
    sys.exit(main())
