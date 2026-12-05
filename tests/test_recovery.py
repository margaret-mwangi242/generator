"""Stage 4: crash-safe recovery and safe stopping.

Everything runs on isolated, synthetic copies under output/_tests/stage4_recovery_<date>/ (never project files) with a
private heavy-work lock and injected sensor readings. Crashes are real: an isolated, test-owned child process ends
abruptly (os._exit) at each named write/rename/hash/encode point, or its own process tree is hard-stopped during an
FFmpeg encode. Recovery is then run twice and must give the same verified result without deleting or overwriting
anything that is not GENERATOR's own temporary file.
"""
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHILD = ROOT / "tests" / "_recovery_child.py"
EVIDENCE = ROOT / "output" / "_tests" / f"stage4_recovery_{time.strftime('%Y-%m-%d')}" / time.strftime("run_%H%M%S")
FPS, W, H = 24, 160, 96
OK = {"free_ram_gb": 6.0, "total_ram_gb": 15.6, "commit_free_gb": 9.0, "pagefile_system_managed": True,
      "pagefile_gb": 13.0, "free_disk_gb": 40.0, "disk_path": "C:\\", "on_mains": True, "ac_state": "mains",
      "battery_pct": 90, "temperature_c": 65.0, "at": "12:00:00"}

from app.core.config import tool_path  # noqa: E402
from conftest import PRODUCTION_JOBS, production_snapshot, snapshot_diff  # noqa: E402  (REAL production paths)

pytestmark = pytest.mark.skipif(not tool_path("ffmpeg") or os.name != "nt", reason="needs ffmpeg on Windows")


# ----------------------------------------------------------------------------- isolation + snapshots
@pytest.fixture(scope="module", autouse=True)
def real_files_untouched():
    """Production projects/outputs/settings/job history/logs must be byte-for-byte unchanged by this module."""
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    before = production_snapshot()
    yield
    diff = snapshot_diff(before, production_snapshot())
    (EVIDENCE / "real_snapshot_diff.json").write_text(json.dumps(dict(diff, files=len(before)), indent=1))
    assert not any(diff.values()), f"production files changed: {diff}"


@pytest.fixture
def iso(request, monkeypatch, tmp_path):
    """Private lock tag + fake (good) sensors for this process and every child; a fresh evidence folder."""
    sensors = tmp_path / "sensors.json"
    sensors.write_text(json.dumps(OK))
    tag = "s4" + uuid.uuid4().hex[:10]
    monkeypatch.setenv("GENERATOR_HEAVYLOCK_TAG", tag)
    monkeypatch.setenv("GENERATOR_PREFLIGHT_FAKE", str(sensors))
    monkeypatch.setenv("GENERATOR_PREFLIGHT_POLL", "0.2")
    monkeypatch.setenv("GENERATOR_RUNTIME_SCALE", "0.1")
    monkeypatch.delenv("GENERATOR_CRASH_AT", raising=False)
    import importlib
    from app.core import heavylock, safe_stop
    importlib.reload(heavylock)
    safe_stop._reset_for_tests()
    d = EVIDENCE / "".join(c if c.isalnum() or c in "_-" else "_" for c in request.node.name)
    d.mkdir(parents=True, exist_ok=True)

    def set_sensors(**kw):
        t = sensors.with_suffix(".tmp")
        t.write_text(json.dumps(dict(OK, **kw)))
        os.replace(t, sensors)
    yield {"dir": d, "sensors": set_sensors, "tag": tag}
    safe_stop._reset_for_tests()
    from app.core.config import CONFIG_DIR
    (CONFIG_DIR / f"heavy_lock_test_{tag}.json").unlink(missing_ok=True)
    monkeypatch.delenv("GENERATOR_HEAVYLOCK_TAG")
    importlib.reload(heavylock)


def _child(mode, arg, crash=None, timeout=600, **popen):
    env = dict(os.environ)
    env.pop("GENERATOR_CRASH_AT", None)
    if crash:
        env["GENERATOR_CRASH_AT"] = crash
    return subprocess.run([sys.executable, str(CHILD), mode, str(arg)], env=env, capture_output=True, text=True,
                          timeout=timeout, cwd=str(ROOT), **popen)


def _ff(*args):
    subprocess.run([tool_path("ffmpeg"), "-y", "-v", "error", *args], check=True)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def tree(d):
    """name -> sha256 of every file under d (relative paths)."""
    return {str(p.relative_to(d)): sha(p) for p in sorted(Path(d).rglob("*"))
            if p.is_file() and p.name not in ("log.txt", "render_status.json")}     # live status display, not data


# ----------------------------------------------------------------------------- synthetic inputs
_TEMPLATES = {}


def _master_template(n_frames=(36, 30)):
    """PNG frames for 2 scenes (made once per session, copied for each test)."""
    key = ("masters", n_frames)
    if key in _TEMPLATES:
        return _TEMPLATES[key]
    t = EVIDENCE / "_template_masters_{}".format("_".join(map(str, n_frames)))
    specs = []
    for i, (n, src) in enumerate(zip(n_frames, ("testsrc2", "smptebars")), 1):
        fd = t / "cache" / f"frames_s{i}"
        fd.mkdir(parents=True, exist_ok=True)
        _ff("-f", "lavfi", "-i", f"{src}=size={W}x{H}:rate={FPS}", "-frames:v", str(n), "-start_number", "1",
            str(fd / "f_%04d.png"))
        specs.append({"index": i, "id": f"s{i}", "frames": n, "nominal_frames": n - (6 if i < len(n_frames) else 0),
                      "hash": f"spec{i}hash", "fps": FPS, "width": W, "height": H, "transition_to_next": "dissolve",
                      "frames_dir": str(fd)})
    (t / "specs.json").write_text(json.dumps(specs))
    _TEMPLATES[key] = t
    return t


def _masters_workdir(d, n_frames=(36, 30)):
    t = _master_template(n_frames)
    w = d / "work"
    shutil.copytree(t, w)
    specs = json.loads((w / "specs.json").read_text())
    for sp in specs:                                     # frames_dir inside the copy
        sp["frames_dir"] = str(w / "cache" / f"frames_{sp['id']}")
    (w / "specs.json").write_text(json.dumps(specs))
    (w / "render").mkdir()
    return w, specs


def _delivery_template():
    """3 lossless 35 s scene masters (accepted, with checksum records) + a soundtrack: gives 3 CapCut parts."""
    if "delivery" in _TEMPLATES:
        return _TEMPLATES["delivery"]
    from app.video import cinema as CIN
    t = EVIDENCE / "_template_delivery"
    mdir = t / "render"
    mdir.mkdir(parents=True, exist_ok=True)
    specs = []
    for i, src in enumerate(("testsrc2", "smptebars", "rgbtestsrc"), 1):
        nom = 35 * FPS
        n = nom + (12 if i < 3 else 0)
        sp = {"index": i, "id": f"s{i}", "frames": n, "nominal_frames": nom, "hash": f"d{i}", "fps": FPS,
              "width": W, "height": H, "transition_to_next": "dissolve"}
        out = CIN.master_path(mdir, sp)
        _ff("-f", "lavfi", "-i", f"{src}=size={W}x{H}:rate={FPS}", "-frames:v", str(n), "-c:v", "libx264", "-qp", "0",
            "-pix_fmt", "yuv420p", str(out))
        CIN._accept_master(out, sp)
        specs.append(sp)
    total = sum(sp["nominal_frames"] for sp in specs)
    _ff("-f", "lavfi", "-i", "sine=frequency=330:sample_rate=44100", "-t", f"{total / FPS:.3f}", "-ac", "2",
        str(t / "mix.wav"))
    (t / "story.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
    (t / "setup.json").write_text(json.dumps({"specs": specs, "crf": 20, "preset": "veryfast", "parts_crf": 20,
                                              "fps": FPS, "width": W, "height": H}))
    _TEMPLATES["delivery"] = t
    return t


def _delivery_workdir(d, preset=None):
    w = d / "work"
    shutil.copytree(_delivery_template(), w)
    if preset:
        st = json.loads((w / "setup.json").read_text())
        st["preset"] = preset
        (w / "setup.json").write_text(json.dumps(st))
    (w / "out").mkdir()
    return w


# ----------------------------------------------------------------------------- 1. scene masters: crash at every point
MASTER_POINTS = ["atomic:before_replace", "master:after_pending", "master:after_encode", "master:after_verify",
                 "promote:before_rename", "promote:after_rename", "master:after_promote", "master:after_check",
                 "master:after_hash", "master:after_accept"]


@pytest.mark.parametrize("point", MASTER_POINTS)
def test_scene_master_crash_then_recover_twice(iso, point):
    from app.video import cinema as CIN
    from app.video import verify as V
    w, specs = _masters_workdir(iso["dir"])
    mdir = w / "render"
    # files that are not GENERATOR's (or not verifiably so) must survive untouched
    (mdir / "my_notes.txt").write_text("user file")
    # a file with EXACTLY the temporary name GENERATOR would use, but no owner record: not verifiably ours
    key = hashlib.sha1(json.dumps({"kind": "scene_master", "target": "scene_01_s1.mp4", "spec": specs[0]["hash"]},
                                  sort_keys=True).encode()).hexdigest()[:10]
    decoy = f"scene_01_s1.partial-{key}.mp4"
    (mdir / decoy).write_bytes(b"unknown partial file, no owner record")
    (mdir / "render_status.json").write_text('{"old": "status"}')
    keep = {n: sha(mdir / n) for n in ("my_notes.txt", decoy)}

    r = _child("masters", w, crash=point)
    assert r.returncode == 77, f"child did not crash at {point}: rc={r.returncode} {r.stderr[-800:]}"
    if point == "atomic:before_replace":         # the half-way atomic write left the old file intact
        assert json.loads((mdir / "render_status.json").read_text()) == {"old": "status"}

    from tests._recovery_child import run_masters
    rows1 = run_masters(w)
    t1 = tree(w / "render")
    rows2 = run_masters(w)
    t2 = tree(w / "render")
    assert [r["status"] for r in rows2] == ["done (kept)", "done (kept)"], rows2
    assert t1 == t2, "a second recovery must change nothing"
    expected_first = {"promote:after_rename": "done (recovered)", "master:after_promote": "done (recovered)",
                      "master:after_check": "done (recovered)", "master:after_hash": "done (kept)",
                      "master:after_accept": "done (kept)"}.get(point, "done")
    assert rows1[0]["status"] == expected_first, rows1
    for sp in specs:
        out = CIN.master_path(mdir, sp)
        chk = json.loads(out.with_name(out.stem + ".check.json").read_text())
        assert CIN.master_ok(mdir, sp) and chk["sha256"] == sha(out) and chk["spec_hash"] == sp["hash"]
        assert V.verify_video(out, frames=sp["frames"], fps=FPS, width=W, height=H) == []
        assert not out.with_name(out.stem + ".pending.json").exists()
    for n, h in keep.items():
        assert sha(mdir / n) == h, f"{n} was changed"
    assert not list(mdir.glob("*__damaged*")) and not list(mdir.glob("*__unverified*"))
    log = (w / "log.txt").read_text(encoding="utf-8")
    if point != "atomic:before_replace":
        assert f"Leaving {decoy} untouched" in log
    if point in ("master:after_encode", "master:after_verify", "promote:before_rename"):
        assert "Reusing GENERATOR's own unfinished temporary file" in log
    (iso["dir"] / "result.json").write_text(json.dumps({"point": point, "first": rows1, "second": rows2}, indent=1))


def test_scene_master_hard_stop_during_encode(iso):
    """The FFmpeg encode itself is interrupted: the test hard-stops its OWN child process tree mid-encode."""
    from app.video import cinema as CIN
    from app.video import verify as V
    w, specs = _masters_workdir(iso["dir"], n_frames=(1500, 30))
    mdir = w / "render"
    p = subprocess.Popen([sys.executable, str(CHILD), "masters", str(w)], cwd=str(ROOT), stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    t0, tmp = time.time(), None
    while time.time() - t0 < 120 and p.poll() is None:
        cands = [c for c in mdir.glob("scene_01_s1.partial-*.mp4") if c.stat().st_size > 0]
        if cands:
            tmp = cands[0]
            break
        time.sleep(0.02)
    assert tmp is not None and p.poll() is None, "encode finished before it could be interrupted"
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)   # test-owned tree only
    p.wait(30)
    time.sleep(0.5)
    assert V.verify_video(tmp, frames=1500), "the interrupted temp must not verify as complete"
    assert not CIN.master_path(mdir, specs[0]).exists(), "an interrupted encode must never reach the final name"
    from tests._recovery_child import run_masters
    rows = run_masters(w)
    assert rows[0]["status"] == "done"
    assert run_masters(w)[0]["status"] == "done (kept)"
    out = CIN.master_path(mdir, specs[0])
    assert V.verify_video(out, frames=1500, fps=FPS, width=W, height=H) == []
    assert not tmp.exists(), "the reused temp was promoted (not left behind)"


def test_stale_master_from_older_story_is_kept(iso):
    from app.video import cinema as CIN
    w, specs = _masters_workdir(iso["dir"])
    mdir = w / "render"
    old = CIN.master_path(mdir, specs[0])
    old.write_bytes(b"an older version of this scene")
    old.with_suffix(".hash").write_text("oldspec")
    h_old = sha(old)
    from tests._recovery_child import run_masters
    run_masters(w)
    kept = mdir / f"{old.stem}__old_oldspec.mp4"
    assert kept.exists() and sha(kept) == h_old
    assert CIN.master_ok(mdir, specs[0])


# ----------------------------------------------------------------------------- 2. damaged files
@pytest.mark.parametrize("damage", ["truncate", "zero_fill"])
def test_damaged_master_detected_set_aside_and_rerendered(iso, damage):
    from app.video import cinema as CIN
    w, specs = _masters_workdir(iso["dir"])
    mdir = w / "render"
    from tests._recovery_child import run_masters
    run_masters(w)
    out = CIN.master_path(mdir, specs[0])
    size = out.stat().st_size
    if damage == "truncate":
        with open(out, "r+b") as fh:
            fh.truncate(size // 2)
    else:
        out.write_bytes(b"\0" * size)              # same size, contents lost (e.g. power cut before flush)
    damaged_sha = sha(out)
    rows = run_masters(w)
    assert rows[0]["status"] == "done" and rows[1]["status"] == "done (kept)"
    aside = list(mdir.glob(f"{out.stem}__damaged_*.mp4"))
    assert len(aside) == 1 and sha(aside[0]) == damaged_sha, "the damaged file is kept (renamed), never deleted"
    assert CIN.master_ok(mdir, specs[0])
    assert run_masters(w)[0]["status"] == "done (kept)"


def test_damaged_frames_detected(iso):
    from app.render import blender_runner as BR
    from app.video import verify as V
    w, _ = _masters_workdir(iso["dir"])
    fd = w / "cache" / "frames_s1"
    frames = sorted(fd.glob("f_*.png"))
    last, prev = frames[-1], frames[-2]
    with open(last, "r+b") as fh:
        fh.truncate(last.stat().st_size // 3)
    prev.write_bytes(b"\0" * prev.stat().st_size)
    assert not V.frame_ok(last) and not V.frame_ok(prev) and V.frame_ok(frames[-3])
    log = []
    assert BR.deep_check_last_frames(fd, log.append, last=3) == 2
    assert frames[-3].exists() and not last.exists() and not prev.exists()
    assert BR.deep_check_last_frames(fd, log.append, last=3) == 0          # repeatable


# ----------------------------------------------------------------------------- 3. final MP4 + CapCut parts
FINAL_POINTS = ["final:after_encode", "atomic:before_replace", "final:after_pending", "promote:before_rename",
                "promote:after_rename", "final:after_promote"]


@pytest.mark.parametrize("point", FINAL_POINTS)
def test_final_crash_then_recover_twice(iso, point):
    from app.video import verify as V
    w = _delivery_workdir(iso["dir"])
    total = 105 * FPS
    r = _child("final", w, crash=point)
    assert r.returncode == 77, f"rc={r.returncode} {r.stderr[-800:]}"
    from tests._recovery_child import run_final
    a = run_final(w)
    t1 = tree(w / "out")
    b = run_final(w)
    assert b["reused"] and b["path"] == a["path"] and tree(w / "out") == t1
    finals = [p for p in (w / "out").glob("story_final*.mp4") if ".partial-" not in p.name]
    assert [p.name for p in finals] == ["story_final.mp4"], f"no duplicate final expected: {finals}"
    assert V.verify_video(Path(a["path"]), frames=total, fps=FPS, width=W, height=H, audio_s=total / FPS) == []
    j = json.loads((w / "render" / "delivery.json").read_text())
    rec = next(iter(j.values()))["final"]
    assert rec["sha256"] == sha(a["path"])
    if point in ("promote:after_rename", "final:after_promote"):
        assert a["reused"], "a verified final renamed just before the crash is adopted, not encoded again"


def test_final_hard_stop_during_encode(iso):
    from app.video import verify as V
    w = _delivery_workdir(iso["dir"], preset="veryslow")
    p = subprocess.Popen([sys.executable, str(CHILD), "final", str(w)], cwd=str(ROOT), stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    t0, tmp = time.time(), None
    while time.time() - t0 < 120 and p.poll() is None:
        c = [x for x in (w / "out").glob("story_final.partial-*.mp4") if x.stat().st_size > 0]
        if c:
            tmp = c[0]
            break
        time.sleep(0.02)
    assert tmp is not None and p.poll() is None, "encode finished before it could be interrupted"
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)   # test-owned tree only
    p.wait(30)
    time.sleep(0.5)
    assert V.verify_video(tmp), "a hard-stopped encode must not verify"
    assert not (w / "out" / "story_final.mp4").exists()
    from tests._recovery_child import run_final
    a = run_final(w)
    assert not a["reused"] and Path(a["path"]).name == "story_final.mp4"
    assert run_final(w)["reused"]


def test_existing_video_is_never_overwritten(iso):
    w = _delivery_workdir(iso["dir"])
    mine = w / "out" / "story_final.mp4"
    mine.write_bytes(b"the user's finished video from an earlier run")
    h = sha(mine)
    from tests._recovery_child import run_final
    a = run_final(w)
    assert Path(a["path"]).name == "story_final_v2.mp4" and sha(mine) == h


def test_damaged_final_is_kept_and_made_again(iso):
    w = _delivery_workdir(iso["dir"])
    from tests._recovery_child import run_final
    a = run_final(w)
    p = Path(a["path"])
    with open(p, "r+b") as fh:
        fh.truncate(p.stat().st_size - 5000)
    dmg = sha(p)
    b = run_final(w)
    assert not b["reused"] and Path(b["path"]).name == "story_final_v2.mp4"
    assert sha(p) == dmg, "the damaged file is kept for inspection, not overwritten"


CAPCUT_POINTS = ["part:after_encode", "promote:before_rename", "promote:after_rename", "part:after_promote",
                 "part:after_journal_1", "part:after_journal_2"]


@pytest.mark.parametrize("point", CAPCUT_POINTS)
def test_capcut_crash_then_recover_twice(iso, point):
    from app.video import verify as V
    w = _delivery_workdir(iso["dir"])
    r = _child("capcut", w, crash=point)
    assert r.returncode == 77, f"rc={r.returncode} {r.stderr[-800:]}"
    from tests._recovery_child import run_capcut
    a = run_capcut(w)
    t1 = tree(w / "out")
    b = run_capcut(w)
    assert tree(w / "out") == t1 and a["folder"] == b["folder"]
    folder = Path(a["folder"])
    assert folder.name == "story_capcut", "resume continues in the same folder"
    assert len(a["parts"]) == 3 and sum(p["frames"] for p in a["parts"]) == 105 * FPS
    for p in a["parts"]:
        assert V.verify_video(folder / p["file"], frames=p["frames"], fps=FPS, audio_s=p["frames"] / FPS) == []
    assert not list(folder.glob("*__unverified*")) and not list(folder.glob("*.partial-*.mp4"))
    log = (w / "log.txt").read_text(encoding="utf-8")
    if point == "part:after_journal_2":
        assert log.count("already verified - kept") >= 2
    if point == "part:after_promote":
        assert "from the interrupted run - kept" in log


def test_damaged_capcut_part_set_aside(iso):
    w = _delivery_workdir(iso["dir"])
    from tests._recovery_child import run_capcut
    a = run_capcut(w)
    p2 = Path(a["folder"]) / "Part_02.mp4"
    p2.write_bytes(b"\0" * p2.stat().st_size)
    dmg = sha(p2)
    run_capcut(w)
    aside = list(Path(a["folder"]).glob("Part_02__unverified_*.mp4"))
    assert len(aside) == 1 and sha(aside[0]) == dmg
    assert sha(p2) != dmg


def test_scene_clip_crash_points(iso):
    from app.video import verify as V
    w, specs = _masters_workdir(iso["dir"])
    st = {"fps": FPS, "frames": 36, "hash": "cliphash"}
    (w / "setup.json").write_text(json.dumps(st))
    shutil.copytree(w / "cache" / "frames_s1", w / "frames")
    for f in (w / "frames").glob("f_*.png"):          # encode_frames reads JPEG frames
        _ff("-i", str(f), str(f.with_suffix(".jpg")))
    (w / "clips").mkdir()
    for point in ("clip:after_encode", "clip:after_replace", "atomic:before_replace"):
        r = _child("clip", w, crash=point)
        assert r.returncode == 77, r.stderr[-500:]
        h = w / "clips" / "s1.hash"
        assert not (h.exists() and h.read_text() == "cliphash"), f"{point}: an unfinished clip must not look finished"
    r = _child("clip", w)
    assert r.returncode == 0, r.stderr[-500:]
    assert (w / "clips" / "s1.hash").read_text() == "cliphash"
    assert V.verify_video(w / "clips" / "s1.mp4", frames=36) == []


# ----------------------------------------------------------------------------- 4. temp ownership + no-overwrite helpers
def test_temp_ownership(iso):
    from app.core import safe_io as SIO
    d = iso["dir"]
    final = d / "video.mp4"
    owner = {"kind": "final", "inputs": "abc"}
    t1 = SIO.claim_temp(final, owner)
    t1.write_bytes(b"half")
    assert SIO.claim_temp(final, owner) == t1, "own temp with matching owner record is reused"
    t2 = SIO.claim_temp(final, {"kind": "final", "inputs": "OTHER"})
    assert t2 != t1 and t1.read_bytes() == b"half", "different inputs: other name, original untouched"
    # a file with GENERATOR-like name but no owner record is never reused
    lone = d / "clip.partial-1234567890.mp4"
    lone.write_bytes(b"not ours")
    import hashlib as _h
    key = _h.sha1(json.dumps({"x": 1}, sort_keys=True).encode()).hexdigest()[:10]
    fake_temp = d / f"clip.partial-{key}.mp4"
    fake_temp.write_bytes(b"someone else's")
    t3 = SIO.claim_temp(d / "clip.mp4", {"x": 1})
    assert t3 != fake_temp and fake_temp.read_bytes() == b"someone else's"
    # deliverable helpers: identical kept, different -> versioned, never overwritten
    p = d / "a.srt"
    assert SIO.write_deliverable_text(p, "one") == p
    assert SIO.write_deliverable_text(p, "one") == p
    q = SIO.write_deliverable_text(p, "two")
    assert q.name == "a_v2.srt" and p.read_text() == "one"
    with pytest.raises(FileExistsError):
        tmp = d / "x.tmp"
        tmp.write_text("x")
        SIO.promote(tmp, p, exact=True)
    assert p.read_text() == "one"


def test_atomic_metadata_write_survives_crash(iso):
    f = iso["dir"] / "status.json"
    f.write_text('{"ok": true}')
    r = _child("atomic", f, crash="atomic:before_replace")
    assert r.returncode == 77 and f.read_text() == '{"ok": true}'
    assert _child("atomic", f).returncode == 0 and f.read_text().startswith("NEW CONTENT")


# ----------------------------------------------------------------------------- 5. safe stopping
def _long_encode_cmd(out, seconds=120):
    return [tool_path("ffmpeg"), "-y", "-hide_banner", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=24",
            "-t", str(seconds), "-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p", str(out)]


def test_ffmpeg_clean_quit_on_stop_safely(iso):
    from app.core import process, safe_stop
    from app.video import verify as V
    out = iso["dir"] / "quit.mp4"
    ev, res = threading.Event(), {}

    def run():
        safe_stop.bind(ev)
        try:
            process.run(_long_encode_cmd(out))
            res["r"] = "finished"
        except safe_stop.SafeStopped as e:
            res["r"] = f"stopped: {e}"
        finally:
            safe_stop.bind(None)
    th = threading.Thread(target=run)
    th.start()
    time.sleep(4)
    t_req = time.time()
    ev.set()
    th.join(60)
    assert not th.is_alive()
    assert res["r"].startswith("stopped"), res
    assert time.time() - t_req < 20
    # FFmpeg closed its file itself: it is a valid, fully decodable (short) MP4 - proof of a clean quit, not a kill
    assert V.verify_video(out) == [], "clean quit must leave a readable file"


def test_ffmpeg_clean_quit_on_critical_memory(iso):
    from app.core import process, safe_stop
    out = iso["dir"] / "critical.mp4"
    res = {}

    def run():
        try:
            process.run(_long_encode_cmd(out))
            res["r"] = "finished"
        except safe_stop.SafeStopped as e:
            res["r"] = f"stopped: {e}"
    th = threading.Thread(target=run)
    th.start()
    time.sleep(3)
    iso["sensors"](commit_free_gb=0.3)               # critically low committable memory
    th.join(90)
    assert res.get("r", "").startswith("stopped"), res


def test_stop_safely_and_resume_job(iso, monkeypatch):
    """Job manager: Stop safely -> status 'stopped' (lock released, sleep request released) -> Resume reuses work."""
    from app.core import heavylock, jobs as J, power, safe_stop
    from app.video import cinema as CIN
    w, specs = _masters_workdir(iso["dir"])
    index = iso["dir"] / "jobs.json"
    # the manager is bound to its own history file and log folder for its whole life (never a global path)
    mgr = J.JobManager(index=index, log_dir=iso["dir"])
    assert mgr.index == index and mgr.index != PRODUCTION_JOBS
    calls = {"n": 0}

    def fake_render(specs_, *a, **k):          # imitates Blender: stops at a checkpoint when asked
        calls["n"] += 1
        if specs_[0]["id"] == "s2" and calls.get("block", True):
            while not safe_stop.requested():
                time.sleep(0.05)
            raise safe_stop.SafeStopped("Blender stopped at a checkpoint (test)")
    monkeypatch.setattr(CIN.BR, "render_scenes", fake_render)
    awake = {}

    def fn(job):
        awake["during"] = power.active()
        return {"rows": CIN.render_scene_masters(job, specs, w / "render", w / "cache", w / "scenes", False,
                                                 lambda n, s: None)}
    job = J.Job("generate", "stage4 test", {"quality": "x"}, None, [("render", "Rendering", 1)])
    mgr.submit(job, fn, heavy=True)
    t0 = time.time()
    while not (CIN.master_ok(w / "render", specs[0]) and calls["n"] >= 2) and time.time() - t0 < 60:
        time.sleep(0.05)
    assert mgr.stop_safely(job.id)
    while job.status == "running" and time.time() - t0 < 60:
        time.sleep(0.05)
    assert job.status == "stopped" and job.message == J.STOPPED_MESSAGE
    assert awake["during"] is True
    time.sleep(0.5)
    assert heavylock.read_info() is None, "the heavy-work slot is released after a safe stop"
    s1 = CIN.master_path(w / "render", specs[0])
    h1 = sha(s1)
    # Resume (pressed by the user): a new job reuses the finished scene
    calls["block"] = False
    job2 = J.Job("generate", "stage4 test resume", {"quality": "x"}, None, [("render", "Rendering", 1)])
    mgr.submit(job2, fn, heavy=True)
    while job2.status in ("queued", "running") and time.time() - t0 < 120:
        time.sleep(0.05)
    assert job2.status == "succeeded", job2.error
    assert [r["status"] for r in job2.result["rows"]] == ["done (kept)", "done"]
    assert sha(s1) == h1
    # a queued job that is stopped never starts
    gate = threading.Event()
    blocker = J.Job("generate", "blocker", {}, None, [("render", "R", 1)])
    queued = J.Job("generate", "queued", {}, None, [("render", "R", 1)])
    mgr.submit(blocker, lambda j: gate.wait(30) and {}, heavy=True)
    mgr.submit(queued, lambda j: {"ran": True}, heavy=True)
    time.sleep(0.5)
    assert mgr.stop_safely(queued.id)
    gate.set()
    while queued.status in ("queued", "running") and time.time() - t0 < 120:
        time.sleep(0.05)
    assert queued.status == "stopped" and not queued.result
    # do not finish while the worker may still write: wait until every job's final record is in ITS history file
    want = {job.id: "stopped", job2.id: "succeeded", blocker.id: "succeeded", queued.id: "stopped"}
    t1 = time.time()
    while time.time() - t1 < 30:
        disk = {h["id"]: h["status"] for h in json.loads(index.read_text())}
        if all(disk.get(k) == v for k, v in want.items()):
            break
        time.sleep(0.05)
    assert all(disk.get(k) == v for k, v in want.items()), disk
    assert all((iso["dir"] / f"{j}.log").exists() for j in want), "job logs are in the manager's own folder"


def test_long_pause_becomes_safe_stop_and_battery_stop(iso, monkeypatch):
    """A pause that lasts runtime.pause_to_stop_minutes (30 min; scaled down here) ends as 'stopped safely';
    so does a battery at/below 15 % while paused. Kept frames are reported."""
    from app.core import preflight, safe_stop
    from app.render import blender_runner as BR
    monkeypatch.setenv("GENERATOR_RUNTIME_SCALE", "0.001")          # 30 min -> 1.8 s
    iso["sensors"](free_ram_gb=0.2)                                    # resources never recover

    class Mon:
        pause_keys, pause_requested, stop_requested = ["ram"], "free RAM low", None
        proc_peak = {"working_set_gb": 1.0, "private_gb": 1.0}
    req = preflight.requirement("render", disk_gb=0.5, minutes=5)
    pf = iso["dir"] / "pause.flag"
    pf.write_text("pause")
    outcome = {"monitor": Mon(), "req": req, "kept": [("s1", 12, 48)], "pause_file": pf, "stop": False}
    log = []
    t0 = time.time()
    with pytest.raises(safe_stop.SafeStopped) as e:
        BR._wait_to_resume(outcome, 1, threading.Event(), log.append)
    assert "without resources recovering" in str(e.value) and "s1 12/48 frames" in str(e.value)
    assert preflight.DEFAULTS["runtime"]["pause_to_stop_minutes"] == 30          # the real (unscaled) limit
    assert time.time() - t0 < 30
    iso["sensors"](free_ram_gb=0.2, on_mains=False, ac_state="battery", battery_pct=14)
    monkeypatch.setenv("GENERATOR_RUNTIME_SCALE", "0.1")
    with pytest.raises(safe_stop.SafeStopped) as e:
        BR._wait_to_resume(outcome, 1, threading.Event(), log.append)
    assert "battery at 14%" in str(e.value)
    # a Stop safely request while paused also ends it, and Cancel still means cancel
    ev = threading.Event()
    safe_stop.bind(ev)
    iso["sensors"](free_ram_gb=0.2)
    threading.Timer(0.5, ev.set).start()
    with pytest.raises(safe_stop.SafeStopped):
        BR._wait_to_resume(outcome, 1, threading.Event(), log.append)
    safe_stop.bind(None)
    from app.core.process import Cancelled
    cx = threading.Event()
    threading.Timer(0.5, cx.set).start()
    with pytest.raises(Cancelled):
        BR._wait_to_resume(outcome, 1, cx, log.append)


# ----------------------------------------------------------------------------- 6. sleep prevention
def test_sleep_prevention_held_only_with_the_lock(iso):
    from app.core import heavylock, power
    ES_CONT, ES_SYS, ES_DISPLAY, ES_AWAY = 0x80000000, 0x1, 0x2, 0x40
    assert not power.active()
    heavylock.acquire("test", title="stage4 sleep test")
    try:
        st = power.current_thread_state()
        assert power.active() and st & ES_SYS and st & ES_CONT
        assert not st & ES_DISPLAY and not st & ES_AWAY, "never keeps the display on or uses away mode"
    finally:
        heavylock.release()
    assert not power.active()
    assert power.current_thread_state() & ES_SYS == 0, "request released when heavy work ends"


# ----------------------------------------------------------------------------- 7. shutdown handling
def _read_events(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines()] if Path(p).exists() else []


def test_shutdown_handler_idempotent(iso):
    out = iso["dir"] / "install.jsonl"
    r = _child("install_twice", out)
    assert r.returncode == 0, r.stderr[-800:]
    ev = _read_events(out)
    inst = next(e for e in ev if e["ev"] == "install")
    assert inst["first"] is True and inst["second"] is False and inst["handle1"] is True and inst["handle2"] is False
    assert inst["hwnd"]
    assert [e["ev"] for e in ev].count("stop_called") == 1 and [e["ev"] for e in ev].count("interrupted") == 1


def test_windows_shutdown_messages(iso):
    """WM_QUERYENDSESSION is always allowed (never blocks Windows); WM_ENDSESSION triggers the safe stop."""
    from ctypes import wintypes
    out = iso["dir"] / "wm.jsonl"
    p = subprocess.Popen([sys.executable, str(CHILD), "shutdown_window", str(out)], cwd=str(ROOT))
    t0 = time.time()
    while not any(e["ev"] == "ready" for e in _read_events(out)) and time.time() - t0 < 30:
        time.sleep(0.05)
    hwnd = next(e for e in _read_events(out) if e["ev"] == "ready")["hwnd"]
    assert hwnd
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT,
                                        wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    res = ctypes.c_size_t(0)
    assert u32.SendMessageTimeoutW(hwnd, 0x11, 0, 0, 0x2, 5000, ctypes.byref(res))
    assert res.value == 1, "the session end is allowed"
    assert not any(e["ev"] == "stop_called" for e in _read_events(out)), "a query alone does not stop work"
    u32.SendMessageTimeoutW(hwnd, 0x16, 1, 0, 0x2, 5000, ctypes.byref(res))   # (Windows ignores this reply)
    p.wait(30)
    evs = [e["ev"] for e in _read_events(out)]
    assert "stop_called" in evs and "interrupted" in evs and "handled" in evs


def test_real_ctrl_c(iso):
    """A real Ctrl+C sent to a test-owned process on its own (hidden) console."""
    out = iso["dir"] / "ctrlc.jsonl"
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0                                     # SW_HIDE
    p = subprocess.Popen([sys.executable, str(CHILD), "ctrlc", str(out)], cwd=str(ROOT),
                         creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=si)
    t0 = time.time()
    while not any(e["ev"] == "ready" for e in _read_events(out)) and time.time() - t0 < 30:
        time.sleep(0.05)
    real_pid = next(e for e in _read_events(out) if e["ev"] == "ready")["pid"]    # python itself (not the venv launcher)
    r = _child("send_ctrl_c", real_pid)
    assert r.returncode == 0, r.stdout + r.stderr
    p.wait(30)
    ev = _read_events(out)
    evs = [e["ev"] for e in ev]
    assert "stop_called" in evs and "interrupted" in evs and "keyboard_interrupt" in evs   # then normal shutdown
    assert next(e for e in ev if e["ev"] == "stop_called")["reason"] == "Ctrl+C"
    assert evs.index("interrupted") < evs.index("keyboard_interrupt")
