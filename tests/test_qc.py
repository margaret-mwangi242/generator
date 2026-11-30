"""Video quality control report."""
import json
import subprocess

import pytest

from app.core.config import tool_path
from app.video import qc

pytestmark = pytest.mark.skipif(not tool_path("ffmpeg"), reason="ffmpeg missing")


def _make(path, secs=3, audio=True):
    cmd = [tool_path("ffmpeg"), "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=s=320x180:r=12:d={secs}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=f=440:d={secs}", "-af", "volume=2dB"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"] + (["-c:a", "aac"] if audio else []) + ["-shortest", str(path)]
    subprocess.run(cmd, check=True)


def test_good_video_passes(tmp_path):
    v = tmp_path / "ok.mp4"
    _make(v)
    meta = tmp_path / "m.json"
    meta.write_text(json.dumps({"title": "t", "description": "d", "tags": ["a"], "made_for_kids": True}))
    thumb = tmp_path / "t.jpg"
    subprocess.run([tool_path("ffmpeg"), "-y", "-loglevel", "error", "-i", str(v), "-frames:v", "1", str(thumb)], check=True)
    r = qc.run_qc(v, 3.0, 320, 180, None, thumb, meta, False)
    assert r["passed"], r
    names = {c["name"] for c in r["checks"]}
    assert {"Not corrupted (full decode)", "Duration", "Resolution", "Audio stream", "Audio is audible"} <= names


def test_problems_are_reported_with_fixes(tmp_path):
    v = tmp_path / "silent.mp4"
    _make(v, audio=False)
    r = qc.run_qc(v, 10.0, 640, 360, None, None, None, False)
    assert not r["passed"]
    fails = {c["name"]: c for c in r["checks"] if c["status"] == "fail"}
    assert "Duration" in fails and "Resolution" in fails and "Audio stream" in fails
    assert all(c["fix"] for c in fails.values())
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(v.read_bytes()[:20000])
    r2 = qc.run_qc(bad, 3.0, 320, 180, None, None, None, False)
    assert not r2["passed"]
