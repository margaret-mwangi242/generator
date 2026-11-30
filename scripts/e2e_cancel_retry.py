"""Check cancellation and resume against a running GENERATOR server (http://127.0.0.1:8765)."""
import subprocess
import sys
import time

import httpx

U = "http://127.0.0.1:8765"
c = httpx.Client(base_url=U, timeout=60)


def frames(job):
    for s in job["stages"]:
        if s["key"] == "render" and s["detail"]:
            d = s["detail"].split(" ")[0]
            if "/" in d:
                return int(d.split("/")[0]), int(d.split("/")[1])
    return 0, 0


def blender_running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq blender.exe"], capture_output=True, text=True).stdout
    return "blender.exe" in out


p = c.post("/api/projects", json={"settings": {"topic": "a frog leaping in the jungle", "duration": 30}}).json()
job = c.post(f"/api/projects/{p['id']}/generate", json={"quality": "draft"}).json()
print("project", p["id"], "job", job["id"])
while True:
    j = c.get(f"/api/jobs/{job['id']}").json()
    done, total = frames(j)
    if done >= 60:
        break
    if j["status"] in ("failed", "succeeded"):
        sys.exit("ended before cancel: " + j["status"])
    time.sleep(2)
print(f"cancelling at {done}/{total} frames")
t = time.time()
c.post(f"/api/jobs/{job['id']}/cancel")
while c.get(f"/api/jobs/{job['id']}").json()["status"] == "running":
    time.sleep(0.5)
j = c.get(f"/api/jobs/{job['id']}").json()
time.sleep(1)
print(f"status={j['status']} after {time.time() - t:.1f}s; blender still running: {blender_running()}")
assert j["status"] == "cancelled" and not blender_running()

r = c.post(f"/api/jobs/{job['id']}/retry").json()
print("retry job", r["id"])
first_seen = None
while True:
    j = c.get(f"/api/jobs/{r['id']}").json()
    d, tot = frames(j)
    if first_seen is None and tot:
        first_seen = d
        print(f"retry render starts at {d}/{tot} frames (previous run reached {done})")
    if j["status"] in ("succeeded", "failed", "cancelled"):
        break
    time.sleep(3)
print("retry status", j["status"], j.get("error"))
log = c.get(f"/api/jobs/{r['id']}/log").text
print("\n".join(l for l in log.splitlines() if "cached" in l or "Rendering" in l or "Finished" in l))
assert j["status"] == "succeeded" and first_seen and first_seen >= done - 12
print("CANCEL/RESUME OK", j["result"]["video"])
