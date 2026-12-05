"""Safe stopping (Stage 4): stop heavy work ONLY at safe points, never by killing.

* Blender: a pause-flag file makes it stop after its current checkpoint range (frames on disk are complete).
* FFmpeg: it is sent its own quit key ("q"); it closes its output itself. The output is always a GENERATOR-owned
  temporary file, so an interrupted encode never reaches a final name and simply restarts on Resume.
* A safely stopped job ends with status "stopped" and is resumed with the Resume button (never automatically).

Triggers: the "Stop safely" button, a pause that lasted runtime.pause_to_stop_minutes, a critically low battery,
GENERATOR being closed (Ctrl+C / window closed) and Windows shutting down / logging off (app/core/shutdown.py).
"""
from __future__ import annotations

import threading
import time

_tls = threading.local()
_lock = threading.Lock()
_active: dict[int, dict] = {}          # id -> {"kind": "blender"|"ffmpeg", "stop": callable, "label": str}
_next = [0]
_emergency = {"reason": None, "at": None}


class SafeStopped(Exception):
    """The job stopped at a safe point; completed work is kept and Resume continues it."""


def bind(event: threading.Event | None):
    """The current job's 'stop safely' request event (per thread)."""
    _tls.event = event


def requested() -> bool:
    ev = getattr(_tls, "event", None)
    return bool((ev is not None and ev.is_set()) or _emergency["reason"])


def checker():
    """A requested() that works from other threads (pollers/monitors) for the job bound to THIS thread."""
    ev = getattr(_tls, "event", None)
    return lambda: bool((ev is not None and ev.is_set()) or _emergency["reason"])


def emergency_reason() -> str | None:
    return _emergency["reason"]


def reason() -> str:
    if _emergency["reason"]:
        return _emergency["reason"]
    return getattr(_tls, "reason", None) or "Stop safely was requested"


def register(kind: str, stop, label: str = "") -> int:
    """A running Blender/FFmpeg step that can be stopped at a safe point (`stop()` must not block or kill)."""
    with _lock:
        _next[0] += 1
        _active[_next[0]] = {"kind": kind, "stop": stop, "label": label}
        return _next[0]


def unregister(token: int):
    with _lock:
        _active.pop(token, None)


def emergency(why: str, log=None) -> int:
    """GENERATOR is closing or Windows is shutting down: ask every registered step to stop at its safe point now.
    Returns the number of steps asked. Non-blocking (Windows gives a console process only a few seconds)."""
    if _emergency["reason"] is None:
        _emergency.update(reason=why, at=time.time())
    with _lock:
        items = list(_active.values())
    for it in items:
        try:
            it["stop"]()
        except Exception:
            pass
    if log:
        try:
            log(f"Safe stop for all running steps ({why}): {len(items)} asked to stop at a safe point")
        except Exception:
            pass
    return len(items)


def _reset_for_tests():
    _emergency.update(reason=None, at=None)
    with _lock:
        _active.clear()
