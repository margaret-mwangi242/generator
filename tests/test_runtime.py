"""Stage 3 resource safety: runtime monitoring, safe checkpoint pause/resume, render-time estimates.

Sensor readings are injected (GENERATOR_PREFLIGHT_FAKE, honoured only in test mode with a private lock tag) and the
monitor's time constants are scaled down (GENERATOR_RUNTIME_SCALE, test mode only).

The two real-Blender tests (marked `real_blender`) are opt-in: set GENERATOR_REAL_BLENDER_TEST=1 and run them under
the machine-wide lock, e.g.
    python scripts/heavy_run.py --kind test --title "Stage 3 tests" -- python -m pytest tests/test_runtime.py
They render small 360p/180p clips into output/_tests/stage3_runtime_<date>/ and never touch project files.
"""
import hashlib
import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OK = {"free_ram_gb": 6.0, "total_ram_gb": 15.6, "commit_free_gb": 9.0, "pagefile_system_managed": True,
      "pagefile_gb": 13.0, "free_disk_gb": 40.0, "disk_path": "C:\\", "on_mains": True, "ac_state": "mains",
      "battery_pct": 90, "temperature_c": 65.0, "at": "12:00:00"}
REAL = os.environ.get("GENERATOR_REAL_BLENDER_TEST") == "1"
EVIDENCE = ROOT / "output" / "_tests" / f"stage3_runtime_{time.strftime('%Y-%m-%d')}"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    f = tmp_path / "sensors.json"
    f.write_text(json.dumps(OK))
    tag = "r" + uuid.uuid4().hex[:10]
    monkeypatch.setenv("GENERATOR_HEAVYLOCK_TAG", tag)
    monkeypatch.setenv("GENERATOR_PREFLIGHT_FAKE", str(f))
    monkeypatch.setenv("GENERATOR_PREFLIGHT_POLL", "0.2")
    monkeypatch.setenv("GENERATOR_RUNTIME_SCALE", "0.1")      # 5 s poll -> 0.5 s, 45 s sustain -> 4.5 s ...
    import importlib
    from app.core import heavylock
    importlib.reload(heavylock)
    assert heavylock.INFO.name == f"heavy_lock_test_{tag}.json"

    def set_(**kw):
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(OK, **kw)))
        os.replace(tmp, f)
    yield set_
    from app.core.config import CONFIG_DIR
    (CONFIG_DIR / f"heavy_lock_test_{tag}.json").unlink(missing_ok=True)
    monkeypatch.delenv("GENERATOR_HEAVYLOCK_TAG")
    importlib.reload(heavylock)


class Log(list):
    def __call__(self, m):
        self.append((time.time(), m))

    def has(self, s):
        return any(s in m for _, m in self)

    def first(self, s):
        return next(t for t, m in self if s in m)


def mon(req=None, **kw):
    from app.core import preflight
    from app.core.runtime_monitor import RuntimeMonitor
    log = Log()
    return RuntimeMonitor(req or preflight.requirement("render", minutes=5, label="t"), log, **kw), log


# ----------------------------------------------------------------------------- monitor rules
def test_short_spikes_are_ignored_sustained_low_memory_warns_then_recovers(fake):
    m, log = mon()
    t = 1000.0
    fake(free_ram_gb=0.6)                            # below the 0.75 GB warning level
    m.check(now=t)
    m.check(now=t + 2.0)                             # 2 s < 3 s (30 s scaled) -> nothing yet
    assert not log.has("Runtime warning")
    m.check(now=t + 3.1)
    assert log.has("Runtime warning (t): free RAM low: 0.60 GB")
    fake()
    m.check(now=t + 4)
    assert log.has("Runtime: recovered - ram back to normal")


def test_pause_requested_once_after_the_sustain_time(fake):
    calls = []
    m, log = mon(pausable=True, on_pause=calls.append, tool="Blender")
    t = 1000.0
    fake(commit_free_gb=1.0)                         # below the 1.25 GB pause level (sustain 20 s -> 2 s)
    m.check(now=t)
    m.check(now=t + 1.5)
    assert calls == []
    m.check(now=t + 2.1)
    m.check(now=t + 3.0)
    assert len(calls) == 1 and "committable memory 1.00 GB" in calls[0]
    assert m.pause_keys == ["commit"] and log.has("Runtime PAUSE requested (t)")
    assert log.has("Blender will stop at its next checkpoint; completed frames are kept")


def test_unpausable_step_is_never_stopped_only_logged(fake):
    m, log = mon(pausable=False, tool="ffmpeg.exe")
    fake(free_ram_gb=0.2)
    m.check(now=10.0)
    m.check(now=20.0)
    assert m.pause_requested is None
    assert log.has("ffmpeg.exe has no safe checkpoint, so it is NOT stopped")


def test_power_and_heat_rules(fake):
    from app.core import preflight
    m, log = mon(preflight.requirement("render_cinema", label="cin"), pausable=True, on_pause=lambda _m: None)
    fake(on_mains=False, ac_state="battery", battery_pct=80)
    m.check(now=0.0)
    m.check(now=2.9)
    assert m.pause_requested is None                 # 3 s grace (30 s scaled) for a brief unplug
    m.check(now=3.1)
    assert "needs mains power" in m.pause_requested
    m2, log2 = mon(preflight.requirement("preview", label="pv"), pausable=True, on_pause=lambda _m: None)
    m2.check(now=0.0)
    m2.check(now=10.0)
    assert m2.pause_requested is None and log2.has("running on battery (80%)")   # previews: warning only
    fake(temperature_c=93.0)
    m3, _ = mon(pausable=True, on_pause=lambda _m: None)
    m3.check(now=0.0)
    m3.check(now=6.1)                                # 60 s sustain -> 6 s
    assert "thermal zone 93 C" in m3.pause_requested and m3.pause_keys == ["temp"]


def test_lock_record_is_checked_and_restored(fake):
    from app.core import heavylock
    heavylock.acquire("render-sim", title="monitor test")
    try:
        m, log = mon()
        m.start(None)
        m.stop()
        rec = heavylock.read_info()
        heavylock._write_info(dict(rec, pid=4, ctime=1))          # simulate a corrupted / overwritten record
        m.check()
        assert log.has("lock record no longer names this process")
        assert heavylock.read_info()["pid"] == heavylock.MY_PID
        m.check()
        assert log.has("heavy-work lock record restored")
    finally:
        heavylock.release()


# ----------------------------------------------------------------------------- resume rule (hysteresis)
def test_resume_requirement_is_stricter_than_the_start_rule():
    from app.core import preflight
    base = preflight.requirement("render", minutes=5, label="scene")
    r = preflight.resume_requirement(base, ["commit"], pauses=1, proc_peak={"working_set_gb": 1.6, "private_gb": 2.4})
    assert r["min_free_ram_gb"] == 2.1 and r["commit_hard_gb"] == 2.9          # tool peak + 0.5 GB headroom
    r2 = preflight.resume_requirement(base, ["commit"], pauses=2, proc_peak={"working_set_gb": 1.6, "private_gb": 2.4})
    assert r2["min_free_ram_gb"] == 2.6                                        # repeated pause: +0.5 GB
    rt = preflight.resume_requirement(base, ["temp"])
    assert rt["temp_start_max_c"] == 80.0 and "commit_hard_gb" not in rt
    probs, _ = preflight.evaluate(r, dict(OK, commit_free_gb=2.5))
    assert "to resume" in probs[0]


def test_resume_waits_until_resources_stay_ok(fake):
    from app.core import preflight
    req = preflight.requirement("render", minutes=5, label="scene")
    fake(free_ram_gb=0.5)
    log = Log()

    def flap():                                  # OK for a moment, low again, then OK for good
        time.sleep(0.6); fake()
        time.sleep(0.4); fake(free_ram_gb=0.5)
        time.sleep(0.6); fake()
    threading.Thread(target=flap, daemon=True).start()
    t0 = time.time()
    preflight.wait_until_ok(req, log=log, stable_seconds=1.5)
    assert time.time() - t0 >= 1.6 + 1.5 - 0.3
    assert log.has("confirming they stay OK for 2 s") or log.has("confirming they stay OK for 1 s")


def test_ffmpeg_like_step_continues_under_pressure(fake, tmp_path):
    """A heavy step without checkpoints gets a warn-only monitor through process.run and is never stopped."""
    from app.core import preflight, process
    from app.core.runtime_monitor import RuntimeMonitor
    log = Log()
    req = preflight.requirement("encode", label="encode test")
    rm = RuntimeMonitor(req, log, pausable=False, tool="encoder")
    threading.Timer(0.5, lambda: fake(free_ram_gb=0.2)).start()
    code = process.run([sys.executable, "-c", "import time; time.sleep(9); print('ENC_DONE')"],
                       on_line=lambda l: log(l), requirements=req, runtime=rm)
    assert code == 0 and log.has("ENC_DONE")
    assert log.has("encoder has no safe checkpoint, so it is NOT stopped")
    assert log.has("Runtime summary for encode test")


ALLOC_CHILD = ("import subprocess, sys, time\n"
               "c = subprocess.Popen([sys.executable, '-c', 'b = bytearray(400 * 1024 * 1024); import time; time.sleep(8)'])\n"
               "c.wait(); print('WORKLOAD_DONE')\n")


def test_heavy_run_reports_the_workloads_memory_including_descendants(fake):
    """The command is a launcher that starts a GRANDCHILD allocating 400 MB: heavy_run must report the workload's
    memory (~0.4 GB), not the tiny launcher (the old 0.00 GB)."""
    import subprocess
    base = getattr(sys, "_base_executable", sys.executable)
    out = subprocess.run([base, str(ROOT / "scripts" / "heavy_run.py"), "--kind", "test", "--title", "mem",
                          "--", base, "-c", ALLOC_CHILD], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    line = next(l for l in out.stdout.splitlines() if "Runtime summary for mem" in l)
    assert "workload (" in line and "incl. descendants" in line
    ws = float(line.split("peak working set ")[1].split(" GB")[0])
    priv = float(line.split("peak private ")[1].split(" GB")[0])
    assert ws >= 0.38 and priv >= 0.38, line


def test_unmeasurable_memory_is_labelled_unavailable(fake):
    m, log = mon(pids_fn=lambda: [999999999])          # no such process
    m.check()
    m.stop()
    assert m.mem_samples == 0
    m.stats["samples"] = 1
    m.stop()
    assert log.has("memory: unavailable") and not log.has("peak working set 0.00")


def test_a_single_startup_reading_is_labelled_incomplete(fake):
    m, log = mon(pids_fn=lambda: [os.getpid()])
    m.check()
    m.stop()
    assert log.has("memory: incomplete (step too short - only 1 reading") and not log.has("peak working set")
    m.check()
    m.stop()
    assert log.has("peak working set")                 # two or more readings: a real (sampled) peak is reported


# ----------------------------------------------------------------------------- estimates
def _rows(tmp_path, monkeypatch, rows):
    from app.core import estimate as EST
    f = tmp_path / "scene_stats.json"
    f.write_text(json.dumps(rows))
    monkeypatch.setattr(EST, "SCENE_STATS", f)
    return EST


def _row(pix, smp, spf, env="garden", chars=1, frames=200):
    return {"pixels": pix, "samples": smp, "frames": frames, "seconds": spf * frames, "env": env, "chars": chars}


def test_cinema_measurements_no_longer_shrink_draft_estimates(tmp_path, monkeypatch):
    rows = [_row(230400, 8, 1.7 + 0.01 * i) for i in range(20)] + [_row(2073600, 16, 4.4) for _ in range(10)]
    EST = _rows(tmp_path, monkeypatch, rows)
    assert 1.75 < EST.seconds_per_frame(640, 360, 8) < 1.85                 # was ~0.5 with the old shared model
    assert 4.3 < EST.seconds_per_frame(1920, 1080, 16) < 4.5
    # a resolution never measured is scaled from the nearest measured group by the measured exponent
    assert 2.4 < EST.seconds_per_frame(1280, 720, 8) < 3.0


def test_scene_complexity_and_conservative_estimate(tmp_path, monkeypatch):
    rows = ([_row(230400, 8, 1.6, "garden", 1) for _ in range(10)] + [_row(230400, 8, 1.7, "garden", 2) for _ in range(10)]
            + [_row(230400, 8, 2.3, "bedroom", 2) for _ in range(4)] + [_row(230400, 8, 2.4, "garden", 3) for _ in range(3)])
    EST = _rows(tmp_path, monkeypatch, rows)
    sp = lambda env, n: {"id": "s", "width": 640, "height": 360, "samples": 8, "frames": 200,
                         "environment": {"id": env}, "characters": [{}] * n}
    simple = EST.estimate_specs([sp("garden", 1)])
    busy = EST.estimate_specs([sp("bedroom", 3)])
    assert busy["typical_s"] > 1.6 * simple["typical_s"]
    assert simple["conservative_s"] >= 1.25 * simple["typical_s"]


def test_mains_rule_uses_the_conservative_estimate(tmp_path, monkeypatch):
    rows = [_row(230400, 8, 1.7 * (1.0 if i % 3 else 1.6)) for i in range(30)]   # a realistic spread
    _rows(tmp_path, monkeypatch, rows)
    from app.render import blender_runner as BR
    specs = [{"id": f"s{i}", "width": 640, "height": 360, "samples": 8, "frames": 200, "environment": {"id": "garden"},
              "characters": [{}], "frames_dir": str(tmp_path / f"f{i}")} for i in range(4)]
    r = BR.render_requirement(specs)
    from app.core import estimate as EST
    typ = EST.estimate_specs(specs)["typical_s"] / 60
    assert typ < 30 <= r["minutes"] and r["mains"] is True                 # typical says 25 min; conservative > 30
    cin = BR.render_requirement([dict(specs[0], frame_format="PNG", frames=10)])
    assert cin["kind"] == "render_cinema" and cin["mains"] is True and cin["minutes"] < 5


# ----------------------------------------------------------------------------- real Blender (opt-in)
def _scene_spec(out: Path, sid: str, index: int, frames: int, w=640, h=360, png=False) -> dict:
    src = ROOT / "cache" / "a-little-bunny-finds-a-lost-duck-cb5db3" / "blender_job_1796232852.json"
    sp = json.loads(src.read_text(encoding="utf-8"))["scenes"][0]          # story_scene_03 (read-only copy)
    sp = {k: v for k, v in sp.items() if k not in ("pause_file", "checkpoint_frames")}
    sp.update(id=sid, index=index, frames=frames, nominal_frames=frames, width=w, height=h, blend_path=None,
              frames_dir=str(out / "frames" / sid), thumbnail=None)
    if png:
        sp["frame_format"] = "PNG"
    sp["hash"] = hashlib.sha1(json.dumps(sp, sort_keys=True).encode()).hexdigest()[:16]
    return sp


def _frames(d: Path) -> dict:
    return {f.name: f.stat().st_mtime_ns for f in sorted(d.glob("f_*.*"))}


def _pressure_once(fake, frames_dir: Path, after_frames: int, log: Log, hold_s: float, evidence: dict):
    """Simulated memory pressure: once `after_frames` exist, committable memory 'drops' until the pause has
    happened, then stays low `hold_s` longer (the render must stay paused), then recovers."""
    def run():
        while len(list(frames_dir.glob("f_*.*"))) < after_frames:
            time.sleep(0.2)
        fake(commit_free_gb=0.9, free_ram_gb=0.3)
        evidence["pressure_at"] = time.time()
        while not log.has("Paused safely at a checkpoint"):
            time.sleep(0.2)
        evidence["frames_at_pause"] = _frames(frames_dir)
        time.sleep(hold_s)
        evidence["frames_after_hold"] = _frames(frames_dir)
        fake()
        evidence["recovered_at"] = time.time()
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


@pytest.mark.skipif(not REAL, reason="real Blender test - opt-in (GENERATOR_REAL_BLENDER_TEST=1, run under heavy_run)")
def test_real_blender_pauses_at_a_checkpoint_and_resumes_without_rerendering(fake, monkeypatch):
    from app.core import estimate as EST
    from app.render import blender_runner as BR
    out = EVIDENCE / f"pause_resume_{time.strftime('%H%M%S')}"
    out.mkdir(parents=True)
    monkeypatch.setattr(EST, "record_scene", lambda *a, **k: None)     # test clips must not feed real estimates
    sp = _scene_spec(out, "t_scene_pause", 3, 72)
    fdir = Path(sp["frames_dir"])
    log, ev = Log(), {}
    th = _pressure_once(fake, fdir, 8, log, 4.0, ev)
    t0 = time.time()
    eng = BR.render_scenes([sp], out, threading.Event(), log, lambda d, t, c: None, checkpoint_frames=6)
    th.join(5)
    final = _frames(fdir)
    (out / "log.txt").write_text("\n".join(f"{t - t0:7.1f}s {m}" for t, m in log), encoding="utf-8")
    assert eng == sp["engine"] and len(final) == 72 and BR.scene_done(sp)
    paused = ev["frames_at_pause"]
    assert 8 <= len(paused) < 72 and len(paused) % 6 == 0                   # stopped exactly at a checkpoint
    assert ev["frames_after_hold"] == paused                                 # nothing rendered while paused
    assert all(final[n] == m for n, m in paused.items())                    # kept frames NOT rendered again
    order = [log.first(s) for s in ("Runtime PAUSE requested", "stopped cleanly at a checkpoint",
                                    "Paused safely at a checkpoint", "Resuming the render")]
    assert order == sorted(order) and order[-1] >= ev["recovered_at"]
    assert sum("Blender: building t_scene_pause" in m for _, m in log) == 2  # one relaunch, no kill
    assert not log.has("failed") and not log.has("ERROR")
    (out / "result.json").write_text(json.dumps({"frames_final": len(final), "frames_at_pause": len(paused),
                                                 "seconds": round(time.time() - t0, 1)}, indent=1))


@pytest.mark.skipif(not REAL, reason="real Blender test - opt-in (GENERATOR_REAL_BLENDER_TEST=1, run under heavy_run)")
def test_real_cinema_pause_keeps_finished_scene_masters(fake, monkeypatch):
    from app.core import estimate as EST
    from app.render import blender_runner as BR
    from app.video import cinema
    out = EVIDENCE / f"cinema_pause_{time.strftime('%H%M%S')}"
    out.mkdir(parents=True)
    monkeypatch.setattr(EST, "record_scene", lambda *a, **k: None)     # test clips must not feed real estimates
    monkeypatch.setattr(BR, "_checkpoint_frames", lambda spec: 4)       # tiny clips: checkpoints every 4 frames
    specs = [_scene_spec(out, f"t_cin_{i}", i, 36, 320, 180, png=True) for i in (1, 2)]
    mdir = out / "masters"
    log = Log()

    class J:
        scenes, cancel_event = None, threading.Event()
        def log(self, m): log(m)
        def check_cancel(self): pass
        def set_progress(self, *a): pass
    ev = {}
    master1 = {}

    def watch():                       # when scene 1's master exists, remember it, then cause pressure in scene 2
        while not cinema.master_ok(mdir, specs[0]):
            time.sleep(0.2)
        p = cinema.master_path(mdir, specs[0])
        master1.update(mtime=p.stat().st_mtime_ns, sha=hashlib.sha256(p.read_bytes()).hexdigest())
    threading.Thread(target=watch, daemon=True).start()
    th = _pressure_once(fake, Path(specs[1]["frames_dir"]), 4, log, 2.0, ev)
    t0 = time.time()
    rows = cinema.render_scene_masters(J(), specs, mdir, out, out / "jpg", True, lambda n, s: None)
    th.join(5)
    (out / "log.txt").write_text("\n".join(f"{t - t0:7.1f}s {m}" for t, m in log), encoding="utf-8")
    assert [r["status"] for r in rows] == ["done", "done"]
    p1 = cinema.master_path(mdir, specs[0])
    assert p1.stat().st_mtime_ns == master1["mtime"]                         # scene 1 master untouched by the pause
    assert hashlib.sha256(p1.read_bytes()).hexdigest() == master1["sha"]
    assert cinema._frame_count(cinema.master_path(mdir, specs[1])) == 36
    assert log.has("Paused safely at a checkpoint") and log.has("Resuming the render")
    assert ev["frames_after_hold"] == ev["frames_at_pause"]
