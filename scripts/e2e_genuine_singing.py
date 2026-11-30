"""Test MP4 with genuine singing: uses the vocal exported from OpenUtau for cache/openutau_test/rhyme.ustx."""
import hashlib
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient  # noqa: E402

from app.content import lyrics as L, rhyme_engine as R  # noqa: E402
from app.server import app  # noqa: E402

test = ROOT / "cache" / "openutau_test"
ly = R.generate_lyrics({"topic": "a happy bunny hopping in the garden", "duration": 30, "seed": 11})
settings = {"title": "Happy Bunny test", "topic": "a happy bunny hopping in the garden", "duration": 30, "seed": 11,
            "music_key": "C", "music_style": "playful", "vocal_mode": "openutau", "characters": ["bunny"],
            "environment": "garden"}
with TestClient(app) as c:
    p = c.post("/api/projects", json={"settings": settings, "lyrics_text": L.lyrics_to_text(ly)}).json()
    pid = p["id"]
    od = ROOT / "projects" / pid / "audio" / "openutau"
    od.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(test / "rhyme.wav", od / "song.wav")
    (od / "song.key").write_text(hashlib.sha1((test / "rhyme.ustx").read_bytes()).hexdigest()[:12])
    job = c.post(f"/api/projects/{pid}/generate", json={"quality": "draft"}).json()
    t0, last, waited = time.time(), "", None
    while True:
        j = c.get(f"/api/jobs/{job['id']}").json()
        msg = f"{j['status']:10s} {j['message']}"
        if msg != last:
            print(f"[{time.time() - t0:5.0f}s] {msg}", flush=True)
            last = msg
        if "waiting for your export" in (j["message"] or ""):
            waited = waited or time.time()
            if time.time() - waited > 20:
                print("MISMATCH: regenerated song differs from the exported one - cancelling")
                c.post(f"/api/jobs/{job['id']}/cancel")
        if j["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(3)
    print(c.get(f"/api/jobs/{job['id']}/log").text[-1500:])
    print("RESULT", j["status"], j.get("result"), j.get("error"))
    print("PROJECT", pid)
