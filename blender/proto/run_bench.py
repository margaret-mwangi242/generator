"""Render-speed benchmark on an existing scene (opened read-only: this script never saves the .blend).

blender -b <scene.blend> --python blender/proto/run_bench.py -- <out_dir> <frames,comma> <config,config,...>
Each config renders the frames to <out_dir>/<config>/f_####.png and prints
@@T <config> <frame> <frame_set seconds> <render seconds>.
"""
import sys
import time
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proto import bench_cfg as B  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:]
out = Path(args[0]).resolve()
frames = [int(f) for f in args[1].split(",")]
configs = args[2].split(",")
B.frames = frames
sc, e, apply = B.sc, B.e, B.apply
BASE = B.BASE


print("@@INFO", bpy.app.version_string, "gpu backend:", bpy.context.preferences.system.gpu_backend
      if hasattr(bpy.context.preferences.system, "gpu_backend") else "?", BASE, flush=True)
# warm-up (shader compilation) — not timed
sc.frame_set(frames[0])
sc.render.filepath = str(out / "_warmup.png")
t = time.time()
bpy.ops.render.render(write_still=True)
print(f"@@WARMUP {time.time() - t:.1f}s", flush=True)
for cfg in configs:
    if cfg.startswith("anim"):          # e.g. "anim-s8+lod": one animation render over min(frames)..max(frames)
        apply(cfg.split("-", 1)[1] if "-" in cfg else "base")
        (out / cfg).mkdir(parents=True, exist_ok=True)
        sc.frame_start, sc.frame_end = min(frames), max(frames)
        sc.render.filepath = str(out / cfg / "f_")
        stamps = []
        h = lambda s, *a: stamps.append(time.time())
        bpy.app.handlers.render_write.append(h)
        t = time.time()
        bpy.ops.render.render(animation=True)
        bpy.app.handlers.render_write.remove(h)
        n = sc.frame_end - sc.frame_start + 1
        steady = (stamps[-1] - stamps[0]) / max(1, len(stamps) - 1)
        print(f"@@ANIM {cfg} frames={n} total={time.time() - t:.1f}s per_frame={(time.time() - t) / n:.2f}s "
              f"steady={steady:.2f}s", flush=True)
        continue
    apply(cfg)
    (out / cfg).mkdir(parents=True, exist_ok=True)
    for f in frames:
        t = time.time()
        sc.frame_set(f)
        ts = time.time() - t
        sc.render.filepath = str(out / cfg / f"f_{f:04d}.png")
        t = time.time()
        bpy.ops.render.render(write_still=True)
        print(f"@@T {cfg} {f} {ts:.2f} {time.time() - t:.2f}", flush=True)
print("@@DONE", flush=True)
