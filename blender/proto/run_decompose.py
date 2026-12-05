"""Where does a frame's time go? Read-only profiling of an existing scene (never saves the .blend).

blender -b <scene.blend> --python blender/proto/run_decompose.py -- <out_dir> <first_frame> <n_frames> <launch_epoch>

Prints @@ lines:
  LOAD       seconds from process launch (bash timestamp) to this script running (startup + .blend load)
  WARMUP     first render (shader compilation + first sync)
  UPDATED    which datablocks the dependency graph re-evaluates on a frame change (is grass re-evaluated?)
  FSET       frame_set (viewport dependency graph) time, full scene and with parts disabled
  R          render() time per frame for a configuration at 1 and 16 samples (fixed vs per-sample cost)
  RERENDER   render() of an unchanged frame (no frame change): pure per-call engine overhead
  ANIM       one animation render over the frames (steady per-frame time between written frames)
"""
import statistics as stt
import sys
import time
from pathlib import Path

import bpy

T_SCRIPT = time.time()
args = sys.argv[sys.argv.index("--") + 1:]
out = Path(args[0]).resolve()
f0, n = int(args[1]), int(args[2])
launch = float(args[3])
frames = list(range(f0, f0 + n))
out.mkdir(parents=True, exist_ok=True)
print(f"@@LOAD {T_SCRIPT - launch:.1f}s", flush=True)
sc = bpy.context.scene
e = sc.eevee
gr = bpy.data.objects["Garden_ground"]
garden = set(bpy.data.collections["Garden"].all_objects) | set(bpy.data.collections["GardenLib"].all_objects)


def psmod(key):
    return next(m for m in gr.modifiers if m.type == "PARTICLE_SYSTEM" and key in m.name)


CATS = {
    "grass": lambda on: setattr(psmod("Grass"), "show_render", on),
    "flowers": lambda on: setattr(psmod("Flowers"), "show_render", on),
    "leaves": lambda on: [setattr(o, "hide_render", not on) for o in bpy.data.objects
                          if "_crown" in o.name or o.name.startswith(("bush", "ftree"))],
    "characters": lambda on: [setattr(o, "hide_render", not on) for o in bpy.data.objects
                              if o not in garden and o.type in ("MESH", "CURVE", "ARMATURE")],
    "water": lambda on: [setattr(o, "hide_render", not on) for o in bpy.data.objects if o.name.startswith("Stream")],
    "shadows": lambda on: [setattr(l, "use_shadow", on) for l in bpy.data.lights],
    "raytracing": lambda on: setattr(e, "use_raytracing", on),
    "dof": lambda on: [setattr(c.dof, "use_dof", on) for c in bpy.data.cameras],
}


def render(path):
    sc.render.filepath = str(path)
    t = time.time()
    bpy.ops.render.render(write_still=True)
    return time.time() - t


# --- warm-up (first render: shader compilation)
sc.frame_set(frames[0])
print(f"@@WARMUP {render(out / '_warm.png'):.1f}s", flush=True)

# --- what gets re-evaluated on a frame change?
updates = []


def on_update(scene, dg):
    for u in dg.updates:
        updates.append((u.id.name, u.is_updated_geometry, u.is_updated_transform))


bpy.app.handlers.depsgraph_update_post.append(on_update)
sc.frame_set(frames[0] + 1)
sc.frame_set(frames[0])
bpy.app.handlers.depsgraph_update_post.remove(on_update)
geo = sorted({u[0] for u in updates if u[1]})
print(f"@@UPDATED total={len({u[0] for u in updates})} geometry={len(geo)} "
      f"grass_ground_geometry={'Garden_ground' in geo} grassclump_geometry={'GrassClump' in geo}", flush=True)
print("@@UPDATED_GEOMETRY_SAMPLE", geo[:40], flush=True)


# --- frame_set cost and its parts (viewport dependency graph, no rendering)
def fset_time():
    ts = []
    for f in frames:
        t = time.time()
        sc.frame_set(f)
        ts.append(time.time() - t)
    return stt.mean(ts)


def viewport_toggle(kind, on):
    if kind == "grass_ps":
        psmod("Grass").show_viewport = on
    elif kind == "wind":
        bpy.data.objects["GrassClump"].modifiers["Wind"].show_viewport = on
    elif kind == "characters":
        for o in bpy.data.objects:
            if o not in garden and o.type in ("MESH", "CURVE", "ARMATURE"):
                o.hide_viewport = not on


print(f"@@FSET all {fset_time():.2f}", flush=True)
for kind in ("wind", "grass_ps", "characters"):
    viewport_toggle(kind, False)
    print(f"@@FSET without_{kind} {fset_time():.2f}", flush=True)
    viewport_toggle(kind, True)


# --- render cost: fixed (1 sample) vs per-sample (16), full scene and with each category removed
def bench(label):
    res = {}
    for s in (1, 16):
        e.taa_render_samples = s
        render(out / "_prime.png")       # absorb any recompilation caused by the change
        ts = [render(out / f"{label}_s{s}_{f:04d}.png") for f in frames if sc.frame_set(f) is None]
        res[s] = stt.mean(ts)
    per_sample = (res[16] - res[1]) / 15
    print(f"@@R {label} s1={res[1]:.2f} s16={res[16]:.2f} fixed~{res[1] - per_sample:.2f} "
          f"per_sample={per_sample:.3f}", flush=True)
    return res


bench("full")
e.taa_render_samples = 1
sc.frame_set(frames[0])
rr = [render(out / "_rr.png") for _ in range(3)]
print(f"@@RERENDER s1 same frame: {' '.join(f'{x:.2f}' for x in rr)}", flush=True)
for cat, fn in CATS.items():
    fn(False)
    bench(f"no_{cat}")
    fn(True)

# --- one animation render vs separate render() calls
for s in (1, 16):
    e.taa_render_samples = s
    sc.frame_start, sc.frame_end = frames[0], frames[-1]
    sc.render.filepath = str(out / f"anim_s{s}_")
    stamps = []
    h = lambda *a: stamps.append(time.time())  # noqa: E731
    bpy.app.handlers.render_write.append(h)
    t = time.time()
    bpy.ops.render.render(animation=True)
    tot = time.time() - t
    bpy.app.handlers.render_write.remove(h)
    steady = (stamps[-1] - stamps[0]) / max(1, len(stamps) - 1)
    print(f"@@ANIM s{s} frames={len(frames)} total={tot:.1f}s per_frame={tot / len(frames):.2f}s "
          f"steady={steady:.2f}s first={stamps[0] - t:.2f}s", flush=True)
print("@@DONE", flush=True)
