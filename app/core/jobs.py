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

INDEX = JOBS_DIR / "jobs.json"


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
        self.error = None
        self.result: dict = {}
        self.created = time.time()
        self.started = None
        self.finished = None
        self.cancel_event = threading.Event()
        self.log_path = LOG_DIR / f"{self.id}.log"
        self._lock = threading.Lock()

    # ---- progress helpers used by pipelines
    def log(self, msg: str):
        line = time.strftime("[%H:%M:%S] ") + msg
        with self._lock:
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def stage(self, key: str, detail: str = ""):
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
        if self.cancel_event.is_set():
            raise Cancelled()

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
                "params": self.params}


class JobManager:
    def __init__(self):
        self.jobs: dict[str, Job] = {}
        self.history: list[dict] = []
        self.heavy = queue.Queue()
        self._lock = threading.Lock()
        self._load_history()
        threading.Thread(target=self._worker, daemon=True, name="render-worker").start()

    # ---- persistence
    def _load_history(self):
        if INDEX.exists():
            try:
                self.history = json.loads(INDEX.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.history = []
        changed = False
        for h in self.history:
            if h.get("status") in ("queued", "running"):
                h["status"] = "interrupted"
                h["error"] = "GENERATOR was closed while this job was running. Press Retry to resume."
                changed = True
        if changed:
            self._save_history()

    def _save_history(self):
        INDEX.write_text(json.dumps(self.history[-300:], indent=1), encoding="utf-8")

    def _record(self, job: Job):
        with self._lock:
            d = job.to_dict()
            self.history = [h for h in self.history if h["id"] != job.id] + [d]
            self._save_history()

    # ---- api
    def submit(self, job: Job, fn: Callable[[Job], dict], heavy: bool = True) -> Job:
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
        while True:
            job, fn = self.heavy.get()
            if job.cancel_event.is_set():
                job.status = "cancelled"
                job.message = "Cancelled before start"
                job.finished = time.time()
                self._record(job)
                continue
            self._run(job, fn)

    def _run(self, job: Job, fn):
        job.status = "running"
        job.started = time.time()
        job.message = "Starting"
        self._record(job)
        try:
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
        except Exception as exc:  # report every failure to the dashboard
            job.status = "failed"
            job.error = f"{exc}"
            job.message = "Failed"
            job.log("ERROR: " + str(exc))
            job.log(traceback.format_exc())
            self._fail_stage(job, "failed")
        finally:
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

    def active_for_project(self, project_id: str) -> dict | None:
        for j in self.jobs.values():
            if j.project_id == project_id and j.status in ("queued", "running"):
                return j.to_dict()
        return None

    def log_text(self, job_id: str, tail: int = 400) -> str:
        p = LOG_DIR / f"{job_id}.log"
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
