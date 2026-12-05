"""Machine-wide cooperative heavy-work lock (Stage 1 of the resource-safety architecture).

Only ONE demanding task (Blender render/preview, video encoding, future Remix processing, Clover/benchmark runs)
may run at a time across every GENERATOR process and every launcher that uses this module or
`scripts/heavy_run.py`.

How it works (Windows, standard library + ctypes only):
* Authority = a named Windows mutex. Acquisition is atomic; if the holding process crashes, Windows releases the
  mutex automatically ("abandoned"), so a crash can never leave a permanent lock and a reused PID can never be
  mistaken for the holder.
* Description = `configuration/heavy_lock.json` (written atomically by the holder): pid, process creation time,
  job id/title, stage, start time, and the child processes it started (Blender, FFmpeg) with their creation times.
  Waiting tasks show this to the user.
* Orphans: if a holder crashed while its Blender/FFmpeg child keeps running, the next task does NOT start (and
  never kills anything): it waits until those recorded children have exited. Identity is always (pid, creation
  time), so a new unrelated process that reuses a recorded PID is not mistaken for the old one.
* Cooperative only: processes that do not use this lock (a Blender window opened by hand, other apps) are not
  controlled by it.
"""
from __future__ import annotations

import ctypes
import json
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from .config import CONFIG_DIR

# tests set GENERATOR_HEAVYLOCK_TAG so they use a private mutex/record and can never block or disturb real work
_TAG = "".join(ch for ch in os.environ.get("GENERATOR_HEAVYLOCK_TAG", "") if ch.isalnum())[:40]
INFO = CONFIG_DIR / (f"heavy_lock_test_{_TAG}.json" if _TAG else "heavy_lock.json")
NAMES = tuple(n + (f"_test_{_TAG}" if _TAG else "") for n in
              ("Global\\GENERATOR_HeavyWork_v1", "Local\\GENERATOR_HeavyWork_v1"))
WAIT_OBJECT_0, WAIT_ABANDONED, WAIT_TIMEOUT = 0x0, 0x80, 0x102
PROCESS_QUERY_LIMITED_INFORMATION, STILL_ACTIVE = 0x1000, 259

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.restype = wintypes.HANDLE
_k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32.WaitForSingleObject.restype = wintypes.DWORD
_k32.ReleaseMutex.argtypes = [wintypes.HANDLE]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
_k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]

# --- Windows Job Objects: track a whole process TREE (children, grandchildren...) even if the launcher dies
JOB_OBJECT_QUERY = 0x0004
_k32.CreateJobObjectW.restype = wintypes.HANDLE
_k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
_k32.OpenJobObjectW.restype = wintypes.HANDLE
_k32.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_k32.GetCurrentProcess.restype = wintypes.HANDLE
_k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                           ctypes.c_void_p]


class _JobAccounting(ctypes.Structure):          # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]


class _JobPidList(ctypes.Structure):              # JOBOBJECT_BASIC_PROCESS_ID_LIST (room for 64 ids)
    _fields_ = [("NumberOfAssignedProcesses", wintypes.DWORD), ("NumberOfProcessIdsInList", wintypes.DWORD),
                ("ProcessIdList", ctypes.c_size_t * 64)]


def tree_job_create() -> tuple[str, int]:
    """Create a named job and put THIS process in it: everything it starts from now on (at any depth) joins the job.
    No kill-on-close limit is set - the job only observes, it never terminates anything."""
    name = f"Local\\GENERATOR_HeavyTree_{MY_PID}_{MY_CTIME}" + (f"_test_{_TAG}" if _TAG else "")
    h = _k32.CreateJobObjectW(None, name)
    if not h:
        raise OSError(f"CreateJobObject failed ({ctypes.get_last_error()})")
    if not _k32.AssignProcessToJobObject(h, _k32.GetCurrentProcess()):
        raise OSError(f"AssignProcessToJobObject failed ({ctypes.get_last_error()})")
    return name, h


def tree_job_processes(name: str) -> list[int] | None:
    """PIDs still running inside the named job, or None if the job no longer exists (all its processes ended)."""
    h = _k32.OpenJobObjectW(JOB_OBJECT_QUERY, False, name)
    if not h:
        return None
    try:
        acc = _JobAccounting()
        _k32.QueryInformationJobObject(h, 1, ctypes.byref(acc), ctypes.sizeof(acc), None)
        lst = _JobPidList()
        _k32.QueryInformationJobObject(h, 3, ctypes.byref(lst), ctypes.sizeof(lst), None)
        pids = [int(lst.ProcessIdList[i]) for i in range(min(lst.NumberOfProcessIdsInList, 64))]
        return pids if acc.ActiveProcesses else []
    finally:
        _k32.CloseHandle(h)


def _survivors(rec: dict) -> list[dict]:
    """Processes of a previous holder that are still running: recorded children (pid+ctime) and every live
    member of its recorded process-tree jobs (catches grandchildren started by drivers)."""
    out = [dict(c) for c in rec.get("children", []) if is_same_process_alive(c.get("pid"), c.get("ctime"))]
    seen = {c["pid"] for c in out}
    for name in rec.get("tree_jobs", []):
        for pid in tree_job_processes(name) or []:
            if pid not in seen and process_ctime(pid) is not None:
                out.append({"pid": pid, "ctime": process_ctime(pid), "name": "process in " + name.split("\\")[-1]})
                seen.add(pid)
    return out


def record_members(rec: dict, pids: list[int], label: str = "descendant") -> bool:
    """Persist live tree members (pid + creation time) in the holder record so they stay protected even if the
    job's name vanishes with this process (a job name only lives while some handle to it is open). Dead entries
    are pruned. Returns True if the record changed. Safe to call from a monitor thread of the holding process."""
    if rec is None or rec.get("pid") != MY_PID:
        return False
    alive = [c for c in rec.get("children", []) if is_same_process_alive(c.get("pid"), c.get("ctime"))]
    known = {c["pid"] for c in alive}
    for pid in pids:
        if pid != MY_PID and pid not in known:
            ct = process_ctime(pid)
            if ct is not None:
                alive.append({"pid": pid, "ctime": ct, "name": label})
                known.add(pid)
    if alive != rec.get("children", []):
        rec["children"] = alive
        _write_info(rec)
        return True
    return False


def note_tree_job(name: str):
    """Record a process-tree job in the holder record (see tree_job_create)."""
    if held():
        _tls.rec.setdefault("tree_jobs", [])
        if name not in _tls.rec["tree_jobs"]:
            _tls.rec["tree_jobs"].append(name)
        _write_info(_tls.rec)


_tls = threading.local()          # per thread: held count, record, current job (for "waiting" messages)
_handle_lock = threading.Lock()
_handle = None


class LockCancelled(Exception):
    """The task was cancelled while waiting for the heavy-work slot."""


# ----------------------------------------------------------------------------- process identity
def process_ctime(pid: int) -> int | None:
    """Creation time (100-ns FILETIME ticks) of a RUNNING process, or None if it is not running / not visible."""
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return None
    try:
        code = wintypes.DWORD()
        if not _k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != STILL_ACTIVE:
            return None
        c, e, k, u = (wintypes.FILETIME() for _ in range(4))
        if not _k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
            return None
        return (c.dwHighDateTime << 32) | c.dwLowDateTime
    finally:
        _k32.CloseHandle(h)


def is_same_process_alive(pid: int, ctime: int | None) -> bool:
    """True only if the process with this PID is running AND has the recorded creation time (PID-reuse safe)."""
    if not pid or ctime is None:
        return False
    return process_ctime(pid) == int(ctime)


MY_PID = os.getpid()
MY_CTIME = process_ctime(MY_PID)


# ----------------------------------------------------------------------------- mutex + description file
def _mutex():
    global _handle
    with _handle_lock:
        if _handle is None:
            for name in NAMES:
                h = _k32.CreateMutexW(None, False, name)
                if h:
                    _handle = h
                    break
            if _handle is None:
                raise OSError(f"Could not create the heavy-work mutex (error {ctypes.get_last_error()})")
        return _handle


def read_info() -> dict | None:
    try:
        return json.loads(INFO.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


WRITE_RETRY_S = 5.0                 # how long a record update keeps retrying while a reader briefly holds the file
_write_lock = threading.Lock()      # one writer at a time within this process (holder thread + its monitor thread)


class LockRecordError(OSError):
    """The heavy-work record could not be written (another process held the file open for too long)."""


def _write_info(rec: dict):
    """Atomically replace the holder record. Each attempt uses its own temporary name (this lock file + this process
    + this thread), retries with back-off while another process briefly has the record open, and on final failure
    removes ONLY its own temporary file. Never touches another process's temporary file or the record itself."""
    with _write_lock:
        tmp = INFO.with_name(f"{INFO.stem}.{MY_PID}.{threading.get_ident()}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, indent=1))
                fh.flush()
                os.fsync(fh.fileno())
            deadline, delay = time.monotonic() + WRITE_RETRY_S, 0.01
            while True:
                try:
                    os.replace(tmp, INFO)
                    return
                except PermissionError as exc:   # a reader has it open (Windows refuses to replace an open file)
                    if time.monotonic() >= deadline:
                        raise LockRecordError(f"could not update {INFO.name} for {WRITE_RETRY_S:.0f} s: {exc}") from exc
                    time.sleep(delay)
                    delay = min(delay * 2, 0.2)
        finally:
            try:
                if tmp.exists():                  # only after a failed attempt: our own file, never anyone else's
                    tmp.unlink()
            except OSError:
                pass


def _clear_info():
    rec = read_info()
    if rec and rec.get("pid") == MY_PID and rec.get("ctime") == MY_CTIME:
        try:
            INFO.unlink()
        except OSError:
            pass


def describe(rec: dict | None) -> str:
    if not rec:
        return "another heavy task"
    since = time.strftime("%H:%M", time.localtime(rec.get("started", time.time())))
    what = rec.get("title") or rec.get("job_id") or rec.get("kind", "task")
    stage = f", stage: {rec['stage']}" if rec.get("stage") else ""
    return f"{what} ({rec.get('kind', 'task')}, PID {rec.get('pid')}{stage}, since {since})"


def holder() -> dict | None:
    """Current holder record if it belongs to a live process (or has live recorded children), else None."""
    rec = read_info()
    if not rec:
        return None
    if is_same_process_alive(rec.get("pid"), rec.get("ctime")):
        return rec
    alive = _survivors(rec)
    return dict(rec, orphans=alive) if alive else None


def status() -> dict:
    h = holder()
    return {"busy": h is not None, "holder": h, "text": describe(h) if h else "free"}


# ----------------------------------------------------------------------------- acquire / release
def _set_job_message(msg: str):
    job = getattr(_tls, "job", None)
    if job is not None:
        job.message = msg


def set_context(job):
    """Remember the job running on this thread, so lock waits can be shown in its message."""
    _tls.job = job


def acquire(kind: str, title: str = "", job_id: str | None = None, stage: str = "",
            cancel: threading.Event | None = None, on_wait: Callable[[dict | None], None] | None = None,
            poll: float = 1.0) -> dict:
    """Block until this thread holds the heavy-work slot (re-entrant per thread). Never kills anything."""
    if getattr(_tls, "count", 0) > 0:
        _tls.count += 1
        return _tls.rec
    h = _mutex()
    last = None
    while True:
        if cancel is not None and cancel.is_set():
            raise LockCancelled()
        r = _k32.WaitForSingleObject(h, int(poll * 1000))
        if r in (WAIT_OBJECT_0, WAIT_ABANDONED):
            break
        if r != WAIT_TIMEOUT:
            raise OSError(f"Waiting for the heavy-work mutex failed ({r:#x}, error {ctypes.get_last_error()})")
        cur = read_info()
        msg = "Waiting for the heavy-work slot - in use by " + describe(cur)
        if msg != last:
            _set_job_message(msg)
            if on_wait:
                on_wait(cur)
            last = msg
    # we own the mutex. A leftover record from another process means that holder ended without releasing (crash /
    # killed). If it was the only process with the mutex open, Windows destroyed the mutex, so the wait returns
    # WAIT_OBJECT_0 rather than WAIT_ABANDONED - the leftover record is what identifies the crash then.
    # A previous holder that crashed may also have left Blender/FFmpeg running: wait for those (never kill them).
    prev = read_info()
    stale = bool(prev) and not (prev.get("pid") == MY_PID and prev.get("ctime") == MY_CTIME)
    if stale:
        while True:
            orphans = _survivors(prev)
            if not orphans:
                break
            if cancel is not None and cancel.is_set():
                _k32.ReleaseMutex(h)
                raise LockCancelled()
            msg = ("Waiting: a task from a closed process is still running ("
                   + ", ".join(f"{c.get('name', 'process')} PID {c['pid']}" for c in orphans) + ") - it is not stopped")
            if msg != last:
                _set_job_message(msg)
                if on_wait:
                    on_wait(dict(prev, orphans=orphans))
                last = msg
            time.sleep(poll)
    rec = {"pid": MY_PID, "ctime": MY_CTIME, "kind": kind, "title": title, "job_id": job_id, "stage": stage,
           "started": time.time(), "started_text": time.strftime("%Y-%m-%d %H:%M:%S"), "children": [],
           "previous_abandoned": r == WAIT_ABANDONED or stale,
           "previous_holder": prev if stale else None}
    try:
        _write_info(rec)
    except Exception:
        _k32.ReleaseMutex(h)                 # never keep the slot without a record saying who holds it
        raise
    _tls.count, _tls.rec = 1, rec
    job = getattr(_tls, "job", None)
    if last is not None and job is not None and job.message == last:
        job.message = "Starting"             # display only: the wait is over
    from . import power                      # Stage 4: no idle sleep while this thread holds the heavy-work slot
    power.keep_awake()
    return rec


def release():
    if getattr(_tls, "count", 0) <= 0:
        return
    _tls.count -= 1
    if _tls.count == 0:
        _clear_info()
        _tls.rec = None
        _k32.ReleaseMutex(_mutex())
        from . import power
        power.allow_sleep()


def held() -> bool:
    return getattr(_tls, "count", 0) > 0


def update(stage: str | None = None):
    if held() and stage is not None:
        _tls.rec["stage"] = stage
        _write_info(_tls.rec)


def note_child(pid: int, name: str):
    """Record a child process (Blender/FFmpeg) so a crash of this process can never let a second task overlap it."""
    if held():
        _tls.rec["children"] = [c for c in _tls.rec["children"] if is_same_process_alive(c["pid"], c["ctime"])]
        _tls.rec["children"].append({"pid": pid, "ctime": process_ctime(pid), "name": name})
        _write_info(_tls.rec)


class hold:
    """with hold("render", "My job", job_id, cancel=ev): ..."""

    def __init__(self, kind, title="", job_id=None, stage="", cancel=None, on_wait=None):
        self.a = (kind, title, job_id, stage, cancel, on_wait)

    def __enter__(self):
        return acquire(*self.a)

    def __exit__(self, *exc):
        release()
        return False
