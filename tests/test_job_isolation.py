"""Job-history isolation (regression for the Stage 4 incident of 2026-12-02 23:22, when a test's background worker
wrote its test jobs into the production projects/_jobs/jobs.json after the test had restored the global path).

A JobManager keeps the history file and log folder it was created with. A worker that finishes AFTER a test has
changed or restored the module-level paths must still write only to its own isolated file, never to whatever the
global path points at by then (here a decoy standing in for production), and never to the real production file.
"""
import hashlib
import importlib
import json
import threading
import time
import uuid
from pathlib import Path

import pytest

from app.core import config
from app.core import jobs as J
from conftest import PRODUCTION_JOBS, TEST_DATA_ROOT

sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None


@pytest.fixture
def private_lock(monkeypatch):
    """Heavy jobs take the heavy-work slot: use a private test lock so nothing real is blocked."""
    monkeypatch.setenv("GENERATOR_HEAVYLOCK_TAG", "ji" + uuid.uuid4().hex[:10])
    from app.core import heavylock
    importlib.reload(heavylock)
    yield
    (config.CONFIG_DIR / heavylock.INFO.name).unlink(missing_ok=True)
    monkeypatch.delenv("GENERATOR_HEAVYLOCK_TAG")
    importlib.reload(heavylock)


def _wait(pred, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("heavy", [False, True])
def test_delayed_worker_cannot_write_production_history(tmp_path, monkeypatch, private_lock, heavy):
    real_before = sha(PRODUCTION_JOBS)
    decoy = tmp_path / "stand_in_for_production" / "jobs.json"       # where the global path points "after the test"
    decoy.parent.mkdir()
    decoy.write_text("[]")
    decoy_before = sha(decoy)
    iso = tmp_path / "isolated" / "jobs.json"
    iso.parent.mkdir()
    # 1. the test configures its isolated path and creates its manager (as tests did before the fix)
    monkeypatch.setattr(J, "INDEX", iso)
    monkeypatch.setattr(J, "LOG_DIR", iso.parent)
    mgr = J.JobManager()
    gate = threading.Event()
    job = J.Job("generate", "delayed test job", {}, None, [("work", "Work", 1.0)])
    mgr.submit(job, lambda j: gate.wait(10) and {"ok": 1}, heavy=heavy)
    assert _wait(lambda: job.status == "running")
    # 2. the test "ends": the global paths now point somewhere else while the worker is still busy
    monkeypatch.setattr(J, "INDEX", decoy)
    monkeypatch.setattr(J, "LOG_DIR", decoy.parent)
    # 3. the delayed worker finishes and records its result
    gate.set()
    assert _wait(lambda: any(h["id"] == job.id and h["status"] == "succeeded"
                             for h in json.loads(iso.read_text())))
    time.sleep(0.5)                                  # give any stray write a chance to happen
    assert sha(decoy) == decoy_before, "the worker wrote to the global path it no longer belongs to"
    assert sorted(p.name for p in decoy.parent.iterdir()) == ["jobs.json"], "no logs/lock files next to the decoy"
    assert (iso.parent / f"{job.id}.log").exists(), "the job log is in the manager's own folder"
    assert sha(PRODUCTION_JOBS) == real_before, "production job history changed"


def test_manager_keeps_explicit_paths(tmp_path):
    m = J.JobManager(index=tmp_path / "a" / "jobs.json", log_dir=tmp_path / "logs")
    assert m.index == tmp_path / "a" / "jobs.json" and m.log_dir == tmp_path / "logs"
    assert m.log_text("nope") == ""


def test_tests_run_on_private_data_folder():
    """Every test (and every process it starts) uses the private test data folder, never production."""
    root = Path(__file__).resolve().parents[1]
    assert config.TEST_DATA_ROOT and Path(config.TEST_DATA_ROOT) == TEST_DATA_ROOT
    for d in (config.PROJECTS_DIR, config.OUTPUT_DIR, config.CACHE_DIR, config.JOBS_DIR, config.LOG_DIR):
        assert Path(d).is_relative_to(TEST_DATA_ROOT), d
        assert not Path(d).is_relative_to(root / "projects") and not Path(d).is_relative_to(root / "output")
    assert J.INDEX.is_relative_to(TEST_DATA_ROOT) and J.INDEX != PRODUCTION_JOBS


def test_app_level_manager_is_isolated():
    """The app-wide manager used by tests that start the real application (TestClient) is on the test folder."""
    from fastapi.testclient import TestClient
    from app.server import app
    with TestClient(app) as c:
        assert isinstance(c.get("/api/jobs").json(), list)
    assert J.manager().index.is_relative_to(TEST_DATA_ROOT)
