"""Correctness check for per-frame camera culling of the Geometry Nodes grass (read-only; never saves).

blender -b <scene.blend> --python blender/proto/run_gncheck.py -- <report.json>

For the first, second, middle and last frame of every shot (camera markers):
  * the grass clumps that are strictly inside the camera frame WITHOUT culling (no margin),
  * must all exist, at the same position, WITH culling on (any absent clump = culling error).
Also records instance counts for: particles (baseline), GN, GN+cull, GN+LOD, GN+cull+LOD.
"""
import json
import sys
import time
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proto import bench_cfg as B  # noqa: E402

out = Path(sys.argv[sys.argv.index("--") + 1])
sc = B.sc
marks = sorted((m.frame, m.name, m.camera.name) for m in sc.timeline_markers if m.camera)
ends = [m[0] for m in marks[1:]] + [sc.frame_end + 1]
checks = []
for (f0, name, cam), f1 in zip(marks, ends):
    for f in sorted({f0, f0 + 1, (f0 + f1 - 1) // 2, f1 - 1}):
        checks.append((name, cam, f))


def grass_points(frame):
    sc.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    return [i.matrix_world.translation.copy() for i in dg.object_instances
            if i.is_instance and i.object.original.name == "GrassClump"]


def key(p):
    return (round(p.x, 4), round(p.y, 4), round(p.z, 4))


rep = {"shots": [], "summary": {}}
total_missing = 0
for name, cam, f in checks:
    row = {"shot": name, "camera": cam, "frame": f}
    B.gn_grass(True, use_cull=False, use_lod=False)
    t = time.time()
    full = grass_points(f)
    row["gn_eval_s"] = round(time.time() - t, 2)
    active = sc.camera
    row["active_camera"] = active.name
    strict = {key(p) for p in full
              if (lambda c: c.z > 0 and 0 <= c.x <= 1 and 0 <= c.y <= 1)(world_to_camera_view(sc, active, p))}
    B.gn_grass(True, use_cull=True, use_lod=False)
    culled = {key(p) for p in grass_points(f)}
    missing = len(strict - culled)
    total_missing += missing
    B.gn_grass(True, use_cull=True, use_lod=True)
    row.update(gn_all=len(full), visible_strict=len(strict), gn_cull=len(culled),
               gn_cull_lod=len(grass_points(f)), missing_visible=missing,
               camera_matches_marker=(active.name == cam))
    B.gn_grass(False)
    rep["shots"].append(row)
    print("@@CHECK", row, flush=True)
rep["summary"] = {"frames_checked": len(checks), "total_missing_visible_clumps": total_missing,
                  "camera_mismatches": sum(1 for r in rep["shots"] if not r["camera_matches_marker"])}
out.write_text(json.dumps(rep, indent=1))
print("@@SUMMARY", rep["summary"], flush=True)
