"""Stage 1 resource safety: machine-wide heavy-work lock.

Every scenario runs in separate OS processes (like separate GENERATOR instances / launchers) using a PRIVATE test
lock (GENERATOR_HEAVYLOCK_TAG), so these tests can never block, interrupt or be blocked by real renders.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from app.core.config import CONFIG_DIR, tool_path

PROJECTS_DIR = Path(__file__).resolve().parents[1] / "projects"     # the REAL projects (must stay untouched)

ROOT = Path(__file__).resolve().parents[1]
CHILD = ROOT / "tests" / "_lock_child.py"
PY = sys.executable


@pytest.fixture
def env(tmp_path):
    tag = "t" + uuid.uuid4().hex[:10]
    e = dict(os.environ, GENERATOR_HEAVYLOCK_TAG=tag)
    yield e, tmp_path, CONFIG_DIR / f"heavy_lock_test_{tag}.json"
    (CONFIG_DIR / f"heavy_lock_test_{tag}.json").unlink(missing_ok=True)


def spawn(e, *args):
    return subprocess.Popen([PY, str(CHILD), *map(str, args)], env=e, cwd=str(ROOT))


def events(f):
    f = Path(f)
    rows = [json.loads(l) for g in f.parent.glob(f.name + ".*") for l in g.read_text(encoding="utf-8").splitlines() if l]
    return sorted(rows, key=lambda x: x["t"])


def wait_for(pred, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.1)
    return False


def test_two_generator_instances_run_one_at_a_time(env):
    e, tmp, info = env
    out = tmp / "ev.jsonl"
    a = spawn(e, "job", out, "Job A", 3, tmp)
    b = spawn(e, "job", out, "Job B", 3, tmp)
    assert a.wait(60) == 0 and b.wait(60) == 0
    ev = events(out)
    st = {x["title"]: x["t"] for x in ev if x["ev"] == "start"}
    en = {x["title"]: x["t"] for x in ev if x["ev"] == "end"}
    first, second = sorted(st, key=st.get)
    assert st[second] >= en[first], "the second instance started while the first was still running"
    waits = [x["msg"] for x in ev if x["ev"] == "message" and x["title"] == second and "Waiting for the heavy-work slot" in x["msg"]]
    assert waits and first in waits[0], f"waiting job must show who owns the slot: {waits}"
    rec = next(x["info"] for x in ev if x["ev"] == "start" and x["title"] == first)
    assert rec["pid"] and rec["ctime"] and rec["job_id"] and rec["stage"] == "render" and rec["started"]
    # released after normal completion: record removed, slot free
    assert not info.exists()
    assert all(x["status"] == "succeeded" for x in ev if x["ev"] == "done")


@pytest.mark.skipif(not tool_path("blender"), reason="Blender not configured")
def test_two_blender_launches_never_overlap(env):
    e, tmp, info = env
    out = tmp / "ev.jsonl"
    a = spawn(e, "blender", out, 4)
    b = spawn(e, "blender", out, 4)
    assert a.wait(300) == 0 and b.wait(300) == 0
    ev = events(out)
    runs = {}
    for x in ev:
        if x["ev"] in ("BSTART", "BEND"):
            runs.setdefault(x["pid"], {})[x["ev"]] = x["at"]
    assert len(runs) == 2
    (s1, e1), (s2, e2) = sorted((r["BSTART"], r["BEND"]) for r in runs.values())
    assert s2 >= e1, "two Blender processes ran at the same time"
    assert all(x["code"] == 0 for x in ev if x["ev"] == "exit")
    assert not info.exists()


def test_benchmark_waits_while_render_runs(env):
    e, tmp, info = env
    e = _on_mains(e, tmp)                  # heavy_run's resource check must not depend on the charger
    out = tmp / "ev.jsonl"
    render = spawn(e, "hold", out, 5)
    assert wait_for(lambda: any(x["ev"] == "acquired" for x in events(out)))
    t_start = time.time()
    bench = subprocess.run([PY, str(ROOT / "scripts" / "heavy_run.py"), "--kind", "benchmark", "--title", "bench test",
                            "--", PY, "-c", "import time; print('BENCH_RAN', time.time())"],
                           env=e, cwd=str(ROOT), capture_output=True, text=True, timeout=60)
    render.wait(30)
    released = next(x["t"] for x in events(out) if x["ev"] == "released")
    ran = float(next(l.split()[1] for l in bench.stdout.splitlines() if l.startswith("BENCH_RAN")))
    assert "waiting - in use by simulated render" in bench.stdout
    assert ran >= released - 0.05, "benchmark started while the render held the slot"
    assert ran - t_start > 3
    assert bench.returncode == 0 and not info.exists()


def test_stale_lock_after_crash_is_recovered(env):
    e, tmp, info = env
    out = tmp / "ev.jsonl"
    holder = spawn(e, "hold", out, 3600)
    assert wait_for(lambda: any(x["ev"] == "acquired" for x in events(out)))
    assert info.exists()
    real = next(x["pid"] for x in events(out) if x["ev"] == "acquired")      # the interpreter holding the lock
    subprocess.run(["taskkill", "/F", "/PID", str(real)], capture_output=True)              # simulated crash
    holder.wait(10)
    t0 = time.time()
    p = spawn(e, "acquire_once", out, "after_crash")
    assert p.wait(30) == 0
    acq = next(x for x in events(out) if x["ev"] == "acquired" and x.get("label") == "after_crash")
    assert acq["abandoned"] is True and acq["t"] - t0 < 10
    assert next(x for x in events(out) if x["ev"] == "released" and x.get("label") == "after_crash")["info_exists"] is False


def test_orphaned_child_of_crashed_holder_is_waited_for_not_killed(env):
    e, tmp, info = env
    out = tmp / "ev.jsonl"
    holder = spawn(e, "hold_with_child", out, 6)
    assert wait_for(lambda: any(x["ev"] == "holding" for x in events(out)))
    hold_ev = next(x for x in events(out) if x["ev"] == "holding")
    child = hold_ev["child"]
    subprocess.run(["taskkill", "/F", "/PID", str(hold_ev["pid"])], capture_output=True)   # holder crashes, child lives
    holder.wait(10)
    p = spawn(e, "acquire_once", out, "after_orphan")
    time.sleep(2)
    from app.core import heavylock as H
    assert H.process_ctime(child) is not None, "the orphaned child must not be killed"
    assert not any(x["ev"] == "acquired" and x.get("label") == "after_orphan" for x in events(out)), "must wait for the orphan"
    assert p.wait(30) == 0
    acq = next(x for x in events(out) if x["ev"] == "acquired" and x.get("label") == "after_orphan")
    assert H.process_ctime(child) is None and acq["t"] > 0


def test_pid_reuse_is_not_mistaken_for_holder(env):
    e, tmp, info = env
    out = tmp / "ev.jsonl"
    from app.core import heavylock as H
    me = os.getpid()
    real = H.process_ctime(me)
    assert H.is_same_process_alive(me, real)
    assert not H.is_same_process_alive(me, real - 10_000_000)          # same PID, different start time
    # a leftover record naming a LIVE pid (ours) with the wrong creation time, as after PID reuse
    info.write_text(json.dumps({"pid": me, "ctime": real - 1, "kind": "render", "title": "old crashed job",
                                "children": [{"pid": me, "ctime": real - 2, "name": "blender"}], "started": 0}))
    p = spawn(e, "status", out, me, real - 1)
    assert p.wait(30) == 0
    st = next(x for x in events(out) if x["ev"] == "status")
    assert st["status"]["busy"] is False and st["alive"] is False
    p = spawn(e, "acquire_once", out)                                  # must not wait on the reused PID
    assert p.wait(30) == 0


def _tree_hash(d: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(d.rglob("*")):
        if f.is_file():
            h.update(str(f.relative_to(d)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def test_crash_recovery_leaves_project_files_untouched(env):
    e, tmp, info = env
    before = _tree_hash(PROJECTS_DIR)
    real_info = (CONFIG_DIR / "heavy_lock.json")
    real_before = real_info.read_bytes() if real_info.exists() else None
    out = tmp / "ev.jsonl"
    holder = spawn(e, "hold", out, 3600)
    assert wait_for(lambda: any(x["ev"] == "acquired" for x in events(out)))
    real = next(x["pid"] for x in events(out) if x["ev"] == "acquired")
    subprocess.run(["taskkill", "/F", "/PID", str(real)], capture_output=True)
    holder.wait(10)
    p = spawn(e, "acquire_once", out, "recovery")
    assert p.wait(30) == 0
    assert any(x["ev"] == "acquired" and x.get("label") == "recovery" and x["abandoned"] for x in events(out))
    assert _tree_hash(PROJECTS_DIR) == before
    assert (real_info.read_bytes() if real_info.exists() else None) == real_before   # the real lock untouched


# ----------------------------------------------------------------------------- process-tree tracking (heavy_run.py)
# The base interpreter, not the venv redirector: .venv\Scripts\python.exe runs Python inside its own
# kill-on-close job, so if the redirector ends, Windows kills the whole tree - that would hide (and is not) the
# behaviour under test. heavylock/heavy_run use only the standard library, so the base interpreter runs them.
BASE = getattr(sys, "_base_executable", sys.executable)


MAINS_OK = {"free_ram_gb": 6.0, "total_ram_gb": 15.6, "commit_free_gb": 9.0, "pagefile_system_managed": True,
            "pagefile_gb": 13.0, "free_disk_gb": 40.0, "disk_path": "C:\\", "on_mains": True, "ac_state": "mains",
            "battery_pct": 100, "temperature_c": 60.0, "at": "12:00:00"}


def _on_mains(e, tmp):
    """Deterministic sensor readings (on mains, plenty of memory) for heavy_run's resource check, so these tests do
    not depend on the charger being plugged in. Honoured only with the private test lock tag (test mode)."""
    f = tmp / "sensors_mains.json"
    f.write_text(json.dumps(MAINS_OK))
    return dict(e, GENERATOR_PREFLIGHT_FAKE=str(f))


def _heavy_run(e, out, *driver_args):
    return subprocess.Popen([BASE, str(ROOT / "scripts" / "heavy_run.py"), "--kind", "benchmark", "--title", "tree test",
                             "--", BASE, str(CHILD), "tree_driver", str(out), *map(str, driver_args)],
                            env=e, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def test_grandchild_survives_crash_of_wrapper_and_driver_and_blocks_lock(env):
    e, tmp, info = env
    e = _on_mains(e, tmp)
    out = tmp / "ev.jsonl"
    hr = _heavy_run(e, out, 8, "stay")
    assert wait_for(lambda: any(x["ev"] == "gc_started" for x in events(out)), 60)
    rec = json.loads(info.read_text())
    gc = next(x["pid"] for x in events(out) if x["ev"] == "gc_started")
    driver = next(x["pid"] for x in events(out) if x["ev"] == "driver_started")
    assert rec.get("tree_jobs"), "the process-tree job must be recorded"
    # the old design recorded only the direct child: the grandchild was invisible (the gap being fixed)
    assert [c for c in rec["children"] if c["pid"] == driver or c["name"].startswith("python")]
    assert wait_for(lambda: gc in [c["pid"] for c in json.loads(info.read_text())["children"]], 10)
    # crash: kill the wrapper's interpreter and the driver only (no /T) - the grandchild keeps running
    for pid in (rec["pid"], driver):
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    hr.wait(20)
    from app.core import heavylock as H
    assert H.process_ctime(gc) is not None, "the grandchild must survive (nothing kills it)"
    rec2 = json.loads(info.read_text())
    assert gc in [c["pid"] for c in rec2["children"]], "the monitor recorded the grandchild in the lock record"
    p = spawn(e, "acquire_once", out, "next_heavy_job")
    time.sleep(2)
    assert not any(x["ev"] == "acquired" and x.get("label") == "next_heavy_job" for x in events(out)),         "another heavy job acquired the slot while the grandchild was still running"
    assert p.wait(60) == 0
    gc_end = next(x["t"] for x in events(out) if x["ev"] == "gc_end")            # finished on its own: not killed
    acq = next(x for x in events(out) if x["ev"] == "acquired" and x.get("label") == "next_heavy_job")
    assert acq["t"] >= gc_end and acq["abandoned"] is True
    assert H.tree_job_processes(rec["tree_jobs"][0]) is None, "job is gone once all its processes ended"
    assert not info.exists()


def test_wrapper_waits_for_leftover_grandchild_before_releasing(env):
    e, tmp, info = env
    e = _on_mains(e, tmp)
    out = tmp / "ev.jsonl"
    hr = _heavy_run(e, out, 6, "exit")                 # the driver exits at once, leaving its 'Blender' running
    assert wait_for(lambda: any(x["ev"] == "gc_started" for x in events(out)), 60)
    p = spawn(e, "acquire_once", out, "next_heavy_job")
    log, _ = hr.communicate(timeout=60)
    assert hr.returncode == 0
    assert "waiting for 1 process(es) it started" in log, log
    assert p.wait(60) == 0
    gc_end = next(x["t"] for x in events(out) if x["ev"] == "gc_end")
    acq = next(x for x in events(out) if x["ev"] == "acquired" and x.get("label") == "next_heavy_job")
    assert acq["t"] >= gc_end and acq["abandoned"] is False        # a normal, clean hand-over
    assert not info.exists()
