r"""Run any demanding command (Clover prototype, benchmarks, manual Blender/FFmpeg) under the machine-wide
heavy-work lock, without modifying the command or the script it runs.

    .venv\Scripts\python.exe scripts\heavy_run.py --kind clover --title "Clover idle clip" -- ^
        "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b --factory-startup --python ... -- ...

* Waits (printing who holds the slot) until no other integrated heavy task runs; never interrupts anything.
* Puts itself in a named Windows Job Object before starting the command, so the command and EVERYTHING it starts
  (a driver's Blender/FFmpeg grandchildren included) belong to that job. The job name and the direct child
  (PID + creation time) are stored in the lock record, and every 0.5 s the job's live members (grandchildren
  included) are written there too: if this launcher and the driver are closed or crash, the next task waits
  until every recorded process has exited (nothing is ever killed). On a normal exit the slot is
  released only after everything the command started has finished.
* Before starting, checks free RAM, disk (--disk-gb + 5 GB margin), mains power (unless --allow-battery) and the
  laptop thermal zone; if anything is short it waits and prints why (Stage 2). It never stops anything running.
* Exit code = the command's exit code (3 if cancelled while waiting).
"""
import argparse
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core import heavylock, preflight  # noqa: E402
from app.core.runtime_monitor import RuntimeMonitor  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", default="manual", help="clover | benchmark | manual | ...")
    ap.add_argument("--title", default="")
    # resource check before the command starts (Stage 2); defaults = the 'prototype' profile in app/core/preflight.py
    ap.add_argument("--disk-gb", type=float, default=2.0, help="disk this run needs (the safety margin is added)")
    ap.add_argument("--min-free-ram-gb", type=float, default=None)
    ap.add_argument("--peak-ram-gb", type=float, default=None)
    ap.add_argument("--allow-battery", action="store_true", help="short runs only: do not require mains power")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("no command given after --")
    title = a.title or Path(cmd[0]).name

    def waiting(rec):
        print(f"[heavy_run {time.strftime('%H:%M:%S')}] waiting - in use by {heavylock.describe(rec)}", flush=True)

    try:
        rec = heavylock.acquire(a.kind, title=title, stage="run", on_wait=waiting)
    except KeyboardInterrupt:
        print("[heavy_run] cancelled while waiting", flush=True)
        sys.exit(3)
    print(f"[heavy_run {time.strftime('%H:%M:%S')}] slot acquired: {title}", flush=True)
    req = preflight.requirement("prototype", disk_gb=a.disk_gb, label=title)
    if a.min_free_ram_gb is not None:
        req["min_free_ram_gb"] = a.min_free_ram_gb
    if a.peak_ram_gb is not None:
        req["peak_ram_gb"] = a.peak_ram_gb
    if a.allow_battery:
        req["mains"] = False
    try:
        preflight.wait_until_ok(req, log=lambda m: print(f"[heavy_run {time.strftime('%H:%M:%S')}] {m}", flush=True))
    except KeyboardInterrupt:
        heavylock.release()
        print("[heavy_run] cancelled while waiting for resources", flush=True)
        sys.exit(3)
    try:
        # everything started from here on (driver, Blender/FFmpeg it launches, any depth) joins this job, so the
        # whole tree stays visible to the lock even if this launcher and the driver are closed or crash
        job_name, _job = heavylock.tree_job_create()
        heavylock.note_tree_job(job_name)
        proc = subprocess.Popen(cmd)
        heavylock.note_child(proc.pid, Path(cmd[0]).name)
        # Stage 3: monitor resources while it runs - warnings only (an arbitrary command has no safe checkpoint,
        # so it is never paused or stopped); everything is printed and written to cache/logs/resources.log
        # memory = the WHOLE workload: every process in this launcher's job object (the command, e.g. a venv python
        # launcher, the real interpreter it starts, and any Blender/FFmpeg grandchildren) - not this launcher itself
        def workload_pids():
            pids = [p for p in (heavylock.tree_job_processes(job_name) or []) if p != heavylock.MY_PID]
            return pids or [proc.pid]
        rmon = RuntimeMonitor(req, log=lambda m: print(f"[heavy_run {time.strftime('%H:%M:%S')}] {m}", flush=True),
                              pausable=False, tool=Path(cmd[0]).name, pids_fn=workload_pids).start(proc.pid)
        # every 0.5 s, write the job's live members (pid + creation time) into the lock record: if this launcher is
        # killed, the job's NAME disappears with it, but the recorded grandchildren keep the slot protected
        stop = threading.Event()

        def monitor():
            while not stop.wait(0.5):
                heavylock.record_members(rec, heavylock.tree_job_processes(job_name) or [])
        mon = threading.Thread(target=monitor, daemon=True)
        mon.start()
        try:
            code = proc.wait()
        finally:
            stop.set()
            mon.join(timeout=5)
            rmon.stop()
        # normal exit of the command: do not release while anything it started is still running (e.g. a
        # Blender a driver left behind) - wait for it, never kill it
        last = None
        while True:
            left = [p for p in (heavylock.tree_job_processes(job_name) or []) if p != heavylock.MY_PID]
            if not left:
                break
            if left != last:
                print(f"[heavy_run {time.strftime('%H:%M:%S')}] command finished; waiting for {len(left)} process(es) "
                      f"it started: {left}", flush=True)
                last = left
            time.sleep(1)
    finally:
        heavylock.release()
        print(f"[heavy_run {time.strftime('%H:%M:%S')}] slot released", flush=True)
    sys.exit(code)


main()
