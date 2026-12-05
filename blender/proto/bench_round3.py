"""Round-3 session experiments (runs with the system Python; launches Blender; read-only on the scene).

python blender/proto/bench_round3.py <candidate_config> [steps]
steps (default all): profile,launches,resume,long,cycles
Writes logs and frames under output/_prototype/bench/round3/.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BLENDER = r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
FFMPEG = r"C:\Users\Maggie\Downloads\ffmpeg-9.1-essentials_build\ffmpeg-9.1-essentials_build\bin\ffmpeg.exe"
FFPROBE = FFMPEG.replace("ffmpeg.exe", "ffprobe.exe")
SCENE = ROOT / "output/_prototype/bunny_demo/frames/bunny_demo.blend"
import os
OUT = Path(os.environ.get("R3OUT", ROOT / "output/_prototype/bench/round3"))
SESSION = ROOT / "blender/proto/run_session.py"
cand = sys.argv[1]
steps = sys.argv[2].split(",") if len(sys.argv) > 2 else ["profile", "launches", "resume", "long", "cycles"]
OUT.mkdir(parents=True, exist_ok=True)
results = {}
res_file = OUT / "results.json"
if res_file.exists():
    results = json.loads(res_file.read_text())


def save():
    res_file.write_text(json.dumps(results, indent=1))


def blender(out_dir, first, last, cfg, mode, log, wait=True):
    cmd = [BLENDER, "-b", str(SCENE), "--python", str(SESSION), "--", str(out_dir), str(first), str(last), cfg, mode,
           f"{time.time():.3f}"]
    f = open(log, "w", encoding="utf-8")
    p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT)
    if wait:
        p.wait()
        f.close()
        return p, [l.strip() for l in open(log, encoding="utf-8", errors="replace") if l.startswith("@@")]
    return p, f


def lines(log):
    return [l.strip() for l in open(log, encoding="utf-8", errors="replace") if l.startswith("@@")]


def note(key, val):
    results[key] = val
    save()
    print(key, val, flush=True)


# ---------------------------------------------------------------- C. time split for baseline vs candidate
if "profile" in steps:
    for name, cfg in (("baseline_s16", "base"), ("candidate", cand)):
        t = time.time()
        _, ls = blender(OUT / f"profile_{name}", 120, 167, cfg, "profile", OUT / f"profile_{name}.log")
        note(f"profile_{name}", {"cfg": cfg, "wall": round(time.time() - t, 1), "lines": ls})

# ---------------------------------------------------------------- C2. candidate-only time split, and presets
if "candprofile" in steps:
    t = time.time()
    _, ls = blender(OUT / "profile_candidate", 120, 167, cand, "profile", OUT / "profile_candidate.log")
    note("profile_candidate", {"cfg": cand, "wall": round(time.time() - t, 1), "lines": ls})
if "presets" in steps:
    for name, extra in (("preset_360p", "+r360"), ("preset_1080p", "+r1080")):
        t = time.time()
        _, ls = blender(OUT / name, 120, 143, cand + extra, "profile", OUT / f"{name}.log")
        note(name, {"cfg": cand + extra, "wall": round(time.time() - t, 1), "lines": ls})

# ---------------------------------------------------------------- D. same-session batches vs separate launches
if "launches" in steps:
    t = time.time()
    _, ls = blender(OUT / "batches", 120, 167, cand, "batches:4", OUT / "batches.log")
    note("same_session_batches", {"wall": round(time.time() - t, 1), "lines": ls})
    walls, per = 0.0, []
    for i in range(4):
        a = 120 + 12 * i
        t = time.time()
        _, ls = blender(OUT / f"launch{i}", a, a + 11, cand, "plain", OUT / f"launch{i}.log")
        w = time.time() - t
        walls += w
        per.append({"frames": f"{a}-{a + 11}", "wall": round(w, 1), "lines": ls})
    note("separate_launches", {"total_wall": round(walls, 1), "per_launch": per})

# ---------------------------------------------------------------- E. real interruption + resume
if "resume" in steps:
    d = OUT / "resume"
    rd = d / "plain"
    first, last = 300, 347
    p, fh = blender(d, first, last, cand, "plain", OUT / "resume_part1.log", wait=False)
    t0 = time.time()
    while True:
        pngs = sorted(rd.glob("f_*.png")) if rd.exists() else []
        done = [x for x in pngs if x.stat().st_size > 0]
        if len(done) >= 12 or p.poll() is not None or time.time() - t0 > 1800:
            break
        time.sleep(0.5)
    time.sleep(2.0)                                    # land the kill in the middle of the next frame
    p.kill()
    p.wait()
    fh.close()
    files = sorted(rd.glob("f_*.png"))
    state = [{"file": x.name, "bytes": x.stat().st_size, "mtime": round(x.stat().st_mtime, 2)} for x in files]
    zero = [s["file"] for s in state if s["bytes"] == 0]
    note("resume_after_kill", {"files": len(files), "zero_byte_placeholders": zero, "state": state})
    # safeguard under test: remove zero-byte placeholders left by the killed frame, then resume
    for z in zero:
        (rd / z).unlink()
    t = time.time()
    _, ls = blender(d, first, last, cand, "plain", OUT / "resume_part2.log")
    files = sorted(rd.glob("f_*.png"))
    nums = [int(x.stem.split("_")[1]) for x in files]
    expected = list(range(first, last + 1))
    missing = sorted(set(expected) - set(nums))
    zero2 = [x.name for x in files if x.stat().st_size == 0]
    bad = []
    for x in files:
        r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(x)],
                           capture_output=True, text=True)
        if r.returncode or r.stdout.strip() != "1280,720":
            bad.append(x.name)
    mt = [x.stat().st_mtime for x in files]
    mp4 = d / "resume_test.mp4"
    subprocess.run([FFMPEG, "-y", "-v", "error", "-framerate", "24", "-start_number", str(first), "-i",
                    str(rd / "f_%04d.png"), "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(mp4)])
    pr = subprocess.run([FFPROBE, "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames,duration",
                         "-of", "json", str(mp4)], capture_output=True, text=True)
    # continuity: SSIM between consecutive frames (a duplicate ~1.0, a corrupt/black frame very low)
    ss = subprocess.run([FFMPEG, "-v", "info", "-i", str(mp4), "-i", str(mp4), "-lavfi",
                         "[1:v]trim=start_frame=1,setpts=PTS-STARTPTS[b];[0:v][b]ssim=stats_file=-", "-f", "null", "-"],
                        capture_output=True, text=True)
    vals = [float(l.split("All:")[1].split()[0]) for l in ss.stdout.splitlines() if "All:" in l]
    note("resume_verified", {"resume_wall": round(time.time() - t, 1), "lines": ls, "frames_on_disk": len(files),
                             "missing": missing, "zero_byte_after": zero2, "invalid_png": bad,
                             "numbering_contiguous": nums == expected,
                             "mtime_increasing_with_frame_number": all(x <= y for x, y in zip(mt, mt[1:])),
                             "mp4_probe": json.loads(pr.stdout or "{}"),
                             "consecutive_ssim_min": min(vals) if vals else None,
                             "consecutive_ssim_max": max(vals) if vals else None,
                             "consecutive_ssim_values": [round(v, 4) for v in vals]})

# ---------------------------------------------------------------- F. 30-minute stability run
if "long" in steps:
    t = time.time()
    _, ls = blender(OUT / "long", 120, 167, cand, "repeat:6", OUT / "long.log")
    note("long_session", {"wall": round(time.time() - t, 1), "start": time.strftime("%H:%M:%S", time.localtime(t)),
                          "lines": ls})

# ---------------------------------------------------------------- G. Cycles CPU vs Eevee
if "cycles" in steps:
    for name, cfg, a, b in (("cycles_360p", "cyc32+r360", 120, 121), ("cycles_720p", "cyc32", 120, 121)):
        t = time.time()
        _, ls = blender(OUT / name, a, b, cfg, "profile", OUT / f"{name}.log")
        note(name, {"wall": round(time.time() - t, 1), "lines": ls})
print("@@ROUND3 DONE", flush=True)
