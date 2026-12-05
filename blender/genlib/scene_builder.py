"""Assemble a complete animated scene from a JSON scene spec and render it."""
from __future__ import annotations

import json
import math
import os
import random
import sys
import time

import bpy

from . import animation, characters, environments, props, util
from .util import empty, material, gradient_material, text_object, pop_scale, no_shadow

LENS = 35.0
SENSOR = 36.0


def emit(event: str, **data):
    data["event"] = event
    print("@@EVENT " + json.dumps(data), flush=True)


# ----------------------------------------------------------------------------- render settings
def configure_render(spec: dict):
    sc = bpy.context.scene
    engine = spec.get("engine", "BLENDER_EEVEE")
    available = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    if engine not in available:
        engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in available else available[0]
    sc.render.engine = engine
    sc.render.resolution_x = int(spec["width"])
    sc.render.resolution_y = int(spec["height"])
    sc.render.resolution_percentage = 100
    sc.render.fps = int(spec["fps"])
    sc.render.fps_base = 1.0
    sc.frame_start = 1
    sc.frame_end = int(spec["frames"])
    samples = int(spec.get("samples", 8))
    if engine == "BLENDER_EEVEE":
        ee = sc.eevee
        ee.taa_render_samples = samples
        for attr, val in (("use_raytracing", False), ("use_shadows", True), ("shadow_ray_count", 1),
                          ("shadow_step_count", 4), ("use_fast_gi", False)):
            try:
                setattr(ee, attr, val)
            except (AttributeError, TypeError):
                pass
    elif engine == "CYCLES":
        sc.cycles.device = "CPU"
        sc.cycles.samples = max(8, samples)
        sc.cycles.use_denoising = True
    elif engine == "BLENDER_WORKBENCH":
        sh = sc.display.shading
        sh.light = "STUDIO"
        sh.color_type = "MATERIAL"
        sh.show_shadows = True
        sh.show_cavity = False
        sc.display.render_aa = "8"
    try:
        sc.view_settings.view_transform = "Standard"
        sc.view_settings.look = "None"
    except (TypeError, AttributeError):
        pass
    sc.render.film_transparent = False
    sc.render.use_motion_blur = False
    if spec.get("frame_format") == "PNG":          # Cinema preset: lossless intermediate frames
        sc.render.image_settings.file_format = "PNG"
        sc.render.image_settings.color_mode = "RGB"
        sc.render.image_settings.color_depth = "8"
        sc.render.image_settings.compression = 15
    else:
        sc.render.image_settings.file_format = "JPEG"
        sc.render.image_settings.quality = 90
    sc.render.use_overwrite = False
    sc.render.use_placeholder = False
    sc.render.use_file_extension = True
    return engine


# ----------------------------------------------------------------------------- framing
def _hfrac(w, h):
    """Horizontal view size relative to a 36 mm sensor width."""
    return 1.0 if w >= h else w / h


def _visible(dist, w, h, lens=LENS):
    if w >= h:
        vw = dist * SENSOR / lens
        return vw, vw * h / w
    vh = dist * SENSOR / lens
    return vh * w / h, vh


def setup_camera(spec, positions, lead_rig, lead_path, shot=None, move=None, f0=1, f1=None, name="Camera",
                 focus=None, focus_rig=None):
    """Create a tracked camera. focus = indices of the characters to frame (close-ups, two-shots)."""
    w, h = spec["width"], spec["height"]
    shot = shot or spec.get("camera", {}).get("shot", "medium")
    move = move or spec.get("camera", {}).get("move", "static")
    n = f1 or spec["frames"]
    all_positions = positions
    if focus:
        positions = [positions[i] for i in focus if i < len(positions)] or positions
        lead_rig = focus_rig or lead_rig
    ty = sum(p[1] for p in positions) / len(positions) if positions else 0.0
    if shot == "two":
        shot = "medium_tight"
    xs = [p[0] for p in positions] or [0.0]
    cx = (min(xs) + max(xs)) / 2
    group_w = (max(xs) - min(xs)) + 2.2
    lens = {"close": 42.0, "wide": 30.0}.get(shot, LENS)
    hf = _hfrac(w, h)
    lead_h = lead_rig["height"] if lead_rig else 2.1
    base = {"wide": (9.0, 2.7, 1.35), "medium": (6.0, 1.9, 1.15), "medium_tight": (4.4, 1.7, 1.2),
            "close": (3.4, lead_h * 0.78, lead_h * 0.72),
            "low": (5.6, 0.45, 1.4), "high": (7.2, 6.3, 0.9)}.get(shot, (6.0, 1.9, 1.15))
    dist, elev, tz = base
    if spec.get("title_card") or spec.get("end_card"):
        tz += 0.6
    min_dist = group_w * 1.18 * lens / SENSOR / hf
    if shot == "close":
        dist = max(dist, 1.8 * lens / SENSOR / hf)
        tx = positions[0][0] if positions else 0.0
    else:
        dist = max(dist, min_dist)
        tx = cx
    if hf < 1.0:  # portrait: lift the target so characters sit in the lower half
        tz += 0.5
    cam_data = bpy.data.cameras.new("Camera")
    cam_data.lens = lens
    cam_data.sensor_width = SENSOR
    cam_data.sensor_fit = "AUTO"
    cam_data.clip_start = 0.1
    cam_data.clip_end = 300
    cam = bpy.data.objects.new(name, cam_data)
    bpy.context.scene.collection.objects.link(cam)
    if name == "Camera" or bpy.context.scene.camera is None:
        bpy.context.scene.camera = cam
    target = empty(name + "Target", (tx, ty, tz))
    con = cam.constraints.new("TRACK_TO")
    con.target = target
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"

    def cam_pos(tx_, dist_, elev_, ang=0.0):
        return (tx_ + dist_ * math.sin(ang), ty - dist_ * math.cos(ang), elev_)

    start = dict(t=(tx, ty, tz), c=cam_pos(tx, dist, elev))
    end = dict(start)
    if move == "dolly_in":
        start = dict(t=(tx, 0, tz), c=cam_pos(tx, dist * 1.2, elev + 0.2))
        end = dict(t=(tx, 0, tz), c=cam_pos(tx, dist * 0.9, elev - 0.1))
    elif move == "dolly_out":
        start = dict(t=(tx, 0, tz), c=cam_pos(tx, dist * 0.9, elev - 0.1))
        end = dict(t=(tx, 0, tz), c=cam_pos(tx, dist * 1.2, elev + 0.3))
    elif move in ("pan_left", "pan_right"):
        d = 1.4 if move == "pan_right" else -1.4
        start = dict(t=(tx - d * 0.6, 0, tz), c=cam_pos(tx - d, dist, elev))
        end = dict(t=(tx + d * 0.6, 0, tz), c=cam_pos(tx + d, dist, elev))
    elif move == "orbit":
        start = dict(t=(tx, 0, tz), c=cam_pos(tx, dist, elev, -0.42))
        end = dict(t=(tx, 0, tz), c=cam_pos(tx, dist, elev, 0.42))
    elif move == "crane_up":
        start = dict(t=(tx, 0, tz - 0.2), c=cam_pos(tx, dist * 1.05, max(0.4, elev - 1.2)))
        end = dict(t=(tx, 0, tz), c=cam_pos(tx, dist * 1.05, elev + 1.4))
    elif move == "follow" and lead_path:
        (x0, y0), (x1, y1) = lead_path
        off = cx - positions[0][0] if positions else 0.0
        start = dict(t=(x0 + off * 0.5, y0 * 0.5, tz), c=cam_pos(x0 + off * 0.5, dist, elev))
        end = dict(t=(x1 + off * 0.5, y1 * 0.5, tz), c=cam_pos(x1 + off * 0.5, dist * 0.95, elev))
    for frame, st in ((f0, start), (max(f0 + 1, n), end)):
        cam.location = st["c"]
        cam.keyframe_insert("location", frame=frame)
        target.location = st["t"]
        target.keyframe_insert("location", frame=frame)
    return cam, lens


def setup_shots(spec, positions, rigs, lead_path):
    """Several cameras cut on timeline markers (story dialogue: cut to whoever is speaking).

    spec['shots'] = [{'start','end' (seconds, scene-local), 'shot', 'move', 'focus': [char indices]}]"""
    sc = bpy.context.scene
    fps = spec["fps"]
    first = None
    lens0 = LENS
    for k, sh in enumerate(spec["shots"]):
        f0 = max(1, int(round(sh["start"] * fps)) + 1)
        f1 = max(f0 + 1, int(round(sh["end"] * fps)) + 1)
        focus = sh.get("focus") or None
        focus_rig = rigs[focus[0]] if focus and focus[0] < len(rigs) else None
        cam, lens = setup_camera(spec, positions, rigs[0] if rigs else None, lead_path, sh.get("shot", "medium"),
                                 sh.get("move", "static"), f0, f1, name=f"Cam{k:02d}", focus=focus, focus_rig=focus_rig)
        m = sc.timeline_markers.new(f"shot{k:02d}", frame=f0 if k else 1)
        m.camera = cam
        if first is None:
            first, lens0 = cam, lens
    sc.camera = first
    return first, lens0


def hud(cam, lens, w, h, depth=4.0):
    """An empty in front of the camera; children stay on screen regardless of camera moves."""
    root = empty("HUD", (0, 0, -depth), cam)
    vw, vh = _visible(depth, w, h, lens)
    return root, vw, vh


def _fit_text(ob, max_w):
    bpy.context.view_layer.update()
    width = ob.dimensions.x
    if width > max_w > 0:
        k = max_w / width
        ob.scale = (ob.scale[0] * k, ob.scale[1] * k, ob.scale[2] * k)


def _wrap(text, n=16):
    words = text.split()
    lines, cur = [], ""
    for wd in words:
        if cur and len(cur) + 1 + len(wd) > n:
            lines.append(cur)
            cur = wd
        else:
            cur = (cur + " " + wd).strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines[:3])


def _key_pop(ob, spec, start, end, base=1.0, wobble=0.0):
    fps, n = spec["fps"], spec["frames"]
    for f in range(1, n + 1):
        t = (f - 1) / fps
        s = pop_scale(t, start, end) * base
        ob.scale = (s, s, s)
        ob.keyframe_insert("scale", frame=f)
        if wobble:
            ob.rotation_euler = (math.pi / 2 + 0.0, wobble * math.sin(t * 2.1), wobble * 0.6 * math.sin(t * 1.3))
            ob.keyframe_insert("rotation_euler", frame=f)


RAINBOW = ["#FF3D7F", "#FF9F1C", "#FFD23F", "#3BCB5C", "#1FA8F0", "#8A4DE8"]


def outlined_text(name, body, size, mat, parent, loc=(0, 0, 0), max_w=None):
    """Readable on-screen text: a bright extruded face plus a dark offset copy behind it."""
    grp = empty(name, loc, parent)
    face = text_object(name + "_face", body, size, size * 0.16, size * 0.045, (0, 0, 0), mat, grp)
    face.rotation_euler = (0, 0, 0)  # camera (HUD) space already faces the viewer
    back = text_object(name + "_back", body, size, size * 0.1, size * 0.09, (size * 0.05, -size * 0.06, -size * 0.12),
                       material("#2B1748", 0.6), grp)
    back.rotation_euler = (0, 0, 0)
    if max_w:
        bpy.context.view_layer.update()
        width = face.dimensions.x
        if width > max_w > 0:
            k = max_w / width
            grp.scale = (k, k, k)
    return grp


def title_card(spec, cam, lens, text, end_card=False):
    w, h = spec["width"], spec["height"]
    root, vw, vh = hud(cam, lens, w, h)
    portrait = h > w
    holder = empty("TitleHolder", (0, vh * (0.25 if not portrait else 0.28), 0), root)
    mat = gradient_material(RAINBOW, "X", emission=0.15, name="TitleRainbow")
    size = vh * (0.17 if not end_card else 0.22)
    outlined_text("Title", _wrap(text, 14 if portrait else 18), size, mat, holder, max_w=vw * 0.88)
    if end_card:
        outlined_text("Subtitle", "See you next time!", size * 0.38, material("#FFFFFF", 0.4, emission=0.3),
                      holder, (0, -size * 0.95, 0), max_w=vw * 0.8)
    fps, n = spec["fps"], spec["frames"]
    for f in range(1, n + 1):
        t = (f - 1) / fps
        s = pop_scale(t, 0.25, None, 0.6)
        holder.scale = (s, s, s)
        holder.rotation_euler = (0.08 * math.sin(t * 1.6), 0.12 * math.sin(t * 1.1), 0.04 * math.sin(t * 2.0))
        holder.keyframe_insert("scale", frame=f)
        holder.keyframe_insert("rotation_euler", frame=f)
    no_shadow(root)


def overlay_items(spec, cam, lens, overlays, rng, ctx):
    """Educational overlays: big numbers / letters / colour words / shape names, plus items to count."""
    if not overlays:
        return
    w, h = spec["width"], spec["height"]
    root, vw, vh = hud(cam, lens, w, h)
    portrait = h > w
    for k, ov in enumerate(overlays):
        start, end = ov.get("start", 0.0), ov.get("end")
        if end is not None and end >= spec["frames"] / spec["fps"] - 0.05:
            end = None
        col = ov.get("color")
        # solid bright colours read better than a gradient on thin glyphs such as "1"
        col = col or ["#FF3D7F", "#FF9F1C", "#1FA8F0", "#3BCB5C", "#8A4DE8"][k % 5]
        tx_mat = material(col, 0.3, emission=0.2, coat=0.5)
        size = vh * 0.22
        y = vh * (0.36 if not portrait else 0.32)
        has_items = bool(ov.get("props"))
        x = (-vw * (0.3 if not portrait else 0.27) if has_items else 0.0)
        holder = empty(f"Overlay_{k}", (x, y, 0), root)
        outlined_text(f"OvText_{k}", ov["text"], size, tx_mat, holder,
                      max_w=vw * (0.35 if has_items else 0.8))
        if ov.get("caption"):
            outlined_text(f"OvCap_{k}", ov["caption"], size * 0.42, material("#FFFFFF", 0.4, emission=0.3), holder,
                          (0, -size * 0.75, 0), max_w=vw * 0.4)
        _key_pop(holder, spec, start, end)
        pr = ov.get("props")
        if pr:
            count = max(1, min(10, int(pr.get("count", 1))))
            origin = (vw * (0.14 if not portrait else 0.12), y, -0.6)
            scale = min(vh * (0.17 if not portrait else 0.1) / 0.8, (vw * 0.5) / (count * 0.75))
            grp = empty(f"OvItems_{k}", origin, root)
            grp.scale = (scale, scale, scale)
            # props are modelled Z-up/facing -Y; map that onto camera space (Y-up/facing +Z)
            grp.rotation_euler = (-math.pi / 2, 0, 0)
            ptype = pr.get("type", "balloons")
            kwargs = dict(count=count, start=start + 0.2, end=end, parent=grp, origin=(0, 0, 0), color=pr.get("color"))
            if ptype == "shapes":
                props.shapes(ctx, rng, shape=pr.get("shape", "star"), start=start + 0.2, end=end, parent=grp, origin=(0, 0, 0))
            elif ptype == "stars":
                props.stars(ctx, rng, **kwargs)
            elif ptype == "fish":
                props.fish(ctx, rng, **kwargs)
            elif ptype == "flowers":
                for i in range(count):
                    fl = props.flower(f"ovfl_{k}_{i}", ((i - (count - 1) / 2) * 0.75, 0, -0.3), props.PALETTE[i % 7], grp)
                    _key_pop(fl, spec, start + 0.2 + i * 0.12, end)
            else:
                props.balloons(ctx, rng, **kwargs)
    no_shadow(root)


# ----------------------------------------------------------------------------- scene
def _positions(n):
    if n == 1:
        return [(0.0, 0.0)]
    if n == 2:
        return [(-0.85, 0.0), (0.85, 0.15)]
    if n == 3:
        return [(0.0, 0.0), (-1.7, 0.35), (1.7, 0.35)]
    return [(-0.8, 0.0), (0.8, 0.0), (-2.4, 0.45), (2.4, 0.45)][:n]


def build_scene(spec: dict):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    util.reset_caches()
    configure_render(spec)
    seed = int(spec.get("seed", 1))
    rng = random.Random(seed * 31 + int(spec.get("index", 0)))
    chars = spec.get("characters", [])
    positions = _positions(len(chars))
    if chars and all(c.get("position") for c in chars):
        positions = [tuple(c["position"]) for c in chars]
    ctx = {"fps": spec["fps"], "frames": spec["frames"], "bpm": spec.get("bpm", 110),
           "global_start": spec.get("global_start", 0.0), "center": 0.0,
           "spread": (max(p[0] for p in positions) - min(p[0] for p in positions)) if positions else 0.0}
    environments.build_environment(spec["environment"], ctx, seed=seed, night=spec.get("night", False))
    rigs = []
    lead_path = None
    sleepers = []
    for i, (c, pos) in enumerate(zip(chars, positions)):
        rig = characters.build_character(c["def"], f"C{i}_{c['def'].get('id', 'x')}", (pos[0], pos[1], 0))
        sc_ctx = {"fps": spec["fps"], "frames": spec["frames"], "bpm": spec.get("bpm", 110),
                  "global_start": spec.get("global_start", 0.0), "speech": spec.get("speech", [])}
        aspec = {"action": c.get("action", "idle"), "expression": c.get("expression", "happy"),
                 "expression_start": c.get("expression_start"), "position": list(pos), "sings": c.get("sings", i == 0)}
        if c.get("segments"):
            aspec["segments"] = c["segments"]
        if "speech" in c:
            aspec["speech"] = c["speech"]
        animation.animate_character(rig, aspec,
                                    sc_ctx, seed=seed + i * 101 + int(spec.get("index", 0)))
        if i == 0 and c.get("action") in ("walk", "run", "enter") and not c.get("segments"):
            lead_path = animation.path_for(c["action"], pos[0], pos[1], pos[0])
        if c.get("action") == "sleep":
            sleepers.append((pos[0], rig["height"]))
        rigs.append(rig)
    for p in spec.get("props", []):
        fn = props.PROP_BUILDERS.get(p.get("type"))
        if fn:
            fn(ctx, rng, rigs=rigs, **{k: v for k, v in p.items() if k != "type"})
    if sleepers:
        props.zzz(ctx, sleepers)
    if spec.get("shots"):
        cam, lens = setup_shots(spec, positions, rigs, lead_path)
    else:
        cam, lens = setup_camera(spec, positions, rigs[0] if rigs else None, lead_path)
    if spec.get("title_card") and spec.get("title"):
        title_card(spec, cam, lens, spec["title"])
    if spec.get("end_card"):
        title_card(spec, cam, lens, spec.get("end_text", "Bye-bye!"), end_card=True)
    overlay_items(spec, cam, lens, spec.get("overlays", []), rng, ctx)
    return cam


def render_scene(spec: dict):
    t0 = time.time()
    emit("scene_start", id=spec["id"], frames=spec["frames"])
    build_scene(spec)
    emit("scene_built", id=spec["id"], seconds=round(time.time() - t0, 2))
    if spec.get("blend_path"):
        os.makedirs(os.path.dirname(spec["blend_path"]), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=spec["blend_path"], copy=True, compress=True)
    out_dir = spec["frames_dir"]
    os.makedirs(out_dir, exist_ok=True)
    sc = bpy.context.scene
    sc.render.filepath = os.path.join(out_dir, "f_")
    existing = len([f for f in os.listdir(out_dir) if f.endswith((".jpg", ".png"))])
    if existing < spec["frames"]:
        pause_file, chunk = spec.get("pause_file"), int(spec.get("checkpoint_frames") or 0)
        if pause_file and chunk > 0:
            # Stage 3 safe pause: render in short frame ranges (same frames, same settings - measured
            # 47/48 frames pixel-identical, the last at 83 dB PSNR; ~1 s overhead per range). Between ranges a
            # pause request (flag file written by the app's resource monitor) stops cleanly: every written frame
            # is complete and is kept; the resumed run skips existing frames (use_overwrite = False).
            ext = ".png" if spec.get("frame_format") == "PNG" else ".jpg"
            end = sc.frame_end
            try:
                for f0 in range(1, end + 1, chunk):
                    f1 = min(end, f0 + chunk - 1)
                    if all(os.path.exists(os.path.join(out_dir, f"f_{n:04d}{ext}")) for n in range(f0, f1 + 1)):
                        continue
                    sc.frame_start, sc.frame_end = f0, f1
                    bpy.ops.render.render(animation=True)
                    if f1 < end and os.path.exists(pause_file):
                        done = len([f for f in os.listdir(out_dir) if f.endswith(ext)])
                        emit("paused", id=spec["id"], frames_done=done, frames=spec["frames"],
                             seconds=round(time.time() - t0, 2))
                        return "paused"
            finally:
                sc.frame_start, sc.frame_end = 1, end
        else:
            bpy.ops.render.render(animation=True)
    th = spec.get("thumbnail")
    if th:
        sc.frame_set(int(th.get("frame", max(1, spec["frames"] - 2))))
        sc.render.resolution_x, sc.render.resolution_y = int(th["width"]), int(th["height"])
        if sc.render.engine == "BLENDER_EEVEE":
            sc.eevee.taa_render_samples = max(16, sc.eevee.taa_render_samples)
        sc.render.filepath = th["path"]
        sc.render.image_settings.file_format = "JPEG"      # the thumbnail is always a .jpg
        sc.render.image_settings.quality = 92
        sc.render.use_overwrite = True
        bpy.ops.render.render(write_still=True)
    emit("scene_done", id=spec["id"], seconds=round(time.time() - t0, 2))


# ----------------------------------------------------------------------------- previews
def studio(spec):
    environments.setup_world("#8FCBFF", "#FFE3F0", 0.7)
    environments.sun_light(2.6, "#FFF4E0", 50, -30, 10)
    environments.point_light((-2.5, -3, 3), 120, "#FFE7F2", 1.5)
    environments.cylinder("Floor", 30, 0.2, (0, 0, -0.1), (0, 0, 0), (1, 1, 1),
                          environments.ground_material("#FFB8D9", 0.06, 1.0), None, seg=64, smooth=False)


def render_character_preview(spec):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    util.reset_caches()
    configure_render(dict(spec, frames=1))
    studio(spec)
    rig = characters.build_character(spec["def"], "P", (0, 0, 0))
    animation.static_pose(rig, spec.get("pose", "wave"), 0.9, expression="excited")
    h = rig["height"]
    cam_data = bpy.data.cameras.new("Camera")
    cam_data.lens = 50
    cam = bpy.data.objects.new("Camera", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    d = 2.0 + h * 1.25
    cam.location = (d * 0.38, -d, h * 0.6 + 0.35)
    tgt = empty("T", (0, 0, h * 0.5))
    con = cam.constraints.new("TRACK_TO")
    con.target = tgt
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"
    sc = bpy.context.scene
    sc.render.filepath = spec["path"]
    sc.render.image_settings.file_format = "PNG"
    sc.render.use_overwrite = True
    bpy.ops.render.render(write_still=True)
    emit("preview_done", path=spec["path"])


def render_environment_preview(spec):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    util.reset_caches()
    configure_render(dict(spec, frames=1))
    ctx = {"fps": 12, "frames": 1, "bpm": 110, "global_start": 0.0, "center": 0.0, "spread": 0.0}
    environments.build_environment(spec["environment"], ctx, seed=3, night=spec.get("night", False))
    cam_data = bpy.data.cameras.new("Camera")
    cam_data.lens = 28
    cam = bpy.data.objects.new("Camera", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cam.location = (0, -10, 3.0)
    tgt = empty("T", (0, 2, 1.6))
    con = cam.constraints.new("TRACK_TO")
    con.target = tgt
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"
    sc = bpy.context.scene
    sc.render.filepath = spec["path"]
    sc.render.image_settings.file_format = "PNG"
    sc.render.use_overwrite = True
    bpy.ops.render.render(write_still=True)
    emit("preview_done", path=spec["path"])


def probe(spec):
    """Tiny render used to detect a working render engine on this machine."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    util.reset_caches()
    engine = configure_render(dict(spec, frames=1, width=96, height=54))
    environments.setup_world("#88CCFF", "#FFFFFF")
    environments.sun_light()
    util.sphere("S", 0.5, (0, 0, 0.5), mat=material("#FF5C8A"))
    cam_data = bpy.data.cameras.new("Camera")
    cam = bpy.data.objects.new("Camera", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cam.location = (0, -4, 1.0)
    cam.rotation_euler = (math.radians(85), 0, 0)
    sc = bpy.context.scene
    sc.render.filepath = spec["path"]
    sc.render.image_settings.file_format = "PNG"
    sc.render.use_overwrite = True
    t = time.time()
    bpy.ops.render.render(write_still=True)
    emit("probe_done", engine=engine, seconds=round(time.time() - t, 2),
         gpu=bpy.app.build_platform.decode() if isinstance(bpy.app.build_platform, bytes) else str(bpy.app.build_platform))
