"""Compare particle grass instances with the GN replica (read-only; never saves)."""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proto import bench_cfg as B  # noqa: E402

sc = B.sc
sc.frame_set(120)


def stream_y(x):
    return 1.35 + 0.28 * math.sin(0.45 * x + 0.6)


def stats(tag):
    dg = bpy.context.evaluated_depsgraph_get()
    rows = []
    for i in dg.object_instances:
        if i.is_instance and i.object.original.name == "GrassClump":
            m = i.matrix_world
            rows.append((m.translation.copy(), m.to_scale(), m.to_3x3().normalized()))
    n = len(rows)
    in_stream = sum(1 for p, _, _ in rows if abs(p.y - stream_y(p.x)) < 0.45)
    sx = sorted(s.x for _, s, _ in rows)
    upx = sum((r @ Vector((1, 0, 0))).z for _, _, r in rows) / n
    upz = sum((r @ Vector((0, 0, 1))).z for _, _, r in rows) / n
    upy = sum((r @ Vector((0, 1, 0))).z for _, _, r in rows) / n
    print(f"@@{tag} n={n} in_stream={in_stream} scale p10/50/90={sx[n // 10]:.2f}/{sx[n // 2]:.2f}/{sx[9 * n // 10]:.2f} "
          f"mean world-up component of local X={upx:.2f} Y={upy:.2f} Z={upz:.2f}", flush=True)
    for p, s, r in rows[:3]:
        print(f"@@{tag}_sample pos={tuple(round(c, 2) for c in p)} scale={tuple(round(c, 2) for c in s)} "
              f"X->{tuple(round(c, 2) for c in r @ Vector((1, 0, 0)))} Z->{tuple(round(c, 2) for c in r @ Vector((0, 0, 1)))}",
              flush=True)


st = B.grass_mod().particle_system.settings
print("@@PS", {k: getattr(st, k) for k in ("particle_size", "size_random", "hair_length", "rotation_mode", "use_rotations",
                                          "rotation_factor_random", "phase_factor", "phase_factor_random",
                                          "use_rotation_instance", "use_scale_instance", "use_emit_random", "emit_from")},
      flush=True)
gc = bpy.data.objects["GrassClump"]
print("@@CLUMP dims", tuple(round(d, 3) for d in gc.dimensions), "bbox z-range",
      round(min(v.co.z for v in gc.data.vertices), 3), round(max(v.co.z for v in gc.data.vertices), 3),
      "x-range", round(min(v.co.x for v in gc.data.vertices), 3), round(max(v.co.x for v in gc.data.vertices), 3), flush=True)
gr = B.gr
print("@@GROUND vgroups", [g.name for g in gr.vertex_groups], "mesh attrs", [a.name for a in gr.data.attributes], flush=True)
stats("PARTICLES")
B.gn_grass(True)
print("@@VG ground", [g.name for g in gr.vertex_groups], "gn obj", [g.name for g in bpy.data.objects["BenchGNGrass"].vertex_groups], flush=True)
stats("GN")
dg = bpy.context.evaluated_depsgraph_get()
print("@@FLOWERS instances", sum(1 for i in dg.object_instances if i.is_instance and i.parent and i.parent.original.name == "Garden_ground"
                                  and i.object.original.name != "GrassClump"), flush=True)
cam = bpy.data.objects.get("S2_hop_track")
import bpy as _b
sc.render.resolution_percentage = 50
sc.eevee.taa_render_samples = 16
for tag, on in (("particles", False), ("gn", True)):
    B.gn_grass(on)
    sc.render.filepath = str(Path(sys.argv[sys.argv.index("--") + 1]) / f"inspect_{tag}_0120.png")
    _b.ops.render.render(write_still=True)
    sc.frame_set(1)
    sc.render.filepath = str(Path(sys.argv[sys.argv.index("--") + 1]) / f"inspect_{tag}_0001.png")
    _b.ops.render.render(write_still=True)
    sc.frame_set(120)
