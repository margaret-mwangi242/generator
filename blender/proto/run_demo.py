"""Bunny + Lily demo render.

blender -b --factory-startup --python blender/proto/run_demo.py -- <timeline.json> <out_dir> <first> <last> <step> <w> <h> <samples> [water_v]
<first> may also be a comma list of frames (then <last>/<step> are ignored). water_v: 1 = baseline stream, 2 = flowing water.
"""
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy  # noqa: E402

from proto import anim2 as A, bunny as BN, character as C, garden2 as G2, stage as S  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:]
tl = A.TL(args[0])
out = Path(args[1]).resolve()
if "," in args[2]:
    frame_list = [int(a) for a in args[2].split(",")]
    first = last = step = 0
else:
    frame_list = None
    first, last, step = (int(a) for a in args[2:5])
w, h, samples = (int(a) for a in args[5:8])
water_v = int(args[8]) if len(args) > 8 else 1
out.mkdir(parents=True, exist_ok=True)
S.reset()
S.render_settings(w, h, samples=samples)
sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, tl.frames
S.world_sky(top="#5A97DC", horizon="#E3EEF2", strength=0.95)
t0 = time.time()
benny = BN.build_benny()
A.bake_benny(benny, tl, None, random.Random(2))
lily = C.build_lily()
A.bake_lily(lily, tl, random.Random(5))
print(f"@@BAKED {time.time() - t0:.0f}s", flush=True)
G2.build(tl.frames, tl.fps, water_v=water_v)
S.sun("Sun", (48, 0, -30), energy=4.2, color="#FFE9C9", angle=2.5)
S.area_light("Fill", (-1.0, -3.0, 2.0), (0, 0.1, 0.6), 80, "#FFE4C8", 2.5)
S.area_light("Bounce", (0.5, -1.4, 0.05), (0, 0.1, 0.6), 18, "#CFE8B0", 1.5)
A.cameras(S, tl, benny, lily)
bpy.ops.wm.save_as_mainfile(filepath=str(out / "bunny_demo.blend"))
print(f"@@BUILT {time.time() - t0:.0f}s", flush=True)
for f in (frame_list or range(first, min(last, tl.frames) + 1, step)):
    sc.frame_set(f)
    sc.render.filepath = str(out / f"f_{f:04d}.png")
    t = time.time()
    bpy.ops.render.render(write_still=True)
    print(f"@@FRAME {f} {time.time() - t:.1f}s", flush=True)
print("@@DONE", flush=True)
