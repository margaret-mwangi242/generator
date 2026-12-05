"""A detailed garden for the prototype: layered foreground / middle ground / background.

Efficiency on an Intel UHD 620: everything repeated (grass clumps, flowers, leaves, stones) is an
instance of one small mesh via particle systems, distant objects are simple shapes with an
'aerial perspective' shader (they fade into the sky colour with distance), wind is cheap
keyframed rotation / deform modifiers.
"""
from __future__ import annotations

import math
import random

import bmesh
import bpy
import numpy as np
from mathutils import Vector

from . import mats as M
from .lily import link_obj, mesh_obj, subsurf
from .mats import hex_rgb, link

HAZE = "#BFD6EA"


def collection(name):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def hidden_collection(name):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    c.hide_render = True
    c.hide_viewport = True
    return c


def haze_material(name, color, rough=0.8, start=8.0, end=70.0, strength=0.85, sss=0.0):
    """Principled material that blends towards the haze colour with camera distance."""
    m = M.principled(name, color, rough=rough, sss=sss)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    cam = nt.nodes.new("ShaderNodeCameraData")
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = start
    mr.inputs["From Max"].default_value = end
    mr.inputs["To Max"].default_value = strength
    link(nt, cam, "View Distance", mr, "Value")
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = hex_rgb(color)
    mix.inputs["B"].default_value = hex_rgb(HAZE)
    link(nt, mr, "Result", mix, "Factor")
    link(nt, mix, "Result", b, "Base Color")
    em = mix.outputs["Result"]
    nt.links.new(em, b.inputs["Emission Color"])
    link(nt, mr, "Result", b, "Emission Strength")
    return m


def ground(coll, rng):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=120, y_segments=120, size=40.0)
    for v in bm.verts:
        x, y = v.co.x, v.co.y
        v.co.z = 0.18 * math.sin(x * 0.21 + 1.3) * math.sin(y * 0.17) + 0.08 * math.sin(x * 0.6 + y * 0.4)
        # keep the acting area flat
        flat = math.exp(-((x / 9.0) ** 4 + ((y - 0.3) / 3.4) ** 4))
        v.co.z *= (1 - flat)
        if y > 12:
            v.co.z += (y - 12) * 0.09
    me = bpy.data.meshes.new("Garden_ground")
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    ob = bpy.data.objects.new("Garden_ground", me)
    link_obj(ob, coll)
    m = M.principled("Garden_soil", "#5E8E3A", rough=0.9)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n1 = nt.nodes.new("ShaderNodeTexNoise")
    n1.inputs["Scale"].default_value = 0.35
    n1.inputs["Detail"].default_value = 6.0
    link(nt, tc, "Object", n1, "Vector")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = hex_rgb("#3F6E25")
    ramp.color_ramp.elements[1].color = hex_rgb("#8DB04E")
    link(nt, n1, "Fac", ramp, "Fac")
    cam = nt.nodes.new("ShaderNodeCameraData")
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 10.0
    mr.inputs["From Max"].default_value = 60.0
    mr.inputs["To Max"].default_value = 0.7
    link(nt, cam, "View Distance", mr, "Value")
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    link(nt, ramp, "Color", mix, "A")
    mix.inputs["B"].default_value = hex_rgb(HAZE)
    link(nt, mr, "Result", mix, "Factor")
    link(nt, mix, "Result", b, "Base Color")
    me.materials.append(m)
    return ob


def grass_clump(lib):
    """A clump of 7 curved, tapered blades (one mesh, instanced thousands of times)."""
    rng = random.Random(4)
    verts, faces = [], []
    for k in range(7):
        a = rng.uniform(0, 2 * math.pi)
        h = rng.uniform(0.10, 0.20)
        lean = rng.uniform(0.15, 0.45)
        w = rng.uniform(0.008, 0.012)
        ox, oy = rng.uniform(-0.02, 0.02), rng.uniform(-0.02, 0.02)
        dx, dy = math.cos(a), math.sin(a)
        px, py = -dy, dx
        base = len(verts)
        seg = 4
        for i in range(seg + 1):
            t = i / seg
            cx = ox + dx * lean * h * t * t
            cy = oy + dy * lean * h * t * t
            cz = h * t
            ww = w * (1 - t * 0.95)
            verts += [(cx - px * ww, cy - py * ww, cz), (cx + px * ww, cy + py * ww, cz)]
        for i in range(seg):
            a0 = base + 2 * i
            faces.append((a0, a0 + 1, a0 + 3, a0 + 2))
    m = M.principled("Garden_grass", "#5C9A35", rough=0.55, sss=0.15, sss_radius=(0.4, 1.0, 0.2))
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    link(nt, tc, "Object", sep, "Vector")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = hex_rgb("#2F5A1C")
    ramp.color_ramp.elements[1].position = 0.18
    ramp.color_ramp.elements[1].color = hex_rgb("#9CC75A")
    link(nt, sep, "Z", ramp, "Fac")
    link(nt, ramp, "Color", b, "Base Color")
    verts = [(z, y, -x) for (x, y, z) in verts]          # up -> +X (particle instance axis)
    ob = mesh_obj("GrassClump", verts, faces, m, lib)
    return ob


def flower(lib, name, petal_col, center_col="#F6C945", petals=6, size=1.0):
    """A small daisy-like flower on a stem."""
    bm = bmesh.new()
    pm = M.principled(f"{name}_petal", petal_col, rough=0.45, sss=0.35, sss_radius=(1, 0.6, 0.6))
    cm = M.principled(f"{name}_center", center_col, rough=0.6)
    sm = M.principled(f"{name}_stem", "#4E8A2E", rough=0.6)
    obs = []
    stem_h = 0.20 * size
    cu = bpy.data.curves.new(f"{name}_stem", "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = 0.0025 * size
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(1)
    for bp, p in zip(sp.bezier_points, [(0, 0, 0), (0.02 * size, 0, stem_h)]):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    cu.materials.append(sm)
    st = bpy.data.objects.new(f"{name}_stem", cu)
    link_obj(st, lib)
    verts, faces = [], []
    for k in range(petals):
        a = 2 * math.pi * k / petals
        ca, sa = math.cos(a), math.sin(a)
        L, W = 0.035 * size, 0.012 * size
        base = len(verts)
        ring = [(0.004, 0), (L * 0.35, W), (L * 0.8, W * 0.8), (L, 0), (L * 0.8, -W * 0.8), (L * 0.35, -W)]
        for (u, v) in ring:
            z = stem_h + 0.004 * (u / L) ** 2 * size * 3
            verts.append((0.02 * size + u * ca - v * sa, u * sa + v * ca, z))
        faces.append(tuple(range(base, base + 6)))
    pet = mesh_obj(f"{name}_petals", verts, faces, pm, lib)
    pet.modifiers.new("Solid", "SOLIDIFY").thickness = 0.0015
    subsurf(pet, 1, 1)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=0.009 * size)
    me = bpy.data.meshes.new(f"{name}_ctr")
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    me.materials.append(cm)
    ctr = bpy.data.objects.new(f"{name}_ctr", me)
    ctr.location = (0.02 * size, 0, stem_h + 0.004)
    ctr.scale = (1, 1, 0.6)
    link_obj(ctr, lib)
    # join into one object for instancing
    for o in (pet, ctr):
        o.parent = st
    st.rotation_euler = (0, math.pi / 2, 0)              # up -> +X (particle instance axis)
    fc = bpy.data.collections.new(f"{name}_coll")
    for o in (st, pet, ctr):
        for c in o.users_collection:
            c.objects.unlink(o)
        fc.objects.link(o)
    return fc


def leaf(lib):
    """Single leaf card with a midrib fold, two-tone, slightly translucent."""
    verts = [(0, 0, 0), (0.025, 0.012, 0.003), (0.05, 0.0, 0.006), (0.025, -0.012, 0.003), (0.025, 0, 0.0)]
    faces = [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
    m = M.principled("Garden_leaf", "#4F8F33", rough=0.5, sss=0.25, sss_radius=(0.5, 1.0, 0.3))
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = hex_rgb("#2E6A24")
    ramp.color_ramp.elements[1].color = hex_rgb("#8CBF45")
    link(nt, oi, "Random", ramp, "Fac")
    link(nt, ramp, "Color", b, "Base Color")
    ob = mesh_obj("Leaf", verts, faces, m, lib)
    return ob


def scatter(target, inst, count, seed, size=1.0, size_rand=0.4, collection=None, rot_rand=1.0, emit_from="FACE",
            vgroup=None, phase_rand=1.0):
    ps_mod = target.modifiers.new(f"ps_{inst.name if inst else collection.name}", "PARTICLE_SYSTEM")
    ps = ps_mod.particle_system
    st = ps.settings
    st.type = "HAIR"
    st.use_advanced_hair = True
    st.count = count
    st.hair_length = 1.0
    st.emit_from = emit_from
    st.use_emit_random = True
    st.distribution = "RAND"
    st.render_type = "COLLECTION" if collection else "OBJECT"
    if collection:
        st.instance_collection = collection
        st.use_collection_pick_random = True
    else:
        st.instance_object = inst
    st.particle_size = size
    st.size_random = size_rand
    st.use_rotations = True
    st.rotation_mode = "NOR"
    st.rotation_factor_random = rot_rand * 0.15
    st.phase_factor_random = phase_rand * 2.0
    st.use_rotation_instance = False
    ps.seed = seed
    if vgroup:
        ps.vertex_group_density = vgroup
    return ps


def tree(coll, lib, leaf_ob, loc, rng, height=3.2, crown=1.3, name="Tree"):
    """Trunk + branches (skin modifier) and a crown of a few thousand instanced leaves."""
    bark = M.principled(f"{name}_bark", "#6B4A32", rough=0.85)
    nt = bark.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (8, 8, 1.2)
    link(nt, tc, "Object", mp, "Vector")
    wv = nt.nodes.new("ShaderNodeTexNoise")
    wv.inputs["Scale"].default_value = 6.0
    wv.inputs["Detail"].default_value = 8.0
    link(nt, mp, "Vector", wv, "Vector")
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.6
    link(nt, wv, "Fac", bump, "Height")
    link(nt, bump, "Normal", b, "Normal")
    verts, edges, radii = [(0, 0, 0)], [], [(0.16, 0.16)]
    trunk_top = height * 0.55
    for i in range(1, 5):
        t = i / 4
        verts.append((0.05 * math.sin(t * 3), 0.04 * math.cos(t * 2), trunk_top * t))
        radii.append((0.15 - 0.07 * t,) * 2)
        edges.append((i - 1, i))
    top = len(verts) - 1
    for k in range(5):
        a = 2 * math.pi * k / 5 + rng.uniform(-0.3, 0.3)
        mid = (math.cos(a) * crown * 0.35, math.sin(a) * crown * 0.35, trunk_top + crown * 0.35)
        tip = (math.cos(a) * crown * 0.7, math.sin(a) * crown * 0.7, trunk_top + crown * 0.75)
        verts += [mid, tip]
        radii += [(0.05, 0.05), (0.02, 0.02)]
        edges += [(top, len(verts) - 2), (len(verts) - 2, len(verts) - 1)]
    me = bpy.data.meshes.new(f"{name}_wood")
    me.from_pydata(verts, edges, [])
    wood = bpy.data.objects.new(f"{name}_wood", me)
    link_obj(wood, coll)
    sk = wood.modifiers.new("Skin", "SKIN")
    for i, r in enumerate(radii):
        me.skin_vertices[0].data[i].radius = r
    me.skin_vertices[0].data[0].use_root = True
    ss = wood.modifiers.new("Sub", "SUBSURF")
    ss.levels = ss.render_levels = 2
    me.materials.append(bark)
    wood.location = loc
    # crown volume: a few lumpy blobs that emit leaves from their surface
    crown_obs = []
    for k in range(5):
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)
        for v in bm.verts:
            v.co *= 1 + 0.18 * math.sin(v.co.x * 5 + k) * math.sin(v.co.y * 4) * math.sin(v.co.z * 3 + k)
        me2 = bpy.data.meshes.new(f"{name}_crown{k}")
        bm.to_mesh(me2)
        bm.free()
        cm = haze_material(f"{name}_crownm{k}", "#24481A", rough=0.9, start=15, end=80, strength=0.6)
        me2.materials.append(cm)
        me2.shade_smooth()
        co = bpy.data.objects.new(f"{name}_crown{k}", me2)
        a = 2 * math.pi * k / 5
        r = crown * (0.75 if k else 0.0)
        co.location = (loc[0] + math.cos(a) * r * 0.55, loc[1] + math.sin(a) * r * 0.55,
                       loc[2] + trunk_top + crown * (0.95 if k else 1.25))
        s = crown * (0.62 if k else 0.8)
        co.scale = (s, s, s * 0.82)
        link_obj(co, coll)
        scatter(co, leaf_ob, 2600, k + 7, size=3.2, size_rand=0.5)
        crown_obs.append(co)
    return wood, crown_obs


def fence(coll, x0, x1, y, rng):
    wood = M.principled("Fence_wood", "#E9DDC6", rough=0.7)
    obs = []
    x = x0
    while x <= x1:
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        for v in bm.verts:
            if v.co.z > 0.4:
                v.co.x *= 0.4 if v.co.z > 0.45 else 1.0
        me = bpy.data.meshes.new("picket")
        bm.to_mesh(me)
        bm.free()
        me.materials.append(wood)
        p = bpy.data.objects.new("picket", me)
        p.scale = (0.07, 0.025, 0.75)
        p.location = (x, y, 0.37)
        p.rotation_euler = (rng.uniform(-0.03, 0.03), rng.uniform(-0.04, 0.04), 0)
        bv = p.modifiers.new("Bevel", "BEVEL")
        bv.width = 0.01
        bv.segments = 2
        link_obj(p, coll)
        obs.append(p)
        x += 0.16
    for z in (0.25, 0.55):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        me = bpy.data.meshes.new("rail")
        bm.to_mesh(me)
        bm.free()
        me.materials.append(wood)
        r = bpy.data.objects.new("rail", me)
        r.scale = (x1 - x0 + 0.2, 0.025, 0.05)
        r.location = ((x0 + x1) / 2, y + 0.03, z)
        r.modifiers.new("Bevel", "BEVEL").width = 0.008
        link_obj(r, coll)
    return obs


def stepping_stones(coll, rng, path):
    sm = M.principled("Stone", "#B8AFA2", rough=0.75)
    nt = sm.node_tree
    b = nt.nodes["Principled BSDF"]
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = 30.0
    n.inputs["Detail"].default_value = 6.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.3
    link(nt, n, "Fac", bump, "Height")
    link(nt, bump, "Normal", b, "Normal")
    for (x, y) in path:
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=1.0)
        for v in bm.verts:
            v.co *= 1 + 0.12 * math.sin(v.co.x * 6 + x) * math.cos(v.co.y * 5)
        me = bpy.data.meshes.new("stone")
        bm.to_mesh(me)
        bm.free()
        me.shade_smooth()
        me.materials.append(sm)
        st = bpy.data.objects.new("stone", me)
        s = rng.uniform(0.17, 0.23)
        st.scale = (s, s * rng.uniform(0.75, 0.95), 0.03)
        st.location = (x, y, 0.0)
        st.rotation_euler = (0, 0, rng.uniform(0, 3))
        link_obj(st, coll)


def bush(coll, leaf_ob, loc, size, seed):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)
    for v in bm.verts:
        v.co *= 1 + 0.15 * math.sin(v.co.x * 5 + seed) * math.sin(v.co.y * 4 + seed)
        if v.co.z < -0.2:
            v.co.z = -0.2
    me = bpy.data.meshes.new("bush")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(haze_material(f"bushm{seed}", "#3E7A2A", start=12, end=70))
    me.shade_smooth()
    ob = bpy.data.objects.new("bush", me)
    ob.scale = (size, size * 0.9, size * 0.75)
    ob.location = loc
    link_obj(ob, coll)
    scatter(ob, leaf_ob, int(1400 * size * size), seed, size=2.6, size_rand=0.5)
    return ob


def hills(coll):
    for i, (x, y, sx, sy, sz, col) in enumerate([(-30, 45, 40, 14, 7, "#6FA04A"), (25, 50, 45, 16, 9, "#5E9440"),
                                                  (0, 80, 80, 20, 16, "#7BA65A"), (-60, 90, 50, 20, 22, "#8AAE6E")]):
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=1.0)
        me = bpy.data.meshes.new(f"hill{i}")
        bm.to_mesh(me)
        bm.free()
        me.shade_smooth()
        me.materials.append(haze_material(f"hillm{i}", col, start=20, end=110, strength=0.8))
        h = bpy.data.objects.new(f"hill{i}", me)
        h.scale = (sx, sy, sz)
        h.location = (x, y, -sz * 0.35)
        link_obj(h, coll)


def far_trees(coll, rng, n=26, leaf_ob=None):
    tm = haze_material("fartree", "#2E5A22", start=15, end=90, strength=0.6)
    trunk = haze_material("fartrunk", "#5A4030", start=15, end=90)
    for i in range(n):
        x = rng.uniform(-28, 28)
        y = rng.uniform(18, 34)
        s = rng.uniform(1.4, 2.6)
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)
        for v in bm.verts:
            v.co *= 1 + 0.16 * math.sin(v.co.x * 6 + i) * math.sin(v.co.z * 5 + i) * math.cos(v.co.y * 4)
        me = bpy.data.meshes.new("ftree")
        bm.to_mesh(me)
        bm.free()
        me.shade_smooth()
        me.materials.append(tm)
        t = bpy.data.objects.new("ftree", me)
        t.scale = (s, s, s * 1.15)
        t.location = (x, y, s * 0.95 + (y - 12) * 0.09)
        link_obj(t, coll)
        if leaf_ob is not None:
            scatter(t, leaf_ob, 2200, 50 + i, size=8.0, size_rand=0.5)


def clouds(coll, rng):
    cm = M.principled("cloud", "#FFFFFF", rough=1.0, sss=0.6, sss_radius=(1, 1, 1),
                      emission=("#FFF6EA", 0.45))
    obs = []
    for i in range(7):
        mb = bpy.data.metaballs.new(f"cloud{i}")
        mb.resolution = 0.6
        mb.render_resolution = 0.4
        for k in range(7):
            e = mb.elements.new()
            e.co = (rng.uniform(-3, 3), rng.uniform(-0.6, 0.6), rng.uniform(-0.3, 0.6) + (0.5 if abs(k - 3) < 2 else 0))
            e.radius = rng.uniform(1.2, 2.0)
        mb.materials.append(cm)
        ob = bpy.data.objects.new(f"cloud{i}", mb)
        ob.location = (rng.uniform(-60, 60), rng.uniform(90, 130), rng.uniform(22, 40))
        ob.scale = (2.2, 1.2, 1.0)
        link_obj(ob, coll)
        obs.append(ob)
    return obs


def butterfly(coll, color, name):
    wm = M.principled(f"{name}_wing", color, rough=0.4, sss=0.4, sss_radius=(1, 0.8, 0.5))
    body = bpy.data.objects.new(name, None)
    link_obj(body, coll)
    wings = []
    for s in (1, -1):
        verts = [(0, 0, 0), (s * 0.03, 0.02, 0.0), (s * 0.045, -0.005, 0.0), (s * 0.03, -0.03, 0.0), (s * 0.01, -0.025, 0)]
        w = mesh_obj(f"{name}_w{s}", verts, [(0, 1, 2, 3, 4)], wm, coll)
        w.parent = body
        wings.append(w)
    return body, wings


def build_garden(rng=None):
    rng = rng or random.Random(11)
    env = collection("Garden")
    lib = hidden_collection("GardenLib")
    gr = ground(env, rng)
    clump = grass_clump(lib)
    leaf_ob = leaf(lib)
    flowers = [flower(lib, f"Flower{i}", c, size=s) for i, (c, s) in
               enumerate([("#FFFFFF", 1.0), ("#F7A6C8", 1.1), ("#B8A2F2", 0.9), ("#FFD35C", 1.0), ("#FF8E7A", 1.05)])]
    fl_all = bpy.data.collections.new("Flowers_all")
    lib.children.link(fl_all)
    for fc in flowers:
        fl_all.children.link(fc)
    # density mask: no grass on the stone path, more flowers at the sides
    me = gr.data
    vg_grass = gr.vertex_groups.new(name="grass")
    vg_fl = gr.vertex_groups.new(name="flowers")
    for v in me.vertices:
        x, y = v.co.x, v.co.y
        on_path = abs(y - (-0.3 + 0.05 * x)) < 0.35 and abs(x) < 8
        near = math.exp(-((x / 9) ** 2 + ((y - 1) / 7) ** 2))
        vg_grass.add([v.index], 0.0 if on_path else max(0.05, near), "REPLACE")
        vg_fl.add([v.index], 0.0 if on_path else near * (0.35 + 0.65 * (abs(y + 0.3) > 1.2)), "REPLACE")
    scatter(gr, clump, 110000, 3, size=1.5, size_rand=0.5, vgroup="grass")
    scatter(gr, None, 3200, 5, size=1.9, size_rand=0.35, collection=fl_all, vgroup="flowers")
    stepping_stones(env, rng, [(x, -0.3 + 0.05 * x + rng.uniform(-0.05, 0.05)) for x in np.arange(-7.0, 7.5, 0.5)])
    fence(env, -9.0, 9.0, 4.2, rng)
    t1 = tree(env, lib, leaf_ob, (-3.6, 5.6, 0), rng, height=3.6, crown=1.5, name="TreeA")
    t2 = tree(env, lib, leaf_ob, (4.4, 7.5, 0), rng, height=4.2, crown=1.7, name="TreeB")
    t3 = tree(env, lib, leaf_ob, (10.5, 9.0, 0), rng, height=4.0, crown=1.6, name="TreeC")
    bushes = [bush(env, leaf_ob, (x, y, 0.25), s, i) for i, (x, y, s) in
              enumerate([(-1.6, 4.9, 0.6), (1.3, 5.2, 0.7), (6.5, 5.0, 0.8), (-6.8, 5.2, 0.75), (-9.5, 3.0, 0.9)])]
    hills(env)
    far_trees(env, rng, leaf_ob=leaf_ob)
    cl = clouds(env, rng)
    return {"ground": gr, "trees": [t1, t2, t3], "bushes": bushes, "clouds": cl, "grass": clump, "flowers": flowers,
            "coll": env}


def animate_wind(g, frames, fps):
    """Gentle wind: grass clump bends, tree crowns and bushes sway, clouds drift."""
    clump = g["grass"]
    bend = clump.modifiers.new("Wind", "SIMPLE_DEFORM")
    bend.deform_method = "BEND"
    bend.deform_axis = "Z"
    for f in range(1, frames + 1, 4):
        t = f / fps
        bend.angle = 0.10 + 0.07 * math.sin(2 * math.pi * t / 2.6) + 0.03 * math.sin(2 * math.pi * t / 0.9)
        bend.keyframe_insert("angle", frame=f)
    for wood, crowns in g["trees"]:
        for k, c in enumerate(crowns):
            base = c.rotation_euler.copy()
            for f in range(1, frames + 1, 6):
                t = f / fps
                c.rotation_euler = (base.x + 0.025 * math.sin(2 * math.pi * t / 3.1 + k),
                                    base.y + 0.02 * math.sin(2 * math.pi * t / 2.3 + k * 0.7), base.z)
                c.keyframe_insert("rotation_euler", frame=f)
    for b in g["bushes"]:
        for f in range(1, frames + 1, 6):
            t = f / fps
            b.rotation_euler = (0.015 * math.sin(2 * math.pi * t / 2.7 + b.location.x), 0, 0)
            b.keyframe_insert("rotation_euler", frame=f)
    for c in g["clouds"]:
        x0 = c.location.x
        c.location.x = x0
        c.keyframe_insert("location", frame=1)
        c.location.x = x0 + 0.9 * frames / fps
        c.keyframe_insert("location", frame=frames)
