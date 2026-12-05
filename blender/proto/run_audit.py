"""Static render audit of a scene (read-only; never saves).

blender -b <scene.blend> --python blender/proto/run_audit.py -- <out.json> <frame>
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
out = Path(args[0])
frame = int(args[1])
sc = bpy.context.scene
r, e = sc.render, sc.eevee
sc.frame_set(frame)
rep = {"blender": bpy.app.version_string, "engine": r.engine,
       "resolution": [r.resolution_x, r.resolution_y, r.resolution_percentage], "fps": r.fps}
prefs = bpy.context.preferences
rep["gpu_backend"] = getattr(prefs.system, "gpu_backend", "?")
try:
    import gpu
    rep["gpu"] = {"vendor": gpu.platform.vendor_get(), "renderer": gpu.platform.renderer_get(),
                  "version": gpu.platform.version_get(), "backend": gpu.platform.backend_type_get()}
except Exception as ex:  # noqa: BLE001
    rep["gpu"] = str(ex)
eev = {}
for p in e.bl_rna.properties:
    if p.identifier in ("rna_type",) or p.type in ("POINTER", "COLLECTION"):
        continue
    try:
        v = getattr(e, p.identifier)
        eev[p.identifier] = v if isinstance(v, (int, float, str, bool)) else list(v)
    except Exception:  # noqa: BLE001
        pass
try:
    rto = e.ray_tracing_options
    eev["ray_tracing_options"] = {p.identifier: getattr(rto, p.identifier) for p in rto.bl_rna.properties
                                  if p.type in ("INT", "FLOAT", "ENUM", "BOOLEAN") and p.identifier != "rna_type"}
except Exception:  # noqa: BLE001
    pass
rep["eevee"] = eev
rep["motion_blur"] = r.use_motion_blur
rep["threads"] = {"mode": r.threads_mode, "threads": r.threads}
rep["simplify"] = r.use_simplify
rep["color"] = [sc.view_settings.view_transform, sc.view_settings.look]
rep["film_filter"] = getattr(r, "filter_size", None)
# Cycles devices (what Cycles could use on this machine)
try:
    cp = prefs.addons["cycles"].preferences
    devs = {}
    for t in ("CUDA", "OPTIX", "HIP", "ONEAPI", "METAL"):
        try:
            cp.compute_device_type = t
            cp.refresh_devices()
            devs[t] = [(d.name, d.type) for d in cp.devices if d.type != "CPU"]
        except Exception as ex:  # noqa: BLE001
            devs[t] = f"unavailable: {ex}"
    devs["CPU"] = [d.name for d in cp.devices if d.type == "CPU"]
    rep["cycles_devices"] = devs
except Exception as ex:  # noqa: BLE001
    rep["cycles_devices"] = str(ex)
# geometry actually drawn (evaluated, instances expanded)
dg = bpy.context.evaluated_depsgraph_get()
tri_cache = {}
by_src = Counter()
inst_by_src = Counter()
for inst in dg.object_instances:
    ob = inst.object
    if ob.type not in ("MESH", "CURVE", "META", "SURFACE"):
        continue
    key = ob.original.name if ob.original else ob.name
    base = key.split(".")[0]
    if ob.data and ob.data.name_full not in tri_cache:
        try:
            me = ob.to_mesh()
            me.calc_loop_triangles()
            tri_cache[ob.data.name_full] = len(me.loop_triangles)
            ob.to_mesh_clear()
        except Exception:  # noqa: BLE001
            tri_cache[ob.data.name_full] = 0
    n = tri_cache.get(ob.data.name_full, 0) if ob.data else 0
    cat = base
    for pref in ("GrassClump", "Flower", "Leaf", "ftree", "bstone", "reed", "cattail", "picket", "stone", "ctop",
                 "cleaf", "bush", "hill", "cloud", "Tree"):
        if base.startswith(pref):
            cat = pref
            break
    by_src[cat] += n
    if inst.is_instance:
        inst_by_src[cat] += 1
rep["triangles_total"] = sum(by_src.values())
rep["triangles_by_category_top"] = by_src.most_common(25)
rep["instances_by_category"] = inst_by_src.most_common(15)
rep["objects"] = len(bpy.data.objects)
rep["lights"] = [(l.name, l.type, round(l.energy, 2), l.use_shadow) for l in bpy.data.lights]
rep["images"] = [(i.name, list(i.size)) for i in bpy.data.images if i.size[0]]
mats = defaultdict(list)
for m in bpy.data.materials:
    if not m.use_nodes:
        continue
    b = m.node_tree.nodes.get("Principled BSDF")
    if b:
        if b.inputs["Subsurface Weight"].default_value > 0:
            mats["subsurface"].append(m.name)
        if b.inputs["Transmission Weight"].default_value > 0 or b.inputs["Transmission Weight"].is_linked:
            mats["transmission"].append(m.name)
        if b.inputs["Coat Weight"].default_value > 0:
            mats["coat"].append(m.name)
    if any(n.type == "BUMP" for n in m.node_tree.nodes):
        mats["bump"].append(m.name)
rep["materials"] = {"count": len(bpy.data.materials), **{k: v for k, v in mats.items()}}
rep["particle_systems"] = [(o.name, ps.name, ps.settings.count, ps.settings.render_type)
                           for o in bpy.data.objects for ps in getattr(o, "particle_systems", [])]
rep["modifiers"] = Counter(m.type for o in bpy.data.objects for m in o.modifiers).most_common()
out.write_text(json.dumps(rep, indent=1, default=str))
print("@@AUDIT written", out, flush=True)
