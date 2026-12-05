"""Run external tools (Blender, FFmpeg) with live output, cancellation and timeouts."""
from __future__ import annotations

import os
import subprocess
import threading
import time
from typing import Callable

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class Cancelled(Exception):
    """Raised when the user cancels a running job."""


def heavy_kind(cmd: list[str]) -> str | None:
    """Which launches need the machine-wide heavy-work slot: every Blender run, and FFmpeg video encodes."""
    exe = os.path.basename(str(cmd[0])).lower()
    if exe.startswith("blender"):
        return "blender"
    if exe.startswith("ffmpeg") and any(str(a) in ("libx264", "libx265", "libvpx-vp9") for a in cmd):
        return "ffmpeg-encode"
    return None


def kill_tree(proc: subprocess.Popen):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=CREATE_NO_WINDOW)
    else:
        proc.kill()


def run(cmd: list[str], on_line: Callable[[str], None] | None = None, cancel: threading.Event | None = None,
        timeout: float | None = None, cwd: str | None = None, env: dict | None = None,
        requirements: dict | None = None, runtime=None) -> int:
    """Run cmd, streaming merged stdout/stderr lines to on_line. Returns the exit code.

    Raises Cancelled if `cancel` is set while running, TimeoutError on timeout.
    Blender runs and video encodes first take the machine-wide heavy-work slot (waiting, never interrupting),
    then wait until the resource check passes (RAM, disk, mains for long renders, temperature) - Stage 2.
    `requirements` (preflight.requirement(...)) describes this step; Blender/encode launches get a default.
    While a heavy step runs it is monitored (Stage 3): `runtime` = a RuntimeMonitor supplied by the caller (Blender
    scene renders: pausable at checkpoints); otherwise heavy steps get a warn-only monitor (nothing is stopped)."""
    from . import heavylock
    kind = heavy_kind(cmd)
    if kind and not heavylock.held():
        try:
            heavylock.acquire(kind, title=os.path.basename(str(cmd[0])), cancel=cancel)
        except heavylock.LockCancelled:
            raise Cancelled() from None
        try:
            req = _preflight(cmd, kind, requirements, cancel)
            return _run(cmd, on_line, cancel, timeout, cwd, env, kind, _monitor(cmd, kind, req, runtime))
        finally:
            heavylock.release()
    req = None
    if kind or requirements:
        req = _preflight(cmd, kind, requirements, cancel)
    return _run(cmd, on_line, cancel, timeout, cwd, env, kind, _monitor(cmd, kind, req, runtime))


def _monitor(cmd, kind, req, runtime):
    if runtime is not None or not kind or req is None:
        return runtime
    from .runtime_monitor import RuntimeMonitor
    return RuntimeMonitor(req, pausable=False, tool=os.path.basename(str(cmd[0])))


def _preflight(cmd, kind, requirements, cancel) -> dict:
    from . import preflight
    req = requirements or preflight.requirement("preview" if kind == "blender" else "encode", disk_gb=1.0,
                                                label=os.path.basename(str(cmd[0])))
    try:
        preflight.wait_until_ok(req, cancel)
    except preflight.ResourceWaitCancelled:
        raise Cancelled() from None
    return req


def _run(cmd, on_line, cancel, timeout, cwd, env, kind, monitor=None) -> int:
    from . import heavylock, safe_stop
    # Stage 4: video encodes get a stdin pipe so they can be asked to quit cleanly with FFmpeg's own "q" key
    quittable = kind == "ffmpeg-encode"
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.PIPE if quittable else subprocess.DEVNULL,
                            cwd=cwd, env=env, creationflags=CREATE_NO_WINDOW, bufsize=1,
                            text=True, encoding="utf-8", errors="replace")
    if kind:
        heavylock.note_child(proc.pid, os.path.basename(str(cmd[0])))
    quit_state = {"sent": None}

    def ask_quit(why: str = ""):
        if quit_state["sent"] is None and proc.poll() is None:
            quit_state["sent"] = why or "stop requested"
            try:
                proc.stdin.write("q")
                proc.stdin.flush()
            except (OSError, ValueError):
                pass
    token = safe_stop.register("ffmpeg", lambda: ask_quit(safe_stop.reason()), os.path.basename(str(cmd[0]))) \
        if quittable else None
    if monitor is not None:
        if quittable:
            monitor.on_critical = ask_quit
        monitor.start(proc.pid)
    try:
        code = _wait(proc, cmd, on_line, cancel, timeout,
                     on_tick=(lambda: ask_quit(safe_stop.reason()) if safe_stop.requested() else None)
                     if quittable else None)
    finally:
        if token is not None:
            safe_stop.unregister(token)
        if monitor is not None:
            monitor.stop()
    if quit_state["sent"] is not None:
        raise safe_stop.SafeStopped(f"FFmpeg was asked to quit cleanly ({quit_state['sent']}); its unfinished output "
                                    "stays a temporary file and the encode restarts on Resume")
    return code


def _wait(proc, cmd, on_line, cancel, timeout, on_tick=None) -> int:
    done = threading.Event()

    def reader():
        try:
            for line in proc.stdout:
                if on_line:
                    try:
                        on_line(line.rstrip("\r\n"))
                    except Exception:  # a broken callback must not kill the reader
                        pass
        finally:
            done.set()

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    start = time.time()
    try:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                kill_tree(proc)
                raise Cancelled()
            if timeout and time.time() - start > timeout:
                kill_tree(proc)
                raise TimeoutError(f"{os.path.basename(cmd[0])} exceeded {int(timeout)} s")
            if on_tick:
                on_tick()
            time.sleep(0.25)
    finally:
        done.wait(timeout=5)
    return proc.returncode
