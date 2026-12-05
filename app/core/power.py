"""Temporary idle-sleep prevention while heavy work runs (Stage 4).

Uses SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) on the thread that holds the heavy-work lock and
clears it when the lock is released. This only stops Windows from going to sleep because the laptop seems idle;
it does NOT block sleep chosen by the user (Start > Sleep, power button) or closing the lid, does not keep the
display on and changes no Windows power settings. If GENERATOR exits, Windows drops the request automatically.
"""
from __future__ import annotations

import ctypes
import threading

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
_tls = threading.local()


def _set(flags: int) -> int:
    try:
        return int(ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags)) or 0)
    except (AttributeError, OSError):
        return 0


def keep_awake() -> bool:
    """Call on the thread that starts heavy work. Returns True if Windows accepted the request."""
    ok = _set(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) != 0
    _tls.active = ok
    return ok


def allow_sleep():
    """Call on the same thread when the heavy work ends."""
    if getattr(_tls, "active", False):
        _set(ES_CONTINUOUS)
        _tls.active = False


def active() -> bool:
    return bool(getattr(_tls, "active", False))


def current_thread_state() -> int:
    """This thread's execution-state flags (reads them by re-setting the same value; for tests/diagnostics)."""
    prev = _set(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if active() else 0))
    return prev
