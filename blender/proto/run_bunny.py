"""Bunny turnaround + face test: blender -b --factory-startup --python blender/proto/run_bunny.py -- <out>"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy  # noqa: E402

from proto import bunny as B, expressions as X, mats as M, poses as P, stage as S  # noqa: E402

out = Path(sys.argv[sys.argv.index("--") + 1])
out.mkdir(parents=True, exist_ok=True)
S.reset()
S.render_settings(640, 800, samples=16)
S.world_sky(strength=0.55)
b = B.build_benny()
X.init(b)
P.clear(b["rig"])
for bone, d in B.REST.items():
    P.aim(b["rig"], bone, d)
import bmesh  # noqa: E402
bm = bmesh.new()
bmesh.ops.create_circle(bm, cap_ends=True, segments=64, radius=3.0)
me = bpy.data.meshes.new("floor")
bm.to_mesh(me)
fl = bpy.data.objects.new("floor", me)
bpy.context.scene.collection.objects.link(fl)
me.materials.append(M.principled("floor", "#D8CFC2", rough=0.8))
S.portrait_lights((0, 0, 0.45), 1.4)
for name, loc in {"front": (0, -1.6, 0.5), "three_quarter": (-1.1, -1.15, 0.55), "side": (-1.6, 0, 0.48)}.items():
    cam = S.camera(name, loc, (0, 0, 0.42), lens=50)
    bpy.context.scene.camera = cam
    bpy.context.scene.render.filepath = str(out / f"bunny_{name}.png")
    bpy.ops.render.render(write_still=True)
S.render_settings(640, 640, samples=16)
cam = S.camera("face", (-0.22, -0.55, 0.57), (0, 0, 0.55), lens=70)
bpy.context.scene.camera = cam
for e in ("smile", "laugh", "surprised", "sad"):
    X.apply(b, e)
    bpy.context.scene.render.filepath = str(out / f"bunny_expr_{e}.png")
    bpy.ops.render.render(write_still=True)
print("@@DONE")
