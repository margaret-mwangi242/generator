"""Resource panel (Stage 5): readings, alerts, lock holder, waiting reasons. Read-only, private lock, no Blender."""
import importlib
import json
import subprocess
import threading
import time
import uuid

import pytest

OK = {"free_ram_gb": 6.0, "total_ram_gb": 15.6, "commit_free_gb": 9.0, "pagefile_system_managed": True,
      "pagefile_gb": 4.0, "free_disk_gb": 40.0, "disk_path": "C:\\", "on_mains": True, "ac_state": "mains",
      "battery_pct": 90, "temperature_c": 60.0, "at": "12:00:00"}


@pytest.fixture
def R(monkeypatch, tmp_path):
    monkeypatch.setenv("GENERATOR_HEAVYLOCK_TAG", "rp" + uuid.uuid4().hex[:10])
    f = tmp_path / "sensors.json"
    f.write_text(json.dumps(OK))
    monkeypatch.setenv("GENERATOR_PREFLIGHT_FAKE", str(f))
    from app.core import heavylock, resource_panel
    importlib.reload(heavylock)
    monkeypatch.setattr(resource_panel, "CACHE_S", 0.0)
    resource_panel._cache["v"] = None
    resource_panel.sensors_file = f
    yield resource_panel
    heavylock.INFO.unlink(missing_ok=True)
    resource_panel._cache["v"] = None
    monkeypatch.delenv("GENERATOR_HEAVYLOCK_TAG")
    importlib.reload(heavylock)


def job(id, status, created=1.0, message="", **kw):
    return dict({"id": id, "kind": "generate", "title": f"Job {id}", "status": status, "message": message, "progress": None,
                 "stages": [], "scenes": [], "started": None, "created": created}, **kw)


def test_idle(R):
    d = R.snapshot([job("old", "succeeded")])
    assert d["slot"] == {"busy": False, "text": "free"} and d["jobs"] == [] and d["alerts"] == {}
    assert d["readings"]["free_ram_gb"] == 6.0


def test_alerts_use_the_safety_monitors_limits(R):
    R.sensors_file.write_text(json.dumps(dict(OK, free_ram_gb=0.3, free_disk_gb=4.0, temperature_c=93.0, on_mains=False)))
    a = R.snapshot([])["alerts"]
    assert {k: v["level"] for k, v in a.items()} == {"ram": "pause", "disk": "warn", "temp": "pause", "power": "warn"}


def test_holder_and_queue_reasons(R):
    R.heavylock.acquire("generator-job", title="Job a", job_id="a", stage="render")
    try:
        d = R.snapshot([job("c", "queued", 3.0, "Waiting in queue"), job("b", "queued", 2.0, "Waiting in queue"),
                        job("a", "running", 1.0, "Rendering"), job("z", "succeeded", 0.5)])
    finally:
        R.heavylock.release()
    assert d["slot"]["busy"] and d["slot"]["this_app"] and d["slot"]["stage"] == "render" and d["slot"]["job_id"] == "a"
    assert [j["id"] for j in d["jobs"]] == ["a", "b", "c"], "running first, then the queue in order"
    assert d["jobs"][0]["waiting"] is None
    assert all('"Job a" to finish' in j["waiting"] for j in d["jobs"][1:])


def test_lock_and_resource_waits_show_their_own_reason(R):
    for status, msg in (("queued", "Waiting for the heavy-work slot - in use by Clover"),
                        ("running", "Waiting for resources (scene 2): needs mains power")):
        assert R.snapshot([job("a", status, message=msg)])["jobs"][0]["waiting"] == msg


def test_wait_message_clears_when_resources_recover(R, monkeypatch):
    from app.core import preflight
    monkeypatch.setenv("GENERATOR_PREFLIGHT_POLL", "0.2")

    class J:
        message = "Rendering"
        log = staticmethod(lambda m: None)
    j = J()
    R.sensors_file.write_text(json.dumps(dict(OK, free_ram_gb=0.5)))

    def work():
        preflight.set_job(j)
        preflight.wait_until_ok(preflight.requirement("render", label="scene 1"))
    t = threading.Thread(target=work)
    t.start()
    t0 = time.time()
    while not j.message.startswith("Waiting for resources") and time.time() - t0 < 10:
        time.sleep(0.05)
    assert j.message.startswith("Waiting for resources")
    R.sensors_file.write_text(json.dumps(OK))
    t.join(10)
    assert not t.is_alive() and j.message == "Resources OK - continuing"


def test_lock_wait_message_clears_when_the_slot_is_free(R):
    H = R.heavylock

    class J:
        message = "Rendering"
    j = J()

    def work():
        H.set_context(j)
        H.acquire("test", title="second", poll=0.1)
        H.release()
    H.acquire("test", title="first")
    t = threading.Thread(target=work)
    t.start()
    t0 = time.time()
    while not j.message.startswith("Waiting for the heavy-work slot") and time.time() - t0 < 10:
        time.sleep(0.05)
    assert j.message.startswith("Waiting for the heavy-work slot")
    H.release()
    t.join(10)
    assert not t.is_alive() and j.message == "Starting"


def test_real_readings_start_no_helper_process(monkeypatch):
    """Refreshes run every few seconds during renders: no powershell/typeperf, and tabs share one reading."""
    monkeypatch.delenv("GENERATOR_PREFLIGHT_FAKE", raising=False)
    from app.core import resource_panel as R

    def boom(*a, **k):
        raise AssertionError("a helper process was started")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    R._cache["v"] = None
    s = R.readings()
    assert s["total_ram_gb"] > 1 and s["free_disk_gb"] > 0
    assert s["cpu_pct"] is None or 0 <= s["cpu_pct"] <= 100
    assert R.readings() is s
    R._cache["v"] = None


def test_endpoint():
    from fastapi.testclient import TestClient
    from app.server import app
    with TestClient(app) as c:
        d = c.get("/api/resources").json()
        assert set(d) == {"readings", "alerts", "slot", "jobs"}
        assert c.get("/static/js/resources.js").status_code == 200
