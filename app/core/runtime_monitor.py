"""Runtime resource monitoring during heavy steps (Stage 3 of the resource-safety architecture).

While a Blender render, video encode or `heavy_run.py` command runs, a background thread reads (every
runtime.poll_seconds, default 5 s) free RAM, committable memory, page-file size, free disk, power, the laptop's
coarse thermal zone, the tool's own memory (working set / private bytes) and the heavy-work lock record.

* Warning  - a condition lasted *_warn_s  -> logged once (and "recovered" logged when it clears).
* Pause    - a pause condition lasted *_sustain_s:
    - pausable steps (Blender scene renders): a pause REQUEST is made (`on_pause`, which writes a flag file).
      Blender sees it at its next checkpoint (every ~45 s of frames), saves nothing half-done, and exits
      normally; the runner then waits for resume conditions and relaunches it - completed frames are kept.
    - other steps (FFmpeg encodes, heavy_run commands): they have no safe checkpoint, so they are NOT stopped;
      this is logged, and the NEXT step waits for resources (Stage 2 start check).
* Nothing is ever killed, suspended or terminated by this module, and no other application is touched.
* Every warning, pause request, recovery and a minute-by-minute summary go to cache/logs/resources.log and
  (warnings/pauses/summary) to the job log.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable

from . import heavylock, preflight

GB = 1024 ** 3
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def process_memory(pid: int) -> dict | None:
    """Working set / private bytes (current and peak) of a process, read-only. None if not readable."""
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return None
    try:
        pmc = _PMC()
        pmc.cb = ctypes.sizeof(pmc)
        if not k32.K32GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
            return None
        return {"working_set_gb": round(pmc.WorkingSetSize / GB, 2), "peak_working_set_gb": round(pmc.PeakWorkingSetSize / GB, 2),
                "private_gb": round(pmc.PagefileUsage / GB, 2), "peak_private_gb": round(pmc.PeakPagefileUsage / GB, 2)}
    finally:
        k32.CloseHandle(h)


def conditions(req: dict, s: dict, rt: dict) -> dict[str, tuple[str, str]]:
    """Current runtime conditions: key -> (level 'warn'|'pause', message). Sustain times are applied by the monitor."""
    c = {}
    if s["free_ram_gb"] < rt["ram_pause_gb"]:
        c["ram"] = ("pause", f"free RAM {s['free_ram_gb']:.2f} GB is below {rt['ram_pause_gb']} GB (Windows is paging heavily)")
    elif s["free_ram_gb"] < rt["ram_warn_gb"]:
        c["ram"] = ("warn", f"free RAM low: {s['free_ram_gb']:.2f} GB (< {rt['ram_warn_gb']} GB)")
    if s["commit_free_gb"] < rt["commit_pause_gb"]:
        c["commit"] = ("pause", f"committable memory {s['commit_free_gb']:.2f} GB is below {rt['commit_pause_gb']} GB "
                                "(out-of-memory risk)")
    elif s["commit_free_gb"] < rt["commit_warn_gb"]:
        c["commit"] = ("warn", f"committable memory low: {s['commit_free_gb']:.2f} GB (< {rt['commit_warn_gb']} GB); "
                               "Windows is likely growing the page file, which uses disk space")
    if s["free_disk_gb"] < rt["disk_pause_gb"]:
        c["disk"] = ("pause", f"free disk {s['free_disk_gb']:.1f} GB is below {rt['disk_pause_gb']} GB")
    elif s["free_disk_gb"] < rt["disk_warn_gb"]:
        c["disk"] = ("warn", f"free disk low: {s['free_disk_gb']:.1f} GB (< {rt['disk_warn_gb']} GB)")
    t = s.get("temperature_c")
    if t is not None:
        if t >= rt["temp_pause_c"]:
            c["temp"] = ("pause", f"laptop thermal zone {t:.0f} C is at/above {rt['temp_pause_c']:.0f} C")
        elif t >= rt["temp_warn_c"]:
            c["temp"] = ("warn", f"laptop thermal zone high: {t:.0f} C (>= {rt['temp_warn_c']:.0f} C)")
    if not s.get("on_mains", True):
        bp = s.get("battery_pct")
        if req.get("mains"):
            c["power"] = ("pause", "running on battery - this step needs mains power"
                                   + (f" (battery {bp}%)" if bp is not None else ""))
        elif bp is not None and bp <= rt["battery_pause_pct"]:
            c["power"] = ("pause", f"battery at {bp}% (<= {rt['battery_pause_pct']}%)")
        else:
            c["power"] = ("warn", "running on battery" + (f" ({bp}%)" if bp is not None else ""))
    return c


class RuntimeMonitor:
    """Create in the thread that holds the heavy-work lock; start(pid) after the tool started; stop() after it exits."""

    def __init__(self, req: dict, log: Callable[[str], None] | None = None, pausable: bool = False,
                 on_pause: Callable[[str], None] | None = None, tool: str = "the tool",
                 pids_fn: Callable[[], list[int]] | None = None):
        """pids_fn: returns ALL processes of the workload (e.g. heavy_run's job-object members: the launcher, the
        real interpreter, Blender/FFmpeg grandchildren). Without it only the direct child (start(pid)) is measured."""
        self.req, self.pausable, self.on_pause, self.tool = req, pausable, on_pause, tool
        self.pids_fn = pids_fn
        self.on_critical = None                 # Stage 4: unpausable steps (FFmpeg) - asked to quit cleanly
        self.critical: str | None = None
        self.stop_requested: str | None = None  # Stage 4: pausable steps - stop safely instead of pausing
        self._crit_since: dict[str, float] = {}
        self.mem_samples = 0                    # readings in which at least one workload process could be measured
        self.mem_procs_max = 0
        self.log = preflight.audit_log(log)
        self.rt = preflight.settings()["runtime"]
        self.pid = None
        self.lock_rec = getattr(heavylock._tls, "rec", None) if heavylock.held() else None
        self.since: dict[str, tuple[str, float]] = {}       # key -> (level, first seen)
        self.reported: dict[str, str] = {}                  # key -> level already logged
        self.pause_requested: str | None = None
        self.pause_keys: list[str] = []
        self.unpausable_noted = False
        self.stats = {"samples": 0}
        self.proc_peak: dict = {}
        self._stop = threading.Event()
        self._th = None

    # -- lifecycle
    def start(self, pid: int | None = None):
        self.pid = pid
        if self.lock_rec is None and heavylock.held():      # start() runs in the thread holding the lock
            self.lock_rec = getattr(heavylock._tls, "rec", None)
        self._stop.clear()
        self._th = threading.Thread(target=self._loop, daemon=True, name="runtime-monitor")
        self._th.start()
        return self

    def stop(self):
        self._stop.set()
        if self._th:
            self._th.join(timeout=10)
        st = self.stats
        if st["samples"]:
            pf = (f", page file {st['pf_first']:.1f} -> max {st['pf_max']:.1f} GB" if st.get("pf_first") is not None else "")
            if 0 < self.mem_samples < 2:
                tool = (f"; {self.tool} memory: incomplete (step too short - only {self.mem_samples} reading, "
                        "taken at start-up; no valid peak)")
            elif self.mem_samples:
                what = (f"{self.tool} workload ({self.mem_procs_max} process(es) incl. descendants, total sampled every "
                        f"{float(self.rt['poll_seconds']):.0f} s)" if self.pids_fn else self.tool)
                tool = (f"; {what} peak working set {self.proc_peak.get('working_set_gb', 0):.2f} GB, "
                        f"peak private {self.proc_peak.get('private_gb', 0):.2f} GB")
            elif self.pid or self.pids_fn:
                tool = f"; {self.tool} memory: unavailable (its processes could not be measured)"
            else:
                tool = ""
            temp = f", thermal zone max {st['temp_max']:.0f} C" if st.get("temp_max") is not None else ""
            self.log(f"Runtime summary for {self.req['label']}: {st['samples']} readings, free RAM min {st['ram_min']:.2f} GB, "
                     f"committable min {st['commit_min']:.2f} GB, free disk min {st['disk_min']:.1f} GB{pf}{temp}"
                     f"{', on battery at some point' if st.get('battery') else ''}{tool}")

    # -- one reading (also called directly by tests)
    def check(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        s = preflight.read_sensors(self.req.get("disk_path"))
        self._stats(s)
        pm = self._measure_memory()
        cur = conditions(self.req, s, self.rt)
        for key in list(self.since):
            if key not in cur or cur[key][0] != self.since[key][0]:
                if key not in cur and key in self.reported:
                    self.log(f"Runtime: recovered - {key} back to normal ({preflight.describe_sensors(s)})")
                    self.reported.pop(key, None)
                del self.since[key]
        for key, (level, msg) in cur.items():
            first = self.since.setdefault(key, (level, now))[1]
            if key == "power":
                need = float(self.rt["battery_sustain_s"]) if level == "pause" else 0.0
            else:
                need = float(self.rt[f"{key}_sustain_s"] if level == "pause" else self.rt.get(f"{key}_warn_s", 0))
            if now - first < need:
                continue
            if level == "warn" and self.reported.get(key) != "warn":
                self.log(f"Runtime warning ({self.req['label']}): {msg} | {preflight.describe_sensors(s)}")
                self.reported[key] = "warn"
            elif level == "pause" and self.reported.get(key) != "pause":
                self.reported[key] = "pause"
                self._pause(key, msg, s)
        self._check_critical(s, now)
        self._check_lock()
        self.stats["samples"] += 1
        if self.stats["samples"] % max(1, int(60 / max(0.1, float(self.rt["poll_seconds"])))) == 0:
            preflight._with_audit(None, None)(f"Runtime ({self.req['label']}): {preflight.describe_sensors(s)}"
                                              + (f" | {self.tool} working set {pm['working_set_gb']:.2f} GB"
                                                 if pm else ""))
        return s

    def _check_critical(self, s: dict, now: float):
        """Stage 4: conditions where waiting is not safe. Blender (pausable): battery critically low -> stop safely
        (pause at the checkpoint, then end the job as 'stopped'). FFmpeg (unpausable): critically low committable
        memory / disk / battery -> ask it to quit cleanly (its output is only a temporary file)."""
        rt = self.rt
        bp = s.get("battery_pct")
        on_batt = not s.get("on_mains", True)
        crit = {}
        if self.pausable:
            if on_batt and bp is not None and bp <= rt["stop_battery_pct"]:
                crit["battery"] = f"battery at {bp}% (<= {rt['stop_battery_pct']}%) - stopping safely"
        else:
            if s["commit_free_gb"] < rt["critical_commit_gb"]:
                crit["commit"] = f"committable memory critically low ({s['commit_free_gb']:.2f} GB)"
            if s["free_disk_gb"] < rt["critical_disk_gb"]:
                crit["disk"] = f"free disk critically low ({s['free_disk_gb']:.1f} GB)"
            if on_batt and bp is not None and bp <= rt["ffmpeg_quit_battery_pct"]:
                crit["battery"] = f"battery at {bp}% (<= {rt['ffmpeg_quit_battery_pct']}%)"
        for k in list(self._crit_since):
            if k not in crit:
                del self._crit_since[k]
        for k, msg in crit.items():
            first = self._crit_since.setdefault(k, now)
            if now - first < float(rt["critical_sustain_s"]):
                continue
            if self.pausable and self.stop_requested is None:
                self.stop_requested = msg
                self.log(f"Runtime STOP SAFELY ({self.req['label']}): {msg} | {preflight.describe_sensors(s)}")
                if "battery" not in self.pause_keys:
                    self.pause_keys.append("power")
                if self.pause_requested is None:
                    self.pause_requested = msg
                    if self.on_pause:
                        try:
                            self.on_pause(msg)
                        except Exception:
                            pass
            elif not self.pausable and self.critical is None:
                self.critical = msg
                self.log(f"Runtime CRITICAL ({self.req['label']}): {msg} - {self.tool} is asked to quit cleanly; its "
                         f"unfinished output stays a temporary file | {preflight.describe_sensors(s)}")
                if self.on_critical:
                    try:
                        self.on_critical(msg)
                    except Exception:
                        pass

    def _measure_memory(self) -> dict | None:
        """Current workload memory (sum over its processes) and update the peaks. None = nothing measurable.
        Peak = max(highest sampled total, each process's own exact peak) - a total between samples can be missed."""
        try:
            pids = list(self.pids_fn() or []) if self.pids_fn else ([self.pid] if self.pid else [])
        except Exception:
            pids = []
        got = [m for m in (process_memory(p) for p in pids) if m]
        if not got:
            return None
        self.mem_samples += 1
        self.mem_procs_max = max(self.mem_procs_max, len(got))
        cur = {"working_set_gb": round(sum(m["working_set_gb"] for m in got), 2),
               "private_gb": round(sum(m["private_gb"] for m in got), 2)}
        self.proc_peak = {
            "working_set_gb": max(self.proc_peak.get("working_set_gb", 0), cur["working_set_gb"],
                                  max(m["peak_working_set_gb"] for m in got)),
            "private_gb": max(self.proc_peak.get("private_gb", 0), cur["private_gb"],
                              max(m["peak_private_gb"] for m in got))}
        return cur

    def _pause(self, key, msg, s):
        if self.pausable:
            self.pause_keys.append(key)
            if self.pause_requested is None:
                self.pause_requested = msg
                self.log(f"Runtime PAUSE requested ({self.req['label']}): {msg} - {self.tool} will stop at its next "
                         f"checkpoint; completed frames are kept | {preflight.describe_sensors(s)}")
                if self.on_pause:
                    try:
                        self.on_pause(msg)
                    except Exception as exc:   # never let a callback error stop monitoring
                        self.log(f"Runtime: pause request could not be delivered: {exc}")
        elif not self.unpausable_noted:
            self.unpausable_noted = True
            self.log(f"Runtime: {msg} - {self.tool} has no safe checkpoint, so it is NOT stopped; it continues and the "
                     f"next step waits until resources recover | {preflight.describe_sensors(s)}")

    def _stats(self, s):
        st = self.stats
        st["ram_min"] = min(st.get("ram_min", 1e9), s["free_ram_gb"])
        st["commit_min"] = min(st.get("commit_min", 1e9), s["commit_free_gb"])
        st["disk_min"] = min(st.get("disk_min", 1e9), s["free_disk_gb"])
        if s.get("pagefile_gb") is not None:
            st.setdefault("pf_first", s["pagefile_gb"])
            st["pf_max"] = max(st.get("pf_max", 0), s["pagefile_gb"])
        if s.get("temperature_c") is not None:
            st["temp_max"] = max(st.get("temp_max", -1e9), s["temperature_c"])
        if not s.get("on_mains", True):
            st["battery"] = True

    def _check_lock(self):
        """The lock record must still name this process; if it was overwritten, log it and restore it."""
        if self.lock_rec is None:
            return
        rec = heavylock.read_info()
        if not rec or rec.get("pid") != heavylock.MY_PID or rec.get("ctime") != heavylock.MY_CTIME:
            if self.reported.get("lock") != "warn":
                self.log("Runtime warning: the heavy-work lock record no longer names this process "
                         f"(found: {heavylock.describe(rec) if rec else 'nothing'}); the lock itself is still held - "
                         "restoring the record")
                self.reported["lock"] = "warn"
            try:
                heavylock._write_info(self.lock_rec)
            except OSError:
                pass
        elif self.reported.pop("lock", None):
            self.log("Runtime: heavy-work lock record restored")

    def _loop(self):
        poll = float(self.rt["poll_seconds"])
        while not self._stop.is_set():
            try:
                self.check()
            except Exception as exc:          # monitoring must never break the step it watches
                try:
                    self.log(f"Runtime monitor error (monitoring continues): {exc}")
                except Exception:
                    pass
            self._stop.wait(poll)
