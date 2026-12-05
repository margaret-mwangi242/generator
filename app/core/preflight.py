"""Resource checks before demanding operations (Stage 2 of the resource-safety architecture).

Before a demanding step starts (every Blender run - per scene in Cinema 1080p -, every video encode, every
`scripts/heavy_run.py` command) the current machine state is measured and compared with what the step needs:

* free physical RAM >= a minimum (to start without thrashing)                     -> hard rule (waits)
* committable memory (RAM + page file) >= the step's measured peak                -> hard rule only if the page
                                                                                     file is NOT system-managed;
                                                                                     otherwise a logged warning
* free disk >= the step's estimate + a safety margin (default 5 GB)               -> hard rule (waits)
* mains power for long renders (Cinema renders, renders >= 30 min, heavy_run)     -> hard rule (waits)
* laptop thermal zone below a start limit (default 90 C), only where measurable   -> hard rule (waits)

If a rule is not met the step does NOT start: it waits, re-checking every 10 s, and shows why ("Waiting for
resources: ..."). Nothing that is already running is stopped, suspended or killed (safe stopping inside a
running step is Stage 4). Every check is written to the job log with the measured values.

Measurement limits on this laptop (no admin rights, no extra packages): temperature is ONE coarse ACPI thermal
zone (\\_TZ.THM0) read through Windows' own `typeperf`; there are no per-core or GPU temperatures. If it cannot
be read the temperature rule is skipped and that is logged.
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from .config import load_settings

GB = 1024 ** 3
CREATE_NO_WINDOW = 0x08000000

# Defaults from measurements on this laptop (i5-8350U / 16 GB / UHD 620):
#   1080p Cinema render: Blender peak 3.6 GB (2026-12-02 test); garden benchmark 5.1-5.9 GB; Clover ~6 GB.
DEFAULTS = {
    "disk_margin_gb": 5.0,
    "temp_start_max_c": 90.0,
    "long_render_minutes": 30.0,
    "poll_seconds": 10.0,
    "kinds": {
        "render":        {"min_free_ram_gb": 1.5, "peak_ram_gb": 4.5, "mains": "if_long"},
        "render_cinema": {"min_free_ram_gb": 1.5, "peak_ram_gb": 4.5, "mains": True},
        "preview":       {"min_free_ram_gb": 1.0, "peak_ram_gb": 2.5, "mains": False},
        "encode":        {"min_free_ram_gb": 0.75, "peak_ram_gb": 1.5, "mains": False},
        "prototype":     {"min_free_ram_gb": 1.5, "peak_ram_gb": 6.5, "mains": True},
    },
    # Stage 3: monitoring WHILE a heavy step runs (app/core/runtime_monitor.py). Basis (2026-12-02, this laptop):
    #   360p preview: free RAM fell 2.0 -> 0.44 GB, committable memory 4.2 -> 3.26 GB, Windows grew the page file by
    #   ~2.1 GB (= the "missing" disk space) - no low-memory events, render OK. Thermal zone 58-81 C in all tests.
    # A warning is logged when a condition has lasted *_warn_s; a safe pause is requested when the pause condition
    # has lasted *_sustain_s (short spikes are ignored). Pauses happen only at checkpoints - never by killing.
    "runtime": {
        "poll_seconds": 5.0,
        "ram_warn_gb": 0.75, "ram_pause_gb": 0.35, "ram_warn_s": 30, "ram_sustain_s": 45,
        "commit_warn_gb": 2.5, "commit_pause_gb": 1.25, "commit_warn_s": 15, "commit_sustain_s": 20,
        "disk_warn_gb": 5.0, "disk_pause_gb": 3.0, "disk_warn_s": 0, "disk_sustain_s": 10,
        "temp_warn_c": 85.0, "temp_pause_c": 92.0, "temp_resume_c": 80.0, "temp_warn_s": 30, "temp_sustain_s": 60,
        "battery_sustain_s": 30, "battery_pause_pct": 20,
        "resume_stable_s": 30, "resume_ram_headroom_gb": 0.5, "repeat_pause_extra_gb": 0.5,
        "checkpoint_seconds": 45,
        # Stage 4: safe stopping
        "pause_to_stop_minutes": 30,        # a pause this long becomes "stopped safely" (slot released, Resume later)
        "stop_battery_pct": 15,             # on battery at/below this: Blender stops safely
        "ffmpeg_quit_battery_pct": 10,      # on battery at/below this: FFmpeg is asked to quit cleanly ("q")
        "critical_commit_gb": 0.5,          # committable memory below this: FFmpeg is asked to quit cleanly
        "critical_disk_gb": 1.5,            # free disk below this: FFmpeg is asked to quit cleanly
        "critical_sustain_s": 10,
    },
}


def settings() -> dict:
    """Code defaults, optionally overridden by settings.json -> "resources" (same keys)."""
    over = load_settings().get("resources", {}) or {}
    s = json.loads(json.dumps(DEFAULTS))
    for k, v in over.items():
        if k == "kinds" and isinstance(v, dict):
            for kind, vals in v.items():
                s["kinds"].setdefault(kind, {}).update(vals)
        else:
            s[k] = v
        if k == "runtime" and isinstance(v, dict):
            s["runtime"] = dict(DEFAULTS["runtime"], **v)
    if os.environ.get("GENERATOR_HEAVYLOCK_TAG") and os.environ.get("GENERATOR_PREFLIGHT_POLL"):   # tests only
        s["poll_seconds"] = float(os.environ["GENERATOR_PREFLIGHT_POLL"])
    if os.environ.get("GENERATOR_HEAVYLOCK_TAG") and os.environ.get("GENERATOR_RUNTIME_SCALE"):    # tests only
        f = float(os.environ["GENERATOR_RUNTIME_SCALE"])
        s["runtime"] = {k: (v * f if (k.endswith("_s") or k.endswith("_minutes") or k == "poll_seconds") else v) for k, v in s["runtime"].items()}
    return s


# ----------------------------------------------------------------------------- sensors (stdlib + ctypes only)
class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class _PowerStatus(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wintypes.DWORD),
                ("BatteryFullLifeTime", wintypes.DWORD)]


_pagefile_auto: bool | None = None
_temp_cache = {"t": 0.0, "v": None}


def _pagefile_system_managed() -> bool:
    global _pagefile_auto
    if _pagefile_auto is None:
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                "(Get-CimInstance Win32_ComputerSystem).AutomaticManagedPagefile"],
                               capture_output=True, text=True, timeout=30, creationflags=CREATE_NO_WINDOW)
            _pagefile_auto = r.stdout.strip().lower() == "true"
        except (OSError, subprocess.SubprocessError):
            _pagefile_auto = False          # unknown -> treat the commit check as a hard rule (conservative)
    return _pagefile_auto


def read_temperature_c() -> float | None:
    """Coarse laptop thermal zone via Windows' typeperf (cached 20 s). None if not measurable."""
    if time.time() - _temp_cache["t"] < 20:
        return _temp_cache["v"]
    v = None
    try:
        r = subprocess.run(["typeperf", r"\Thermal Zone Information(*)\Temperature", "-sc", "1"],
                           capture_output=True, text=True, timeout=20, creationflags=CREATE_NO_WINDOW)
        rows = [l for l in r.stdout.splitlines() if l.startswith('"') and "/" in l.split(",")[0]]
        if rows:
            vals = [float(x.strip('"')) for x in rows[-1].split(",")[1:] if x.strip('"')]
            if vals:
                v = round(max(vals) - 273.15, 1)          # hottest zone, Kelvin -> Celsius
    except (OSError, subprocess.SubprocessError, ValueError):
        v = None
    _temp_cache.update(t=time.time(), v=v)
    return v


def read_sensors(disk_path: str | Path | None = None, quick: bool = False) -> dict:
    """Current machine state. quick=True (resource panel only) skips the two readings that start a helper process
    (temperature, page-file mode: None); every start/resume check and the runtime monitor use the full reading.
    In tests (GENERATOR_HEAVYLOCK_TAG set) GENERATOR_PREFLIGHT_FAKE may name a JSON file
    whose values replace the real readings (re-read on every call, so a test can change them over time)."""
    fake = os.environ.get("GENERATOR_PREFLIGHT_FAKE")
    if fake and os.environ.get("GENERATOR_HEAVYLOCK_TAG"):
        try:
            return json.loads(Path(fake).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    m = _MemStatus()
    m.dwLength = ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    p = _PowerStatus()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p))
    no_battery = p.BatteryFlag == 128
    d = Path(disk_path) if disk_path else Path(__file__).resolve().parents[2]
    while not d.exists() and d != d.parent:
        d = d.parent
    return {"free_ram_gb": round(m.ullAvailPhys / GB, 2), "total_ram_gb": round(m.ullTotalPhys / GB, 2),
            "commit_free_gb": round(m.ullAvailPageFile / GB, 2), "pagefile_system_managed": None if quick else _pagefile_system_managed(),
            # commit limit = RAM + page file(s), so this is the page file's CURRENT size (Windows grows/shrinks it)
            "pagefile_gb": round(max(0, m.ullTotalPageFile - m.ullTotalPhys) / GB, 2),
            "free_disk_gb": round(shutil.disk_usage(d).free / GB, 2), "disk_path": str(d),
            "on_mains": True if no_battery else (p.ACLineStatus == 1),
            "ac_state": {0: "battery", 1: "mains", 255: "unknown"}.get(p.ACLineStatus, str(p.ACLineStatus)),
            "battery_pct": None if no_battery or p.BatteryLifePercent == 255 else int(p.BatteryLifePercent),
            "temperature_c": None if quick else read_temperature_c(), "at": time.strftime("%H:%M:%S")}


# ----------------------------------------------------------------------------- requirements + evaluation
def requirement(kind: str, disk_gb: float = 0.0, minutes: float | None = None, disk_path: str | Path | None = None,
                label: str = "") -> dict:
    """What a step needs. disk_gb = this step's own estimate (the safety margin is added on top)."""
    s = settings()
    k = dict(s["kinds"].get(kind, s["kinds"]["render"]))
    mains = k.get("mains", False)
    if mains == "if_long":
        mains = minutes is not None and minutes >= float(s["long_render_minutes"])
    return {"kind": kind, "label": label or kind, "min_free_ram_gb": float(k["min_free_ram_gb"]),
            "peak_ram_gb": float(k["peak_ram_gb"]), "disk_gb": round(float(disk_gb), 2),
            "disk_margin_gb": float(s["disk_margin_gb"]), "mains": bool(mains), "minutes": minutes,
            "temp_start_max_c": float(s["temp_start_max_c"]), "disk_path": str(disk_path) if disk_path else None}


def evaluate(req: dict, sensors: dict) -> tuple[list[str], list[str]]:
    """(blocking problems, warnings) - both human readable."""
    probs, warns = [], []
    if sensors["free_ram_gb"] < req["min_free_ram_gb"]:
        probs.append(f"needs {req['min_free_ram_gb']:.1f} GB free RAM ({sensors['free_ram_gb']:.1f} GB free) - "
                     "close other programs")
    if req.get("commit_hard_gb") and sensors["commit_free_gb"] < req["commit_hard_gb"]:       # resume after a pause
        probs.append(f"needs {req['commit_hard_gb']:.1f} GB committable memory to resume "
                     f"({sensors['commit_free_gb']:.1f} GB) - close other programs")
    elif sensors["commit_free_gb"] < req["peak_ram_gb"]:
        msg = (f"committable memory {sensors['commit_free_gb']:.1f} GB is below this step's peak "
               f"{req['peak_ram_gb']:.1f} GB")
        if sensors.get("pagefile_system_managed"):
            warns.append(msg + " (Windows can grow the page file; continuing)")
        else:
            probs.append(msg + " - close other programs")
    need_disk = req["disk_gb"] + req["disk_margin_gb"]
    if sensors["free_disk_gb"] < need_disk:
        probs.append(f"needs {need_disk:.1f} GB free disk ({req['disk_gb']:.1f} GB estimate + {req['disk_margin_gb']:.0f} GB "
                     f"margin), only {sensors['free_disk_gb']:.1f} GB free on {sensors.get('disk_path', 'the drive')}")
    if req["mains"] and not sensors["on_mains"]:
        bp = sensors.get("battery_pct")
        probs.append("needs mains power for a long render - please connect the charger"
                     + (f" (on battery, {bp}%)" if bp is not None else ""))
    t = sensors.get("temperature_c")
    if t is None:
        warns.append("temperature not measurable - temperature check skipped")
    elif t >= req["temp_start_max_c"]:
        probs.append(f"laptop thermal zone {t:.0f} C is at/above the start limit {req['temp_start_max_c']:.0f} C - "
                     "letting it cool down")
    return probs, warns


def describe_sensors(s: dict) -> str:
    t = f"{s['temperature_c']:.0f} C" if s.get("temperature_c") is not None else "n/a"
    bat = f", battery {s['battery_pct']}%" if s.get("battery_pct") is not None else ""
    pf = f", page file {s['pagefile_gb']:.1f} GB" if s.get("pagefile_gb") is not None else ""
    return (f"RAM {s['free_ram_gb']:.1f}/{s.get('total_ram_gb', 0):.1f} GB free, commit {s['commit_free_gb']:.1f} GB{pf}, "
            f"disk {s['free_disk_gb']:.1f} GB free, power {s.get('ac_state', '?')}{bat}, thermal zone {t}")


class ResourceWaitCancelled(Exception):
    """Cancelled while waiting for resources."""


_tls = threading.local()


def set_job(job):
    """The job running on this thread (its message shows a resource wait; its log gets every check)."""
    _tls.job = job


def _with_audit(log, req):
    """Every check is also appended to cache/logs/resources.log (also when no job/log is attached)."""
    from .config import LOG_DIR

    def both(msg: str):
        try:
            with open(LOG_DIR / "resources.log", "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()} {msg}\n")
        except OSError:
            pass
        if log is not None:
            log(msg)
    return both


def audit_log(log: Callable[[str], None] | None = None) -> Callable[[str], None]:
    """A logger that writes to cache/logs/resources.log and to `log` (or the current job's log)."""
    job = getattr(_tls, "job", None)
    return _with_audit(log if log is not None else (job.log if job is not None else None), None)


def resume_requirement(req: dict, reasons: list[str], pauses: int = 1, proc_peak: dict | None = None) -> dict:
    """What must hold (continuously for runtime.resume_stable_s) before a paused step resumes. Stricter than the
    start rule (hysteresis), so a step does not bounce between pause and resume:
      memory pause  -> free RAM >= max(start minimum, the tool's measured peak working set + headroom)
                       and committable memory >= max(commit warning level, its peak private memory + headroom),
                       raised by runtime.repeat_pause_extra_gb for every further pause of the same step
      heat pause    -> thermal zone <= runtime.temp_resume_c
      power pause   -> mains power;  disk pause -> the normal start rule (estimate + 5 GB margin)."""
    rt = settings()["runtime"]
    r = dict(req, label=f"{req['label']} (resume)")
    extra = float(rt["repeat_pause_extra_gb"]) * max(0, pauses - 1)
    head = float(rt["resume_ram_headroom_gb"])
    peak = proc_peak or {}
    if any(k in reasons for k in ("ram", "commit")):
        r["min_free_ram_gb"] = round(max(req["min_free_ram_gb"], peak.get("working_set_gb", 0) + head) + extra, 2)
        r["commit_hard_gb"] = round(max(float(rt["commit_warn_gb"]), peak.get("private_gb", 0) + head) + extra, 2)
    if "temp" in reasons:
        r["temp_start_max_c"] = min(req["temp_start_max_c"], float(rt["temp_resume_c"]))
    if "power" in reasons:
        r["mains"] = True
    return r


def wait_until_ok(req: dict, cancel: threading.Event | None = None, log: Callable[[str], None] | None = None,
                  on_wait: Callable[[list[str]], None] | None = None, stable_seconds: float = 0.0) -> dict:
    """Block until `req` is met (never stops anything). Returns the sensor reading that passed.
    stable_seconds > 0: the requirement must hold continuously that long (used to resume after a pause)."""
    job = getattr(_tls, "job", None)
    log = log if log is not None else (job.log if job is not None else None)
    log = _with_audit(log, req)
    poll = float(settings()["poll_seconds"])
    if stable_seconds:
        poll = min(poll, max(0.2, stable_seconds / 3))
    last = shown = None
    started = time.time()
    ok_since = None
    while True:
        if cancel is not None and cancel.is_set():
            raise ResourceWaitCancelled()
        s = read_sensors(req.get("disk_path"))
        probs, warns = evaluate(req, s)
        if not probs and stable_seconds:
            ok_since = ok_since or time.time()
            if time.time() - ok_since < stable_seconds:
                if last != "stable":
                    log(f"Resources OK for {req['label']} - confirming they stay OK for {stable_seconds:.0f} s: "
                        f"{describe_sensors(s)}")
                    last = "stable"
                t0 = time.time()
                while time.time() - t0 < poll:
                    if cancel is not None and cancel.is_set():
                        raise ResourceWaitCancelled()
                    time.sleep(0.1)
                continue
        if probs:
            ok_since = None
        if not probs:
            waited = f" after waiting {time.time() - started:.0f} s" if last is not None else ""
            log(f"Resource check OK for {req['label']}{waited}: {describe_sensors(s)}"
                + (" | warning: " + "; ".join(warns) if warns else ""))
            if job is not None and shown is not None and job.message == shown:
                job.message = "Resources OK - continuing"      # display only: the wait is over
            return s
        msg = "Waiting for resources (" + req["label"] + "): " + "; ".join(probs)
        if msg != last:
            log(msg + " | " + describe_sensors(s))
            if job is not None:
                job.message = shown = msg
            if on_wait:
                on_wait(probs)
            last = msg
        t0 = time.time()
        while time.time() - t0 < poll:
            if cancel is not None and cancel.is_set():
                raise ResourceWaitCancelled()
            time.sleep(0.25)
