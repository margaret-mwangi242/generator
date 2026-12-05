"""Lily: prototype of GENERATOR's new cinematic character style (original design).

A young girl (about 7), built entirely procedurally:
  * sculpted head mesh (brow, sockets, cheeks, nose, lips, chin) with an open mouth slit,
  * layered eyes (fibred iris, glossy coat) with eyelids, lashes and brows,
  * stylised clumped hair (ribbon strands following the skull + two curly pigtails),
  * one smooth body mesh (skin modifier) driven by an armature,
  * a cotton dress with folds, puff sleeves, collar, socks and shoes,
  * facial shape keys for expressions and mouth shapes.
Head origin = head centre; the character faces -Y.
"""
from __future__ import annotations

import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector

from . import mats as M

# ----------------------------------------------------------------------------- helpers


def smooth01(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def gauss(px, pz, cx, cz, sx, sz):
    return np.exp(-(((px - cx) / sx) ** 2 + ((pz - cz) / sz) ** 2))


def link_obj(ob, coll=None):
    (coll or bpy.context.scene.collection).objects.link(ob)
    return ob


def mesh_obj(name, verts, faces, mat=None, coll=None, smooth=True):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    link_obj(ob, coll)
    if smooth:
        me.shade_smooth()
    if mat:
        me.materials.append(mat)
    return ob


def quad_sphere(cuts=40):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    for v in bm.verts:
        v.co = v.co.normalized()
    return bm


def subsurf(ob, levels=1, render=2):
    m = ob.modifiers.new("Subsurf", "SUBSURF")
    m.levels = levels
    m.render_levels = render
    return m


# ----------------------------------------------------------------------------- head

HEAD = dict(rx=0.102, ry=0.106, rz=0.104)
MOUTH_Z = -0.060
EYE_X, EYE_Z, EYE_R = 0.040, 0.006, 0.0228
LID_OPEN_UP, LID_OPEN_LO = -0.62, 0.78     # radians; blink closes the upper lid to ~+0.12


def sculpt_head(P):
    """P: (N,3) unit-sphere points -> sculpted head coordinates (metres)."""
    x, y, z = P[:, 0] * HEAD["rx"], P[:, 1] * HEAD["ry"], P[:, 2] * HEAD["rz"]
    # back of the skull a little fuller, top a little rounder
    y = np.where(y > 0, y * 1.04, y)
    # jaw: narrows towards a soft chin, lower face gets longer
    t = smooth01(-z / HEAD["rz"]) ** 1.2
    x = x * (1 - 0.11 * t ** 1.6)
    y = np.where(y > 0, y * (1 - 0.45 * t), y * (1 - 0.08 * t))
    z = z - 0.006 * t
    front = smooth01(-y / 0.05)                         # 1 on the face, 0 at the sides/back

    def push(cx, cz, sx, sz, amount):
        return amount * gauss(x, z, cx, cz, sx, sz) * front

    dy = np.zeros_like(x)
    # gentle flat face plane so features read from 3/4 views
    dy += push(0.0, -0.01, 0.06, 0.07, 0.006)
    # eye sockets + brow ridge
    for s in (1, -1):
        dy += push(s * EYE_X, EYE_Z, 0.024, 0.02, 0.0075)          # socket (pushes back)
        dy -= push(s * 0.042, 0.036, 0.03, 0.012, 0.004)           # brow
        dy -= push(s * 0.054, -0.042, 0.034, 0.032, 0.0110)        # cheeks (baby fat)
    # nose: soft bridge + button tip with slightly upturned end
    dy -= push(0.0, -0.014, 0.008, 0.018, 0.0025)
    dy -= push(0.0, -0.030, 0.011, 0.009, 0.0105)
    for s in (1, -1):
        dy -= push(s * 0.0100, -0.0355, 0.006, 0.005, 0.0035)      # nostril wings
    # lips + chin
    dy -= push(0.0, MOUTH_Z + 0.007, 0.022, 0.007, 0.0045)        # upper lip
    dy -= push(0.0, MOUTH_Z - 0.009, 0.019, 0.008, 0.0045)        # lower lip
    dy += push(0.0, MOUTH_Z - 0.021, 0.022, 0.006, 0.0018)        # crease under the lip
    dy -= push(0.0, -0.090, 0.026, 0.016, 0.0030)                  # chin
    dy += push(0.0, -0.047, 0.005, 0.006, 0.0010)                  # philtrum groove
    y = y + dy                                          # dy > 0 pushes back (+Y)
    return np.stack([x, y, z], 1)


def build_head(coll, skin_mat, lip_mat=None):
    bm = quad_sphere(58)
    bm.verts.ensure_lookup_table()
    P = np.array([v.co[:] for v in bm.verts])
    H = sculpt_head(P)
    for v, h in zip(bm.verts, H):
        v.co = Vector(h)
    # cut the mouth slit (front faces on the lip line)
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        w = 0.0185                                       # half width of the mouth
        if c.y < -0.06 and abs(c.x) < w and abs(c.z - MOUTH_Z) < 0.0016:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context="FACES")
    for v in bm.verts:                                   # lips meet at rest; jaw_open separates them
        if v.is_boundary:
            v.co.z = MOUTH_Z + (v.co.z - MOUTH_Z) * 0.12
            v.co.y += 0.0012                              # lip edges roll inward slightly
    me = bpy.data.meshes.new("Lily_head")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Lily_head", me)
    link_obj(ob, coll)
    me.shade_smooth()
    me.materials.append(skin_mat)
    co = np.zeros(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    front = smooth01(-y / 0.05)
    blush = np.zeros(len(co))
    for s in (1, -1):
        blush += 0.55 * gauss(x, z, s * 0.056, -0.038, 0.02, 0.016) * front
    blush += 0.25 * gauss(x, z, 0.0, -0.034, 0.01, 0.008) * front          # nose tip warmth
    lips = gauss(x, z, 0.0, MOUTH_Z - 0.001, 0.016, 0.0055) * front
    lips = smooth01(lips * 1.5) * 0.8
    blush = np.clip(blush + 0.55 * lips, 0, 1)
    for nm, arr in (("blush", blush), ("lips", lips)):
        a = me.attributes.new(nm, "FLOAT", "POINT")
        a.data.foreach_set("value", arr.astype(np.float32))
    add_face_shapes(ob, co)
    subsurf(ob, 1, 2)
    return ob


MOUTH_W = 0.0185


def add_face_shapes(ob, co):
    """Facial shape keys. The lip line splits the face exactly: everything under the slit (lower lip,
    chin, jaw) follows the jaw; corners blend so cheeks never tear."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    front = smooth01(-y / 0.04)
    ob.shape_key_add(name="Basis", from_mix=False)

    def key(name, d):
        k = ob.shape_key_add(name=name, from_mix=False)
        k.data.foreach_set("co", (co + d).astype(np.float32).ravel())
        k.slider_max = 1.0
        return k

    band = (np.abs(x) < MOUTH_W + 0.002) & (np.abs(z - MOUTH_Z) < 0.008) & (y < -0.05)
    soft_below = smooth01((MOUTH_Z - z) / 0.014 + 0.5)
    below = np.where(band, (z < MOUTH_Z).astype(float), soft_below)
    lat = np.exp(-(x / 0.050) ** 2)
    chin_zone = smooth01((z + 0.125) / 0.03)                          # fades out under the chin/neck
    w_jaw = below * lat * chin_zone * smooth01(-y / 0.02 + 0.6)
    hinge = np.array([0.0, 0.035, -0.010])
    rel = co - hinge
    d = np.zeros_like(co)
    ang = 0.30
    c, sn = np.cos(ang * w_jaw), np.sin(ang * w_jaw)
    d[:, 1] = (rel[:, 1] * c - rel[:, 2] * sn) - rel[:, 1]
    d[:, 2] = (rel[:, 1] * sn + rel[:, 2] * c) - rel[:, 2]
    upper = (1 - below) * gauss(x, z, 0, MOUTH_Z, MOUTH_W * 1.1, 0.008) * front
    d[:, 2] += 0.002 * upper                                          # upper lip lifts a little
    key("jaw_open", d)

    corner = sum(gauss(x, z, s * MOUTH_W, MOUTH_Z, 0.013, 0.010) for s in (1, -1)) * front
    cheek = sum(gauss(x, z, s * 0.048, -0.040, 0.02, 0.018) for s in (1, -1)) * front
    d = np.zeros_like(co)
    d[:, 0] = 0.0025 * corner * np.sign(x)
    d[:, 2] = 0.0062 * corner + 0.0032 * cheek
    d[:, 1] = 0.0012 * corner - 0.0022 * cheek
    key("smile", d)

    d = np.zeros_like(co)
    d[:, 0] = 0.0055 * corner * np.sign(x)
    d[:, 1] = 0.002 * corner
    key("wide", d)

    lipz = gauss(x, z, 0, MOUTH_Z, 0.022, 0.010) * front
    d = np.zeros_like(co)
    d[:, 0] = -0.0085 * corner * np.sign(x)
    d[:, 1] = -0.004 * lipz
    key("oo", d)

    d = np.zeros_like(co)
    d[:, 2] = -0.0055 * corner
    d[:, 1] = 0.0015 * corner
    key("frown", d)

    d = np.zeros_like(co)
    d[:, 2] = -0.0012 * (1 - below) * lipz + 0.0012 * below * lipz
    d[:, 1] = -0.001 * lipz
    key("press", d)


def mouth_interior(coll, parent):
    ys = surface_y(parent, 0.0, MOUTH_Z)
    """Dark mouth bag, upper teeth and tongue behind the lip slit (children of the head)."""
    dark = M.principled("Lily_mouth", "#4A1416", rough=0.6)
    teeth = M.principled("Lily_teeth", "#F4EFE6", rough=0.3, sss=0.1)
    tongue = M.principled("Lily_tongue", "#C8545A", rough=0.45, sss=0.3)
    obs = []
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=14, radius=1.0)
    me = bpy.data.meshes.new("Lily_mouthbag")
    bm.to_mesh(me)
    bm.free()
    bag = bpy.data.objects.new("Lily_mouthbag", me)
    bag.scale = (0.018, 0.013, 0.012)
    bag.location = (0, ys + 0.021, MOUTH_Z - 0.005)
    me.materials.append(dark)
    me.shade_smooth()
    link_obj(bag, coll)
    obs.append(bag)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=10, radius=1.0)
    me = bpy.data.meshes.new("Lily_teeth")
    bm.to_mesh(me)
    bm.free()
    th = bpy.data.objects.new("Lily_teeth", me)
    th.scale = (0.0135, 0.006, 0.003)
    th.location = (0, ys + 0.0075, MOUTH_Z + 0.002)
    me.materials.append(teeth)
    me.shade_smooth()
    link_obj(th, coll)
    obs.append(th)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=10, radius=1.0)
    me = bpy.data.meshes.new("Lily_tongue")
    bm.to_mesh(me)
    bm.free()
    tg = bpy.data.objects.new("Lily_tongue", me)
    tg.scale = (0.012, 0.011, 0.0045)
    tg.location = (0, ys + 0.014, MOUTH_Z - 0.008)
    me.materials.append(tongue)
    me.shade_smooth()
    link_obj(tg, coll)
    obs.append(tg)
    for o in obs:
        o.parent = parent
    return {"bag": bag, "teeth": th, "tongue": tg}


def surface_y(head_ob, x, z):
    co = np.zeros(len(head_ob.data.vertices) * 3)
    head_ob.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    d = (co[:, 0] - x) ** 2 + (co[:, 2] - z) ** 2
    d[co[:, 1] > 0] = 1e9
    i = np.argsort(d)[:4]
    return float(co[i, 1].mean())


def build_eyes(coll, head_ob, skin_mat, iris="#5B7F3E", lash_col="#2A1610", brow_col="#4A2A1A"):
    eye_m = M.eye_material("Lily_eye", iris=iris)
    lash_m = M.principled("Lily_lash", lash_col, rough=0.5)
    brow_m = M.hair("Lily_brow", "#4A2A1A", "#6A4028")
    rig = {"eyes": [], "lids_up": [], "lids_lo": [], "brows": []}
    for s, side in ((1, "L"), (-1, "R")):
        ys = surface_y(head_ob, s * EYE_X, EYE_Z)
        c = Vector((s * EYE_X, ys + 0.0115, EYE_Z))
        # eye pivot (aim) + eyeball
        piv = bpy.data.objects.new(f"Lily_eye_{side}", None)
        piv.location = c
        link_obj(piv, coll)
        piv.parent = head_ob
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=24, radius=1.0)
        # cornea bulge
        for v in bm.verts:
            if v.co.y < -0.6:
                v.co.y -= 0.12 * ((-v.co.y - 0.6) / 0.4) ** 1.5
        me = bpy.data.meshes.new(f"Lily_eyeball_{side}")
        bm.to_mesh(me)
        bm.free()
        me.shade_smooth()
        me.materials.append(eye_m)
        ball = bpy.data.objects.new(f"Lily_eyeball_{side}", me)
        ball.scale = (EYE_R,) * 3
        link_obj(ball, coll)
        ball.parent = piv
        rig["eyes"].append(piv)
        # lids: skin shells hinged at the eye centre; rotation x opens/closes
        for lo in (False, True):
            lid_piv = bpy.data.objects.new(f"Lily_lid{'lo' if lo else 'up'}_{side}", None)
            lid_piv.location = c
            link_obj(lid_piv, coll)
            lid_piv.parent = head_ob
            bm = bmesh.new()
            bmesh.ops.create_uvsphere(bm, u_segments=36, v_segments=20, radius=1.0)
            kill = [v for v in bm.verts if (v.co.z < 0.0 if not lo else v.co.z > 0.0)]
            bmesh.ops.delete(bm, geom=kill, context="VERTS")
            for v in bm.verts:
                v.co *= 1.045
            me = bpy.data.meshes.new(f"Lily_lidm_{side}{int(lo)}")
            bm.to_mesh(me)
            bm.free()
            me.shade_smooth()
            me.materials.append(skin_mat)
            lid = bpy.data.objects.new(f"Lily_lidm_{side}{int(lo)}", me)
            lid.scale = (EYE_R,) * 3
            link_obj(lid, coll)
            lid.parent = lid_piv
            if not lo:
                # lash line along the lid edge + a few upturned lashes at the outer corner
                cu = bpy.data.curves.new(f"Lily_lashline_{side}", "CURVE")
                cu.dimensions = "3D"
                cu.bevel_depth = 0.0011
                cu.bevel_resolution = 2
                sp = cu.splines.new("POLY")
                n = 14
                sp.points.add(n - 1)
                for i in range(n):
                    a = math.pi * (0.06 + 0.88 * i / (n - 1))
                    px, py = math.cos(a) * 1.1, -math.sin(a) * 1.1
                    sp.points[i].co = (px * EYE_R, py * EYE_R, 0.0, 1)
                    sp.points[i].radius = 0.6 + 0.9 * math.sin(math.pi * i / (n - 1)) + (0.6 if (s * px) > 0.5 else 0)
                ll = bpy.data.objects.new(f"Lily_lashline_{side}", cu)
                cu.materials.append(lash_m)
                link_obj(ll, coll)
                ll.parent = lid_piv
                for k in range(3):
                    a = math.pi * (0.1 + 0.08 * k) if s < 0 else math.pi * (0.9 - 0.08 * k)
                    cu2 = bpy.data.curves.new(f"Lily_lash_{side}{k}", "CURVE")
                    cu2.dimensions = "3D"
                    cu2.bevel_depth = 0.0007
                    sp2 = cu2.splines.new("BEZIER")
                    sp2.bezier_points.add(1)
                    p0 = Vector((math.cos(a) * 1.1 * EYE_R, -math.sin(a) * 1.1 * EYE_R, 0.0))
                    out = Vector((math.cos(a), -math.sin(a) * 0.6, 0.9)).normalized() * 0.006
                    for j, p in enumerate((p0, p0 + out)):
                        bp = sp2.bezier_points[j]
                        bp.co = p
                        bp.handle_left_type = bp.handle_right_type = "AUTO"
                        bp.radius = 1.0 - 0.9 * j
                    o2 = bpy.data.objects.new(f"Lily_lash_{side}{k}", cu2)
                    cu2.materials.append(lash_m)
                    link_obj(o2, coll)
                    o2.parent = lid_piv
            lid_piv.rotation_euler.x = LID_OPEN_LO if lo else LID_OPEN_UP
            (rig["lids_lo"] if lo else rig["lids_up"]).append(lid_piv)
        # eyebrow: tapered soft ribbon following the brow ridge
        cu = bpy.data.curves.new(f"Lily_brow_{side}", "CURVE")
        cu.dimensions = "3D"
        cu.bevel_depth = 0.0024
        cu.bevel_resolution = 3
        sp = cu.splines.new("BEZIER")
        pts = [(-0.017, 0.031), (-0.002, 0.036), (0.014, 0.035), (0.024, 0.029)]
        sp.bezier_points.add(len(pts) - 1)
        for j, (bx, bz) in enumerate(pts):
            gx = s * (EYE_X + bx * s) if s > 0 else s * (EYE_X - bx)
            gx = s * EYE_X + bx * s
            gy = surface_y(head_ob, gx, EYE_Z + bz) - 0.0012
            bp = sp.bezier_points[j]
            bp.co = (gx, gy, EYE_Z + bz)
            bp.handle_left_type = bp.handle_right_type = "AUTO"
            bp.radius = [0.75, 1.0, 0.85, 0.35][j]
        cu.materials.append(brow_m)
        brow_piv = bpy.data.objects.new(f"Lily_browpiv_{side}", None)
        brow_piv.location = (s * EYE_X, 0, EYE_Z + 0.032)
        link_obj(brow_piv, coll)
        brow_piv.parent = head_ob
        br = bpy.data.objects.new(f"Lily_brow_{side}", cu)
        link_obj(br, coll)
        br.parent = brow_piv
        br.location = (-s * EYE_X, 0, -(EYE_Z + 0.032))
        rig["brows"].append(brow_piv)
    return rig


def build_ears(coll, head_ob, skin_mat):
    for s in (1, -1):
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=12, radius=1.0)
        for v in bm.verts:
            if v.co.x * s > 0.3:                       # cupped outer side
                v.co.x -= s * 0.35 * (v.co.x * s - 0.3)
        me = bpy.data.meshes.new(f"Lily_ear{s}")
        bm.to_mesh(me)
        bm.free()
        me.shade_smooth()
        me.materials.append(skin_mat)
        e = bpy.data.objects.new(f"Lily_ear{s}", me)
        e.scale = (0.008, 0.014, 0.021)
        e.location = (s * 0.094, 0.01, -0.012)
        e.rotation_euler = (0.0, 0.0, s * -0.25)
        link_obj(e, coll)
        e.parent = head_ob


# ----------------------------------------------------------------------------- hair

def _cap_point(d, lift=0.0):
    """Point on the hair volume around the skull along unit direction d (head space)."""
    d = Vector(d).normalized()
    rx, ry, rz = HEAD["rx"] * 1.08, HEAD["ry"] * 1.1, HEAD["rz"] * 1.08
    if d.y > 0:
        ry *= 1.04
    k = 1.0 / math.sqrt((d.x / rx) ** 2 + (d.y / ry) ** 2 + (d.z / rz) ** 2)
    return d * (k + lift)


def _slerp(a, b, t):
    a, b = Vector(a).normalized(), Vector(b).normalized()
    dot = max(-1.0, min(1.0, a.dot(b)))
    om = math.acos(dot)
    if om < 1e-4:
        return a
    return (a * math.sin((1 - t) * om) + b * math.sin(t * om)) / math.sin(om)


def _strand(coll, name, pts, radii, mat, bevel):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.resolution_u = 8
    cu.bevel_mode = "OBJECT"
    cu.bevel_object = bevel
    cu.use_fill_caps = True
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(pts) - 1)
    for bp, p, r in zip(sp.bezier_points, pts, radii):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "AUTO"
        bp.radius = r
    cu.materials.append(mat)
    ob = bpy.data.objects.new(name, cu)
    link_obj(ob, coll)
    return ob


class Skull:
    """Ray-casts the sculpted head so hair hugs the real skull (head-local coordinates)."""

    def __init__(self, head_ob):
        from mathutils.bvhtree import BVHTree
        me = head_ob.data
        self.bvh = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [tuple(p.vertices) for p in me.polygons])

    def point(self, d, lift=0.0):
        d = Vector(d).normalized()
        hit = self.bvh.ray_cast(Vector((0, 0, 0)), d, 1.0)
        r = (hit[0] - Vector((0, 0, 0))).length if hit[0] is not None else 0.11
        return d * (r + lift)


def _hairline(theta):
    """Hairline height (head space z) by azimuth: 0 = front (-Y), pi = back."""
    pts = [(0.0, 0.050), (0.45, 0.044), (0.85, 0.028), (1.25, 0.016), (1.55, 0.015), (1.95, -0.02),
           (2.5, -0.07), (math.pi, -0.085)]
    th = abs(theta)
    for (a0, h0), (a1, h1) in zip(pts, pts[1:]):
        if th <= a1:
            u = (th - a0) / (a1 - a0)
            u = u * u * (3 - 2 * u)
            return h0 + (h1 - h0) * u
    return pts[-1][1]


def build_hair(coll, head_ob, rng, base="#4A2616", tip="#62361F"):
    hm = M.hair("Lily_hair", base, tip)
    sk = Skull(head_ob)
    bc = bpy.data.curves.new("Lily_hairbevel", "CURVE")
    bc.dimensions = "2D"
    sp = bc.splines.new("BEZIER")
    sp.bezier_points.add(3)
    W = 0.0125
    for bp, (px, py) in zip(sp.bezier_points, [(1, 0), (0, 0.55), (-1, 0), (0, -0.55)]):
        bp.co = (px * W, py * W, 0)
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    sp.use_cyclic_u = True
    bevel = bpy.data.objects.new("Lily_hairbevel", bc)
    link_obj(bevel, coll)
    bevel.hide_render = bevel.hide_viewport = True
    parts = []
    anchors = [Vector((0.74, 0.30, 0.62)).normalized(), Vector((-0.74, 0.30, 0.62)).normalized()]
    part_x = 0.025

    # sculpted hair shell: outside the hairline it sinks under the skin, so its edge is a smooth
    # intersection with the scalp (no ledge); clump grooves converge on the pigtail anchors
    bm = quad_sphere(56)
    N = 26
    for v in bm.verts:
        d = v.co.normalized()
        pt0 = sk.point(d, 0.0)
        theta = math.atan2(d.x, -d.y)
        mask = smooth01(np.array((pt0.z - _hairline(theta)) / 0.010)).item()
        a = anchors[0] if pt0.x >= part_x * (1 if d.y < 0.3 else 0) else anchors[1]
        # angle around the anchor axis
        ref = Vector((0, -1, 0)) - a * a.dot(Vector((0, -1, 0)))
        ref.normalize()
        perp = d - a * d.dot(a)
        phi = math.atan2(a.cross(ref).dot(perp), ref.dot(perp)) if perp.length > 1e-6 else 0.0
        near = smooth01(np.array((1.0 - d.dot(a)) / 0.25)).item()          # grooves fade into the pigtail
        groove = abs(math.sin(N * phi / 2)) ** 0.45
        crown = 0.0035 * smooth01(np.array((pt0.z - 0.04) / 0.08)).item()  # a little volume on top
        lift = -0.004 + mask * (0.0065 + crown + 0.0024 * groove * near)
        v.co = sk.point(d, lift)
    me = bpy.data.meshes.new("Lily_hairshell")
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    me.materials.append(hm)
    shell = bpy.data.objects.new("Lily_hairshell", me)
    link_obj(shell, coll)
    subsurf(shell, 1, 1)
    parts.append(shell)

    def clump(name, root, target, n=6, lift=(0.004, 0.008), r=(1.1, 1.5, 0.9), tip_taper=False):
        pts, radii = [], []
        for k in range(n):
            t = k / (n - 1)
            d = _slerp(root, target, t)
            pts.append(sk.point(d, lift[0] + lift[1] * math.sin(math.pi * t)))
            rad = 0.35 + (r[1] - 0.35) * math.sin(math.pi * min(1.0, t * 1.15)) ** 0.6
            if tip_taper:
                rad = r[1] * (1 - 0.92 * t ** 1.7) + 0.05
            radii.append(rad)
        return _strand(coll, name, pts, radii, hm, bevel)

    part = 0.22
    lengths = [0.40, 0.47, 0.42, 0.50, 0.45, 0.52]
    for i in range(6):                                    # side-swept fringe, tapering to soft points
        u = i / 5
        root = Vector((part - 0.02 - 0.07 * u, -0.25, 0.97)).normalized()
        ex = 0.50 - 1.0 * u
        tip = Vector((ex + 0.08, -0.93, lengths[i] + 0.08 * abs(ex))).normalized()
        parts.append(clump(f"Lily_hbang{i}", root, tip, n=6, lift=(0.0085, 0.006), r=(1.45, 1.8), tip_taper=True))
    # pigtails: chunky curls around a soft core, with a hair tie
    tie_m = M.principled("Lily_tie", "#F2B33D", rough=0.3, coat=0.5)
    pig_roots = []
    for side, a in enumerate(anchors):
        s = 1 if side == 0 else -1
        pig = bpy.data.objects.new(f"Lily_pigtail_{'L' if s > 0 else 'R'}", None)
        pig.location = sk.point(a, 0.012)
        link_obj(pig, coll)
        pig.parent = head_ob
        pig_roots.append(pig)
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=1.0)
        me2 = bpy.data.meshes.new(f"Lily_tie{s}")
        bm.to_mesh(me2)
        bm.free()
        me2.shade_smooth()
        me2.materials.append(tie_m)
        tie = bpy.data.objects.new(f"Lily_tie{s}", me2)
        tie.scale = (0.021, 0.021, 0.016)
        link_obj(tie, coll)
        tie.parent = pig
        for k in range(10):
            ang = 2 * math.pi * k / 10 + rng.uniform(-0.15, 0.15)
            length = 0.12 + rng.uniform(-0.015, 0.02)
            pts, radii = [], []
            for j in range(7):
                t = j / 6
                spread = 0.010 + 0.022 * math.sin(math.pi * min(1.0, t * 1.3))
                out = s * (0.030 * math.sin(math.pi * 0.55 * t) + 0.01 * t)
                curl = 0.010 * t * math.sin(4.5 * t + ang)
                pts.append(Vector((out + math.cos(ang) * spread + curl, math.sin(ang) * spread * 0.8 + 0.008 * t,
                                   0.006 - length * t ** 1.05)))
                radii.append(1.35 * (1 - 0.9 * t ** 1.5) + 0.05)
            o = _strand(coll, f"Lily_pig{s}_{k}", pts, radii, hm, bevel)
            o.parent = pig
            parts.append(o)
    for o in parts:
        if o.parent is None:
            o.parent = head_ob
    return {"pigtails": pig_roots}
