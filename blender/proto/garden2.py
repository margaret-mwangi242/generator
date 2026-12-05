"""Stream garden for the bunny demo: the prototype garden plus a running stream, reeds, bank stones,
a carrot patch, swaying flowers and several butterflies."""
from __future__ import annotations

import math
import random

import bmesh
import bpy
import numpy as np
from mathutils import Vector

from . import garden as G, mats as M
from .lily import link_obj, mesh_obj, subsurf
from .mats import hex_rgb, link


def stream_y(x):
    return 1.35 + 0.28 * math.sin(0.45 * x + 0.6)


STREAM_W = 0.55


def carve(ground):
    for v in ground.data.vertices:
        d = abs(v.co.y - stream_y(v.co.x))
        if d < STREAM_W + 0.35:
            k = max(0.0, 1 - (d / (STREAM_W + 0.35)) ** 2)
            v.co.z -= 0.16 * k


def water(coll, frames, fps):
    verts, faces = [], []
    xs = np.arange(-14, 14.01, 0.25)
    for i, x in enumerate(xs):
        y = stream_y(x)
        verts += [(x, y - STREAM_W, -0.055), (x, y + STREAM_W, -0.055)]
        if i:
            a = 2 * (i - 1)
            faces.append((a, a + 2, a + 3, a + 1))
    m = M.principled("Water", "#2E7F8C", rough=0.03, spec=0.8, coat=0.4)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.0, 3.0, 1.0)
    link(nt, tc, "Object", mp, "Vector")
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = 5.0
    n.inputs["Detail"].default_value = 4.0
    link(nt, mp, "Vector", n, "Vector")
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    link(nt, n, "Fac", bump, "Height")
    link(nt, bump, "Normal", b, "Normal")
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.35
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = hex_rgb("#245F6B")
    mix.inputs["B"].default_value = hex_rgb("#9CC9D3")
    link(nt, lw, "Facing", mix, "Factor")
    link(nt, mix, "Result", b, "Base Color")
    # flowing: slide the ripple pattern downstream (+X) over time
    for f, x in ((1, 0.0), (frames, 0.9 * frames / fps)):
        mp.inputs["Location"].default_value = (x, 0.0, 0.0)
        mp.inputs["Location"].keyframe_insert("default_value", frame=f)
    act = nt.animation_data.action if nt.animation_data else None
    if act:
        for fc in getattr(act, "fcurves", []):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
    return mesh_obj("Stream", verts, faces, m, coll)


def linear_keys(idb):
    """Make all keyframes of an ID linear (works with Blender 5 layered actions and older ones)."""
    ad = getattr(idb, "animation_data", None)
    if not ad or not ad.action:
        return
    act = ad.action
    fcs = list(getattr(act, "fcurves", None) or [])
    if not fcs:
        for layer in getattr(act, "layers", []):
            for strip in layer.strips:
                for cb in getattr(strip, "channelbags", []):
                    fcs += list(cb.fcurves)
    for fc in fcs:
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"


WATER_Z = -0.055
WATER_HALF = 0.74          # wider than the grass-free channel so the water edge sinks under the banks


def streambed(ground):
    """Pebbly sand/mud colour along the channel (seen through the water), via a vertex attribute
    mixed into the existing ground shader before its haze."""
    me = ground.data
    at = me.attributes.get("streambed") or me.attributes.new("streambed", "FLOAT", "POINT")
    for v in me.vertices:
        d = abs(v.co.y - stream_y(v.co.x))
        at.data[v.index].value = max(0.0, min(1.0, (WATER_HALF + 0.05 - d) / 0.25))
    m = ground.active_material
    nt = m.node_tree
    mix = next(n for n in nt.nodes if n.type == "MIX" and n.inputs["A"].is_linked
               and n.inputs["A"].links[0].from_node.type == "VALTORGB")
    src = mix.inputs["A"].links[0].from_socket
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "streambed"
    tc = nt.nodes.new("ShaderNodeTexCoord")
    vor = nt.nodes.new("ShaderNodeTexVoronoi")              # pebbles
    vor.inputs["Scale"].default_value = 22.0
    link(nt, tc, "Object", vor, "Vector")
    pr = nt.nodes.new("ShaderNodeValToRGB")
    pr.color_ramp.elements[0].color = hex_rgb("#6B5A43")
    pr.color_ramp.elements[1].color = hex_rgb("#A39274")
    link(nt, vor, "Distance", pr, "Fac")
    bed = nt.nodes.new("ShaderNodeMix")
    bed.data_type = "RGBA"
    nt.links.new(src, bed.inputs["A"])
    link(nt, pr, "Color", bed, "B")
    link(nt, attr, "Fac", bed, "Factor")
    nt.links.new(bed.outputs["Result"], mix.inputs["A"])


def water2(coll, frames, fps):
    """Flowing stream: finely divided surface with real animated ripples (two drifting Displace
    layers), two scrolling ripple-normal layers for moving highlights, IOR-based reflections of the
    banks/sky (screen-space ray tracing) and partial transmission with refraction, so the pebbly bed
    shows through, wobbling. Deeper/greener tint in the middle, clearer at the edges."""
    verts, faces = [], []
    xs = np.arange(-13, 13.01, 0.07)
    ac = 12                                               # segments across
    for i, x in enumerate(xs):
        y0 = stream_y(x)
        for j in range(ac + 1):
            v = -1 + 2 * j / ac
            verts.append((x, y0 + v * WATER_HALF, WATER_Z))
        if i:
            a, b = (i - 1) * (ac + 1), i * (ac + 1)
            for j in range(ac):
                faces.append((a + j, b + j, b + j + 1, a + j + 1))
    m = M.principled("Water2", "#1F5752", rough=0.035)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["IOR"].default_value = 1.333
    b.inputs["Transmission Weight"].default_value = 0.72
    try:
        m.use_raytrace_refraction = True
        m.surface_render_method = "DITHERED"
        m.refraction_depth = 0.08
    except AttributeError:
        pass
    tc = nt.nodes.new("ShaderNodeTexCoord")

    def ripple_layer(scale, stretch, speed, drift_y, strength):
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1.0 / stretch, 1.0, 1.0)
        link(nt, tc, "Object", mp, "Vector")
        n = nt.nodes.new("ShaderNodeTexNoise")
        n.noise_dimensions = "4D"
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = 3.0
        n.inputs["Roughness"].default_value = 0.55
        link(nt, mp, "Vector", n, "Vector")
        for f, k in ((1, 0.0), (frames, 1.0)):            # slide downstream + slowly evolve (W)
            mp.inputs["Location"].default_value = (-speed * k * frames / fps, -drift_y * k * frames / fps, 0.0)
            mp.inputs["Location"].keyframe_insert("default_value", frame=f)
            n.inputs["W"].default_value = 0.35 * k * frames / fps
            n.inputs["W"].keyframe_insert("default_value", frame=f)
        bp = nt.nodes.new("ShaderNodeBump")
        bp.inputs["Strength"].default_value = strength
        bp.inputs["Distance"].default_value = 0.02
        link(nt, n, "Fac", bp, "Height")
        return bp

    big = ripple_layer(3.2, 2.2, 0.38, 0.03, 0.55)          # long flowing swells
    small = ripple_layer(14.0, 1.4, 0.55, -0.06, 0.35)      # fine ripples, a bit faster
    link(nt, big, "Normal", small, "Normal")                 # chain: both layers perturb the normal
    link(nt, small, "Normal", b, "Normal")
    # tint: deeper and greener in the middle, clearer near the banks
    sep = nt.nodes.new("ShaderNodeAttribute")
    sep.attribute_name = "across"
    cr = nt.nodes.new("ShaderNodeValToRGB")
    cr.color_ramp.elements[0].color = hex_rgb("#163F3E")
    cr.color_ramp.elements[1].color = hex_rgb("#5E8A6A")
    cr.color_ramp.elements[1].position = 0.95
    link(nt, sep, "Fac", cr, "Fac")
    link(nt, cr, "Color", b, "Base Color")
    tr = nt.nodes.new("ShaderNodeMapRange")                 # clearer (more transmission) at the edges
    tr.inputs["From Min"].default_value, tr.inputs["From Max"].default_value = 0.0, 1.0
    tr.inputs["To Min"].default_value, tr.inputs["To Max"].default_value = 0.6, 0.88
    link(nt, sep, "Fac", tr, "Value")
    link(nt, tr, "Result", b, "Transmission Weight")
    linear_keys(nt)
    ob = mesh_obj("Stream2", verts, faces, m, coll)
    at = ob.data.attributes.new("across", "FLOAT", "POINT")
    for k in range(len(verts)):
        j = k % (ac + 1)
        at.data[k].value = abs(-1 + 2 * j / ac)
    ob.data.shade_smooth()
    # real surface movement: two drifting displacement layers (small, so the banks still hide the edge)
    for name, size, amp, speed, dy in (("RippleA", 0.45, 0.010, 0.38, 0.05), ("RippleB", 0.16, 0.004, 0.6, -0.08)):
        tx = bpy.data.textures.new(name, "CLOUDS")
        tx.noise_scale = size
        tx.noise_depth = 1
        em = bpy.data.objects.new(name + "_drift", None)
        link_obj(em, coll)
        for f, k in ((1, 0.0), (frames, 1.0)):
            em.location = (speed * k * frames / fps, dy * k * frames / fps, 0.0)
            em.keyframe_insert("location", frame=f)
        linear_keys(em)
        dm = ob.modifiers.new(name, "DISPLACE")
        dm.texture = tx
        dm.texture_coords = "OBJECT"
        dm.texture_coords_object = em
        dm.direction = "Z"
        dm.mid_level = 0.5
        dm.strength = amp * 2
    return ob


def bank_stones(coll, rng):
    sm = M.principled("BankStone", "#9E978C", rough=0.7)
    for k in range(70):
        x = rng.uniform(-9, 9)
        side = rng.choice((-1, 1))
        y = stream_y(x) + side * (STREAM_W + rng.uniform(-0.08, 0.15))
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)
        for v in bm.verts:
            v.co *= 1 + 0.15 * math.sin(v.co.x * 5 + k) * math.cos(v.co.y * 4 + k)
        me = bpy.data.meshes.new("bstone")
        bm.to_mesh(me)
        bm.free()
        me.shade_smooth()
        me.materials.append(sm)
        o = bpy.data.objects.new("bstone", me)
        s = rng.uniform(0.05, 0.14)
        o.scale = (s * 1.3, s, s * 0.6)
        o.location = (x, y, -0.04)
        o.rotation_euler = (0, 0, rng.uniform(0, 3))
        link_obj(o, coll)


def reeds(coll, rng, frames, fps):
    m = M.principled("Reed", "#5C8A3A", rough=0.6, sss=0.1)
    tip = M.principled("ReedTip", "#7A4E2C", rough=0.7)
    obs = []
    for k in range(40):
        x = rng.uniform(-9, 9)
        y = stream_y(x) + rng.choice((-1, 1)) * (STREAM_W + rng.uniform(0.0, 0.2))
        h = rng.uniform(0.45, 0.8)
        cu = bpy.data.curves.new("reed", "CURVE")
        cu.dimensions = "3D"
        cu.bevel_depth = 0.006
        sp = cu.splines.new("BEZIER")
        sp.bezier_points.add(1)
        lean = rng.uniform(-0.1, 0.1)
        for bp, p in zip(sp.bezier_points, [(0, 0, 0), (lean, 0, h)]):
            bp.co = p
            bp.handle_left_type = bp.handle_right_type = "AUTO"
            bp.radius = 1.0
        cu.materials.append(m)
        o = bpy.data.objects.new("reed", cu)
        o.location = (x, y, -0.03)
        link_obj(o, coll)
        if k % 3 == 0:
            bm = bmesh.new()
            bmesh.ops.create_uvsphere(bm, u_segments=10, v_segments=6, radius=1.0)
            me = bpy.data.meshes.new("cattail")
            bm.to_mesh(me)
            bm.free()
            me.shade_smooth()
            me.materials.append(tip)
            ct = bpy.data.objects.new("cattail", me)
            ct.scale = (0.014, 0.014, 0.05)
            ct.location = (lean, 0, h)
            link_obj(ct, coll)
            ct.parent = o
        ph = rng.uniform(0, 6)
        for f in range(1, frames + 1, 6):
            t = f / fps
            o.rotation_euler = (0.05 * math.sin(2 * math.pi * t / 2.2 + ph), 0.04 * math.sin(2 * math.pi * t / 3.1 + ph), 0)
            o.keyframe_insert("rotation_euler", frame=f)
        obs.append(o)
    return obs


def carrots(coll, rng, origin=(4.6, 0.3)):
    leaf_m = M.principled("CarrotLeaf", "#4E9A2E", rough=0.55, sss=0.15)
    top_m = M.principled("CarrotTop", "#F07A1E", rough=0.5)
    soil = M.principled("Soil", "#6E4B32", rough=0.95)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    me = bpy.data.meshes.new("bed")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(soil)
    bed = bpy.data.objects.new("CarrotBed", me)
    bed.scale = (1.6, 1.1, 0.08)
    bed.location = (origin[0], origin[1] + 0.2, 0.0)
    bed.modifiers.new("Bevel", "BEVEL").width = 0.03
    link_obj(bed, coll)
    for i in range(6):
        for j in range(4):
            x = origin[0] - 0.65 + i * 0.26 + rng.uniform(-0.03, 0.03)
            y = origin[1] - 0.25 + j * 0.3 + rng.uniform(-0.03, 0.03)
            bm = bmesh.new()
            bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=1.0)
            me = bpy.data.meshes.new("ctop")
            bm.to_mesh(me)
            bm.free()
            me.shade_smooth()
            me.materials.append(top_m)
            c = bpy.data.objects.new("ctop", me)
            c.scale = (0.035, 0.035, 0.03)
            c.location = (x, y, 0.045)
            link_obj(c, coll)
            for k in range(5):
                a = 2 * math.pi * k / 5 + rng.uniform(-0.3, 0.3)
                cu = bpy.data.curves.new("cleaf", "CURVE")
                cu.dimensions = "3D"
                cu.bevel_depth = 0.004
                sp = cu.splines.new("BEZIER")
                sp.bezier_points.add(2)
                for bp, (r, z) in zip(sp.bezier_points, [(0, 0), (0.03, 0.09), (0.07, 0.15)]):
                    bp.co = (math.cos(a) * r, math.sin(a) * r, z)
                    bp.handle_left_type = bp.handle_right_type = "AUTO"
                    bp.radius = 1.0 - 0.5 * z / 0.15
                cu.materials.append(leaf_m)
                lf = bpy.data.objects.new("cleaf", cu)
                lf.location = (x, y, 0.06)
                link_obj(lf, coll)


def flower_sway(flowers, frames, fps):
    for k, fc in enumerate(flowers):
        for o in fc.objects:
            if o.parent is None:
                base = o.rotation_euler.copy()
                for f in range(1, frames + 1, 6):
                    t = f / fps
                    o.rotation_euler = (base.x + 0.08 * math.sin(2 * math.pi * t / 2.4 + k), base.y,
                                        base.z + 0.06 * math.sin(2 * math.pi * t / 1.9 + k))
                    o.keyframe_insert("rotation_euler", frame=f)


def butterflies(coll, frames, fps, rng, n=3):
    cols = ["#F3A23A", "#7FB7F0", "#F37FB0"]
    for i in range(n):
        body, wings = G.butterfly(coll, cols[i % len(cols)], f"Bfly{i}")
        cx, cy, cz = rng.uniform(-2.5, 2.5), rng.uniform(0.6, 2.2), rng.uniform(0.6, 1.1)
        ph = rng.uniform(0, 6)
        rx, ry = rng.uniform(0.8, 1.6), rng.uniform(0.4, 0.9)
        prev = None
        for f in range(1, frames + 1):
            t = f / fps
            p = Vector((cx + rx * math.sin(0.55 * t + ph) + 0.25 * math.sin(1.7 * t + ph),
                        cy + ry * math.sin(0.8 * t + 2 * ph), cz + 0.18 * math.sin(2.3 * t + ph) + 0.05 * math.sin(9 * t)))
            body.location = p
            if prev is not None:
                d = p - prev
                body.rotation_euler = (0, 0, math.atan2(d.x, -d.y) + math.pi)
            prev = p.copy()
            body.keyframe_insert("location", frame=f)
            body.keyframe_insert("rotation_euler", frame=f)
            flap = 0.15 + 1.05 * abs(math.sin(2 * math.pi * 7.0 * t + ph))
            for s, w in zip((1, -1), wings):
                w.rotation_euler = (0, -s * flap, 0)
                w.keyframe_insert("rotation_euler", frame=f)


def backdrop(g, rng):
    """Trees and bushes beyond the carrot patch (+X), so reverse angles and the exit shot have a garden
    behind the characters instead of open lawn and sky."""
    lib = bpy.data.collections["GardenLib"]
    leaf_ob = bpy.data.objects["Leaf"]
    coll = g["coll"]
    for i, (x, y, h, c) in enumerate([(8.2, -1.3, 3.4, 1.4), (9.7, 2.7, 3.8, 1.5), (11.5, -3.6, 4.2, 1.7)]):
        g["trees"].append(G.tree(coll, lib, leaf_ob, (x, y, 0), rng, height=h, crown=c, name=f"TreeBk{i}"))
    for i, (x, y, s) in enumerate([(6.8, -2.1, 0.75), (7.3, -0.2, 0.6), (6.9, 3.0, 0.7), (10.4, -0.6, 0.9),
                                   (5.8, -3.3, 0.8), (8.6, 3.6, 0.8)]):
        g["bushes"].append(G.bush(coll, leaf_ob, (x, y, 0.25), s, 40 + i))


def build(frames, fps, seed=11, water_v=1):
    """water_v=1: the baseline flat stream; 2: flowing 3D water with a visible streambed."""
    rng = random.Random(seed)
    orig_ground = G.ground

    def ground_with_stream(coll, r):
        g = orig_ground(coll, r)
        carve(g)
        return g

    G.ground = ground_with_stream
    try:
        g = G.build_garden(rng)
    finally:
        G.ground = orig_ground
    # no grass / flowers in the water: zero density along the stream
    gr = g["ground"]
    for vg_name in ("grass", "flowers"):
        vg = gr.vertex_groups[vg_name]
        for v in gr.data.vertices:
            if abs(v.co.y - stream_y(v.co.x)) < (STREAM_W + 0.05 if water_v < 2 else WATER_HALF - 0.04):
                vg.add([v.index], 0.0, "REPLACE")
    if water_v >= 2:
        backdrop(g, random.Random(23))
    G.animate_wind(g, frames, fps)
    if water_v >= 2:
        streambed(gr)
        water2(g["coll"], frames, fps)
    else:
        water(g["coll"], frames, fps)
    bank_stones(g["coll"], rng)
    reeds(g["coll"], rng, frames, fps)
    carrots(g["coll"], rng)
    flower_sway(g["flowers"], frames, fps)
    butterflies(g["coll"], frames, fps, rng)
    return g
