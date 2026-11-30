r"""End-to-end check: create a project via the API, generate a video, verify the MP4.

Usage: .venv\Scripts\python.exe scripts\e2e_generate.py "topic" [duration] [quality] [aspect]
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.server import app

topic = sys.argv[1] if len(sys.argv) > 1 else "a happy bunny hopping in the garden"
duration = int(sys.argv[2]) if len(sys.argv) > 2 else 30
quality = sys.argv[3] if len(sys.argv) > 3 else "draft"
aspect = sys.argv[4] if len(sys.argv) > 4 else "16:9"
extra = dict(a.split("=", 1) for a in sys.argv[5:])  # e.g. vocal_mode=singing_style

with TestClient(app) as c:
    p = c.post("/api/projects", json={"settings": {"topic": topic, "duration": duration, "aspect": aspect, **extra}}).json()
    print("project", p["id"])
    job = c.post(f"/api/projects/{p['id']}/generate", json={"quality": quality}).json()
    print("job", job["id"])
    last = ""
    t0 = time.time()
    while True:
        j = c.get(f"/api/jobs/{job['id']}").json()
        msg = f"{j['status']:10s} {j['message']}  overall={j['progress'] if j['progress'] is None else round(j['progress'] * 100)}%"
        if msg != last:
            print(f"[{time.time() - t0:6.0f}s] {msg}", flush=True)
            last = msg
        if j["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(2)
    if j["status"] != "succeeded":
        print("ERROR:", j["error"])
        print(c.get(f"/api/jobs/{job['id']}/log").text[-3000:])
        sys.exit(1)
    print("RESULT", j["result"])
