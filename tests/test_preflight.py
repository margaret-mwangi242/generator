"""Stage 2 resource safety: resource checks before demanding operations.

Rules are tested with injected readings (GENERATOR_PREFLIGHT_FAKE, honoured only in test mode together with the
private test lock tag), so these tests never depend on - or disturb - the real machine state or real work.
"""
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASE = getattr(sys, "_base_executable", sys.executable)

OK = {"free_ram_gb": 6.0, "total_ram_gb": 15.6, "commit_free_gb": 9.0, "pagefile_system_managed": True,
      "free_disk_gb": 40.0, "disk_path": "C:\\", "on_mains": True, "ac_state": "mains", "battery_pct": 90,
      "temperature_c": 65.0, "at": "12:00:00"}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    f = tmp_path / "sensors.json"
    f.write_text(json.dumps(OK))
    tag = "p" + uuid.uuid4().hex[:10]
    monkeypatch.setenv("GENERATOR_HEAVYLOCK_TAG", tag)
    monkeypatch.setenv("GENERATOR_PREFLIGHT_FAKE", str(f))
    monkeypatch.setenv("GENERATOR_PREFLIGHT_POLL", "0.3")
    import importlib
    from app.core import heavylock
    importlib.reload(heavylock)                      # private test mutex/record - never the real lock
    assert heavylock.INFO.name == f"heavy_lock_test_{tag}.json"

    def set_(**kw):
        f.write_text(json.dumps(dict(OK, **kw)))
    yield set_
    from app.core.config import CONFIG_DIR
    (CONFIG_DIR / f"heavy_lock_test_{tag}.json").unlink(missing_ok=True)
    monkeypatch.delenv("GENERATOR_HEAVYLOCK_TAG")
    importlib.reload(heavylock)                      # back to the real lock for any later code


def P():
    from app.core import preflight
    return preflight


# ----------------------------------------------------------------------------- rules
def test_each_rule_blocks_with_a_clear_reason():
    p = P()
    r = p.requirement("render_cinema", disk_gb=3.0, minutes=60)
    assert p.evaluate(r, OK) == ([], [])
    assert "free RAM" in p.evaluate(r, dict(OK, free_ram_gb=0.8))[0][0]
    assert "free disk" in p.evaluate(r, dict(OK, free_disk_gb=7.5))[0][0]          # 3 + 5 margin = 8 needed
    assert p.evaluate(r, dict(OK, free_disk_gb=8.1))[0] == []
    assert "mains power" in p.evaluate(r, dict(OK, on_mains=False, ac_state="battery"))[0][0]
    assert "thermal zone" in p.evaluate(r, dict(OK, temperature_c=93))[0][0]


def test_commit_rule_blocks_only_without_a_system_managed_pagefile():
    p = P()
    r = p.requirement("render", minutes=5)
    probs, warns = p.evaluate(r, dict(OK, commit_free_gb=2.0, pagefile_system_managed=True))
    assert probs == [] and "page file" in warns[0]
    probs, _ = p.evaluate(r, dict(OK, commit_free_gb=2.0, pagefile_system_managed=False))
    assert "committable memory" in probs[0]


def test_unmeasurable_temperature_is_skipped_and_reported():
    p = P()
    probs, warns = p.evaluate(p.requirement("render", minutes=5), dict(OK, temperature_c=None))
    assert probs == [] and "not measurable" in warns[0]


def test_mains_needed_only_for_long_or_cinema_renders():
    p = P()
    assert p.requirement("render", minutes=10)["mains"] is False
    assert p.requirement("render", minutes=45)["mains"] is True
    assert p.requirement("render_cinema", minutes=1)["mains"] is True
    assert p.requirement("preview")["mains"] is False and p.requirement("encode")["mains"] is False


def test_render_requirement_estimates_png_scene(tmp_path):
    from app.render import blender_runner as BR
    sp = {"id": "story_scene_01", "width": 1920, "height": 1080, "frames": 300, "samples": 16, "frame_format": "PNG",
          "frames_dir": str(tmp_path / "frames")}
    r = BR.render_requirement([sp])
    assert r["kind"] == "render_cinema" and r["mains"] is True
    assert 0.5 < r["disk_gb"] < 0.8                                   # ~300 x 1.8 MB PNG + master share
    jp = dict(sp, frame_format=None, frames=40, width=640, height=360)
    r2 = BR.render_requirement([jp])
    assert r2["kind"] == "render" and r2["disk_gb"] < 0.01


def test_real_sensors_are_plausible(monkeypatch):
    monkeypatch.delenv("GENERATOR_PREFLIGHT_FAKE", raising=False)
    s = P().read_sensors()
    assert 4 < s["total_ram_gb"] < 1024 and 0 < s["free_ram_gb"] <= s["total_ram_gb"]
    assert s["free_disk_gb"] > 0 and s["ac_state"] in ("mains", "battery", "unknown")
    assert s["temperature_c"] is None or 0 < s["temperature_c"] < 120


# ----------------------------------------------------------------------------- waiting
class _Job:
    def __init__(self):
        self.message, self.lines = "", []

    def log(self, m):
        self.lines.append(m)


def test_waits_then_starts_when_the_charger_is_connected(fake):
    p = P()
    fake(on_mains=False, ac_state="battery", battery_pct=70)
    job = _Job()
    p.set_job(job)
    during = []
    threading.Timer(1.0, lambda: during.append(job.message)).start()   # what the user sees while it waits
    threading.Timer(1.5, lambda: fake()).start()                       # "charger connected" after 1.5 s
    t0 = time.time()
    s = p.wait_until_ok(p.requirement("render_cinema", disk_gb=1, label="render scene 2"))
    assert time.time() - t0 >= 1.4 and s["on_mains"] is True
    assert any("Waiting for resources (render scene 2): needs mains power" in l for l in job.lines)
    assert any(l.startswith("Resource check OK for render scene 2 after waiting") for l in job.lines)
    assert "Waiting for resources" in during[0]
    assert job.message == "Resources OK - continuing", "the waiting message must clear once the wait is over"
    p.set_job(None)


def test_cancel_while_waiting(fake):
    p = P()
    fake(free_disk_gb=1.0)
    ev = threading.Event()
    threading.Timer(0.8, ev.set).start()
    with pytest.raises(p.ResourceWaitCancelled):
        p.wait_until_ok(p.requirement("render", minutes=5), cancel=ev)


def test_process_run_does_not_start_the_tool_until_resources_are_ok(fake, tmp_path):
    from app.core import process
    p = P()
    fake(free_ram_gb=0.5)
    marker = tmp_path / "started.txt"
    threading.Timer(1.5, lambda: fake()).start()
    t0 = time.time()
    code = process.run([sys.executable, "-c", f"open({str(marker)!r},'w').write(str(__import__('time').time()))"],
                       requirements=p.requirement("render", minutes=5, label="test step"))
    assert code == 0 and float(marker.read_text()) - t0 >= 1.4


def test_cancelled_resource_wait_never_starts_the_tool(fake, tmp_path):
    from app.core import process
    p = P()
    fake(on_mains=False, ac_state="battery")
    marker = tmp_path / "started.txt"
    ev = threading.Event()
    threading.Timer(0.8, ev.set).start()
    with pytest.raises(process.Cancelled):
        process.run([sys.executable, "-c", f"open({str(marker)!r},'w').write('x')"], cancel=ev,
                    requirements=p.requirement("render_cinema", label="test step"))
    assert not marker.exists()


def test_heavy_run_waits_for_resources_then_runs(fake, tmp_path):
    fake(free_disk_gb=3.0)                                             # needs 2 + 5 GB
    env = dict(os.environ)
    proc = subprocess.Popen([BASE, str(ROOT / "scripts" / "heavy_run.py"), "--kind", "benchmark", "--title", "bench",
                             "--", BASE, "-c", "import time; print('BENCH_RAN', time.time())"],
                            env=env, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(2.0)
    t_fix = time.time()
    fake()
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0, out
    assert "Waiting for resources (bench): needs 7.0 GB free disk" in out
    ran = float(next(l.split()[1] for l in out.splitlines() if l.startswith("BENCH_RAN")))
    assert ran >= t_fix


def test_lock_stays_held_while_waiting_for_resources(fake, tmp_path):
    """No second heavy task can slip in while the first is waiting for resources."""
    from app.core import heavylock, process
    p = P()
    fake(free_ram_gb=0.5)
    seen = {}

    def run():
        heavylock.acquire("render-sim", title="waiting render")
        try:
            process.run([sys.executable, "-c", "pass"], requirements=p.requirement("render", minutes=5))
        finally:
            heavylock.release()
    th = threading.Thread(target=run)
    th.start()
    time.sleep(1.0)
    seen["busy"] = heavylock.status()["busy"]
    fake()
    th.join(30)
    assert seen["busy"] is True and heavylock.status()["busy"] is False
