"""Expression sheet: blender -b --factory-startup --python blender/proto/run_expr.py -- <out_dir>"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy  # noqa: E402

from proto import character as C, expressions as X, poses as P, stage as S  # noqa: E402

out = Path(sys.argv[sys.argv.index("--") + 1])
out.mkdir(parents=True, exist_ok=True)
S.reset()
S.render_settings(640, 640, samples=24)
S.world_sky(strength=0.55)
lily = C.build_lily()
P.rest_pose(lily)
X.init(lily)
hz = 0.862
S.portrait_lights((0, 0, hz), 1.0)
cam = S.camera("Cam", (-0.28, -0.62, hz + 0.02), (0, 0, hz - 0.005), lens=85)
bpy.context.scene.camera = cam
for name in ("neutral", "smile", "laugh", "surprised", "sad", "curious", "worried"):
    X.apply(lily, name)
    bpy.context.view_layer.update()
    bpy.context.scene.render.filepath = str(out / f"expr_{name}.png")
    bpy.ops.render.render(write_still=True)
print("@@DONE")
