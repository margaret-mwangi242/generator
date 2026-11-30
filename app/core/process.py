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


def kill_tree(proc: subprocess.Popen):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=CREATE_NO_WINDOW)
    else:
        proc.kill()


def run(cmd: list[str], on_line: Callable[[str], None] | None = None, cancel: threading.Event | None = None,
        timeout: float | None = None, cwd: str | None = None, env: dict | None = None) -> int:
    """Run cmd, streaming merged stdout/stderr lines to on_line. Returns the exit code.

    Raises Cancelled if `cancel` is set while running, TimeoutError on timeout."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            cwd=cwd, env=env, creationflags=CREATE_NO_WINDOW, bufsize=1,
                            text=True, encoding="utf-8", errors="replace")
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
            time.sleep(0.25)
    finally:
        done.wait(timeout=5)
    return proc.returncode
