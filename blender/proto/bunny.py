"""Benny the bunny: rigged, expressive cartoon bunny for the demo (original design).

Skeleton: pelvis/spine/chest/neck/head, bending arms (upper/fore/paw), legs (thigh/shin/long foot),
3-bone ears (springy), tail. Face: sculpted head with cheeks, whisker pads and a cleft mouth that
opens (jaw), shape keys (smile, jaw_open, oo, wide, frown, press), eyes with lids, fur-tuft brows.
The same expression / pose helpers as Lily drive it.
"""
from __future__ import annotations

import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector

from . import mats as M
from .body import _seg_dist, bind, lathe, parent_to_bone
from .lily import LID_OPEN_LO, LID_OPEN_UP, gauss, link_obj, mesh_obj, quad_sphere, smooth01, subsurf

HEAD_Z = 0.525
HR = dict(rx=0.106, ry=0.100, rz=0.098)
MZ = -0.052                   # mouth line (head space)
MW = 0.016
EYE = dict(x=0.047, z=0.016, r=0.0265)

J = {
    "pelvis": (0, 0.0, 0.235), "spine": (0, 0.004, 0.300), "chest": (0, 0.0, 0.365), "neck": (0, 0.0, 0.415),
    "neck_top": (0, 0.004, 0.448),
    "shoulder": (0.060, 0.004, 0.395), "elbow": (0.100, -0.004, 0.330), "wrist": (0.118, -0.012, 0.272),
    "palm": (0.124, -0.018, 0.245),
    "hip": (0.055, 0.010, 0.215), "knee": (0.064, -0.030, 0.125), "ankle": (0.060, 0.030, 0.035),
    "toe": (0.064, -0.115, 0.020),
}


def jp(name, side="L"):
    if name == "fingertip":
        p = Vector(jp("palm", side))
        return p + (p - Vector(jp("wrist", side))).normalized() * 0.03
    x, y, z = J[name]
    return Vector((x if side == "L" else -x, y, z))


def fur(name, base, light, sheen=0.9):
    """Soft fur: fine noise colour variation, fibre-scale bump, strong sheen for a fuzzy rim."""
    m = M.principled(name, base, rough=0.72, sheen=sheen, sheen_tint="#FFFFFF", sss=0.08)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = 90.0
    n.inputs["Detail"].default_value = 6.0
    M.link(nt, tc, "Object", n, "Vector")
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "cream"
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = M.hex_rgb(base)
    mix.inputs["B"].default_value = M.hex_rgb(light)
    M.link(nt, attr, "Fac", mix, "Factor")
    var = nt.nodes.new("ShaderNodeMix")
    var.data_type = "RGBA"
    var.blend_type = "MULTIPLY"
    var.inputs["Factor"].default_value = 0.12
    M.link(nt, mix, "Result", var, "A")
    M.link(nt, n, "Color", var, "B")
    M.link(nt, var, "Result", b, "Base Color")
    fib = nt.nodes.new("ShaderNodeTexNoise")
    fib.inputs["Scale"].default_value = 700.0
    fib.inputs["Detail"].default_value = 3.0
    M.link(nt, tc, "Object", fib, "Vector")
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.0008
    M.link(nt, fib, "Fac", bump, "Height")
    M.link(nt, bump, "Normal", b, "Normal")
    return m


# ----------------------------------------------------------------------------- head
def sculpt(P):
    x, y, z = P[:, 0] * HR["rx"], P[:, 1] * HR["ry"], P[:, 2] * HR["rz"]
    # chubby lower cheeks, slightly narrower top
    lower = smooth01(-z / HR["rz"])
    x = x * (1 + 0.10 * lower - 0.06 * smooth01(z / HR["rz"]))
    y = np.where(y > 0, y * 1.02, y)
    front = smooth01(-y / 0.05)

    def push(cx, cz, sx, sz, a):
        return a * gauss(x, z, cx, cz, sx, sz) * front

    dy = np.zeros_like(x)
    for s in (1, -1):
        dy += push(s * EYE["x"], EYE["z"], 0.026, 0.022, 0.006)          # eye sockets
        dy -= push(s * 0.017, -0.036, 0.016, 0.014, 0.011)                # whisker pads
        dy -= push(s * 0.062, -0.030, 0.03, 0.03, 0.006)                  # cheeks
    dy -= push(0.0, -0.016, 0.012, 0.016, 0.010)                          # snout bridge
    dy -= push(0.0, MZ - 0.012, 0.016, 0.009, 0.004)                      # little chin
    y = y + dy
    return np.stack([x, y, z], 1)


def build_head(coll, fur_m):
    bm = quad_sphere(54)
    P = np.array([v.co[:] for v in bm.verts])
    H = sculpt(P)
    for v, h in zip(bm.verts, H):
        v.co = Vector(h)
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        # cleft: a short vertical philtrum split + horizontal mouth line ("y" shape, rounded)
        if c.y < -0.05 and abs(c.x) < MW and abs(c.z - MZ - 0.004 * (abs(c.x) / MW) ** 2) < 0.0016:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context="FACES")
    for v in bm.verts:
        if v.is_boundary:
            v.co.z = MZ + (v.co.z - MZ) * 0.15 + 0.004 * (abs(v.co.x) / MW) ** 2 * 0.85
            v.co.y += 0.001
    me = bpy.data.meshes.new("Benny_head")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Benny_head", me)
    link_obj(ob, coll)
    me.shade_smooth()
    me.materials.append(fur_m)
    co = np.zeros(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    front = smooth01(-y / 0.04)
    cream = np.clip(sum(gauss(x, z, s * 0.02, -0.035, 0.03, 0.03) for s in (1, -1)) * front * 1.3
                    + gauss(x, z, 0, -0.08, 0.05, 0.03) * front, 0, 1)
    a = me.attributes.new("cream", "FLOAT", "POINT")
    a.data.foreach_set("value", cream.astype(np.float32))
    shapes(ob, co)
    subsurf(ob, 1, 2)
    return ob


def shapes(ob, co):
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    front = smooth01(-y / 0.04)
    ob.shape_key_add(name="Basis", from_mix=False)

    def key(name, d):
        k = ob.shape_key_add(name=name, from_mix=False)
        k.data.foreach_set("co", (co + d).astype(np.float32).ravel())

    band = (np.abs(x) < MW + 0.002) & (np.abs(z - MZ) < 0.008) & (y < -0.05)
    below = np.where(band, (z < MZ + 0.004 * (np.abs(x) / MW) ** 2 * 0.85).astype(float),
                     smooth01((MZ - z) / 0.014 + 0.5))
    w = below * np.exp(-(x / 0.045) ** 2) * smooth01((z + 0.11) / 0.03) * smooth01(-y / 0.02 + 0.6)
    hinge = np.array([0.0, 0.03, -0.01])
    rel = co - hinge
    ang = 0.34
    c, s_ = np.cos(ang * w), np.sin(ang * w)
    d = np.zeros_like(co)
    d[:, 1] = (rel[:, 1] * c - rel[:, 2] * s_) - rel[:, 1]
    d[:, 2] = (rel[:, 1] * s_ + rel[:, 2] * c) - rel[:, 2]
    key("jaw_open", d)
    corner = sum(gauss(x, z, s * MW, MZ + 0.004, 0.012, 0.01) for s in (1, -1)) * front
    cheek = sum(gauss(x, z, s * 0.05, -0.03, 0.025, 0.02) for s in (1, -1)) * front
    d = np.zeros_like(co)
    d[:, 0] = 0.003 * corner * np.sign(x)
    d[:, 2] = 0.006 * corner + 0.005 * cheek
    d[:, 1] = 0.001 * corner - 0.003 * cheek
    key("smile", d)
    d = np.zeros_like(co)
    d[:, 0] = 0.005 * corner * np.sign(x)
    key("wide", d)
    lip = gauss(x, z, 0, MZ, 0.02, 0.01) * front
    d = np.zeros_like(co)
    d[:, 0] = -0.008 * corner * np.sign(x)
    d[:, 1] = -0.004 * lip
    key("oo", d)
    d = np.zeros_like(co)
    d[:, 2] = -0.006 * corner
    key("frown", d)
    d = np.zeros_like(co)
    d[:, 1] = -0.0012 * lip
    key("press", d)


def surface_y(head, x, z):
    co = np.zeros(len(head.data.vertices) * 3)
    head.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    d = (co[:, 0] - x) ** 2 + (co[:, 2] - z) ** 2
    d[co[:, 1] > 0] = 1e9
    return float(co[np.argsort(d)[:4], 1].mean())


def sphere_obj(name, r, loc, scale, mat, coll, parent=None, seg=24, rings=14):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=rings, radius=r)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    ob.scale = scale
    link_obj(ob, coll)
    if parent:
        ob.parent = parent
    return ob


def build_face(coll, head, fur_m, lid_m):
    eye_m = M.eye_material("Benny_eye", iris="#6B3F1D", iris_dark="#2A1408")
    nose_m = M.principled("Benny_nose", "#E98DA0", rough=0.3, coat=0.6, sss=0.3)
    dark = M.principled("Benny_mouth", "#4A1416", rough=0.6)
    tooth = M.principled("Benny_teeth", "#FBF7EE", rough=0.25, sss=0.1)
    tongue = M.principled("Benny_tongue", "#D25F6A", rough=0.45, sss=0.3)
    tuft_m = M.principled("Benny_tuft", "#B88E66", rough=0.7, sheen=0.6)
    lash_m = M.principled("Benny_lash", "#2A1610", rough=0.5)
    whisk_m = M.principled("Benny_whisker", "#F6F0E6", rough=0.4)
    rig = {"eyes": [], "lids_up": [], "lids_lo": [], "brows": []}
    for s, side in ((1, "L"), (-1, "R")):
        ys = surface_y(head, s * EYE["x"], EYE["z"])
        c = Vector((s * EYE["x"], ys + 0.013, EYE["z"]))
        piv = bpy.data.objects.new(f"Benny_eye_{side}", None)
        piv.location = c
        link_obj(piv, coll)
        piv.parent = head
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=24, radius=1.0)
        for v in bm.verts:
            if v.co.y < -0.6:
                v.co.y -= 0.12 * ((-v.co.y - 0.6) / 0.4) ** 1.5
        me = bpy.data.meshes.new(f"Benny_eyeball_{side}")
        bm.to_mesh(me)
        bm.free()
        me.shade_smooth()
        me.materials.append(eye_m)
        ball = bpy.data.objects.new(f"Benny_eyeball_{side}", me)
        ball.scale = (EYE["r"],) * 3
        link_obj(ball, coll)
        ball.parent = piv
        rig["eyes"].append(piv)
        for lo in (False, True):
            lp = bpy.data.objects.new(f"Benny_lid{'lo' if lo else 'up'}_{side}", None)
            lp.location = c
            link_obj(lp, coll)
            lp.parent = head
            bm = bmesh.new()
            bmesh.ops.create_uvsphere(bm, u_segments=36, v_segments=20, radius=1.045)
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if (v.co.z < 0 if not lo else v.co.z > 0)], context="VERTS")
            me = bpy.data.meshes.new(f"Benny_lidm{side}{int(lo)}")
            bm.to_mesh(me)
            bm.free()
            me.shade_smooth()
            me.materials.append(lid_m)
            lid = bpy.data.objects.new(f"Benny_lidm{side}{int(lo)}", me)
            lid.scale = (EYE["r"],) * 3
            link_obj(lid, coll)
            lid.parent = lp
            lp.rotation_euler.x = LID_OPEN_LO if lo else LID_OPEN_UP
            if not lo:
                cu = bpy.data.curves.new(f"Benny_lash{side}", "CURVE")
                cu.dimensions = "3D"
                cu.bevel_depth = 0.0012
                sp = cu.splines.new("POLY")
                n = 14
                sp.points.add(n - 1)
                for i in range(n):
                    a = math.pi * (0.06 + 0.88 * i / (n - 1))
                    sp.points[i].co = (math.cos(a) * 1.08 * EYE["r"], -math.sin(a) * 1.08 * EYE["r"], 0, 1)
                    sp.points[i].radius = 0.5 + 0.9 * math.sin(math.pi * i / (n - 1))
                cu.materials.append(lash_m)
                ll = bpy.data.objects.new(f"Benny_lashline{side}", cu)
                link_obj(ll, coll)
                ll.parent = lp
            (rig["lids_lo"] if lo else rig["lids_up"]).append(lp)
        # fur-tuft brow
        bp_ = bpy.data.objects.new(f"Benny_browpiv_{side}", None)
        bp_.location = (s * EYE["x"], 0, EYE["z"] + 0.036)
        link_obj(bp_, coll)
        bp_.parent = head
        cu = bpy.data.curves.new(f"Benny_brow{side}", "CURVE")
        cu.dimensions = "3D"
        cu.bevel_depth = 0.0032
        sp = cu.splines.new("BEZIER")
        pts = [(-0.014, 0.0), (0.0, 0.004), (0.014, 0.001)]
        sp.bezier_points.add(len(pts) - 1)
        for bpt, (bx, bz) in zip(sp.bezier_points, pts):
            gx = s * EYE["x"] + s * bx
            bpt.co = (gx - s * EYE["x"], surface_y(head, gx, EYE["z"] + 0.036 + bz) - 0.001, bz)
            bpt.handle_left_type = bpt.handle_right_type = "AUTO"
            bpt.radius = 0.9 if abs(bx) < 0.01 else 0.5
        cu.materials.append(tuft_m)
        br = bpy.data.objects.new(f"Benny_brow{side}", cu)
        link_obj(br, coll)
        br.parent = bp_
        rig["brows"].append(bp_)
        # whiskers
        for k in range(3):
            cu = bpy.data.curves.new(f"Benny_wh{side}{k}", "CURVE")
            cu.dimensions = "3D"
            cu.bevel_depth = 0.0005
            sp = cu.splines.new("BEZIER")
            sp.bezier_points.add(1)
            r0 = Vector((s * 0.028, surface_y(head, s * 0.028, -0.034 - 0.005 * k) - 0.001, -0.034 - 0.005 * k))
            r1 = r0 + Vector((s * 0.075, 0.02, 0.012 - 0.012 * k))
            for bpt, p in zip(sp.bezier_points, (r0, r1)):
                bpt.co = p
                bpt.handle_left_type = bpt.handle_right_type = "AUTO"
            cu.materials.append(whisk_m)
            w = bpy.data.objects.new(f"Benny_wh{side}{k}", cu)
            link_obj(w, coll)
            w.parent = head
    # nose (rounded triangle) + mouth interior with two front teeth
    yn = surface_y(head, 0, -0.022)
    nose = sphere_obj("Benny_nose", 1.0, (0, yn - 0.004, -0.021), (0.012, 0.008, 0.008), nose_m, coll, head)
    for v in nose.data.vertices:
        if v.co.z < 0:
            v.co.x *= 1 + 0.6 * v.co.z
    ym = surface_y(head, 0, MZ)
    sphere_obj("Benny_mouthbag", 1.0, (0, ym + 0.017, MZ - 0.006), (0.016, 0.012, 0.012), dark, coll, head)
    for s in (1, -1):
        t = sphere_obj(f"Benny_tooth{s}", 1.0, (s * 0.0042, ym + 0.0075, MZ - 0.0042), (0.0039, 0.0022, 0.0055),
                       tooth, coll, head, seg=12, rings=8)
    sphere_obj("Benny_tongue", 1.0, (0, ym + 0.012, MZ - 0.009), (0.010, 0.009, 0.004), tongue, coll, head)
    return rig


# ----------------------------------------------------------------------------- body + rig
def build_armature(coll):
    arm = bpy.data.armatures.new("Benny_rig")
    ob = bpy.data.objects.new("Benny_rig", arm)
    link_obj(ob, coll)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.edit_bones

    def bone(name, h, t, par):
        b = eb.new(name)
        b.head, b.tail = h, t
        if par:
            b.parent = eb[par]
        return b

    bone("root", (0, 0, 0), (0, 0.1, 0), None)
    bone("pelvis", jp("pelvis"), jp("spine"), "root")
    bone("spine", jp("spine"), jp("chest"), "pelvis")
    bone("chest", jp("chest"), jp("neck"), "spine")
    bone("neck", jp("neck"), jp("neck_top"), "chest")
    bone("head", jp("neck_top"), Vector((0, 0.004, HEAD_Z + 0.09)), "neck")
    bone("tail", Vector((0, 0.07, 0.235)), Vector((0, 0.11, 0.25)), "pelvis")
    for s in ("L", "R"):
        g = 1 if s == "L" else -1
        bone(f"upperarm.{s}", jp("shoulder", s), jp("elbow", s), "chest")
        bone(f"forearm.{s}", jp("elbow", s), jp("wrist", s), f"upperarm.{s}")
        bone(f"hand.{s}", jp("wrist", s), jp("palm", s), f"forearm.{s}")
        bone(f"fingers.{s}", jp("palm", s), jp("fingertip", s), f"hand.{s}")
        bone(f"thigh.{s}", jp("hip", s), jp("knee", s), "pelvis")
        bone(f"shin.{s}", jp("knee", s), jp("ankle", s), f"thigh.{s}")
        bone(f"foot.{s}", jp("ankle", s), jp("toe", s), f"shin.{s}")
        base = Vector((g * 0.040, 0.012, HEAD_Z + 0.075))
        prev = "head"
        pts = [base, base + Vector((g * 0.012, 0.010, 0.075)), base + Vector((g * 0.026, 0.022, 0.150)),
               base + Vector((g * 0.036, 0.030, 0.215))]
        for k in range(3):
            bone(f"ear{k}.{s}", pts[k], pts[k + 1], prev)
            prev = f"ear{k}.{s}"
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in ob.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return ob


def skin_mesh(name, verts, edges, radii, root, coll, levels=2):
    me = bpy.data.meshes.new(name + "_skin")
    me.from_pydata(verts, edges, [])
    ob = bpy.data.objects.new(name + "_skin", me)
    link_obj(ob, coll)
    sk = ob.modifiers.new("Skin", "SKIN")
    sk.use_smooth_shade = True
    for i, r in enumerate(radii):
        me.skin_vertices[0].data[i].radius = r
    me.skin_vertices[0].data[root].use_root = True
    ss = ob.modifiers.new("Sub", "SUBSURF")
    ss.levels = levels
    dg = bpy.context.evaluated_depsgraph_get()
    out = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    bpy.data.objects.remove(ob)
    o2 = bpy.data.objects.new(name, out)
    link_obj(o2, coll)
    out.shade_smooth()
    return o2


def build_body(coll, fur_m):
    V, E, R = [], [], []

    def add(p, r):
        V.append(tuple(p))
        R.append(r)
        return len(V) - 1

    pel = add(J["pelvis"], (0.098, 0.090))
    bel = add((0, -0.010, 0.288), (0.094, 0.088))
    che = add(J["chest"], (0.072, 0.066))
    nek = add(J["neck"], (0.048, 0.046))
    nkt = add(J["neck_top"], (0.042, 0.042))
    E += [(pel, bel), (bel, che), (che, nek), (nek, nkt)]
    for s in (1, -1):
        def m(n):
            x, y, z = J[n]
            return (s * x, y, z)
        sh = add(m("shoulder"), (0.034, 0.034))
        el = add(m("elbow"), (0.028, 0.028))
        wr = add(m("wrist"), (0.024, 0.024))
        pa = add(m("palm"), (0.030, 0.022))
        E += [(che, sh), (sh, el), (el, wr), (wr, pa)]
        palm = Vector(m("palm"))
        fwd = (palm - Vector(m("wrist"))).normalized()
        side = Vector((0, -1, 0)).cross(fwd).normalized()
        for off in (-0.010, 0.0, 0.010):
            tip = add(palm + side * off * 1.2 * s + fwd * 0.02, (0.0105, 0.0095))
            E.append((pa, tip))
        th = add(Vector(m("wrist")) + fwd * 0.012 + Vector((0, -0.016, 0)), (0.008, 0.008))
        E.append((wr, th))
        hp = add(m("hip"), (0.072, 0.076))
        kn = add(m("knee"), (0.050, 0.054))
        an = add(m("ankle"), (0.030, 0.030))
        mid = add(((s * J["ankle"][0] + s * J["toe"][0]) / 2, -0.035, 0.024), (0.044, 0.028))
        to = add(m("toe"), (0.040, 0.022))
        E += [(pel, hp), (hp, kn), (kn, an), (an, mid), (mid, to)]
    body = skin_mesh("Benny_body", V, E, R, pel, coll)
    body.data.materials.append(fur_m)
    me = body.data
    co = np.array([v.co[:] for v in me.vertices])
    cream = np.clip(smooth01((-co[:, 1] - 0.03) / 0.04) * smooth01((0.39 - co[:, 2]) / 0.03) * smooth01((co[:, 2] - 0.2) / 0.03)
                    * (np.abs(co[:, 0]) < 0.07), 0, 1)
    cream = np.maximum(cream, smooth01((0.02 - co[:, 2]) / 0.01))          # pale foot pads
    a = me.attributes.new("cream", "FLOAT", "POINT")
    a.data.foreach_set("value", cream.astype(np.float32))
    return body


def build_ears(coll, fur_m, inner_m, rig):
    obs = []
    for s, side in ((1, "L"), (-1, "R")):
        pts = [rig.data.bones[f"ear{k}.{side}"].head_local for k in range(3)] + [rig.data.bones[f"ear2.{side}"].tail_local]
        V, E, R = [], [], []
        widths = [(0.020, 0.010), (0.034, 0.011), (0.033, 0.010), (0.012, 0.007)]
        for i, (p, r) in enumerate(zip(pts, widths)):
            V.append(tuple(p))
            R.append(r)
            if i:
                E.append((i - 1, i))
        ear = skin_mesh(f"Benny_ear_{side}", V, E, R, 0, coll)
        ear.data.materials.append(fur_m)
        ear.data.materials.append(inner_m)
        for p in ear.data.polygons:                      # inner (front) faces get the pink inner-ear
            if p.normal.y < -0.55 and p.center.z > HEAD_Z + 0.1:
                p.material_index = 1
        obs.append(ear)
    return obs


def build_scarf(coll):
    m = M.fabric("Benny_scarf", "#2F9C95", weave=1000, sheen=0.5, pattern=("#F4E9C8", 70.0))
    sc = lathe("Benny_scarf", [(0.044, 0.400), (0.052, 0.408), (0.053, 0.420), (0.047, 0.430), (0.044, 0.432)],
               seg=48, folds=6, fold_amp=lambda u: 0.05, mat=m, coll=coll, y_scale=0.95)
    subsurf(sc, 1, 2)
    knot = sphere_obj("Benny_knot", 1.0, (0.022, -0.046, 0.402), (0.014, 0.011, 0.013), m, coll)
    tail = lathe("Benny_scarftail", [(0.010, 0.0), (0.014, -0.02), (0.016, -0.045), (0.012, -0.055)], seg=16,
                 mat=m, coll=coll)
    tail.location = (0.028, -0.048, 0.398)
    tail.rotation_euler = (0.25, -0.35, 0)
    return [sc, knot, tail]


def build_benny(coll=None):
    coll = coll or bpy.context.scene.collection
    fur_m = fur("Benny_fur", "#D8B48C", "#FFF4E6")
    lid_m = fur("Benny_lidfur", "#D8B48C", "#D8B48C", sheen=0.5)
    inner = M.principled("Benny_inner", "#F2A9B3", rough=0.55, sss=0.4, sss_radius=(1, 0.5, 0.5))
    rig = build_armature(coll)
    body = build_body(coll, fur_m)
    bind(body, rig, [b for b in rig.data.bones.keys() if not b.startswith(("ear", "root", "head", "tail"))])
    subsurf(body, 0, 1)
    head = build_head(coll, fur_m)
    head.location = (0, 0.004, HEAD_Z)
    face = build_face(coll, head, fur_m, lid_m)
    bpy.context.view_layer.update()
    parent_to_bone(head, rig, "head")
    for ear, side in zip(build_ears(coll, fur_m, inner, rig), ("L", "R")):
        bind(ear, rig, [f"ear{k}.{side}" for k in range(3)] + ["head"], power=5.0, bias={"head": 3.0})
    tail = sphere_obj("Benny_tail", 1.0, (0, 0.085, 0.245), (0.038, 0.034, 0.036), fur("Benny_tailfur", "#FFF6EA", "#FFF6EA", 1.0), coll)
    for v in tail.data.vertices:
        v.co *= 1 + 0.12 * math.sin(v.co.x * 9) * math.sin(v.co.z * 8)
    parent_to_bone(tail, rig, "tail")
    for o in build_scarf(coll):
        parent_to_bone(o, rig, "chest")
    return {"rig": rig, "body": body, "head": head, "face": face, "hair": {"pigtails": []}, "kind": "bunny",
            "lid_open": (-0.85, 0.85)}


REST = {}
for _s, _side in ((1, "L"), (-1, "R")):
    REST[f"upperarm.{_side}"] = (_s * 0.35, -0.10, -1.0)
    REST[f"forearm.{_side}"] = (_s * 0.10, -0.55, -0.8)
    REST[f"hand.{_side}"] = (_s * 0.05, -0.6, -0.6)
    REST[f"fingers.{_side}"] = (_s * 0.02, -0.7, -0.5)
