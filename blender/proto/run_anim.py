"""Render the Lily demonstration.

blender -b --factory-startup --python blender/proto/run_anim.py -- <out_dir> <first> <last> <step> <width> <height> <samples>
Frames go to <out_dir>/f_####.png. The .blend is saved next to them for inspection.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy  # noqa: E402

from proto import anim as A, character as C, garden as G, stage as S  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:]
out = Path(args[0]).resolve()
first, last, step, w, h, samples = (int(a) for a in args[1:7])
out.mkdir(parents=True, exist_ok=True)
S.reset()
S.render_settings(w, h, samples=samples)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, A.FRAMES
S.world_sky(top="#5A97DC", horizon="#E3EEF2", strength=0.95)
t0 = time.time()
lily = C.build_lily()
xs = A.bake(lily)                                   # animate before the heavy garden exists (faster updates)
print(f"@@BAKED {time.time() - t0:.0f}s", flush=True)
g = G.build_garden()
G.animate_wind(g, A.FRAMES, A.FPS)
bf, wings = G.butterfly(g["coll"], "#F3A23A", "Butterfly")
A.animate_butterfly(bf, wings)
S.sun("Sun", (48, 0, -30), energy=4.2, color="#FFE9C9", angle=2.5)
S.area_light("FaceFill", (-1.6, -2.6, 1.9), (0, -0.3, 0.8), 70, "#FFE4C8", 2.0)
S.area_light("Bounce", (0.8, -1.2, 0.05), (0, -0.3, 0.8), 18, "#CFE8B0", 1.5)
A.cameras(S, xs)
bpy.ops.wm.save_as_mainfile(filepath=str(out / "lily_demo.blend"))
print(f"@@BUILT {time.time() - t0:.0f}s", flush=True)
for f in range(first, last + 1, step):
    sc.frame_set(f)
    sc.render.filepath = str(out / f"f_{f:04d}.png")
    t = time.time()
    bpy.ops.render.render(write_still=True)
    print(f"@@FRAME {f} {time.time() - t:.1f}s", flush=True)
print("@@DONE", flush=True)
