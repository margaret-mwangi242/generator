"""Garden still: blender -b --factory-startup --python blender/proto/run_garden.py -- <out_dir> [with_lily]"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy  # noqa: E402

from proto import garden as G, stage as S  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:]
out = Path(args[0])
out.mkdir(parents=True, exist_ok=True)
S.reset()
S.render_settings(1280, 720, samples=16)
S.world_sky(top="#6FA6DE", horizon="#EAF1F2", strength=0.9)
g = G.build_garden()
G.animate_wind(g, 48, 24)
S.sun("Sun", (52, 0, -38), energy=3.6, color="#FFF0D8", angle=2.5)
if len(args) > 1:
    from proto import character as C, poses as P, expressions as X
    lily = C.build_lily()
    P.rest_pose(lily)
    X.init(lily)
    X.apply(lily, "smile")
cam = S.camera("Cam", (0.0, -4.6, 1.15), (0.0, 1.0, 0.75), lens=35, dof=4.6, fstop=4.0)
bpy.context.scene.camera = cam
bpy.context.scene.frame_set(1)
bpy.context.scene.render.filepath = str(out / "garden_wide.png")
t = time.time()
bpy.ops.render.render(write_still=True)
print("@@RENDER_SECONDS", round(time.time() - t, 1))
cam2 = S.camera("Cam2", (-1.1, -2.0, 0.85), (0.0, 0.0, 0.72), lens=50, dof=2.2, fstop=2.8)
bpy.context.scene.camera = cam2
bpy.context.scene.render.filepath = str(out / "garden_medium.png")
t = time.time()
bpy.ops.render.render(write_still=True)
print("@@RENDER_SECONDS", round(time.time() - t, 1))
print("@@DONE")
