"""Whole-session render experiments (read-only scene; never saves the .blend).

blender -b <scene.blend> --python blender/proto/run_session.py -- <out_dir> <first> <last> <config> <mode> <launch_epoch>

config: bench_cfg parts joined by '+', e.g. s12+lod+cull+dn
mode:
  profile     split the time: startup+load, shader compilation, per-frame preparation, GPU sampling, total
  batches:N   the range as N separate animation calls in one session (resumable batches without relaunching)
  resume      render the first half, then the full range with "skip existing frames" (crash/interrupt resume)
  repeat:K    the same range K times back to back (does a long session slow down?)
All times come from render_write timestamps (when each finished frame hits the disk).
"""
import sys
import time
from pathlib import Path

import bpy

T0 = time.time()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proto import bench_cfg as B  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:]
out = Path(args[0]).resolve()
first, last = int(args[1]), int(args[2])
cfg, mode, launch = args[3], args[4], float(args[5])
B.frames = list(range(first, last + 1))
sc = B.sc
out.mkdir(parents=True, exist_ok=True)
print(f"@@STARTUP_LOAD {T0 - launch:.1f}s (process launch -> scene loaded)", flush=True)
t = time.time()
B.apply(cfg)
print(f"@@CONFIG {cfg} applied in {time.time() - t:.1f}s; samples={B.e.taa_render_samples} "
      f"res={sc.render.resolution_x}x{sc.render.resolution_y} engine={sc.render.engine} "
      f"grass={B.grass_mod().particle_system.settings.count}", flush=True)


def anim(a, b, sub, overwrite=True):
    sc.frame_start, sc.frame_end = a, b
    sc.render.use_overwrite = overwrite
    sc.render.use_placeholder = not overwrite
    (out / sub).mkdir(parents=True, exist_ok=True)
    sc.render.filepath = str(out / sub / "f_")
    stamps = []
    h = lambda *x: stamps.append(time.time())  # noqa: E731
    bpy.app.handlers.render_write.append(h)
    t = time.time()
    bpy.ops.render.render(animation=True)
    tot = time.time() - t
    bpy.app.handlers.render_write.remove(h)
    first_lat = (stamps[0] - t) if stamps else 0.0
    steady = (stamps[-1] - stamps[0]) / (len(stamps) - 1) if len(stamps) > 1 else first_lat
    gaps = [b2 - a2 for a2, b2 in zip(stamps, stamps[1:])]
    return {"total": tot, "written": len(stamps), "first": first_lat, "steady": steady,
            "worst": max(gaps) if gaps else first_lat, "gaps": gaps}


def warm():
    """Single still render of the first frame: shader compilation for this config happens here."""
    sc.frame_set(first)
    sc.render.filepath = str(out / "_warm.png")
    t = time.time()
    bpy.ops.render.render(write_still=True)
    return time.time() - t


n = last - first + 1
if mode == "profile":
    w = warm()
    samples = B.e.taa_render_samples if sc.render.engine != "CYCLES" else sc.cycles.samples
    r = anim(first, last, "main")
    print(f"@@WARM first still {w:.1f}s", flush=True)
    if sc.render.engine != "CYCLES":
        B.e.taa_render_samples = 1
        r1 = anim(first, last, "s1")
        B.e.taa_render_samples = samples
        per_sample = (r["steady"] - r1["steady"]) / max(1, samples - 1)
        prep = r1["steady"] - per_sample
        gpu = per_sample * samples
        print(f"@@SPLIT per_frame={r['steady']:.2f}s = preparation {prep:.2f}s + GPU sampling {gpu:.2f}s "
              f"({samples} x {per_sample:.3f}s)", flush=True)
    print(f"@@PROFILE frames={n} anim_total={r['total']:.1f}s steady={r['steady']:.2f}s first_frame={r['first']:.2f}s "
          f"session_total={time.time() - launch:.1f}s", flush=True)
elif mode.startswith("batches:"):
    k = int(mode.split(":")[1])
    warm()
    one = anim(first, last, "one")
    print(f"@@ONE_CALL frames={n} total={one['total']:.1f}s steady={one['steady']:.2f}s first={one['first']:.2f}s", flush=True)
    size = -(-n // k)
    tot = 0.0
    for i in range(k):
        a = first + i * size
        b = min(last, a + size - 1)
        r = anim(a, b, "batched")
        tot += r["total"]
        print(f"@@BATCH {i + 1}/{k} frames {a}-{b} total={r['total']:.1f}s first={r['first']:.2f}s "
              f"steady={r['steady']:.2f}s", flush=True)
    print(f"@@BATCHES total={tot:.1f}s vs one call {one['total']:.1f}s", flush=True)
elif mode == "resume":
    warm()
    mid = first + n // 2 - 1
    a = anim(first, mid, "resume")
    print(f"@@RESUME part1 frames {first}-{mid} written={a['written']} total={a['total']:.1f}s", flush=True)
    b = anim(first, last, "resume", overwrite=False)
    print(f"@@RESUME full range with skip-existing: written={b['written']} (expected {last - mid}) "
          f"total={b['total']:.1f}s first_new_frame={b['first']:.2f}s", flush=True)
elif mode == "plain":
    # production-like: one animation call, skip frames that already exist (resume after interruption)
    r = anim(first, last, "plain", overwrite=False)
    print(f"@@PLAIN frames {first}-{last} written={r['written']} total={r['total']:.1f}s first={r['first']:.2f}s "
          f"steady={r['steady']:.2f}s", flush=True)
elif mode.startswith("repeat:"):
    k = int(mode.split(":")[1])
    warm()
    for i in range(k):
        r = anim(first, last, f"pass{i}")
        print(f"@@PASS {i + 1}/{k} {time.strftime('%H:%M:%S')} total={r['total']:.1f}s steady={r['steady']:.2f}s "
              f"worst_frame={r['worst']:.2f}s", flush=True)
print(f"@@DONE session_total={time.time() - launch:.1f}s", flush=True)
