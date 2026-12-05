"""Data for the resource panel (Stage 5 of the resource-safety architecture). Read-only: nothing here starts, pauses
or stops any work - it shows what the lock (Stage 1), checks (2), monitor (3) and safe stopping (4) are doing.

The panel refreshes every few seconds, also during renders, so readings must be nearly free: CPU and temperature come
from Windows performance counters (PDH, via ctypes) instead of the powershell/typeperf processes used by the start
checks, and all open browser tabs share one reading (CACHE_S). Nothing is measured while no panel is open.

Limits: temperature is ONE coarse laptop thermal zone (no per-core or GPU temperatures). CPU speed is relative to the
processor's base speed: under 100 % while the load is high means the laptop is slowing itself down.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from . import heavylock, preflight
from .runtime_monitor import conditions

CACHE_S = 2.0
STALE_S = 15.0                      # CPU values are averages since the previous reading; older than this: start afresh
_FMT_DOUBLE, _FMT_NOCAP100 = 0x200, 0x8000


class _Value(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("v", ctypes.c_double)]


class _Item(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("value", _Value)]


class Counters:
    """CPU load, CPU speed and the thermal zone. A counter that does not exist on this machine reads as None."""
    PATHS = {"cpu_pct": r"\Processor Information(_Total)\% Processor Time",
             "cpu_speed_pct": r"\Processor Information(_Total)\% Processor Performance",
             "temperature_c": r"\Thermal Zone Information(*)\Temperature"}

    def __init__(self):
        self.q, self.c, self.last = None, {}, 0.0
        try:
            self.pdh = ctypes.WinDLL("pdh")
            q = ctypes.c_void_p()
            if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(q)) == 0:
                self.q = q
                for key, path in self.PATHS.items():
                    c = ctypes.c_void_p()
                    if self.pdh.PdhAddEnglishCounterW(q, path, None, ctypes.byref(c)) == 0:
                        self.c[key] = c
        except (OSError, AttributeError):
            self.q = None

    def _highest(self, c) -> float | None:
        size, n = wintypes.DWORD(0), wintypes.DWORD(0)
        fmt = _FMT_DOUBLE | _FMT_NOCAP100
        self.pdh.PdhGetFormattedCounterArrayW(c, fmt, ctypes.byref(size), ctypes.byref(n), None)
        if not size.value:
            return None
        buf = ctypes.create_string_buffer(size.value)
        if self.pdh.PdhGetFormattedCounterArrayW(c, fmt, ctypes.byref(size), ctypes.byref(n), buf) != 0:
            return None
        items = ctypes.cast(buf, ctypes.POINTER(_Item))
        vals = [items[i].value.v for i in range(n.value) if items[i].value.status in (0, 1)]
        return max(vals) if vals else None

    def read(self) -> dict:
        out = dict.fromkeys(self.PATHS)
        if self.q is None:
            return out
        if time.monotonic() - self.last > STALE_S:
            self.pdh.PdhCollectQueryData(self.q)
            time.sleep(0.25)
        self.pdh.PdhCollectQueryData(self.q)
        self.last = time.monotonic()
        for key, c in self.c.items():
            out[key] = self._highest(c)
        if out["temperature_c"] is not None:
            out["temperature_c"] = round(out["temperature_c"] - 273.15, 1)      # Kelvin
        if out["cpu_pct"] is not None:
            out["cpu_pct"] = round(min(100.0, max(0.0, out["cpu_pct"])))
        if out["cpu_speed_pct"] is not None:
            out["cpu_speed_pct"] = round(out["cpu_speed_pct"])
        return out


_lock = threading.Lock()
_counters: Counters | None = None
_cache = {"t": -1e9, "v": None}


def readings() -> dict:
    """Current machine readings, shared by everyone asking within CACHE_S."""
    global _counters
    with _lock:
        if _cache["v"] is not None and time.monotonic() - _cache["t"] < CACHE_S:
            return _cache["v"]
        _counters = _counters or Counters()
        c = _counters.read()
        s = preflight.read_sensors(quick=True)
        if s.get("temperature_c") is None:
            s["temperature_c"] = c["temperature_c"]
        s.update(cpu_pct=c["cpu_pct"], cpu_speed_pct=c["cpu_speed_pct"])
        _cache.update(t=time.monotonic(), v=s)
        return s


def alerts(s: dict) -> dict:
    """Readings beyond the safety monitor's own limits: key -> {level: warn|pause, text}."""
    return {k: {"level": level, "text": text}
            for k, (level, text) in conditions({}, s, preflight.settings()["runtime"]).items()}


def slot(h: dict | None) -> dict:
    """The heavy-work slot, reduced to what the panel shows."""
    if not h:
        return {"busy": False, "text": "free"}
    return {"busy": True, "text": heavylock.describe(h), "title": h.get("title") or h.get("kind"), "kind": h.get("kind"),
            "stage": h.get("stage"), "job_id": h.get("job_id"), "pid": h.get("pid"), "started": h.get("started"),
            "this_app": h.get("pid") == heavylock.MY_PID,
            "orphans": [c.get("name", "process") for c in h.get("orphans", [])]}


def waiting_reason(job: dict, active: list[dict], sl: dict) -> str | None:
    """Why a job is not working right now (None = it is working)."""
    msg = job.get("message") or ""
    if msg.startswith("Waiting") and msg != "Waiting in queue":
        return msg
    if job["status"] != "queued":
        return None
    ahead = next((j for j in active if j["id"] != job["id"] and j["status"] == "running" and j["id"] == sl.get("job_id")),
                 None) or next((j for j in active if j["id"] != job["id"]
                                and (j.get("created") or 0) < (job.get("created") or 0)), None)
    if ahead:
        return f"Waiting for \"{ahead['title']}\" to finish - one demanding job runs at a time"
    return msg or "Waiting to start"


def snapshot(jobs: list[dict]) -> dict:
    """Everything the panel shows. `jobs`: the job manager's list."""
    s = readings()
    sl = slot(heavylock.holder())
    active = sorted((j for j in jobs if j["status"] in ("running", "queued")),
                    key=lambda j: (j["status"] != "running", j.get("created") or 0))
    keep = ("id", "kind", "title", "status", "message", "progress", "stages", "scenes", "started", "created")
    return {"readings": s, "alerts": alerts(s), "slot": sl,
            "jobs": [dict({k: j.get(k) for k in keep}, waiting=waiting_reason(j, active, sl)) for j in active]}
