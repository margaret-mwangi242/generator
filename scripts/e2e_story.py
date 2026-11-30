r"""Story pipeline check: create a story project via the API, optionally preview one scene, then generate.

Usage: .venv\Scripts\python.exe scripts\e2e_story.py "idea" minutes quality [scene_number_for_preview_only]
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient  # noqa: E402

from app.server import app  # noqa: E402

idea = sys.argv[1]
minutes = float(sys.argv[2]) if len(sys.argv) > 2 else 1
quality = sys.argv[3] if len(sys.argv) > 3 else "draft"
only = int(sys.argv[4]) if len(sys.argv) > 4 else None

with TestClient(app) as c:
    p = c.post("/api/projects", json={"settings": {"topic": idea, "mode": "story", "story_minutes": minutes}}).json()
    st = c.post(f"/api/projects/{p['id']}/story", json={}).json()
    print("project", p["id"], "|", st["story"]["title"], "|", len(st["story"]["scenes"]), "scenes")
    for k, v in st["voice_labels"].items():
        print("  voice", k, "->", v)
    est = c.get(f"/api/projects/{p['id']}/estimate").json()
    print("  estimate draft:", est["draft"]["render_minutes"], "min,", est["draft"]["output_mb"], "MB; standard:",
          est["standard"]["render_minutes"], "min")
    body = {"quality": quality}
    if only:
        body["only_scene"] = only
    job = c.post(f"/api/projects/{p['id']}/generate", json=body).json()
    t0, last = time.time(), ""
    while True:
        j = c.get(f"/api/jobs/{job['id']}").json()
        msg = f"{j['status']:10s} {j['message']}"
        if msg != last:
            print(f"[{time.time() - t0:6.0f}s] {msg}", flush=True)
            last = msg
        if j["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(3)
    if j["status"] != "succeeded":
        print("ERROR:", j["error"])
        print(c.get(f"/api/jobs/{job['id']}/log").text[-3000:])
        sys.exit(1)
    print("RESULT", j["result"])
    print("PROJECT", p["id"])
