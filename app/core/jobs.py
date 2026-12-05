"""Background job manager.

Heavy jobs (rendering) run one at a time on a dedicated worker thread so the
laptop is never asked to render two videos at once; light jobs (previews, voice
tests) run immediately on their own thread. The web server never blocks.
"""
from __future__ import annotations

import json
import queue
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Callable

from .config import JOBS_DIR, LOG_DIR
from .process import Cancelled
from .safe_stop import SafeStopped

STOPPED_MESSAGE = "Stopped safely - press Resume (completed work is kept)"

INDEX = JOBS_DIR / "jobs.json"


class _FileLock:
    """Cross-process lock (lock file created exclusively) so two GENERATOR processes never
    read-merge-write the job history at the same moment. A stale lock (> 10 s) is broken."""

    def __init__(self, path: Path):
        self.path = path

    def __enter__(self):
        import os
        deadline = time.time() + 10
        while True:
            try:
                self.fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 10 or time.time() > deadline:
                        self.path.unlink(missing_ok=True)
                except OSError:
                    pass
                time.sleep(0.01)

    def __exit__(self, *exc):
        import os
        os.close(self.fd)
        try:
            self.path.unlink()
        except OSError:
            pass


class Job:
    def __init__(self, kind: str, title: str, params: dict, project_id: str | None, stages: list[tuple[str, str, float]]):
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.kind = kind
        self.title = title
        self.params = params
        self.project_id = project_id
        self.status = "queued"
        self.stages = [{"key": k, "label": l, "weight": w, "status": "pending", "progress": None, "detail": ""}
                       for k, l, w in stages]
        self.message = "Waiting in queue"
        self.scenes: list[dict] = []          # per-scene render status (Cinema preset)
        self.error = None
        self.result: dict = {}
        self.created = time.time()
        self.started = None
        self.finished = None
        self.cancel_event = threading.Event()
        self.safe_stop_event = threading.Event()     # Stage 4: "Stop safely" (stop at the next safe point, keep work)
        self.log_path = LOG_DIR / f"{self.id}.log"
        self._lock = threading.Lock()

    # ---- progress helpers used by pipelines
    def log(self, msg: str):
        line = time.strftime("[%H:%M:%S] ") + msg
        with self._lock:
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def stage(self, key: str, detail: str = ""):
        from . import heavylock
        heavylock.update(stage=key)
        with self._lock:
            for s in self.stages:
                if s["status"] == "running":
                    s["status"] = "done"
                    s["progress"] = 1.0
                if s["key"] == key:
                    s["status"] = "running"
                    s["detail"] = detail
                    s["progress"] = None
                    self.message = s["label"] + (f" - {detail}" if detail else "")
        self.log(f"== {key}: {detail}")
        self.check_cancel()

    def set_progress(self, fraction: float | None, detail: str | None = None):
        with self._lock:
            for s in self.stages:
                if s["status"] == "running":
                    s["progress"] = None if fraction is None else max(0.0, min(1.0, fraction))
                    if detail is not None:
                        s["detail"] = detail
                        self.message = s["label"] + (f" - {detail}" if detail else "")

    def skip(self, key: str, reason: str):
        with self._lock:
            for s in self.stages:
                if s["key"] == key:
                    s["status"] = "skipped"
                    s["detail"] = reason

    def check_cancel(self):
        """Called by pipelines between steps (safe points): Cancel stops now; Stop safely stops here, keeping work."""
        if self.cancel_event.is_set():
            raise Cancelled()
        from . import safe_stop
        if self.safe_stop_event.is_set() or safe_stop.emergency_reason():
            raise SafeStopped(safe_stop.emergency_reason() or "Stop safely was requested")

    @property
    def progress(self) -> float | None:
        """Overall progress from measured stage progress (weighted). None until something is measurable."""
        total = sum(s["weight"] for s in self.stages if s["status"] != "skipped")
        if not total:
            return None
        acc = 0.0
        for s in self.stages:
            if s["status"] in ("done",):
                acc += s["weight"]
            elif s["status"] == "running" and s["progress"] is not None:
                acc += s["weight"] * s["progress"]
        return acc / total

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "project_id": self.project_id,
                "status": self.status, "stages": self.stages, "message": self.message, "error": self.error,
                "progress": None if self.status == "queued" else (1.0 if self.status == "succeeded" else self.progress),
                "result": self.result, "created": self.created, "started": self.started, "finished": self.finished,
                "params": self.params, "scenes": self.scenes}


class JobManager:
    def __init__(self, index: Path | None = None, log_dir: Path | None = None):
        # The history file and log folder are fixed when the manager is created: its worker threads keep using
        # these exact paths for their whole life and never look up a global again (a test that changes or
        # restores the module-level paths can therefore never redirect a still-running worker elsewhere).
        self.index = Path(index) if index is not None else INDEX
        self.log_dir = Path(log_dir) if log_dir is not None else LOG_DIR
        self.jobs: dict[str, Job] = {}
        self.history: list[dict] = []
        self.heavy = queue.Queue()
        self._lock = threading.Lock()
        self._load_history()
        threading.Thread(target=self._worker, daemon=True, name="render-worker").start()

    # ---- persistence
    def _load_history(self):
        if self.index.exists():
            try:
                self.history = json.loads(self.index.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.history = []
        changed = False
        for h in self.history:
            if h.get("status") in ("queued", "running"):
                # never resumed automatically: the user presses Resume (completed work is kept and reused)
                h["status"] = "interrupted"
                h["error"] = ("GENERATOR was closed while this job was running. Completed work is kept - "
                              "press Resume to continue.")
                changed = True
        if changed:
            self._save_history()

    def _save_history(self):
        import os
        tmp = self.index.with_name(f"{self.index.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(self.history[-300:], indent=1), encoding="utf-8")
        for _ in range(50):                       # atomic swap; Windows may briefly refuse if a reader has it open
            try:
                os.replace(tmp, self.index)
                return
            except PermissionError:
                time.sleep(0.02)
        os.replace(tmp, self.index)

    def _record(self, job: Job):
        with self._lock, _FileLock(self.index.with_suffix(".lock")):
            d = job.to_dict()
            # merge with what is on disk: another GENERATOR process (e.g. a test script) may have
            # recorded its own jobs since we loaded, and must not be overwritten with stale copies
            try:
                disk = json.loads(self.index.read_text(encoding="utf-8")) if self.index.exists() else []
            except (OSError, json.JSONDecodeError):
                disk = []
            mine = {h["id"]: h for h in self.history}
            merged = {h["id"]: h for h in disk}
            for jid, h in mine.items():
                if jid in self.jobs or jid not in merged:    # we own live jobs; keep entries the disk lacks
                    merged[jid] = h
            merged[job.id] = d
            self.history = sorted(merged.values(), key=lambda h: h.get("created") or 0)
            self._save_history()

    # ---- api
    def submit(self, job: Job, fn: Callable[[Job], dict], heavy: bool = True) -> Job:
        job.log_path = self.log_dir / f"{job.id}.log"     # this manager's log folder, fixed at creation
        with self._lock:
            self.jobs[job.id] = job
        job.log(f"Job {job.id} created: {job.title}")
        self._record(job)
        if heavy:
            self.heavy.put((job, fn))
        else:
            threading.Thread(target=self._run, args=(job, fn), daemon=True).start()
        return job

    def _worker(self):
        from . import heavylock
        while True:
            job, fn = self.heavy.get()
            from . import safe_stop
            if job.safe_stop_event.is_set() or safe_stop.emergency_reason():
                job.status = "stopped"
                job.message = "Stopped before start - press Resume to start it"
                job.finished = time.time()
                self._record(job)
                continue
            if job.cancel_event.is_set():
                job.status = "cancelled"
                job.message = "Cancelled before start"
                job.finished = time.time()
                self._record(job)
                continue
            # machine-wide: wait (never interrupt) until no other GENERATOR/Clover/benchmark heavy task is running
            heavylock.set_context(job)
            try:
                heavylock.acquire("generator-job", title=job.title, job_id=job.id, cancel=job.cancel_event,
                                  on_wait=lambda _h, job=job: self._record(job))
            except heavylock.LockCancelled:
                stopped = job.safe_stop_event.is_set()
                job.status = "stopped" if stopped else "cancelled"
                job.message = ("Stopped before start - press Resume to start it" if stopped
                               else "Cancelled while waiting for the heavy-work slot")
                job.finished = time.time()
                self._record(job)
                continue
            try:
                self._run(job, fn)
            finally:
                heavylock.release()
                heavylock.set_context(None)

    def _run(self, job: Job, fn):
        from . import heavylock
        heavylock.set_context(job)          # light jobs: a Blender launch that has to wait shows it in the job message
        from . import preflight
        preflight.set_job(job)              # resource waits/checks show in this job's message and log
        from . import safe_stop
        safe_stop.bind(job.safe_stop_event)  # Blender/FFmpeg steps of this job see "Stop safely"
        job.status = "running"
        job.started = time.time()
        job.message = "Starting"
        self._record(job)
        try:
            job.check_cancel()
            job.result = fn(job) or {}
            for s in job.stages:
                if s["status"] in ("running",):
                    s["status"] = "done"
                    s["progress"] = 1.0
            job.status = "succeeded"
            job.message = "Finished"
            job.log("Job finished successfully")
        except Cancelled:
            job.status = "cancelled"
            job.message = "Cancelled by user"
            job.log("Job cancelled")
            self._fail_stage(job, "cancelled")
        except SafeStopped as exc:
            job.status = "stopped"
            job.message = STOPPED_MESSAGE
            job.error = None
            job.log(f"Stopped safely: {exc}. Completed work is kept; press Resume to continue.")
            self._fail_stage(job, "stopped")
        except Exception as exc:  # report every failure to the dashboard
            job.status = "failed"
            job.error = f"{exc}"
            job.message = "Failed"
            job.log("ERROR: " + str(exc))
            job.log(traceback.format_exc())
            self._fail_stage(job, "failed")
        finally:
            safe_stop.bind(None)
            job.finished = time.time()
            self._record(job)

    @staticmethod
    def _fail_stage(job: Job, status: str):
        for s in job.stages:
            if s["status"] == "running":
                s["status"] = status

    def get(self, job_id: str) -> dict | None:
        j = self.jobs.get(job_id)
        if j:
            return j.to_dict()
        return next((h for h in self.history if h["id"] == job_id), None)

    def list(self, limit: int = 100) -> list[dict]:
        live = {j.id: j.to_dict() for j in self.jobs.values()}
        merged = {h["id"]: h for h in self.history}
        merged.update(live)
        return sorted(merged.values(), key=lambda j: j.get("created") or 0, reverse=True)[:limit]

    def cancel(self, job_id: str) -> bool:
        j = self.jobs.get(job_id)
        if not j or j.status not in ("queued", "running"):
            return False
        j.cancel_event.set()
        j.message = "Cancelling..."
        return True

    def stop_safely(self, job_id: str) -> bool:
        """Stage 4: stop at the next safe point (Blender: after its current checkpoint range; FFmpeg: its own quit key;
        otherwise between steps). Nothing is killed; completed work is kept for Resume."""
        j = self.jobs.get(job_id)
        if not j or j.status not in ("queued", "running"):
            return False
        j.safe_stop_event.set()
        j.message = "Stopping safely (at the next safe point)..."
        j.log("Stop safely requested")
        if j.status == "queued":
            j.cancel_event.set()           # leaves the queue / the wait for the heavy-work slot
        return True

    def mark_all_interrupted(self, why: str):
        """GENERATOR is closing / Windows is shutting down: record running jobs as interrupted (never auto-resumed)."""
        for j in list(self.jobs.values()):
            if j.status in ("queued", "running"):
                j.status = "interrupted"
                j.error = f"{why}. Completed work is kept - press Resume to continue."
                j.message = "Interrupted"
                try:
                    self._record(j)
                except Exception:
                    pass

    def active_for_project(self, project_id: str) -> dict | None:
        for j in self.jobs.values():
            if j.project_id == project_id and j.status in ("queued", "running"):
                return j.to_dict()
        return None

    def log_text(self, job_id: str, tail: int = 400) -> str:
        p = self.log_dir / f"{job_id}.log"
        if not p.exists():
            return ""
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-tail:])


MANAGER: JobManager | None = None


def manager() -> JobManager:
    global MANAGER
    if MANAGER is None:
        MANAGER = JobManager()
    return MANAGER
