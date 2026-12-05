r"""Cinema 1080p story check with a real crash/resume test.

Phase 1:  .venv\Scripts\python.exe scripts\e2e_cinema.py start "idea" <minutes> <kill_after_scene> <kill_after_frames>
          creates a story project, starts a Cinema 1080p render and HARD-KILLS this process and Blender
          (taskkill /T /F) once scene <kill_after_scene> has <kill_after_frames> PNG frames - a simulated crash.
Phase 2:  .venv\Scripts\python.exe scripts\e2e_cinema.py resume <project_id>
          starts the same render again; finished scene masters must be reused, partial frames continued.
Writes a JSON log of timings to output/_tests/cinema_e2e_<project>.json.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import CACHE_DIR, OUTPUT_DIR  # noqa: E402
from app.server import app  # noqa: E402

LOGDIR = OUTPUT_DIR / "_tests"
LOGDIR.mkdir(parents=True, exist_ok=True)


def watch(c, job_id, rec, kill=None):
    t0, last = time.time(), ""
    while True:
        j = c.get(f"/api/jobs/{job_id}").json()
        msg = f"{j['status']:10s} {j['message']}"
        if msg != last:
            print(f"[{time.strftime('%H:%M:%S')} +{time.time() - t0:6.0f}s] {msg}", flush=True)
            last = msg
        rec["scenes"] = j.get("scenes")
        if kill and kill(j):
            rec["killed_at"] = time.strftime("%H:%M:%S")
            rec["killed_scenes"] = j.get("scenes")
            (LOGDIR / f"cinema_e2e_{rec['project']}.json").write_text(json.dumps(rec, indent=1))
            print("SIMULATED CRASH: killing this process and Blender now", flush=True)
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(os.getpid())], capture_output=True)
            os._exit(9)
        if j["status"] in ("succeeded", "failed", "cancelled"):
            return j
        time.sleep(3)


def main():
    mode = sys.argv[1]
    with TestClient(app) as c:
        if mode == "start":
            idea, minutes = sys.argv[2], float(sys.argv[3])
            k_scene, k_frames = int(sys.argv[4]), int(sys.argv[5])
            p = c.post("/api/projects", json={"settings": {"topic": idea, "mode": "story", "story_minutes": minutes,
                                                           "quality": "cinema1080", "combine_final": True,
                                                           "export_parts": True}}).json()
            st = c.post(f"/api/projects/{p['id']}/story", json={}).json()
            est = c.get(f"/api/projects/{p['id']}/estimate").json()["cinema1080"]
            print("project", p["id"], "|", st["story"]["title"], "|", len(st["story"]["scenes"]), "scenes | estimate",
                  est["render_minutes"], "min,", est["frames"], "frames", flush=True)
            rec = {"project": p["id"], "title": st["story"]["title"], "estimate": est, "start": time.strftime("%H:%M:%S")}
            (LOGDIR / f"cinema_e2e_{p['id']}.json").write_text(json.dumps(rec, indent=1))
            job = c.post(f"/api/projects/{p['id']}/generate", json={"quality": "cinema1080"}).json()

            def kill(j):
                sc = j.get("scenes") or []
                if len(sc) < k_scene or sc[k_scene - 1]["status"] != "rendering":
                    return False
                fdir = next((d for d in (CACHE_DIR / p["id"] / "frames").glob("*/" + sc[k_scene - 1]["id"])), None)
                return fdir is not None and len(list(fdir.glob("f_*.png"))) >= k_frames
            watch(c, job["id"], rec, kill)
            print("ERROR: job ended before the crash point")
            sys.exit(1)
        pid = sys.argv[2]
        rec = json.loads((LOGDIR / f"cinema_e2e_{pid}.json").read_text())
        rec["resume_start"] = time.strftime("%H:%M:%S")
        t0 = time.time()
        job = c.post(f"/api/projects/{pid}/generate", json={"quality": "cinema1080"}).json()
        j = watch(c, job["id"], rec)
        rec.update({"resume_end": time.strftime("%H:%M:%S"), "resume_wall_s": round(time.time() - t0, 1),
                    "status": j["status"], "error": j.get("error"), "result": j.get("result")})
        rec["log_tail"] = c.get(f"/api/jobs/{job['id']}/log").text[-6000:]
        (LOGDIR / f"cinema_e2e_{pid}.json").write_text(json.dumps(rec, indent=1))
        print("STATUS", j["status"], j.get("error") or "")
        sys.exit(0 if j["status"] == "succeeded" else 1)


main()
