"""Resume (retry) generation of an existing project via the API and wait for the result."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient  # noqa: E402

from app.server import app  # noqa: E402

pid = sys.argv[1]
quality = sys.argv[2] if len(sys.argv) > 2 else "draft"
with TestClient(app) as c:
    job = c.post(f"/api/projects/{pid}/generate", json={"quality": quality}).json()
    t0, last = time.time(), ""
    while True:
        j = c.get(f"/api/jobs/{job['id']}").json()
        msg = f"{j['status']:10s} {j['message']}"
        if msg != last:
            print(f"[{time.time() - t0:6.0f}s] {msg}", flush=True)
            last = msg
        if j["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(5)
    print(c.get(f"/api/jobs/{job['id']}/log").text[-2500:])
    print("RESULT", j["status"], j.get("result"), j.get("error"))
