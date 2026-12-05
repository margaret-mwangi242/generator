"""'Clover' - realistic-but-magical rabbit prototype (separate from production; builds a fresh scene).

blender -b --factory-startup --python blender/proto/realistic/clover.py -- <out_dir> <mode> [options]
modes:
  test                      one 3/4 portrait still (quick look)
  views                     turnaround: front, 3/4 left, side, 3/4 back, back + high 3/4
  expressions               neutral, happy, surprised, curious, sad, sleepy (close-ups)
  anim:<clip>[:res%]        idle | stand | hop  -> PNG frames
  bench                     render-cost benchmark (fur density x environment x resolution)
  save                      save the prototype .blend (new file, never overwrites anything else)
options (key=value): fur=<strands per m2, default 1.5e6> env=<meadow|studio> res=<percent> samples=<n> vol=<0|1>

Everything is procedural (no downloaded assets). The style reference is used only for colour/lighting targets.
"""
import math
import sys
import time
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Euler, Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else ["//", "test"]
OUT = Path(ARGS[0]).resolve()
MODE = ARGS[1]
OPT = dict(a.split("=", 1) for a in ARGS[2:] if "=" in a)
FUR_DENS = float(OPT.get("fur", 2.2e6))
ENV = OPT.get("env", "meadow")
RES = int(OPT.get("res", 100))
SAMPLES = int(OPT.get("samples", 16))
VOL = OPT.get("vol", "1") == "1"
OUT.mkdir(parents=True, exist_ok=True)
T0 = time.time()


def log(*a):
    print("@@", f"{time.time() - T0:7.1f}s", *a, flush=True)


# ----------------------------------------------------------------------------- scene
def reset_scene():
    for c in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.metaballs, bpy.data.armatures,
              bpy.data.node_groups, bpy.data.cameras, bpy.data.lights, bpy.data.hair_curves):
        for x in list(c):
            c.remove(x)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.fps = 24
    sc.render.resolution_x, sc.render.resolution_y = 1280, 720
    sc.render.resolution_percentage = RES
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    e = sc.eevee
    e.taa_render_samples = SAMPLES
    for k, v in (("use_raytracing", True), ("use_shadows", True), ("shadow_ray_count", 2), ("shadow_step_count", 6),
                 ("use_volumetric_shadows", True), ("volumetric_tile_size", "8"), ("volumetric_samples", 48),
                 ("volumetric_end", 25.0), ("use_fast_gi", True)):
        if hasattr(e, k):
            try:
                setattr(e, k, v)
            except Exception:  # noqa: BLE001
                pass
    if hasattr(sc.render, "hair_type"):
        sc.render.hair_type = "STRAND"
        sc.render.hair_subdiv = 1
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Medium High Contrast"
    except Exception:  # noqa: BLE001
        pass
    sc.render.filter_size = 1.2
    return sc


def mat(name, color=(0.8, 0.8, 0.8), rough=0.5, **kw):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (*color, 1)
    p.inputs["Roughness"].default_value = rough
    for k, v in kw.items():
        p.inputs[k].default_value = v
    return m, p


def link_obj(o):
    bpy.context.scene.collection.objects.link(o)
    return o


# ----------------------------------------------------------------------------- body (metaballs -> remeshed mesh)
# semi-axes in metres; the rabbit faces -Y, +X is its left side, ground at z=0
ELLIPSOIDS = [
    # torso
    ((0, 0.045, 0.088), (0.086, 0.085, 0.086)),      # rump / haunches
    ((0, -0.015, 0.082), (0.068, 0.08, 0.07)),       # belly
    ((0, -0.072, 0.098), (0.05, 0.05, 0.066)),       # chest
    ((0, -0.06, 0.13), (0.054, 0.05, 0.044)),        # shoulders
    ((0, -0.098, 0.155), (0.04, 0.04, 0.045)),       # neck
    # head (rabbit: long egg tilted nose-down, eyes on the sides, convex "Roman nose" bridge,
    # narrow muzzle with two whisker pads, small recessed chin)
    ((0, -0.122, 0.208), (0.043, 0.05, 0.044)),      # cranium (narrower than v1)
    ((0, -0.163, 0.205), (0.025, 0.045, 0.022), (0.42, 0, 0)),  # nasal bridge sloping down to the nose
    ((0.026, -0.146, 0.184), (0.026, 0.03, 0.025)),  # cheek L
    ((-0.026, -0.146, 0.184), (0.026, 0.03, 0.025)),
    ((0, -0.184, 0.184), (0.02, 0.026, 0.021)),      # muzzle
    ((0.0092, -0.199, 0.1775), (0.0112, 0.0112, 0.0105)),  # whisker pad L
    ((-0.0092, -0.199, 0.1775), (0.0112, 0.0112, 0.0105)),
    ((0, -0.203, 0.1905), (0.0098, 0.0092, 0.0092)),  # nose
    ((0, -0.181, 0.167), (0.0098, 0.0105, 0.0072)),  # chin (recessed)
    # legs
    ((0.028, -0.118, 0.011), (0.015, 0.026, 0.01)),  # front paw L
    ((-0.028, -0.118, 0.011), (0.015, 0.026, 0.01)),
    ((0.055, 0.045, 0.06), (0.035, 0.06, 0.05)),     # thigh L
    ((-0.055, 0.045, 0.06), (0.035, 0.06, 0.05)),
    ((0.058, -0.02, 0.012), (0.02, 0.065, 0.012)),   # hind foot L
    ((-0.058, -0.02, 0.012), (0.02, 0.065, 0.012)),
    ((0, 0.132, 0.1), (0.022, 0.02, 0.024)),         # tail
]
CAPSULES = [((0.028, -0.085, 0.075), (0.028, -0.104, 0.02), 0.016),   # front legs
            ((-0.028, -0.085, 0.075), (-0.028, -0.104, 0.02), 0.016)]
HEAD_C = Vector((0, -0.135, 0.2))
NOSE_TIP = Vector((0, -0.211, 0.19))
TAIL_C = Vector((0, 0.134, 0.1))
EYE_R = 0.0116
EYE_DIR = {1: Vector((0.86, -0.42, 0.24)).normalized(), -1: Vector((-0.86, -0.42, 0.24)).normalized()}
EAR_LEN, EAR_W, EAR_CUP, EAR_T = 0.102, 0.043, 0.0085, 0.0032


def metaball_scale():
    """Surface radius of a unit metaball at the threshold used (calibrates element sizes)."""
    mb = bpy.data.metaballs.new("probe")
    mb.resolution = mb.render_resolution = 0.02
    mb.threshold = 0.6
    el = mb.elements.new(type="BALL")
    el.radius, el.stiffness = 1.0, 2.0
    o = link_obj(bpy.data.objects.new("probe", mb))
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    s = (max(v.co.x for v in me.vertices) - min(v.co.x for v in me.vertices)) / 2
    bpy.data.objects.remove(o)
    bpy.data.metaballs.remove(mb)
    bpy.data.meshes.remove(me)
    return s


def build_body_mesh():
    s = metaball_scale()
    log("metaball unit surface radius", round(s, 3))
    mb = bpy.data.metaballs.new("CloverMB")
    mb.resolution = mb.render_resolution = 0.004
    mb.threshold = 0.6
    for co, ax, *rot in ELLIPSOIDS:
        m = max(ax)
        el = mb.elements.new(type="ELLIPSOID")
        el.co = co
        el.radius = m / s
        el.size_x, el.size_y, el.size_z = ax[0] / m, ax[1] / m, ax[2] / m
        if rot:
            el.rotation = Euler(rot[0]).to_quaternion()
        el.stiffness = 2.0
    for a, b, r in CAPSULES:
        a, b = Vector(a), Vector(b)
        el = mb.elements.new(type="CAPSULE")
        el.co = (a + b) / 2
        el.radius = r / s
        el.size_x = (b - a).length / 2
        el.rotation = Vector((1, 0, 0)).rotation_difference((b - a).normalized())
        el.stiffness = 2.0
    o = link_obj(bpy.data.objects.new("CloverMB", mb))
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    bpy.data.objects.remove(o)
    tmp = link_obj(bpy.data.objects.new("tmp", me))
    rm = tmp.modifiers.new("Remesh", "REMESH")
    rm.mode, rm.voxel_size = "VOXEL", 0.0034
    sm = tmp.modifiers.new("Smooth", "SMOOTH")
    sm.factor, sm.iterations = 0.6, 6
    dg = bpy.context.evaluated_depsgraph_get()
    me2 = bpy.data.meshes.new_from_object(tmp.evaluated_get(dg))
    bpy.data.objects.remove(tmp)
    bpy.data.meshes.remove(me)
    log("body mesh", len(me2.vertices), "verts")
    return me2


def ear_frame(side):
    B = Vector((0.017 * side, -0.108, 0.24))
    R = (Matrix.Rotation(0.3 * side, 4, "Z") @ Matrix.Rotation(0.17 * side, 4, "Y") @ Matrix.Rotation(-0.24, 4, "X"))
    return Matrix.Translation(B) @ R


def add_ears(bm):
    """Two cupped ears (front = bare skin, back = furry) added to the body bmesh. Returns per-vertex ear info."""
    info = {}
    NU, NS = 26, 12
    for side in (1, -1):
        M = ear_frame(side)

        def w(u):
            # narrow rolled base, widest a little past half-way, rounded tip
            return 0.5 * EAR_W * (0.42 + 0.58 * math.sin(math.pi * min(1.0, u * 1.08))) * max(0.0, 1 - u ** 3) ** 0.55 + 0.0008

        rows_f, rows_b = [], []
        for i in range(NU + 1):
            u = i / NU
            rf, rb = [], []
            for j in range(NS + 1):
                s = -1 + 2 * j / NS
                x = s * w(u)
                cup = EAR_CUP * (1 - s * s) * (0.55 + 0.75 * math.sin(math.pi * min(1.0, u * 1.05)) - 0.3 * u)
                cup -= 0.0055 * s * s * sm(0.32, 0.0, u)          # base edges roll forward into a funnel
                t = EAR_T * (1 - 0.6 * u)
                pf = M @ Vector((x, cup, u * EAR_LEN))
                pb = M @ Vector((x, cup + t, u * EAR_LEN))
                vf, vb = bm.verts.new(pf), bm.verts.new(pb)
                info[vf] = (side, u, s, True)
                info[vb] = (side, u, s, False)
                rf.append(vf)
                rb.append(vb)
            rows_f.append(rf)
            rows_b.append(rb)
        for i in range(NU):
            for j in range(NS):
                f = bm.faces.new((rows_f[i][j], rows_f[i][j + 1], rows_f[i + 1][j + 1], rows_f[i + 1][j]))
                f.material_index = 1
                bm.faces.new((rows_b[i][j], rows_b[i + 1][j], rows_b[i + 1][j + 1], rows_b[i][j + 1]))
        for i in range(NU):            # rims
            for j in (0, NS):
                a, b, c, d = rows_f[i][j], rows_f[i + 1][j], rows_b[i + 1][j], rows_b[i][j]
                bm.faces.new((a, d, c, b) if j == 0 else (a, b, c, d))
        for j in range(NS):            # tip cap
            bm.faces.new((rows_f[NU][j], rows_b[NU][j], rows_b[NU][j + 1], rows_f[NU][j + 1]))
    return info


LID_CAP = {"lidU": 1.0, "lidL": 0.62}


def add_lids(bm, eyes):
    """Eyelid shells (part of the body mesh so the fur grows on them); returns per-vertex lid info."""
    info = {}
    R1 = EYE_R * 1.1
    for side, n in ((1, "L"), (-1, "R")):
        Bm = eye_basis(side)
        up = Bm @ Vector((0, 0, 1))
        for lid, sgn in (("lidU", 1), ("lidL", -1)):
            cap = LID_CAP[lid]
            a = up * sgn
            ref = Bm @ Vector((1, 0, 0))
            oth = a.cross(ref)
            rings, segs = 7, 28
            grid = []
            for i in range(rings + 1):
                th = cap * (i / rings)
                row = []
                for j in range(segs):
                    ph = 2 * math.pi * j / segs
                    dv = a * math.cos(th) + (ref * math.cos(ph) + oth * math.sin(ph)) * math.sin(th)
                    v = bm.verts.new(eyes[side] + dv * R1)
                    info[v] = (side, n, lid, i / rings, a)
                    row.append(v)
                grid.append(row)
            for i in range(rings):
                for j in range(segs):
                    q = (grid[i][j], grid[i][(j + 1) % segs], grid[i + 1][(j + 1) % segs], grid[i + 1][j])
                    f = bm.faces.new(q if sgn > 0 else q[::-1])
                    f.material_index = 2
    return info


NOSE_TOP, NOSE_APEX, NOSE_HW = 0.1962, 0.1842, 0.0066


def nose_mask(p, soft=0.0009):
    """1 inside the small inverted-triangle rabbit nose (front projection), 0 outside."""
    if p.y > -0.194:
        return 0.0
    t = max(0.0, min(1.0, (p.z - NOSE_APEX) / (NOSE_TOP - NOSE_APEX)))
    d = max(p.z - NOSE_TOP, abs(p.x) - NOSE_HW * (0.25 + 0.75 * t), NOSE_APEX - p.z)
    return 1.0 - sm(-soft, soft, d)


def sm(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def g(p, c, r):
    return math.exp(-((p - c).length / r) ** 2)


def eye_centers(me):
    bvh = BVHTree.FromPolygons([v.co for v in me.vertices], [p.vertices for p in me.polygons])
    out = {}
    for side in (1, -1):
        d = EYE_DIR[side]
        c = Vector((0.0, -0.142, 0.211))
        hit, _n, _i, _d = bvh.ray_cast(c + d * 0.15, -d)
        out[side] = hit - d * (EYE_R * 0.55)
    return out


# ----------------------------------------------------------------------------- fur attributes
CREAM, WHITE = Vector((0.90, 0.86, 0.79)), Vector((0.96, 0.955, 0.94))
FAWN, LFAWN = Vector((0.66, 0.44, 0.25)), Vector((0.80, 0.63, 0.45))


def fur_attributes(me, ear_info_idx, eyes, lid_idx):
    n = len(me.vertices)
    L = np.zeros(n, np.float32)
    lift = np.zeros(n, np.float32)
    dens = np.ones(n, np.float32)
    comb = np.zeros((n, 3), np.float32)
    col = np.zeros((n, 3), np.float32)
    for v in me.vertices:
        p, nrm = v.co, v.normal
        i = v.index
        if i in lid_idx:
            side, n_, lid, rr, a = lid_idx[i]
            v_ = p - eyes[side]
            fv = v_ - a * v_.dot(a)
            length, lf = 0.0017, 0.04
            dens[i] = 1.0
            c = WHITE.lerp(CREAM, 0.5)
        elif i in ear_info_idx:
            side, u, s, front = ear_info_idx[i]
            A = (ear_frame(side).to_3x3() @ Vector((0, 0, 1))).normalized()
            fv = A
            length, lf = 0.0035, 0.08
            # inner ear: furred margin + sparse fine white hairs at the base; outer ear fully furred
            dens[i] = ((0.6 * sm(0.7, 0.95, abs(s)) + 0.14 * sm(0.4, 0.05, u)) if front else 1.0)
            if front:
                length = 0.0035 + 0.003 * sm(0.4, 0.05, u)
            c = LFAWN if (not front and u > 0.8) else (WHITE if front else CREAM)
            if not front and u < 0.72:
                c = CREAM.lerp(LFAWN, 0.25 * sm(0.4, 0.8, u))
        else:
            dh = (p - HEAD_C).length
            head = 1 - sm(0.055, 0.075, dh) if p.z > 0.14 else 0.0
            # comb direction: body flows to the tail and down the flanks; head flows away from the nose
            body_dir = Vector((0, 1, -0.35)) + Vector((0, 0, -0.7)) * sm(0.03, 0.07, abs(p.x))
            head_dir = (p - NOSE_TIP).normalized()
            fv = body_dir.lerp(head_dir, head)
            legs = sm(0.075, 0.05, p.z) * sm(-0.06, -0.08, p.y)
            fv = fv.lerp(Vector((0, -0.25, -1)), legs)
            tail = 1 - sm(0.02, 0.035, (p - TAIL_C).length)
            fv = fv.lerp((p - TAIL_C).normalized(), tail)
            # length
            length = 0.016
            length += (0.02 - length) * sm(0.09, 0.06, p.z) * sm(0.03, -0.02, p.y)                 # belly
            length += (0.028 - length) * g(p, Vector((0, -0.105, 0.115)), 0.045)                    # chest ruff
            for sd in (1, -1):
                length += (0.02 - length) * g(p, Vector((0.035 * sd, -0.15, 0.175)), 0.02)          # cheeks
            length += (0.008 - length) * head
            length += (0.0045 - length) * (1 - sm(0.018, 0.03, (p - Vector((0, -0.196, 0.185))).length))  # muzzle
            for sd in (1, -1):        # whisker pads: slightly longer, fluffier
                length += (0.0062 - length) * g(p, Vector((0.0092 * sd, -0.205, 0.1765)), 0.0065)
            length += (0.009 - length) * legs
            length += (0.007 - length) * sm(0.03, 0.015, p.z)                                        # feet
            length += (0.028 - length) * tail
            lf = 0.3 + 0.2 * g(p, Vector((0, -0.105, 0.115)), 0.045) + 0.5 * tail - 0.22 * head
            for sd, ec in eyes.items():
                de = (p - ec).length
                dens[i] *= sm(EYE_R * 1.05, EYE_R * 1.5, de)
                length = length * (0.35 + 0.65 * sm(EYE_R * 1.2, EYE_R * 2.4, de))
            dens[i] *= 1.0 - nose_mask(p, 0.0016)
            length *= 1.0 - 0.6 * nose_mask(p, 0.004)
            # colour: cream body, white chest/muzzle/belly/paws/eye ring, fawn saddle on the back
            c = CREAM.copy()
            c = c.lerp(LFAWN, 0.55 * sm(0.12, 0.17, p.z) * sm(-0.07, -0.02, p.y) * (1 - head))
            white = max(g(p, Vector((0, -0.105, 0.1)), 0.04), sm(0.07, 0.04, p.z) * sm(0.0, -0.05, p.y),
                        1 - sm(0.016, 0.028, (p - Vector((0, -0.194, 0.178))).length), legs)
            for sd, ec in eyes.items():
                white = max(white, 0.8 * (1 - sm(EYE_R * 1.3, EYE_R * 2.2, (p - ec).length)))
            c = c.lerp(WHITE, min(1.0, white))
            c = c.lerp(WHITE, 0.6 * tail * sm(0.1, 0.08, p.z))
        f = fv - nrm * fv.dot(nrm)
        comb[i] = (f.normalized() if f.length > 1e-6 else nrm.orthogonal().normalized())
        L[i], lift[i], col[i] = length, lf, c
    for name, typ, arr in (("fur_len", "FLOAT", L), ("fur_lift", "FLOAT", lift), ("fur_dens", "FLOAT", dens),
                           ("fur_comb", "FLOAT_VECTOR", comb), ("fur_col", "FLOAT_VECTOR", col)):
        a = me.attributes.new(name, typ, "POINT")
        a.data.foreach_set("value" if typ == "FLOAT" else "vector", arr.ravel())


# ----------------------------------------------------------------------------- Geometry Nodes fur
class NB:
    """Tiny node-building helper."""

    def __init__(self, tree):
        self.t, self.n, self.l = tree, tree.nodes, tree.links

    def node(self, typ, **props):
        nd = self.n.new(typ)
        for k, v in props.items():
            setattr(nd, k, v)
        return nd

    def inp(self, nd, name, idx=0):
        socks = [s for s in nd.inputs if s.name == name and s.enabled] or [s for s in nd.inputs if s.name == name]
        return socks[idx]

    def out(self, nd, name=None, idx=0):
        if name is None:
            return [s for s in nd.outputs if s.enabled][idx]
        socks = [s for s in nd.outputs if s.name == name and s.enabled] or [s for s in nd.outputs if s.name == name]
        return socks[0]

    def link(self, a, b):
        self.l.new(a, b)

    def attr(self, name, typ="FLOAT_VECTOR"):
        nd = self.node("GeometryNodeInputNamedAttribute", data_type=typ)
        nd.inputs["Name"].default_value = name
        return self.out(nd, "Attribute")

    def store(self, geo, name, value, typ="FLOAT_VECTOR", domain="POINT"):
        nd = self.node("GeometryNodeStoreNamedAttribute", data_type=typ, domain=domain)
        self.link(geo, nd.inputs["Geometry"])
        nd.inputs["Name"].default_value = name
        if isinstance(value, (int, float, tuple)):
            self.inp(nd, "Value").default_value = value
        else:
            self.link(value, self.inp(nd, "Value"))
        return nd.outputs["Geometry"]

    def vm(self, op, a, b=None, c=None, scale=None):
        nd = self.node("ShaderNodeVectorMath", operation=op)
        for k, v in enumerate((a, b, c)):
            if v is None:
                continue
            if isinstance(v, (tuple, list)):
                nd.inputs[k].default_value = v
            else:
                self.link(v, nd.inputs[k])
        if scale is not None:
            s = [x for x in nd.inputs if x.name == "Scale"][0]
            if isinstance(scale, (int, float)):
                s.default_value = scale
            else:
                self.link(scale, s)
        return nd.outputs["Value"] if op in ("DOT_PRODUCT", "LENGTH", "DISTANCE") else nd.outputs["Vector"]

    def m(self, op, a, b=None, c=None):
        nd = self.node("ShaderNodeMath", operation=op)
        for k, v in enumerate((a, b, c)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                nd.inputs[k].default_value = v
            else:
                self.link(v, nd.inputs[k])
        return nd.outputs[0]


def fur_tree(body, fur_mat, density):
    t = bpy.data.node_groups.new("CloverFur", "GeometryNodeTree")
    t.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    b = NB(t)
    gin = b.node("NodeGroupInput")
    gout = b.node("NodeGroupOutput")
    _ = gin
    oi = b.node("GeometryNodeObjectInfo", transform_space="RELATIVE")
    oi.inputs["Object"].default_value = body
    geo = oi.outputs["Geometry"]
    # deformed position / normal captured on the evaluated (posed) mesh
    pos = b.out(b.node("GeometryNodeInputPosition"))
    nrm = b.out(b.node("GeometryNodeInputNormal"), "Normal")
    geo = b.store(geo, "dpos", pos)
    geo = b.store(geo, "dnor", nrm)
    # back to the rest shape so the strand layout never changes between frames
    sp = b.node("GeometryNodeSetPosition")
    b.link(geo, sp.inputs["Geometry"])
    b.link(b.attr("rest_position"), sp.inputs["Position"])
    rest = sp.outputs["Geometry"]
    dist = b.node("GeometryNodeDistributePointsOnFaces", distribute_method="RANDOM")
    b.link(rest, dist.inputs["Mesh"])
    b.link(b.m("MULTIPLY", b.attr("fur_dens", "FLOAT"), density), dist.inputs["Density"])
    dist.inputs["Seed"].default_value = 7
    pts = dist.outputs["Points"]
    # per-strand frame in posed space
    root_rest = b.out(b.node("GeometryNodeInputPosition"))
    comb_rest = b.attr("fur_comb")
    probe = b.vm("ADD", root_rest, b.vm("SCALE", comb_rest, scale=0.003))
    sns = b.node("GeometryNodeSampleNearestSurface", data_type="FLOAT_VECTOR")
    b.link(rest, sns.inputs["Mesh"])
    b.link(b.attr("dpos"), b.inp(sns, "Value"))
    b.link(probe, sns.inputs["Sample Position"])
    dpos = b.attr("dpos")
    dnor = b.vm("NORMALIZE", b.attr("dnor"))
    dc = b.vm("SUBTRACT", b.out(sns, "Value"), dpos)
    dc = b.vm("SUBTRACT", dc, b.vm("SCALE", dnor, scale=b.vm("DOT_PRODUCT", dc, dnor)))
    dc = b.vm("NORMALIZE", dc)
    rnd = b.node("FunctionNodeRandomValue", data_type="FLOAT")
    b.inp(rnd, "Min").default_value = 0.75
    b.inp(rnd, "Max").default_value = 1.25
    b.inp(rnd, "Seed").default_value = 3
    length = b.m("MULTIPLY", b.attr("fur_len", "FLOAT"), b.out(rnd))
    lift = b.attr("fur_lift", "FLOAT")
    d0 = b.vm("ADD", b.vm("SCALE", dnor, scale=lift), b.vm("SCALE", dc, scale=b.m("SUBTRACT", 1.0, lift)))
    d0 = b.vm("NORMALIZE", d0)
    vor = b.node("ShaderNodeTexVoronoi", voronoi_dimensions="3D", feature="F1")
    vor.inputs["Scale"].default_value = 260.0
    b.link(root_rest, vor.inputs["Vector"])
    clump = b.vm("SUBTRACT", b.out(vor, "Position"), root_rest)
    clump = b.vm("SUBTRACT", clump, b.vm("SCALE", dnor, scale=b.vm("DOT_PRODUCT", clump, dnor)))
    rv = b.node("FunctionNodeRandomValue", data_type="FLOAT")
    b.inp(rv, "Min").default_value = 0.0
    b.inp(rv, "Max").default_value = 1.0
    b.inp(rv, "Seed").default_value = 11
    for name, val, typ in (("s_root", dpos, "FLOAT_VECTOR"), ("s_n", dnor, "FLOAT_VECTOR"),
                           ("s_c", dc, "FLOAT_VECTOR"), ("s_d", d0, "FLOAT_VECTOR"), ("s_k", clump, "FLOAT_VECTOR"),
                           ("s_L", length, "FLOAT"), ("s_rest", root_rest, "FLOAT_VECTOR"),
                           ("fc", b.attr("fur_col"), "FLOAT_VECTOR"), ("fv", b.out(rv), "FLOAT")):
        pts = b.store(pts, name, val, typ)
    # one 6-point strand per root
    line = b.node("GeometryNodeCurvePrimitiveLine")
    line.inputs["Start"].default_value = (0, 0, 0)
    line.inputs["End"].default_value = (0, 0, 1)
    sub = b.node("GeometryNodeSubdivideCurve")
    b.link(line.outputs["Curve"], sub.inputs["Curve"])
    sub.inputs["Cuts"].default_value = 4
    iop = b.node("GeometryNodeInstanceOnPoints")
    b.link(pts, iop.inputs["Points"])
    b.link(sub.outputs["Curve"], iop.inputs["Instance"])
    real = b.node("GeometryNodeRealizeInstances")
    b.link(iop.outputs["Instances"], real.inputs["Geometry"])
    curves = real.outputs["Geometry"]
    tpar = b.out(b.node("ShaderNodeSeparateXYZ"), "Z")
    sep = tpar.node
    b.link(b.vm("SUBTRACT", b.out(b.node("GeometryNodeInputPosition")), b.attr("s_rest")), sep.inputs[0])
    curves = b.store(curves, "fur_t", tpar, "FLOAT")
    t_ = b.attr("fur_t", "FLOAT")
    t2 = b.m("MULTIPLY", t_, t_)
    L = b.attr("s_L", "FLOAT")
    # shape: lift off the skin along d0, bend with the comb and gravity, clump the tips, add frizz + breeze
    bend = b.vm("ADD", b.vm("SCALE", b.attr("s_c"), scale=0.55), (0, 0, -0.45))
    shape = b.vm("ADD", b.vm("SCALE", b.attr("s_d"), scale=t_), b.vm("SCALE", bend, scale=b.m("MULTIPLY", t2, 0.55)))
    off = b.vm("SCALE", shape, scale=L)
    off = b.vm("ADD", off, b.vm("SCALE", b.attr("s_k"), scale=b.m("MULTIPLY", t2, 0.75)))
    nz = b.node("ShaderNodeTexNoise", noise_dimensions="4D")
    nz.inputs["Scale"].default_value = 1.0
    nz.inputs["Detail"].default_value = 1.0
    b.link(b.vm("SCALE", b.attr("s_rest"), scale=420.0), nz.inputs["Vector"])
    st = b.node("GeometryNodeInputSceneTime")
    b.link(b.m("ADD", b.m("MULTIPLY", t_, 1.5), b.m("MULTIPLY", st.outputs["Seconds"], 0.35)), nz.inputs["W"])
    frizz = b.vm("SUBTRACT", nz.outputs["Color"], (0.5, 0.5, 0.5))
    off = b.vm("ADD", off, b.vm("SCALE", frizz, scale=b.m("MULTIPLY", L, b.m("MULTIPLY", t_, 0.7))))
    newp = b.vm("ADD", b.attr("s_root"), off)
    sp2 = b.node("GeometryNodeSetPosition")
    b.link(curves, sp2.inputs["Geometry"])
    b.link(newp, sp2.inputs["Position"])
    rad = b.node("GeometryNodeSetCurveRadius")
    b.link(sp2.outputs["Geometry"], rad.inputs["Curve"])
    b.link(b.m("MULTIPLY", b.m("SUBTRACT", 1.0, b.m("MULTIPLY", t_, 0.85)), 0.00017), rad.inputs["Radius"])
    sm_ = b.node("GeometryNodeSetMaterial")
    b.link(rad.outputs["Curve"], sm_.inputs["Geometry"])
    sm_.inputs["Material"].default_value = fur_mat
    b.link(sm_.outputs["Geometry"], gout.inputs[0])
    return t


def fur_material():
    m = bpy.data.materials.new("CloverFur")
    m.use_nodes = True
    nt = m.node_tree
    p = nt.nodes["Principled BSDF"]
    fc = nt.nodes.new("ShaderNodeAttribute")
    fc.attribute_name, fc.attribute_type = "fc", "GEOMETRY"
    ft = nt.nodes.new("ShaderNodeAttribute")
    ft.attribute_name, ft.attribute_type = "fur_t", "GEOMETRY"
    fv = nt.nodes.new("ShaderNodeAttribute")
    fv.attribute_name, fv.attribute_type = "fv", "GEOMETRY"
    # root darkening (fake self-shadowing inside the coat) and per-strand tone variation
    ramp = nt.nodes.new("ShaderNodeMapRange")
    nt.links.new(ft.outputs["Fac"], ramp.inputs["Value"])
    ramp.inputs["To Min"].default_value = 0.62
    ramp.inputs["To Max"].default_value = 1.0
    var = nt.nodes.new("ShaderNodeMapRange")
    nt.links.new(fv.outputs["Fac"], var.inputs["Value"])
    var.inputs["To Min"].default_value = 0.9
    var.inputs["To Max"].default_value = 1.05
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(ramp.outputs[0], mul.inputs[0])
    nt.links.new(var.outputs[0], mul.inputs[1])
    tint = nt.nodes.new("ShaderNodeVectorMath")
    tint.operation = "SCALE"
    nt.links.new(fc.outputs["Vector"], tint.inputs[0])
    nt.links.new(mul.outputs[0], tint.inputs["Scale"])
    nt.links.new(tint.outputs["Vector"], p.inputs["Base Color"])
    p.inputs["Roughness"].default_value = 0.5
    p.inputs["Specular IOR Level"].default_value = 0.35
    # translucency gives the warm rim glow when the coat is backlit
    tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
    nt.links.new(tint.outputs["Vector"], tr.inputs["Color"])
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.inputs["Fac"].default_value = 0.4
    nt.links.new(p.outputs[0], mix.inputs[1])
    nt.links.new(tr.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], nt.nodes["Material Output"].inputs["Surface"])
    return m


def skin_materials():
    sk, p = mat("CloverSkin", rough=0.85, **{"Sheen Weight": 0.6, "Sheen Roughness": 0.4})
    at = sk.node_tree.nodes.new("ShaderNodeAttribute")
    at.attribute_name, at.attribute_type = "fur_col", "GEOMETRY"
    sc = sk.node_tree.nodes.new("ShaderNodeVectorMath")
    sc.operation = "SCALE"
    sc.inputs["Scale"].default_value = 0.62
    sk.node_tree.links.new(at.outputs["Vector"], sc.inputs[0])
    nm = sk.node_tree.nodes.new("ShaderNodeAttribute")
    nm.attribute_name, nm.attribute_type = "nose_mask", "GEOMETRY"
    nmix = sk.node_tree.nodes.new("ShaderNodeMix")
    nmix.data_type = "RGBA"
    sk.node_tree.links.new(nm.outputs["Fac"], nmix.inputs["Factor"])
    sk.node_tree.links.new(sc.outputs["Vector"], nmix.inputs["A"])
    nmix.inputs["B"].default_value = (0.5, 0.3, 0.3, 1)
    sk.node_tree.links.new(nmix.outputs["Result"], p.inputs["Base Color"])
    rmix = sk.node_tree.nodes.new("ShaderNodeMapRange")
    sk.node_tree.links.new(nm.outputs["Fac"], rmix.inputs["Value"])
    rmix.inputs["To Min"].default_value = 0.85
    rmix.inputs["To Max"].default_value = 0.42          # nose leather is slightly moist
    sk.node_tree.links.new(rmix.outputs[0], p.inputs["Roughness"])
    # inner ear: thin peach skin with subsurface glow and faint veins
    ear, pe = mat("CloverInnerEar", (0.82, 0.5, 0.48), 0.6,
                  **{"Subsurface Weight": 0.55, "Subsurface Scale": 0.003, "Sheen Weight": 0.35,
                     "Sheen Roughness": 0.5})
    pe.inputs["Subsurface Radius"].default_value = (1.0, 0.3, 0.25)
    nt = ear.node_tree
    L = nt.links

    def node(t, **kw):
        n_ = nt.nodes.new(t)
        for k, v in kw.items():
            setattr(n_, k, v)
        return n_

    def math_(op, a, b=None):
        n_ = node("ShaderNodeMath", operation=op)
        for k, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n_.inputs[k].default_value = v
            else:
                L.new(v, n_.inputs[k])
        return n_.outputs[0]

    eu = node("ShaderNodeAttribute", attribute_name="ear_u", attribute_type="GEOMETRY").outputs["Fac"]
    es = node("ShaderNodeAttribute", attribute_name="ear_s", attribute_type="GEOMETRY").outputs["Fac"]
    # depth: deeper/darker pink in the funnel at the base and along the centre groove, pale at the rims
    base = node("ShaderNodeMapRange")
    L.new(eu, base.inputs["Value"])
    base.inputs["From Min"].default_value, base.inputs["From Max"].default_value = 0.0, 0.45
    base.inputs["To Min"].default_value, base.inputs["To Max"].default_value = 1.0, 0.0
    groove = math_("SUBTRACT", 1.0, math_("MULTIPLY", es, es))
    depth = math_("MINIMUM", math_("ADD", math_("MULTIPLY", base.outputs[0], 0.65), math_("MULTIPLY", groove, 0.35)), 1.0)
    cmix = node("ShaderNodeMix", data_type="RGBA")
    L.new(depth, cmix.inputs["Factor"])
    cmix.inputs["A"].default_value = (0.86, 0.56, 0.53, 1)      # pale pink rim
    cmix.inputs["B"].default_value = (0.56, 0.22, 0.24, 1)      # deep pink in the funnel
    # veins: ridged noise stretched along the ear, fading toward the tip
    cv = node("ShaderNodeCombineXYZ")
    L.new(math_("MULTIPLY", es, 3.0), cv.inputs["X"])
    L.new(math_("MULTIPLY", eu, 1.2), cv.inputs["Y"])
    vn = node("ShaderNodeTexNoise")
    vn.inputs["Scale"].default_value = 3.0
    vn.inputs["Detail"].default_value = 3.0
    vn.inputs["Distortion"].default_value = 0.6
    L.new(cv.outputs[0], vn.inputs["Vector"])
    ridge = math_("ABSOLUTE", math_("SUBTRACT", vn.outputs["Fac"], 0.5))
    vein = node("ShaderNodeMapRange")
    L.new(ridge, vein.inputs["Value"])
    vein.inputs["From Min"].default_value, vein.inputs["From Max"].default_value = 0.0, 0.035
    vein.inputs["To Min"].default_value, vein.inputs["To Max"].default_value = 0.45, 0.0
    tipfade = node("ShaderNodeMapRange")
    L.new(eu, tipfade.inputs["Value"])
    tipfade.inputs["From Min"].default_value, tipfade.inputs["From Max"].default_value = 0.55, 0.95
    tipfade.inputs["To Min"].default_value, tipfade.inputs["To Max"].default_value = 1.0, 0.2
    vmix = node("ShaderNodeMix", data_type="RGBA")
    L.new(math_("MULTIPLY", vein.outputs[0], tipfade.outputs[0]), vmix.inputs["Factor"])
    L.new(cmix.outputs["Result"], vmix.inputs["A"])
    vmix.inputs["B"].default_value = (0.42, 0.08, 0.1, 1)
    L.new(vmix.outputs["Result"], pe.inputs["Base Color"])
    # soft skin texture
    tc = node("ShaderNodeTexCoord")
    nz = node("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 700.0
    nz.inputs["Detail"].default_value = 4.0
    L.new(tc.outputs["Object"], nz.inputs["Vector"])
    bp = node("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.25
    bp.inputs["Distance"].default_value = 0.0002
    L.new(nz.outputs["Fac"], bp.inputs["Height"])
    L.new(bp.outputs["Normal"], pe.inputs["Normal"])
    # thin ear tissue: light from behind shines through (pink glow, veins darker)
    tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
    L.new(vmix.outputs["Result"], tr.inputs["Color"])
    mx2 = nt.nodes.new("ShaderNodeMixShader")
    mx2.inputs["Fac"].default_value = 0.3
    nt.links.new(pe.outputs[0], mx2.inputs[1])
    nt.links.new(tr.outputs[0], mx2.inputs[2])
    nt.links.new(mx2.outputs[0], nt.nodes["Material Output"].inputs["Surface"])
    return sk, ear


def lid_skin_material(lid_idx, me):
    edge = np.zeros(len(me.vertices), np.float32)
    for i, (side, n_, lid, rr, a) in lid_idx.items():
        edge[i] = sm(0.8, 1.0, rr)
    at = me.attributes.new("lid_edge", "FLOAT", "POINT")
    at.data.foreach_set("value", edge)
    m, p = mat("CloverLidSkin", (0.6, 0.57, 0.52), 0.8, **{"Sheen Weight": 0.6})
    nt = m.node_tree
    a = nt.nodes.new("ShaderNodeAttribute")
    a.attribute_name, a.attribute_type = "lid_edge", "GEOMETRY"
    mx = nt.nodes.new("ShaderNodeMix")
    mx.data_type = "RGBA"
    nt.links.new(a.outputs["Fac"], mx.inputs["Factor"])
    mx.inputs["A"].default_value = (0.6, 0.57, 0.52, 1)
    mx.inputs["B"].default_value = (0.03, 0.022, 0.02, 1)
    nt.links.new(mx.outputs["Result"], p.inputs["Base Color"])
    return m


# ----------------------------------------------------------------------------- eyes, lids, nose, mouth, whiskers
def eye_material():
    m = bpy.data.materials.new("CloverEye")
    m.use_nodes = True
    nt = m.node_tree
    p = nt.nodes["Principled BSDF"]
    p.inputs["Roughness"].default_value = 0.35
    p.inputs["Coat Weight"].default_value = 1.0
    p.inputs["Coat Roughness"].default_value = 0.02
    p.inputs["Coat IOR"].default_value = 1.38
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    # r = distance from the eye's forward (+Y) axis, normalised to the radius
    r2 = nt.nodes.new("ShaderNodeVectorMath")
    r2.operation = "LENGTH"
    cmb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(sep.outputs["X"], cmb.inputs["X"])
    nt.links.new(sep.outputs["Z"], cmb.inputs["Y"])
    nt.links.new(cmb.outputs[0], r2.inputs[0])
    div = nt.nodes.new("ShaderNodeMath")
    div.operation = "DIVIDE"
    nt.links.new(r2.outputs["Value"], div.inputs[0])
    div.inputs[1].default_value = EYE_R
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 900.0
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    cr = ramp.color_ramp
    cr.elements[0].position, cr.elements[0].color = 0.0, (0.004, 0.003, 0.003, 1)    # pupil
    cr.elements[1].position, cr.elements[1].color = 0.50, (0.006, 0.004, 0.003, 1)
    for pos, c in ((0.56, (0.07, 0.035, 0.015, 1)), (0.80, (0.11, 0.055, 0.025, 1)), (0.9, (0.02, 0.012, 0.01, 1)),
                   (0.97, (0.03, 0.02, 0.018, 1))):
        e = cr.elements.new(pos)
        e.color = c
    add = nt.nodes.new("ShaderNodeMath")
    add.operation = "MULTIPLY_ADD"
    nt.links.new(noise.outputs["Fac"], add.inputs[0])
    add.inputs[1].default_value = 0.06
    nt.links.new(div.outputs[0], add.inputs[2])
    nt.links.new(add.outputs[0], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], p.inputs["Base Color"])
    return m


def uv_sphere_mesh(name, r, seg=32, rings=16, cap=None):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=rings, radius=r)
    if cap is not None:        # keep only the cap within angle 'cap' of +Z
        kill = [v for v in bm.verts if v.co.z < r * math.cos(cap)]
        bmesh.ops.delete(bm, geom=kill, context="VERTS")
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    return me


def eye_basis(side):
    d = EYE_DIR[side]
    up = (Vector((0, 0, 1)) - d * d.z).normalized()
    x = up.cross(d)
    return Matrix((x, d, up)).transposed()   # columns: local X, local Y = look dir, local Z = up


def build_whiskers(mat_w, surf=None):
    cv = bpy.data.hair_curves.new("CloverWhiskers")
    rng = np.random.default_rng(5)
    strands = []
    for side in (1, -1):
        for k in range(8):
            root = Vector((0.016 * side, -0.203 + 0.002 * (k % 3), 0.176 + 0.0028 * (k - 3.5)))
            if surf is not None:
                root = surf((0.0115 + 0.0018 * (k % 3)) * side, 0.1755 + 0.0021 * (k - 3.5), -0.0008)
            ang = (k - 3.5) * 0.13 + rng.uniform(-0.05, 0.05)
            d = Vector((side * math.cos(ang) * 0.85, -0.42, math.sin(ang) * 0.9 - 0.05)).normalized()
            ln = 0.055 + 0.03 * rng.random()
            pts = [root + d * ln * t + Vector((0, 0, -0.012 * t * t)) + Vector((0, 0.01 * t * t, 0)) for t in np.linspace(0, 1, 6)]
            strands.append(pts)
        for k in range(3):          # eyebrow whiskers
            root = Vector((0.03 * side, -0.162 + 0.006 * k, 0.228))
            d = Vector((side * 0.55, -0.3, 0.75)).normalized()
            pts = [root + d * 0.03 * t + Vector((side * 0.006 * t * t, 0, 0)) for t in np.linspace(0, 1, 6)]
            strands.append(pts)
    cv.add_curves([6] * len(strands))
    flat = np.array([c for s in strands for p in s for c in p], np.float32)
    cv.attributes["position"].data.foreach_set("vector", flat)
    rad = cv.attributes.get("radius") or cv.attributes.new("radius", "FLOAT", "POINT")
    rad.data.foreach_set("value", np.tile(np.linspace(0.00022, 0.00004, 6), len(strands)).astype(np.float32))
    cv.materials.append(mat_w)
    return link_obj(bpy.data.objects.new("CloverWhiskers", cv))


# ----------------------------------------------------------------------------- rig
BONES = [  # name, head, tail, parent, deform
    ("root", (0, 0, 0), (0, 0, 0.04), None, False),
    ("hips", (0, 0.06, 0.08), (0, 0.0, 0.09), "root", True),
    ("spine", (0, 0.0, 0.09), (0, -0.07, 0.11), "hips", True),
    ("neck", (0, -0.07, 0.11), (0, -0.105, 0.17), "spine", True),
    ("head", (0, -0.105, 0.17), (0, -0.165, 0.205), "neck", True),
    ("jaw", (0, -0.155, 0.178), (0, -0.185, 0.168), "head", True),
    ("nose", (0, -0.185, 0.188), (0, -0.203, 0.192), "head", True),
    ("tail", (0, 0.13, 0.1), (0, 0.165, 0.112), "hips", True),
]
for _s, _n in ((1, "L"), (-1, "R")):
    BONES += [
        (f"arm.{_n}", (0.028 * _s, -0.075, 0.1), (0.028 * _s, -0.09, 0.05), "spine", True),
        (f"fore.{_n}", (0.028 * _s, -0.09, 0.05), (0.028 * _s, -0.104, 0.018), f"arm.{_n}", True),
        (f"paw.{_n}", (0.028 * _s, -0.104, 0.018), (0.028 * _s, -0.135, 0.008), f"fore.{_n}", True),
        (f"thigh.{_n}", (0.05 * _s, 0.06, 0.09), (0.058 * _s, 0.0, 0.045), "root", True),
        (f"shin.{_n}", (0.058 * _s, 0.0, 0.045), (0.06 * _s, 0.075, 0.02), f"thigh.{_n}", True),
        (f"foot.{_n}", (0.06 * _s, 0.075, 0.014), (0.06 * _s, -0.06, 0.009), f"shin.{_n}", True),
    ]
BODY_DEFORM = ["hips", "spine", "neck", "head", "tail"] + [f"{b}.{n}" for n in "LR" for b in ("arm", "fore", "paw", "thigh", "shin", "foot")]


def build_rig(eyes):
    ad = bpy.data.armatures.new("CloverRig")
    arm = link_obj(bpy.data.objects.new("CloverRig", ad))
    bones = list(BONES)
    for side, n in ((1, "L"), (-1, "R")):
        M = ear_frame(side)
        A = (M.to_3x3() @ Vector((0, 0, 1))).normalized()
        B = M.translation
        bones += [(f"ear1.{n}", tuple(B), tuple(B + A * EAR_LEN * 0.45), "head", True),
                  (f"ear2.{n}", tuple(B + A * EAR_LEN * 0.45), tuple(B + A * EAR_LEN), f"ear1.{n}", True)]
        e = eyes[side]
        d = EYE_DIR[side]
        for bn in ("eye", "lidU", "lidL"):
            bones.append((f"{bn}.{n}", tuple(e), tuple(e + d * 0.012), "head", bn != "eye"))
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for name, h, t, par, dfm in bones:
        eb = ad.edit_bones.new(name)
        eb.head, eb.tail, eb.roll = h, t, 0.0
        eb.use_deform = dfm
        if par:
            eb.parent = ad.edit_bones[par]
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return arm


def seg_dist(p, a, b):
    ab = b - a
    t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    return (p - (a + ab * t)).length


def skin(body, arm, ear_idx, lid_idx):
    me = body.data
    bones = {b.name: (b.head_local.copy(), b.tail_local.copy()) for b in arm.data.bones}
    n = len(me.vertices)
    names = BODY_DEFORM + ["jaw", "nose"] + [f"ear{k}.{s}" for s in "LR" for k in (1, 2)] + \
        [f"{l}.{s}" for s in "LR" for l in ("lidU", "lidL")]
    W = np.zeros((n, len(names)), np.float32)
    col = {nm: i for i, nm in enumerate(names)}
    for v in me.vertices:
        p = v.co
        if v.index in lid_idx:
            side, n_, lid, rr, a = lid_idx[v.index]
            W[v.index, col[f"{lid}.{n_}"]] = 1.0
            continue
        if v.index in ear_idx:
            side, u, s, front = ear_idx[v.index]
            sd = "L" if side == 1 else "R"
            w2 = sm(0.3, 0.75, u)
            hb = sm(0.08, 0.0, u)
            W[v.index, col[f"ear2.{sd}"]] = w2 * (1 - hb)
            W[v.index, col[f"ear1.{sd}"]] = (1 - w2) * (1 - hb)
            W[v.index, col["head"]] = hb
            continue
        for nm in BODY_DEFORM:
            a, b = bones[nm]
            d = seg_dist(p, a, b)
            W[v.index, col[nm]] = 1.0 / (d ** 4 + 1e-9)
    # smooth body weights over the mesh (removes seams between bone regions)
    edges = np.array([e.vertices[:] for e in me.edges])
    body_rows = np.array([i not in ear_idx and i not in lid_idx for i in range(n)])
    W[body_rows] /= W[body_rows].sum(1, keepdims=True)
    for _ in range(6):
        acc = np.zeros_like(W)
        cnt = np.zeros(n)
        np.add.at(acc, edges[:, 0], W[edges[:, 1]])
        np.add.at(acc, edges[:, 1], W[edges[:, 0]])
        np.add.at(cnt, edges[:, 0], 1)
        np.add.at(cnt, edges[:, 1], 1)
        sm_ = acc / np.maximum(cnt, 1)[:, None]
        W[body_rows] = 0.5 * W[body_rows] + 0.5 * sm_[body_rows]
    # jaw (chin) and nose regions
    for v in me.vertices:
        if v.index in ear_idx or v.index in lid_idx:
            continue
        gj = g(v.co, Vector((0, -0.183, 0.166)), 0.011)
        gn = g(v.co, Vector((0, -0.2, 0.191)), 0.009)
        W[v.index] *= (1 - gj) * (1 - gn)
        W[v.index, col["jaw"]] += gj * (1 - gn)
        W[v.index, col["nose"]] += gn
    W /= W.sum(1, keepdims=True)
    W[W < 0.01] = 0
    W /= W.sum(1, keepdims=True)
    for nm in names:
        vg = body.vertex_groups.new(name=nm)
        j = col[nm]
        idx = np.nonzero(W[:, j])[0]
        for i in idx:
            vg.add([int(i)], float(W[i, j]), "REPLACE")
    md = body.modifiers.new("Armature", "ARMATURE")
    md.object = arm


def parent_to_bone(obj, arm, bone):
    mw = obj.matrix_world.copy()
    obj.parent = arm
    obj.parent_type = "BONE"
    obj.parent_bone = bone
    bpy.context.view_layer.update()
    obj.matrix_world = mw


# ----------------------------------------------------------------------------- shape keys (face)
def shape_keys(body, ear_idx, eyes):
    me = body.data
    body.shape_key_add(name="Basis", from_mix=False)
    co = np.array([v.co[:] for v in me.vertices])

    def key(name, fn):
        k = body.shape_key_add(name=name, from_mix=False)
        new = co.copy()
        for i in range(len(co)):
            if i in ear_idx:
                continue
            d = fn(Vector(co[i]))
            if d is not None:
                new[i] += d
        k.data.foreach_set("co", new.ravel())

    def cheeks_up(p):
        out = Vector((0, 0, 0))
        for s in (1, -1):
            w = g(p, Vector((0.03 * s, -0.165, 0.178)), 0.016)
            out += Vector((0.0015 * s, -0.001, 0.0028)) * w
        return out

    key("smile", cheeks_up)
    key("cheek_puff", lambda p: sum((Vector((0.004 * s, -0.001, 0)) * g(p, Vector((0.03 * s, -0.16, 0.18)), 0.02)
                                     for s in (1, -1)), Vector()))
    key("brow_up", lambda p: sum((Vector((0, 0, 0.0028)) * g(p, eyes[s] + Vector((0, 0.002, 0.016)), 0.011)
                                  for s in (1, -1)), Vector()))
    key("brow_sad", lambda p: sum((Vector((0, 0, 0.0022)) * g(p, eyes[s] + Vector((-0.006 * s, -0.006, 0.015)), 0.008)
                                   - Vector((0, 0, 0.0018)) * g(p, eyes[s] + Vector((0.008 * s, 0.006, 0.013)), 0.008)
                                   for s in (1, -1)), Vector()))
    key("nose_twitch", lambda p: Vector((0, -0.0004, 0.0016)) * g(p, Vector((0, -0.206, 0.19)), 0.008))
    key("mouth_open", lambda p: Vector((0, 0.0012, -0.0028)) * g(p, Vector((0, -0.192, 0.171)), 0.008))


# ----------------------------------------------------------------------------- assemble the character
def build_character():
    me = build_body_mesh()
    eyes = eye_centers(me)
    bm = bmesh.new()
    bm.from_mesh(me)
    ear_info = add_ears(bm)
    lid_info = add_lids(bm, eyes)
    bm.verts.index_update()
    ear_idx = {v.index: info for v, info in ear_info.items()}
    lid_idx = {v.index: info for v, info in lid_info.items()}
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    body = link_obj(bpy.data.objects.new("Clover", me))
    eu = np.zeros(len(me.vertices), np.float32)
    es = np.zeros(len(me.vertices), np.float32)
    for i, (side, u, s_, front) in ear_idx.items():
        eu[i], es[i] = u, s_
    nmask = np.array([nose_mask(v.co) for v in me.vertices], np.float32)
    for nm_, arr in (("ear_u", eu), ("ear_s", es), ("nose_mask", nmask)):
        me.attributes.new(nm_, "FLOAT", "POINT").data.foreach_set("value", arr)
    bvh = BVHTree.FromPolygons([v.co for v in me.vertices], [p.vertices for p in me.polygons])

    def surf(x, z, out=0.0003):
        """Point on the front of the face at (x, z), pushed 'out' along the surface normal."""
        hit, nrm_, _i, _d = bvh.ray_cast(Vector((x, -0.3, z)), Vector((0, 1, 0)))
        return hit + nrm_ * out
    skin_m, ear_m = skin_materials()
    me.materials.append(skin_m)
    me.materials.append(ear_m)
    me.materials.append(lid_skin_material(lid_idx, me))
    fur_attributes(me, ear_idx, eyes, lid_idx)
    body.add_rest_position_attribute = True
    shape_keys(body, {**ear_idx, **lid_idx}, eyes)
    arm = build_rig(eyes)
    skin(body, arm, ear_idx, lid_idx)
    log("skinned")
    # eyes + lids
    em = eye_material()
    def lid_material(name, cap):
        m, p = mat(name, (0.86, 0.83, 0.77), 1.0, **{"Sheen Weight": 1.0, "Sheen Roughness": 0.35})
        nt = m.node_tree
        tc = nt.nodes.new("ShaderNodeTexCoord")
        sp = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(tc.outputs["Object"], sp.inputs[0])
        mr = nt.nodes.new("ShaderNodeMapRange")
        nt.links.new(sp.outputs["Z"], mr.inputs["Value"])
        z0 = EYE_R * 1.07 * math.cos(cap)
        mr.inputs["From Min"].default_value = z0
        mr.inputs["From Max"].default_value = z0 + 0.0018
        mx = nt.nodes.new("ShaderNodeMix")
        mx.data_type = "RGBA"
        nt.links.new(mr.outputs[0], mx.inputs["Factor"])
        mx.inputs["A"].default_value = (0.03, 0.022, 0.02, 1)
        mx.inputs["B"].default_value = (0.86, 0.83, 0.77, 1)
        nt.links.new(mx.outputs["Result"], p.inputs["Base Color"])
        wv = nt.nodes.new("ShaderNodeTexWave")
        wv.inputs["Scale"].default_value = 900.0
        wv.inputs["Distortion"].default_value = 6.0
        wv.inputs["Detail"].default_value = 4.0
        nt.links.new(tc.outputs["Object"], wv.inputs["Vector"])
        bp = nt.nodes.new("ShaderNodeBump")
        bp.inputs["Strength"].default_value = 0.6
        bp.inputs["Distance"].default_value = 0.0004
        nt.links.new(wv.outputs["Fac"], bp.inputs["Height"])
        nt.links.new(bp.outputs["Normal"], p.inputs["Normal"])
        return m
    rim_m, _ = mat("CloverEyeRim", (0.035, 0.025, 0.025), 0.45)
    for side, n in ((1, "L"), (-1, "R")):
        E = eyes[side]
        Bm = eye_basis(side)
        eo = link_obj(bpy.data.objects.new(f"Eye.{n}", uv_sphere_mesh("eye", EYE_R, 48, 24)))
        # sphere mesh has +Z poles; rotate so the pupil (+Y in shader) faces outward
        eo.matrix_world = Matrix.Translation(E) @ Bm.to_4x4()
        eo.data.materials.append(em)
        parent_to_bone(eo, arm, f"eye.{n}")
        rim = bmesh.new()
        bmesh.ops.create_circle(rim, segments=40, radius=EYE_R * 0.93)
        rme = bpy.data.meshes.new("rim")
        rim.to_mesh(rme)
        rim.free()
        ro = link_obj(bpy.data.objects.new(f"EyeRim.{n}", rme))
        ro.matrix_world = Matrix.Translation(E + EYE_DIR[side] * EYE_R * 0.36) @ (Bm @ Matrix.Rotation(math.pi / 2, 3, "X")).to_4x4()
        sk = ro.modifiers.new("Skin", "SKIN")
        _ = sk
        for v in rme.skin_vertices[0].data:
            v.radius = (0.0011, 0.0011)
        ro.modifiers.new("Sub", "SUBSURF").levels = 1
        rme.materials.append(rim_m)
        parent_to_bone(ro, arm, "head")
    # nose pad, nostrils, mouth line
    nose_m, _ = mat("CloverNose", (0.55, 0.3, 0.28), 0.38, **{"Subsurface Weight": 0.3, "Subsurface Scale": 0.002})
    dark_m, _ = mat("CloverDark", (0.03, 0.015, 0.015), 0.5)
    _ = nose_m
    # nostrils: two comma-shaped slits along the upper edges of the nose triangle, curling down at the sides
    nos = bpy.data.hair_curves.new("CloverNostrils")
    pts = []
    for s in (1, -1):
        pts.append([surf(0.0012 * s, 0.1954), surf(0.0032 * s, 0.1950), surf(0.0052 * s, 0.1937),
                    surf(0.0061 * s, 0.1915), surf(0.0055 * s, 0.1897)])
    nos.add_curves([5] * len(pts))
    nos.attributes["position"].data.foreach_set("vector", np.array([c for q in pts for p_ in q for c in p_], np.float32))
    rad = nos.attributes.get("radius") or nos.attributes.new("radius", "FLOAT", "POINT")
    rad.data.foreach_set("value", np.tile(np.array([0.00022, 0.0004, 0.00055, 0.0005, 0.00025], np.float32), len(pts)))
    nos.materials.append(dark_m)
    parent_to_bone(link_obj(bpy.data.objects.new("CloverNostrils", nos)), arm, "nose")
    # split upper lip (philtrum) from the nose apex down, then the Y of the mouth under the whisker pads
    mouth = bpy.data.hair_curves.new("CloverMouth")
    pts = [[surf(0, NOSE_APEX + 0.0004), surf(0, 0.1805), surf(0, 0.1768)]]
    for s in (1, -1):
        pts.append([surf(0, 0.1768), surf(0.0028 * s, 0.1755), surf(0.0058 * s, 0.1758), surf(0.0082 * s, 0.1772)])
    mouth.add_curves([len(q) for q in pts])
    mouth.attributes["position"].data.foreach_set("vector", np.array([c for q in pts for p_ in q for c in p_], np.float32))
    rad = mouth.attributes.get("radius") or mouth.attributes.new("radius", "FLOAT", "POINT")
    rad.data.foreach_set("value", np.full(sum(len(q) for q in pts), 0.0004, np.float32))
    mouth.materials.append(dark_m)
    mo = link_obj(bpy.data.objects.new("CloverMouth", mouth))
    parent_to_bone(mo, arm, "jaw")
    # two upper incisors just behind the split lip (peek out when the mouth opens)
    tooth_m, _ = mat("CloverTooth", (0.86, 0.83, 0.74), 0.3, **{"Subsurface Weight": 0.2, "Subsurface Scale": 0.001})
    for s in (1, -1):
        top = surf(0.0012 * s, 0.1768, -0.0012)
        bm_t = bmesh.new()
        bmesh.ops.create_cube(bm_t, size=1.0)
        me_t = bpy.data.meshes.new("tooth")
        bm_t.to_mesh(me_t)
        bm_t.free()
        to = link_obj(bpy.data.objects.new("Tooth", me_t))
        to.matrix_world = Matrix.Translation(top + Vector((0, 0, -0.0016))) @ Matrix.Diagonal((0.0021, 0.0011, 0.0032, 1))
        bv = to.modifiers.new("Bevel", "BEVEL")
        bv.width, bv.segments = 0.25, 3
        me_t.materials.append(tooth_m)
        for p_ in me_t.polygons:
            p_.use_smooth = True
        parent_to_bone(to, arm, "head")
    wm, _ = mat("CloverWhisker", (0.82, 0.8, 0.76), 0.35)
    wo = build_whiskers(wm, surf)
    parent_to_bone(wo, arm, "nose")
    # fur
    fur_data = bpy.data.hair_curves.new("CloverFurData")
    fur = link_obj(bpy.data.objects.new("CloverFur", fur_data))
    fm = fur_material()
    fur_data.materials.append(fm)
    mod = fur.modifiers.new("Fur", "NODES")
    mod.node_group = fur_tree(body, fm, FUR_DENS)
    log("character built")
    return body, arm, fur


# ----------------------------------------------------------------------------- environment
def blade_mesh():
    bm = bmesh.new()
    rows = []
    for i in range(7):
        t = i / 6
        w = 0.0055 * (1 - t) ** 0.8 + 0.0003
        bend = 0.18 * t * t
        rows.append((bm.verts.new((-w, bend, t)), bm.verts.new((w, bend, t))))
    for i in range(6):
        bm.faces.new((rows[i][0], rows[i][1], rows[i + 1][1], rows[i + 1][0]))
    me = bpy.data.meshes.new("blade")
    bm.to_mesh(me)
    bm.free()
    return me


def daisy_mesh():
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=0.0045, radius2=0.004, depth=0.003)
    for k in range(14):
        a = 2 * math.pi * k / 14
        c, s = math.cos(a), math.sin(a)
        vs = [bm.verts.new((c * r - s * w, s * r + c * w, 0.0012 + 0.001 * r / 0.016)) for r, w in
              ((0.004, -0.0016), (0.016, -0.0022), (0.019, 0.0), (0.016, 0.0022), (0.004, 0.0016))]
        bm.faces.new(vs)
    me = bpy.data.meshes.new("daisy")
    bm.to_mesh(me)
    bm.free()
    return me


def build_meadow():
    sc = bpy.context.scene
    world = bpy.data.worlds.new("Meadow") if not sc.world else sc.world
    sc.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (0.22, 0.27, 0.17, 1)
    bg.inputs["Strength"].default_value = 0.45
    # ground
    gm, gp = mat("Ground", (0.05, 0.09, 0.02), 0.9)
    gnz = gm.node_tree.nodes.new("ShaderNodeTexNoise")
    gnz.inputs["Scale"].default_value = 0.6
    gnz.inputs["Detail"].default_value = 8.0
    gmx = gm.node_tree.nodes.new("ShaderNodeMix")
    gmx.data_type = "RGBA"
    gm.node_tree.links.new(gnz.outputs["Fac"], gmx.inputs["Factor"])
    gmx.inputs["A"].default_value = (0.015, 0.035, 0.008, 1)
    gmx.inputs["B"].default_value = (0.09, 0.13, 0.03, 1)
    gm.node_tree.links.new(gmx.outputs["Result"], gp.inputs["Base Color"])
    bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 4, 0))
    ground = bpy.context.active_object
    ground.data.materials.append(gm)
    # grass + daisies + dandelion clocks around the rabbit (density falls off with distance)
    blade = link_obj(bpy.data.objects.new("Blade", blade_mesh()))
    bmat = bpy.data.materials.new("Grass")
    bmat.use_nodes = True
    nt = bmat.node_tree
    p = nt.nodes["Principled BSDF"]
    at = nt.nodes.new("ShaderNodeAttribute")
    at.attribute_name, at.attribute_type = "gcol", "INSTANCER"
    nt.links.new(at.outputs["Vector"], p.inputs["Base Color"])
    p.inputs["Roughness"].default_value = 0.45
    tr = nt.nodes.new("ShaderNodeBsdfTranslucent")
    nt.links.new(at.outputs["Vector"], tr.inputs["Color"])
    mx = nt.nodes.new("ShaderNodeMixShader")
    mx.inputs["Fac"].default_value = 0.35
    nt.links.new(p.outputs[0], mx.inputs[1])
    nt.links.new(tr.outputs[0], mx.inputs[2])
    nt.links.new(mx.outputs[0], nt.nodes["Material Output"].inputs["Surface"])
    bmat.use_backface_culling = False
    blade.data.materials.append(bmat)
    daisy = link_obj(bpy.data.objects.new("Daisy", daisy_mesh()))
    dm, _ = mat("Petal", (0.9, 0.9, 0.86), 0.5, **{"Subsurface Weight": 0.3})
    daisy.data.materials.append(dm)
    puff = link_obj(bpy.data.objects.new("Puff", uv_sphere_mesh("puff", 0.018, 20, 10)))
    pm = bpy.data.materials.new("Puff")
    pm.use_nodes = True
    pp = pm.node_tree.nodes["Principled BSDF"]
    pp.inputs["Base Color"].default_value = (0.95, 0.95, 0.92, 1)
    pp.inputs["Alpha"].default_value = 0.55
    pp.inputs["Transmission Weight"].default_value = 0.5
    pp.inputs["Sheen Weight"].default_value = 1.0
    puff.data.materials.append(pm)
    for o in (blade, daisy, puff):
        o.hide_render = True
        o.hide_viewport = True
    bpy.ops.mesh.primitive_circle_add(vertices=96, radius=7.0, fill_type="NGON", location=(0, 0, 0))
    patch = bpy.context.active_object
    patch.name = "MeadowPatch"
    patch.hide_render = False
    t = bpy.data.node_groups.new("Meadow", "GeometryNodeTree")
    t.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    b = NB(t)
    gi, go = b.node("NodeGroupInput"), b.node("NodeGroupOutput")
    sub = b.node("GeometryNodeSubdivideMesh")
    b.link(gi.outputs[0], sub.inputs["Mesh"])
    sub.inputs["Level"].default_value = 3
    outs = []
    for kind, obj, dens0, dens1, seed, hmin, hmax in (("grass", blade, 8000.0, 260.0, 1, 0.04, 0.15),
                                                    ("daisy", daisy, 30.0, 4.0, 2, 0.6, 1.1),
                                                    ("puff", puff, 4.0, 1.0, 3, 0.8, 1.2)):
        pos = b.out(b.node("GeometryNodeInputPosition"))
        r = b.vm("LENGTH", b.vm("MULTIPLY", pos, (1.0, 1.0, 0.0)))
        dens = b.m("ADD", b.m("MULTIPLY", b.m("EXPONENT", b.m("MULTIPLY", b.m("MULTIPLY", r, r), -0.5)), dens0 - dens1), dens1)
        # clearing where the rabbit sits / hops (x within 0.2 m, y from -0.6 to 0.25): short grass only
        dist = b.node("GeometryNodeDistributePointsOnFaces", distribute_method="RANDOM")
        b.link(sub.outputs["Mesh"], dist.inputs["Mesh"])
        b.link(dens, dist.inputs["Density"])
        dist.inputs["Seed"].default_value = seed
        oi = b.node("GeometryNodeObjectInfo")
        oi.inputs["Object"].default_value = obj
        iop = b.node("GeometryNodeInstanceOnPoints")
        b.link(dist.outputs["Points"], iop.inputs["Points"])
        b.link(oi.outputs["Geometry"], iop.inputs["Instance"])
        rv = b.node("FunctionNodeRandomValue", data_type="FLOAT_VECTOR")
        b.inp(rv, "Min").default_value = (-0.25, -0.25, 0.0)
        b.inp(rv, "Max").default_value = (0.25, 0.25, 6.283)
        b.inp(rv, "Seed").default_value = seed + 10
        b.link(b.out(rv), iop.inputs["Rotation"])
        rs = b.node("FunctionNodeRandomValue", data_type="FLOAT")
        b.inp(rs, "Min").default_value = hmin
        b.inp(rs, "Max").default_value = hmax
        b.inp(rs, "Seed").default_value = seed + 20
        ppos = b.out(b.node("GeometryNodeInputPosition"))
        dnear = b.vm("LENGTH", b.vm("MULTIPLY", b.vm("SUBTRACT", ppos, (0, -0.1, 0)), (1.0, 0.8, 0.0)))
        mrn = b.node("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP")
        b.link(dnear, mrn.inputs["Value"])
        mrn.inputs["From Min"].default_value, mrn.inputs["From Max"].default_value = 0.9, 1.6
        mrn.inputs["To Min"].default_value, mrn.inputs["To Max"].default_value = 0.5, 1.0
        near = mrn.outputs["Result"]
        far = b.m("ADD", 1.0, b.m("MULTIPLY", b.m("MINIMUM", b.vm("LENGTH", b.vm("MULTIPLY", ppos, (1.0, 1.0, 0.0))), 4.0), 0.5))
        scale = b.m("MULTIPLY", b.m("MULTIPLY", b.out(rs), near), far) if kind == "grass" else b.out(rs)
        b.link(scale, iop.inputs["Scale"])
        geo = iop.outputs["Instances"]
        if kind == "grass":
            cr = b.node("FunctionNodeRandomValue", data_type="FLOAT_VECTOR")
            b.inp(cr, "Min").default_value = (0.03, 0.09, 0.01)
            b.inp(cr, "Max").default_value = (0.12, 0.22, 0.03)
            b.inp(cr, "Seed").default_value = 9
            geo = b.store(geo, "gcol", b.out(cr), "FLOAT_VECTOR", "INSTANCE")
        outs.append(geo)
    j = b.node("GeometryNodeJoinGeometry")
    for o in reversed(outs):
        b.link(o, j.inputs[0])
    b.link(j.outputs[0], go.inputs[0])
    patch.modifiers.new("Meadow", "NODES").node_group = t
    patch.data.materials.append(gm)
    # background trees (soft, out of focus) and the low backlighting sun
    tm, _ = mat("Trunk", (0.05, 0.035, 0.025), 0.8)
    lm, _ = mat("Foliage", (0.05, 0.09, 0.03), 0.7, **{"Subsurface Weight": 0.0})
    rng = np.random.default_rng(4)
    for k in range(9):
        x, y = rng.uniform(-6, 6), rng.uniform(5.5, 11)
        bpy.ops.mesh.primitive_cylinder_add(radius=0.18, depth=7, location=(x, y, 3.5))
        bpy.context.active_object.data.materials.append(tm)
        bpy.context.active_object.visible_shadow = False
        for _ in range(3):
            bpy.ops.mesh.primitive_ico_sphere_add(radius=rng.uniform(1.2, 2.2), subdivisions=2,
                                                  location=(x + rng.uniform(-1, 1), y + rng.uniform(-0.5, 0.5), rng.uniform(4, 6.5)))
            bpy.context.active_object.data.materials.append(lm)
            bpy.context.active_object.visible_shadow = False
    sun = bpy.data.lights.new("Sun", "SUN")
    sun.energy = 13.0
    sun.color = (1.0, 0.8, 0.55)
    sun.angle = math.radians(3)
    so = link_obj(bpy.data.objects.new("Sun", sun))
    so.rotation_euler = (math.radians(-64), 0, math.radians(20))    # low, from behind the rabbit (towards -Y)
    fill = bpy.data.lights.new("Fill", "AREA")
    fill.energy, fill.size, fill.color = 7.0, 3.0, (1.0, 0.95, 0.88)
    fo = link_obj(bpy.data.objects.new("Fill", fill))
    fo.location = (-0.9, -1.4, 0.7)
    fo.rotation_euler = Vector((0.9, 1.4, -0.45)).to_track_quat("Z", "Y").to_euler()
    fo.rotation_euler = (math.radians(70), 0, math.radians(-35))
    # warm haze for light shafts
    if VOL:
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 4, 3))
        vol = bpy.context.active_object
        vol.scale = (18, 16, 6)
        vm = bpy.data.materials.new("Haze")
        vm.use_nodes = True
        nt = vm.node_tree
        nt.nodes.remove(nt.nodes["Principled BSDF"])
        pv = nt.nodes.new("ShaderNodeVolumePrincipled")
        pv.inputs["Density"].default_value = 0.018
        pv.inputs["Anisotropy"].default_value = 0.8
        pv.inputs["Color"].default_value = (1.0, 0.86, 0.66, 1)
        nt.links.new(pv.outputs[0], nt.nodes["Material Output"].inputs["Volume"])
        vol.data.materials.append(vm)
    # floating seeds / pollen that turn into bokeh
    em, ep = mat("Pollen", (1, 0.9, 0.7), 0.5, **{"Emission Strength": 6.0})
    ep.inputs["Emission Color"].default_value = (1, 0.85, 0.6, 1)
    for k in range(70):
        o = link_obj(bpy.data.objects.new("Pollen", uv_sphere_mesh("pollen", rng.uniform(0.0015, 0.004), 8, 6)))
        o.location = (rng.uniform(-1.5, 1.5), rng.uniform(-1.2, 3.5), rng.uniform(0.05, 1.2))
        o.data.materials.append(em)
        d = Vector((rng.uniform(-0.15, 0.15), rng.uniform(-0.1, 0.1), rng.uniform(0.02, 0.12)))
        o.keyframe_insert("location", frame=1)
        o.location += d * 10
        o.keyframe_insert("location", frame=241)


def build_studio():
    sc = bpy.context.scene
    world = bpy.data.worlds.new("Studio")
    sc.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.38, 0.4, 0.36, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.7
    gm, _ = mat("Floor", (0.25, 0.27, 0.22), 0.85)
    bpy.ops.mesh.primitive_plane_add(size=6)
    bpy.context.active_object.data.materials.append(gm)
    for name, e, col, loc, rot in (("Key", 60, (1.0, 0.9, 0.78), (-0.9, -0.9, 1.1), (55, 0, -40)),
                                   ("Rim", 90, (1.0, 0.86, 0.66), (0.5, 1.2, 0.8), (-60, 0, 160)),
                                   ("FillS", 18, (0.8, 0.9, 1.0), (1.2, -0.8, 0.5), (70, 0, 55))):
        L = bpy.data.lights.new(name, "AREA")
        L.energy, L.size, L.color = e, 0.8, col
        o = link_obj(bpy.data.objects.new(name, L))
        o.location = loc
        o.rotation_euler = tuple(math.radians(a) for a in rot)


# ----------------------------------------------------------------------------- camera + posing
def camera(name, loc, target, lens=85, fstop=2.0, focus=None):
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.sensor_width = 36
    cd.dof.use_dof = True
    cd.dof.aperture_fstop = fstop
    o = link_obj(bpy.data.objects.new(name, cd))
    o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    cd.dof.focus_distance = ((Vector(focus or target)) - Vector(loc)).length
    bpy.context.scene.camera = o
    return o


def qrot(arm, bone, *rots):
    """Rotation in rest-pose world axes, converted to the bone's local frame."""
    q = Quaternion()
    for axis, ang in rots:
        q = Quaternion(Vector(axis).normalized(), ang) @ q
    R = arm.data.bones[bone].matrix_local.to_quaternion()
    return R.inverted() @ q @ R


X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)


def ear_axes(side):
    M = ear_frame(side).to_3x3()
    return M @ Vector((1, 0, 0)), M @ Vector((0, 0, 1))


def pose(arm, body, p, frame=None):
    """p: dict of high-level controls (all default 0)."""
    gp = p.get
    rots = {}
    rots["hips"] = [(X, -gp("rise", 0) * 1.05 + gp("body_pitch", 0)), (Z, gp("body_yaw", 0))]
    rots["spine"] = [(X, -gp("rise", 0) * 0.25 + 0.03 * gp("breath", 0))]
    rots["neck"] = [(X, gp("rise", 0) * 0.55 + gp("head_pitch", 0) * 0.4), (Z, gp("head_yaw", 0) * 0.4)]
    rots["head"] = [(X, gp("rise", 0) * 0.55 + gp("head_pitch", 0) * 0.6), (Z, gp("head_yaw", 0) * 0.6),
                    (Y, gp("head_tilt", 0))]
    rots["nose"] = [(X, -0.12 * gp("nose", 0))]
    rots["jaw"] = [(X, 0.25 * gp("mouth", 0))]
    rots["tail"] = [(X, -0.3 * gp("tail", 0))]
    for side, n in ((1, "L"), (-1, "R")):
        ax_x, ax_up = ear_axes(side)
        back = gp("ears_back", 0) + gp(f"ear_back.{n}", 0)
        rots[f"ear1.{n}"] = [(ax_x, -0.9 * back), (Y, side * 0.5 * gp("ears_out", 0)),
                             (ax_up, side * 0.9 * gp(f"ear_swivel.{n}", 0))]
        rots[f"ear2.{n}"] = [(Y, side * 0.75 * (gp("ears_droop", 0) + gp(f"ear_bend.{n}", 0)))]
        d = EYE_DIR[side]
        h = d.cross(Vector(Z)).normalized()
        up = gp("lid_up", 0.0)           # 0 = relaxed, 1 = closed
        rots[f"lidU.{n}"] = [(h, -(0.12 + 1.3 * up) + 0.3 * gp("eyes_wide", 0))]
        rots[f"lidL.{n}"] = [(h, 0.1 + 0.7 * gp("lid_low", 0))]
        rots[f"eye.{n}"] = [(Z, 0.25 * gp("look_x", 0)), (h, -0.2 * gp("look_y", 0))]
        arm_ = gp("arms_up", 0)
        rots[f"arm.{n}"] = [(X, -1.25 * arm_)]
        rots[f"fore.{n}"] = [(X, 1.7 * arm_)]
        rots[f"paw.{n}"] = [(X, 0.8 * arm_)]
        rots[f"thigh.{n}"] = [(X, -0.5 * gp("legs_push", 0))]
        rots[f"shin.{n}"] = [(X, 0.9 * gp("legs_push", 0))]
        rots[f"foot.{n}"] = [(X, -0.5 * gp("legs_push", 0))]
    for bone, rl in rots.items():
        pb = arm.pose.bones[bone]
        pb.rotation_quaternion = qrot(arm, bone, *rl)
        if frame is not None:
            pb.keyframe_insert("rotation_quaternion", frame=frame)
    root = arm.pose.bones["root"]
    # root_loc is given in world axes; the root bone points up (+Z), so convert to its local frame
    root.location = root.bone.matrix_local.to_3x3().inverted() @ Vector(gp("root_loc", (0, 0, 0)))
    if frame is not None:
        root.keyframe_insert("location", frame=frame)
    kb = body.data.shape_keys.key_blocks
    for k in ("smile", "cheek_puff", "brow_up", "brow_sad", "nose_twitch", "mouth_open"):
        kb[k].value = gp(k, 0.0)
        if frame is not None:
            kb[k].keyframe_insert("value", frame=frame)


EXPRESSIONS = {
    "neutral": {},
    "happy": {"smile": 1.0, "cheek_puff": 0.4, "lid_low": 0.55, "lid_up": 0.15, "ears_back": 0.25, "ears_out": 0.25,
              "head_tilt": 0.12, "head_pitch": -0.05},
    "surprised": {"eyes_wide": 1.0, "lid_up": -0.15, "brow_up": 1.0, "ears_back": -0.25, "ears_out": -0.15,
                  "head_pitch": 0.08, "mouth": 0.6, "mouth_open": 0.7, "rise": 0.12},
    "curious": {"head_tilt": -0.32, "head_yaw": 0.15, "ear_swivel.L": 0.6, "ear_back.R": -0.15, "nose_twitch": 0.8,
                "nose": 0.6, "brow_up": 0.5, "look_x": 0.3},
    "sad": {"brow_sad": 1.0, "lid_up": 0.35, "ears_back": 0.45, "ears_droop": 1.0, "ears_out": 1.0, "head_pitch": 0.25,
            "look_y": -0.4},
    "sleepy": {"lid_up": 0.75, "lid_low": 0.35, "ears_back": 0.35, "ears_out": 0.45, "ears_droop": 0.5,
               "head_pitch": 0.12, "head_tilt": 0.1},
}


def clip_controls(clip, f):
    t = f / 24.0
    p = {}
    p["breath"] = math.sin(2 * math.pi * 0.9 * t)
    burst = (math.sin(2 * math.pi * 0.35 * t) > 0.3)
    p["nose"] = (0.6 + 0.4 * math.sin(2 * math.pi * 7 * t)) if burst else 0.2
    p["nose_twitch"] = 0.5 * p["nose"]
    blink = min(abs(t - 1.3), abs(t - 3.4), abs(t - 5.1))
    p["lid_up"] = max(0.0, 1 - blink / 0.07) if blink < 0.07 else 0.0
    p["ear_swivel.L"] = 0.35 * math.sin(2 * math.pi * 0.23 * t)
    p["ear_swivel.R"] = 0.3 * math.sin(2 * math.pi * 0.19 * t + 1.3)
    if clip == "idle":
        p["head_yaw"] = 0.28 * math.sin(2 * math.pi * 0.16 * t)
        p["head_pitch"] = 0.06 * math.sin(2 * math.pi * 0.21 * t + 0.4)
        p["look_x"] = 0.4 * math.sin(2 * math.pi * 0.16 * t + 0.3)
        p["head_tilt"] = 0.08 * math.sin(2 * math.pi * 0.11 * t)
    elif clip == "stand":
        rise = sm(0.8, 1.7, t) * (1 - sm(3.9, 4.6, t))
        p["rise"] = rise
        p["arms_up"] = rise
        p["root_loc"] = (0, 0, 0.012 * rise)
        p["head_yaw"] = rise * 0.45 * math.sin(2 * math.pi * 0.35 * (t - 1.7)) * sm(1.7, 2.1, t)
        p["ears_back"] = -0.2 * rise
        p["eyes_wide"] = 0.6 * rise
        p["ear_swivel.L"] += 0.4 * rise * math.sin(2 * math.pi * 0.5 * t)
        p["ear_swivel.R"] -= 0.4 * rise * math.sin(2 * math.pi * 0.5 * t + 0.8)
    elif clip == "hop":
        y = 0.0
        z = 0.0
        pitch = 0.0
        push = 0.0
        reach = 0.0
        for k, t0 in enumerate((0.5, 1.5)):
            u = (t - t0) / 0.55
            y -= 0.22 * sm(0.0, 1.0, u)
            if 0 <= u <= 1:
                z = 0.05 * math.sin(math.pi * u)
                pitch = -0.35 * math.sin(math.pi * u * 1.0) + 0.35 * sm(0.55, 0.9, u) * (1 - sm(0.9, 1.0, u))
                push = math.sin(math.pi * min(1, u * 1.6))
                reach = math.sin(math.pi * u)
        p["root_loc"] = (0, y, z)
        p["body_pitch"] = pitch
        p["legs_push"] = push
        p["arms_up"] = -0.35 * reach
        p["ears_back"] = 0.35 * reach
        p["head_pitch"] = -0.6 * pitch
    return p


# ----------------------------------------------------------------------------- main
def render(path):
    sc = bpy.context.scene
    sc.render.filepath = str(path)
    t = time.time()
    bpy.ops.render.render(write_still=True)
    return time.time() - t


def main():
    sc = reset_scene()
    body, arm, fur = build_character()
    if ENV == "meadow":
        build_meadow()
    else:
        build_studio()
    dg = bpy.context.evaluated_depsgraph_get()
    fe = fur.evaluated_get(dg)
    try:
        nstr = len(fe.data.curves)
    except Exception:  # noqa: BLE001
        nstr = -1
    log("fur strands", nstr)
    focus = (0.0, -0.17, 0.2)
    if MODE == "debug":
        cd = fe.data
        P = np.zeros(len(cd.points) * 3, np.float32)
        cd.attributes["position"].data.foreach_get("vector", P)
        P = P.reshape(-1, 3)
        log("fur bbox", P.min(0).round(3), P.max(0).round(3))
        for nm in ("s_L", "fur_t", "s_root", "s_d", "s_k", "fc"):
            a = cd.attributes.get(nm)
            if a is None:
                log("attr", nm, "MISSING")
                continue
            log("attr", nm, a.domain, a.data_type, [tuple(round(c, 4) for c in (x.vector if hasattr(x, "vector") else (x.value,))) for x in list(a.data)[:6:2]])
        bm_ = body.evaluated_get(dg).data
        log("body bbox", np.array([v.co[:] for v in bm_.vertices]).min(0).round(3), np.array([v.co[:] for v in bm_.vertices]).max(0).round(3))
        a = body.data.attributes["fur_len"]
        vals = np.zeros(len(a.data), np.float32)
        a.data.foreach_get("value", vals)
        log("fur_len min/mean/max", vals.min(), vals.mean(), vals.max())
        return
    if MODE == "test":
        pose(arm, body, {})
        camera("Cam", (-0.5, -0.85, 0.3), (0.0, -0.05, 0.15), 55, 2.8, focus)
        log("render", round(render(OUT / "test.png"), 1))
    elif MODE == "views":
        pose(arm, body, {})
        for name, ang, h in (("front", 0, 0.2), ("three_quarter_left", 40, 0.22), ("side_left", 90, 0.2),
                             ("three_quarter_back", 145, 0.25), ("back", 180, 0.22), ("high_three_quarter", -35, 0.5)):
            a = math.radians(ang)
            loc = (0.85 * math.sin(a), -0.05 - 0.85 * math.cos(a), h)
            camera("Cam_" + name, loc, (0, -0.03, 0.14), 60, 4.0, (0, -0.06, 0.15))
            log(name, round(render(OUT / f"view_{name}.png"), 1))
    elif MODE == "lookdev":
        pose(arm, body, {})
        shots = []
        for name, ang, h in (("front", 0, 0.2), ("three_quarter_left", 40, 0.22), ("side_left", 90, 0.2)):
            a = math.radians(ang)
            shots.append((f"view_{name}", (0.85 * math.sin(a), -0.05 - 0.85 * math.cos(a), h),
                          (0, -0.03, 0.14), 60, 4.0, (0, -0.06, 0.15)))
        shots += [("face_three_quarter", (-0.3, -0.68, 0.26), (0.0, -0.14, 0.235), 60, 3.2, (0.0, -0.18, 0.2)),
                  ("face_front", (0.0, -0.62, 0.23), (0.0, -0.15, 0.2), 85, 4.0, (0.0, -0.2, 0.19)),
                  ("face_profile", (-0.46, -0.18, 0.21), (0.0, -0.16, 0.2), 85, 4.0, (0.0, -0.17, 0.2)),
                  ("ear_inner", (-0.16, -0.5, 0.34), (0.015, -0.1, 0.28), 85, 4.0, (0.02, -0.11, 0.28))]
        only = OPT.get("shots")
        for name, loc, tgt, lens, fs, foc in shots:
            if only and name not in only.split(","):
                continue
            camera("Cam_" + name, loc, tgt, lens, fs, foc)
            log(name, round(render(OUT / f"{name}.png"), 1))
    elif MODE == "expressions":
        camera("CamFace", (-0.3, -0.68, 0.26), (0.0, -0.14, 0.235), 60, 3.2, (0.0, -0.18, 0.2))
        for name, ctl in EXPRESSIONS.items():
            pose(arm, body, ctl)
            log(name, round(render(OUT / f"expr_{name}.png"), 1))
    elif MODE.startswith("anim:"):
        parts = MODE.split(":")
        clip = parts[1]
        n = {"idle": 120, "stand": 120, "hop": 72}[clip]
        for f in range(1, n + 1):
            pose(arm, body, clip_controls(clip, f), frame=f)
        if clip == "hop":
            camera("CamA", (-1.05, -1.3, 0.24), (0, -0.32, 0.12), 50, 4.5, (0, -0.3, 0.14))
        elif clip == "stand":
            camera("CamA", (-0.42, -0.85, 0.3), (0, -0.08, 0.23), 55, 3.5, (0, -0.12, 0.24))
        else:
            camera("CamA", (-0.35, -0.6, 0.24), (0, -0.1, 0.17), 65, 3.0, focus)
        sc.frame_start, sc.frame_end = 1, n
        if "frames" in OPT:  # quick check stills only
            for f in (int(v) for v in OPT["frames"].split(",")):
                sc.frame_set(f)
                log(f"still {clip} f{f}", round(render(OUT / f"check_{clip}_{f:04d}.png"), 1))
            return
        sc.render.filepath = str(OUT / f"{clip}_")
        stamps = []
        bpy.app.handlers.render_write.append(lambda *a: stamps.append(time.time()))
        t = time.time()
        bpy.ops.render.render(animation=True)
        steady = (stamps[-1] - stamps[0]) / max(1, len(stamps) - 1)
        log(f"ANIM {clip} frames={n} total={time.time() - t:.1f}s first={stamps[0] - t:.1f}s steady={steady:.2f}s")
    elif MODE == "bench":
        pose(arm, body, {})
        camera("Cam", (-0.42, -0.62, 0.26), (0.0, -0.1, 0.16), 70, 2.4, focus)
        render(OUT / "bench_warm.png")
        for f in (1, 2, 3):
            sc.frame_set(f)
            t = time.time()
            dg = bpy.context.evaluated_depsgraph_get()
            dg.update()
            pose(arm, body, clip_controls("idle", f * 10))
            bpy.context.view_layer.update()
            tg = time.time() - t
            tr = render(OUT / f"bench_{f}.png")
            log(f"BENCH fur={FUR_DENS:.0f} env={ENV} res={RES}% samples={SAMPLES} vol={int(VOL)} "
                f"strands={nstr} pose+eval={tg:.2f}s render={tr:.2f}s")
    if MODE == "save" or OPT.get("save") == "1":
        bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "clover_prototype.blend"), copy=True)
        log("saved", OUT / "clover_prototype.blend")
    log("DONE")


main()
