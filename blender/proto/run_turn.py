"""Turnaround: blender -b --factory-startup --python blender/proto/run_turn.py -- <out_dir> [pose]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy  # noqa: E402

from proto import character as C, poses as P, stage as S  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:]
out = Path(args[0])
out.mkdir(parents=True, exist_ok=True)
S.reset()
S.render_settings(700, 1000, samples=24)
S.world_sky(strength=0.55)
lily = C.build_lily()
P.rest_pose(lily)
import bmesh  # noqa: E402
bm = bmesh.new()
bmesh.ops.create_circle(bm, cap_ends=True, segments=64, radius=3.0)
me = bpy.data.meshes.new("floor")
bm.to_mesh(me)
floor = bpy.data.objects.new("floor", me)
bpy.context.scene.collection.objects.link(floor)
from proto import mats as M  # noqa: E402
me.materials.append(M.principled("floor", "#D8CFC2", rough=0.8))
S.portrait_lights((0, 0, 0.6), 2.0)
views = {"front": (0, -2.1, 0.62), "three_quarter": (-1.45, -1.5, 0.68), "side": (-2.1, 0.0, 0.62), "back": (1.2, 1.7, 0.66)}
for name, loc in views.items():
    cam = S.camera("Cam_" + name, loc, (0, 0, 0.52), lens=55)
    bpy.context.scene.camera = cam
    bpy.context.scene.render.filepath = str(out / f"body_{name}.png")
    bpy.ops.render.render(write_still=True)
print("@@DONE")
