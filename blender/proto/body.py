"""Lily's body: one smooth skinned mesh on an armature, plus clothing.

Proportions: about 4.4 heads tall (1.0 m with hair), a stylised child rather than a toy.
All deforming meshes get distance-based bone weights (robust in background mode).
"""
from __future__ import annotations

import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import mats as M
from .lily import link_obj, mesh_obj, smooth01, subsurf

HEAD_Z = 0.862                       # head centre height in the rest pose

# joint positions (A-pose arms) - left side is +X
J = {
    "pelvis": (0, 0.0, 0.480), "spine": (0, 0.004, 0.560), "chest": (0, 0.0, 0.640), "neck": (0, 0.0, 0.722),
    "neck_top": (0, 0.004, 0.775),
    "shoulder": (0.088, 0.004, 0.703), "elbow": (0.150, 0.010, 0.600), "wrist": (0.198, 0.000, 0.508),
    "palm": (0.214, -0.004, 0.474),
    "hip": (0.058, 0.0, 0.452), "knee": (0.062, -0.004, 0.262), "ankle": (0.064, 0.006, 0.062),
    "toe": (0.066, -0.055, 0.022),
}

BONES = [  # name, head joint, tail joint, parent
    ("root", None, None, None),
    ("pelvis", "pelvis", "spine", "root"), ("spine", "spine", "chest", "pelvis"), ("chest", "chest", "neck", "spine"),
    ("neck", "neck", "neck_top", "chest"), ("head", "neck_top", None, "neck"),
]
for _s in ("L", "R"):
    BONES += [(f"upperarm.{_s}", "shoulder", "elbow", "chest"), (f"forearm.{_s}", "elbow", "wrist", f"upperarm.{_s}"),
              (f"hand.{_s}", "wrist", "palm", f"forearm.{_s}"), (f"fingers.{_s}", "palm", "fingertip", f"hand.{_s}"),
              (f"thigh.{_s}", "hip", "knee", "pelvis"), (f"shin.{_s}", "knee", "ankle", f"thigh.{_s}"),
              (f"foot.{_s}", "ankle", "toe", f"shin.{_s}")]


def jpos(name, side="L"):
    if name == "fingertip":
        p = Vector(jpos("palm", side))
        return p + (p - Vector(jpos("wrist", side))).normalized() * 0.045
    x, y, z = J[name]
    return Vector((x if side == "L" else -x, y, z))


def build_armature(coll):
    arm = bpy.data.armatures.new("Lily_rig")
    ob = bpy.data.objects.new("Lily_rig", arm)
    link_obj(ob, coll)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.edit_bones
    for name, h, t, par in BONES:
        side = "R" if name.endswith(".R") else "L"
        b = eb.new(name)
        if name == "root":
            b.head, b.tail = (0, 0, 0), (0, 0.15, 0)
        elif name == "head":
            b.head, b.tail = jpos("neck_top"), Vector((0, 0.004, HEAD_Z + 0.12))
        else:
            b.head, b.tail = jpos(h, side), jpos(t, side)
        if par:
            b.parent = eb[par]
            b.use_connect = False
        b.roll = 0.0
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in ob.pose.bones:
        pb.rotation_mode = "XYZ"
    return ob


def _seg_dist(P, a, b):
    a, b = np.array(a), np.array(b)
    ab = b - a
    t = np.clip(((P - a) @ ab) / max(1e-9, ab @ ab), 0, 1)
    return np.linalg.norm(P - (a + t[:, None] * ab), axis=1)


def bind(mesh_ob, rig, bones=None, power=6.0, bias=None):
    """Distance-based skinning: weight ~ 1/d^power over the nearest bones (smooth joints)."""
    me = mesh_ob.data
    P = np.zeros(len(me.vertices) * 3)
    me.vertices.foreach_get("co", P)
    P = P.reshape(-1, 3) @ np.array(mesh_ob.matrix_world)[:3, :3].T + np.array(mesh_ob.matrix_world)[:3, 3]
    names = bones or [b.name for b in rig.data.bones if b.name != "root"]
    D = np.stack([_seg_dist(P, rig.data.bones[n].head_local, rig.data.bones[n].tail_local) for n in names], 1)
    if bias:
        for n, f in bias.items():
            if n in names:
                D[:, names.index(n)] *= f
    W = 1.0 / np.maximum(D, 1e-4) ** power
    # keep the 3 strongest bones per vertex
    idx = np.argsort(-W, 1)[:, 3:]
    np.put_along_axis(W, idx, 0.0, 1)
    W /= W.sum(1, keepdims=True)
    for j, n in enumerate(names):
        vg = mesh_ob.vertex_groups.new(name=n)
        nz = np.nonzero(W[:, j] > 0.002)[0]
        for i in nz:
            vg.add([int(i)], float(W[i, j]), "REPLACE")
    mod = mesh_ob.modifiers.new("Armature", "ARMATURE")
    mod.object = rig
    mesh_ob.parent = rig
    if len(mesh_ob.modifiers) > 1:                       # deform before solidify/subdivision
        mesh_ob.modifiers.move(len(mesh_ob.modifiers) - 1, 0)
    return mesh_ob


def parent_to_bone(ob, rig, bone):
    """Rigidly attach ob to a bone, keeping its current world placement."""
    bpy.context.view_layer.update()
    mw = ob.matrix_world.copy()
    ob.parent = rig
    ob.parent_type = "BONE"
    ob.parent_bone = bone
    ob.matrix_parent_inverse = Matrix.Identity(4)
    bpy.context.view_layer.update()
    ob.matrix_world = mw


def skin_body(coll, skin_mat):
    """Body via the Skin modifier, evaluated into a real mesh."""
    verts, edges, radii = [], [], []

    def add(p, r):
        verts.append(tuple(p))
        radii.append(r)
        return len(verts) - 1

    pel = add(J["pelvis"], (0.078, 0.064))
    spi = add(J["spine"], (0.066, 0.054))
    che = add(J["chest"], (0.074, 0.058))
    nek = add(J["neck"], (0.040, 0.037))
    nkt = add(J["neck_top"], (0.034, 0.033))
    edges += [(pel, spi), (spi, che), (che, nek), (nek, nkt)]
    for s in (1, -1):
        def m(n):
            x, y, z = J[n]
            return (s * x, y, z)
        sh_in = add((s * 0.05, 0.004, 0.700), (0.034, 0.032))
        sh = add(m("shoulder"), (0.035, 0.034))
        el = add(m("elbow"), (0.026, 0.026))
        wr = add(m("wrist"), (0.019, 0.017))
        pa = add(m("palm"), (0.023, 0.011))
        edges += [(che, sh_in), (sh_in, sh), (sh, el), (el, wr), (wr, pa)]
        palm = Vector(m("palm"))
        fwd = (palm - Vector(m("wrist"))).normalized()
        side = Vector((0, -1, 0)).cross(fwd).normalized()
        for k, off in enumerate((-0.012, -0.004, 0.004, 0.012)):
            base = palm + side * off * s + fwd * 0.004
            mid = base + fwd * (0.017 + 0.003 * (k in (1, 2)))
            tip = mid + fwd * 0.014
            b0 = add(base, (0.0058, 0.0052))
            b1 = add(mid, (0.0054, 0.005))
            b2 = add(tip, (0.0047, 0.0044))
            edges += [(pa, b0), (b0, b1), (b1, b2)]
        th0 = add(Vector(m("wrist")) + fwd * 0.012 + Vector((0, -0.012, 0)), (0.0075, 0.007))
        th1 = add(Vector(m("wrist")) + fwd * 0.026 + Vector((-s * 0.004, -0.026, 0)), (0.0058, 0.0055))
        edges += [(wr, th0), (th0, th1)]
        hp = add(m("hip"), (0.056, 0.055))
        kn = add(m("knee"), (0.036, 0.036))
        cf = add(((s * J["knee"][0] + s * J["ankle"][0]) / 2, 0.006, 0.17), (0.037, 0.037))   # calf
        an = add(m("ankle"), (0.024, 0.024))
        to = add(m("toe"), (0.026, 0.017))
        edges += [(pel, hp), (hp, kn), (kn, cf), (cf, an), (an, to)]
    me = bpy.data.meshes.new("Lily_bodyskin")
    me.from_pydata(verts, edges, [])
    ob = bpy.data.objects.new("Lily_bodyskin", me)
    link_obj(ob, coll)
    sk = ob.modifiers.new("Skin", "SKIN")
    sk.use_smooth_shade = True
    for i, (rx, ry) in enumerate(radii):
        sv = me.skin_vertices[0].data[i]
        sv.radius = (rx, ry)
    me.skin_vertices[0].data[pel].use_root = True
    ss = ob.modifiers.new("Sub", "SUBSURF")
    ss.levels = 2
    dg = bpy.context.evaluated_depsgraph_get()
    body_me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    bpy.data.objects.remove(ob)
    # hide (delete) skin that is always covered by the dress: saves render time, nothing pokes through
    bm = bmesh.new()
    bm.from_mesh(body_me)
    shL0, shR0 = jpos("shoulder", "L"), jpos("shoulder", "R")
    elL, elR = jpos("elbow", "L"), jpos("elbow", "R")
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        P_ = np.array([[c.x, c.y, c.z]])
        d_arm = min(_seg_dist(P_, shL0, elL)[0], _seg_dist(P_, shR0, elR)[0])
        if 0.47 < c.z < 0.695 and math.hypot(c.x, c.y) < 0.095 and d_arm > 0.045:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context="FACES")
    bm.to_mesh(body_me)
    bm.free()
    body = bpy.data.objects.new("Lily_body", body_me)
    link_obj(body, coll)
    body_me.shade_smooth()
    body_me.materials.append(skin_mat)
    return body


def lathe(name, profile, seg=64, folds=0, fold_amp=None, mat=None, coll=None, y_scale=1.0):
    """Surface of revolution around Z: profile [(r, z)], optional radial folds growing with depth."""
    verts, faces = [], []
    n = len(profile)
    for i, (r, z) in enumerate(profile):
        for k in range(seg):
            a = 2 * math.pi * k / seg
            amp = fold_amp(i / (n - 1)) if fold_amp else 0.0
            rr = r * (1 + amp * math.sin(folds * a + 0.6 * math.sin(3 * a)))
            verts.append((rr * math.sin(a), -rr * math.cos(a) * y_scale, z))
    for i in range(n - 1):
        for k in range(seg):
            a, b = i * seg + k, i * seg + (k + 1) % seg
            faces.append((a, b, b + seg, a + seg))
    return mesh_obj(name, verts, faces, mat, coll)


def build_clothes(coll, body, rig):
    dress_m = M.fabric("Lily_dress", "#E2675B", weave=900, sheen=0.5, pattern=("#F7D9CF", 55.0))
    white = M.fabric("Lily_white", "#F6F1E8", weave=1100, sheen=0.4)
    sash_m = M.principled("Lily_sash", "#F2B33D", rough=0.35, sheen=0.4, coat=0.2)
    sock_m = M.fabric("Lily_sock", "#F4EFE6", weave=1400, sheen=0.5, rough=0.85)
    shoe_m = M.principled("Lily_shoe", "#8E2F3A", rough=0.22, coat=0.8, spec=0.6)
    sole_m = M.principled("Lily_sole", "#F1E7DA", rough=0.6)
    out = []
    # bodice: a fitted, closed shell around the torso (arms pass through under the puff sleeves)
    bod = lathe("Lily_bodice", [(0.071, 0.520), (0.069, 0.560), (0.073, 0.600), (0.083, 0.640), (0.090, 0.668),
                                (0.088, 0.692), (0.078, 0.708), (0.070, 0.712)], seg=72, mat=dress_m, coll=coll,
                y_scale=0.76)
    bod.modifiers.new("Solid", "SOLIDIFY").thickness = 0.003
    subsurf(bod, 1, 2)
    out.append(bod)
    # skirt: A-line with soft folds that deepen towards the hem
    prof = [(0.070, 0.565), (0.076, 0.540), (0.090, 0.500), (0.112, 0.450), (0.135, 0.400), (0.152, 0.360),
            (0.160, 0.338), (0.158, 0.330)]
    sk = lathe("Lily_skirt", prof, seg=96, folds=9, fold_amp=lambda u: 0.11 * u ** 1.3, mat=dress_m, coll=coll,
               y_scale=0.86)
    sk.modifiers.new("Solid", "SOLIDIFY").thickness = 0.003
    subsurf(sk, 1, 2)
    out.append(sk)
    # sash with a bow at the back
    sash = lathe("Lily_sash", [(0.072, 0.572), (0.074, 0.563), (0.074, 0.548), (0.071, 0.540)], seg=64,
                 mat=sash_m, coll=coll, y_scale=0.86)
    subsurf(sash, 1, 2)
    out.append(sash)
    for s in (1, -1):
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=12, radius=1.0)
        meb = bpy.data.meshes.new("bowloop")
        bm.to_mesh(meb)
        bm.free()
        meb.shade_smooth()
        meb.materials.append(sash_m)
        lp = bpy.data.objects.new(f"Lily_bow{s}", meb)
        lp.scale = (0.028, 0.008, 0.017)
        lp.location = (s * 0.026, 0.066, 0.558)
        lp.rotation_euler = (0, s * 0.25, 0)
        link_obj(lp, coll)
        out.append(lp)
    # puff sleeves around the shoulders
    for s, side in ((1, "L"), (-1, "R")):
        sh, el = jpos("shoulder", side), jpos("elbow", side)
        axis = (el - sh).normalized()
        prof = [(0.030, -0.012), (0.044, 0.0), (0.048, 0.018), (0.044, 0.036), (0.030, 0.048), (0.026, 0.050)]
        sl = lathe(f"Lily_sleeve_{side}", prof, seg=48, folds=7, fold_amp=lambda u: 0.07, mat=dress_m, coll=coll)
        sl.modifiers.new("Solid", "SOLIDIFY").thickness = 0.003
        subsurf(sl, 1, 2)
        q = Vector((0, 0, 1)).rotation_difference(axis)
        sl.rotation_mode = "QUATERNION"
        sl.rotation_quaternion = q
        sl.location = sh - axis * 0.004
        bpy.context.view_layer.update()
        parent_to_bone(sl, rig, f"upperarm.{side}")
        out.append(sl)
        # shoes: rounded mary-janes with a sole and a strap
        an, to = jpos("ankle", side), jpos("toe", side)
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=28, v_segments=16, radius=1.0)
        for v in bm.verts:
            if v.co.z > 0.35:
                v.co.z = 0.35 + (v.co.z - 0.35) * 0.4
            if v.co.y < 0:
                v.co.y *= 1.25
        mes = bpy.data.meshes.new(f"shoe{side}")
        bm.to_mesh(mes)
        bm.free()
        mes.shade_smooth()
        mes.materials.append(shoe_m)
        shoe = bpy.data.objects.new(f"Lily_shoe_{side}", mes)
        shoe.scale = (0.034, 0.058, 0.036)
        shoe.location = ((an.x + to.x) / 2, (an.y + to.y) / 2 - 0.004, 0.03)
        link_obj(shoe, coll)
        subsurf(shoe, 1, 2)
        sole = lathe(f"Lily_sole_{side}", [(0.0, 0.0), (1.0, 0.0), (1.0, 0.12), (0.0, 0.12)], seg=40, mat=sole_m, coll=coll,
                     y_scale=1.0)
        sole.scale = (0.031, 0.063, 0.05)
        sole.location = (shoe.location.x, shoe.location.y - 0.006, 0.001)
        strap = bpy.data.objects.new(f"Lily_strap_{side}", None)
        cu = bpy.data.curves.new(f"strap{side}", "CURVE")
        cu.dimensions = "3D"
        cu.bevel_depth = 0.0032
        spl = cu.splines.new("BEZIER")
        spl.bezier_points.add(2)
        for bp, p in zip(spl.bezier_points, [(-0.03, -0.012, 0.045), (0.0, -0.022, 0.058), (0.03, -0.012, 0.045)]):
            bp.co = (shoe.location.x + p[0], shoe.location.y + p[1], p[2])
            bp.handle_left_type = bp.handle_right_type = "AUTO"
        cu.materials.append(shoe_m)
        strap = bpy.data.objects.new(f"Lily_strap_{side}", cu)
        link_obj(strap, coll)
        bpy.context.view_layer.update()
        for o in (shoe, sole, strap):
            parent_to_bone(o, rig, f"foot.{side}")
            out.append(o)
    return out, sock_m


def assign_socks(body, sock_m):
    me = body.data
    me.materials.append(sock_m)
    for p in me.polygons:
        if p.center.z < 0.24:
            p.material_index = 1


def build_body(coll, skin_mat):
    rig = build_armature(coll)
    body = skin_body(coll, skin_mat)
    clothes, sock_m = build_clothes(coll, body, rig)
    assign_socks(body, sock_m)
    bind(body, rig)
    subsurf(body, 0, 1)
    for o in clothes:
        if o.name.startswith(("Lily_bodice", "Lily_skirt", "Lily_sash", "Lily_bow", "Lily_collar")):
            if o.name.startswith("Lily_skirt"):
                bind(o, rig, ["pelvis", "spine", "thigh.L", "thigh.R"], power=4.0,
                     bias={"thigh.L": 2.2, "thigh.R": 2.2})
            elif o.name.startswith(("Lily_bow", "Lily_collar")):
                bpy.context.view_layer.update()
                parent_to_bone(o, rig, "spine" if o.name.startswith("Lily_bow") else "chest")
            else:
                bind(o, rig, ["pelvis", "spine", "chest", "neck", "upperarm.L", "upperarm.R"])
    return rig, body
