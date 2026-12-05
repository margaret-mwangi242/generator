"""Face test: blender -b --factory-startup --python blender/proto/run_face.py -- <out_dir>"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy  # noqa: E402

from proto import lily, mats as M, stage as S  # noqa: E402

out = Path(sys.argv[sys.argv.index("--") + 1])
out.mkdir(parents=True, exist_ok=True)
S.reset()
S.render_settings(800, 800, samples=24)
S.world_sky(strength=0.6)
coll = bpy.context.scene.collection
skin = M.skin("Lily_skin")
head = lily.build_head(coll, skin)
head.location = (0, 0, 1.0)
lily.mouth_interior(coll, head)
lily.build_eyes(coll, head, skin)
lily.build_ears(coll, head, skin)
lily.build_hair(coll, head, random.Random(3), base="#4A2616", tip="#62361F")
head.data.shape_keys.key_blocks["smile"].value = 0.6
S.portrait_lights((0, 0, 1.0), 1.0)
views = {"front": (0, -0.75, 1.0), "three_quarter": (-0.5, -0.55, 1.03), "side": (-0.75, 0.0, 1.0)}
for name, loc in views.items():
    cam = S.camera("Cam_" + name, loc, (0, 0, 0.99), lens=85)
    bpy.context.scene.camera = cam
    bpy.context.scene.render.filepath = str(out / f"face_{name}.png")
    bpy.ops.render.render(write_still=True)
print("@@DONE")
