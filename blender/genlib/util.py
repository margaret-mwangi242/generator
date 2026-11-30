"""Low-level helpers: colours, materials, procedural meshes, keyframes."""
from __future__ import annotations

import math

import bmesh
import bpy
from mathutils import Vector

_MAT_CACHE: dict = {}


def reset_caches():
    _MAT_CACHE.clear()


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_rgba(h: str, alpha: float = 1.0) -> tuple:
    h = (h or "#FFFFFF").lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b), alpha)


def mix_hex(a: str, b: str, t: float) -> str:
    a, b = a.lstrip("#"), b.lstrip("#")
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb))


def material(color: str, rough: float = 0.55, emission: float = 0.0, metallic: float = 0.0,
             alpha: float = 1.0, coat: float = 0.0, name: str | None = None):
    key = (color, round(rough, 3), emission, metallic, alpha, coat)
    if name is None and key in _MAT_CACHE:
        return _MAT_CACHE[key]
    m = bpy.data.materials.new(name or f"M_{color.lstrip('#')}")
    rgba = hex_rgba(color, alpha)
    m.diffuse_color = rgba
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = nt.nodes.get("Material Output") or nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(bsdf.outputs[0], out.inputs[0])
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metallic
    if coat:
        bsdf.inputs["Coat Weight"].default_value = coat
    if emission:
        bsdf.inputs["Emission Color"].default_value = rgba
        bsdf.inputs["Emission Strength"].default_value = emission
    if alpha < 1.0:
        bsdf.inputs["Alpha"].default_value = alpha
        try:
            m.surface_render_method = "BLENDED"
        except (AttributeError, TypeError):
            pass
    if name is None:
        _MAT_CACHE[key] = m
    return m


def gradient_material(colors: list[str], axis: str = "X", emission: float = 0.0, name: str = "Gradient"):
    """Material whose colour varies along an object axis (used for rainbow text, stripes)."""
    m = bpy.data.materials.new(name)
    m.diffuse_color = hex_rgba(colors[0])
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs[axis], ramp.inputs[0])
    el = ramp.color_ramp.elements
    for i, c in enumerate(colors):
        pos = i / max(1, len(colors) - 1)
        e = el[i] if i < 2 else el.new(pos)
        e.position = pos
        e.color = hex_rgba(c)
    nt.links.new(ramp.outputs[0], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.35
    bsdf.inputs["Coat Weight"].default_value = 0.4
    if emission:
        nt.links.new(ramp.outputs[0], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = emission
    return m


def stripe_material(c1: str, c2: str, scale: float = 6.0, name: str = "Stripes", rings: bool = False):
    m = bpy.data.materials.new(name)
    m.diffuse_color = hex_rgba(c1)
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.wave_type = "RINGS" if rings else "BANDS"
    wave.inputs["Scale"].default_value = scale
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    ramp.color_ramp.elements[0].color = hex_rgba(c1)
    ramp.color_ramp.elements[1].position = 0.5
    ramp.color_ramp.elements[1].color = hex_rgba(c2)
    nt.links.new(wave.outputs["Fac"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.3
    bsdf.inputs["Coat Weight"].default_value = 0.5
    return m


# ----------------------------------------------------------------------------- objects
def collection():
    return bpy.context.scene.collection


def empty(name: str, loc=(0, 0, 0), parent=None, size: float = 0.2):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_size = size
    collection().objects.link(ob)
    ob.parent = parent
    ob.location = loc
    return ob


def _finish(name, bm, mat, loc, rot, scale, parent, smooth=True, bevel=0.0):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if smooth:
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if mat is not None:
        me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    collection().objects.link(ob)
    ob.parent = parent
    ob.location = loc
    ob.rotation_euler = rot
    ob.scale = scale
    if bevel:
        mod = ob.modifiers.new("Bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 3
        mod.limit_method = "ANGLE"
    return ob


def sphere(name, radius=0.5, loc=(0, 0, 0), scale=(1, 1, 1), mat=None, parent=None, rot=(0, 0, 0), seg=24, rings=14):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=rings, radius=radius)
    return _finish(name, bm, mat, loc, rot, scale, parent)


def ico(name, radius=0.5, loc=(0, 0, 0), scale=(1, 1, 1), mat=None, parent=None, subdiv=2, smooth=True, rot=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=radius)
    return _finish(name, bm, mat, loc, rot, scale, parent, smooth=smooth)


def cylinder(name, radius=0.5, depth=1.0, loc=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1), mat=None, parent=None,
             seg=24, radius2=None, smooth=True, bevel=0.0):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=seg, radius1=radius,
                          radius2=radius if radius2 is None else radius2, depth=depth)
    ob = _finish(name, bm, mat, loc, rot, scale, parent, smooth=smooth, bevel=bevel)
    if smooth:
        # keep caps flat-looking
        mod = ob.modifiers.new("Smooth", "EDGE_SPLIT") if seg <= 32 else None
        if mod:
            mod.split_angle = math.radians(50)
    return ob


def cone(name, radius=0.5, depth=1.0, loc=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1), mat=None, parent=None,
         seg=24, radius2=0.0):
    return cylinder(name, radius, depth, loc, rot, scale, mat, parent, seg, radius2=radius2)


def box(name, size=(1, 1, 1), loc=(0, 0, 0), rot=(0, 0, 0), mat=None, parent=None, bevel=0.04):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    ob = _finish(name, bm, mat, loc, rot, size, parent, smooth=False)
    if bevel:
        mod = ob.modifiers.new("Bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 3
        mod.affect = "EDGES"
        try:
            mod.harden_normals = True
        except AttributeError:
            pass
    return ob


def tube_arc(name, R=0.3, r=0.03, a0=0.0, a1=math.pi, loc=(0, 0, 0), rot=(0, 0, 0), mat=None, parent=None,
             nu=24, nv=10, plane="XZ", scale=(1, 1, 1), taper: float = 1.0):
    """A tube bent along a circular arc (smiles, tails, rainbows, candy canes, rings)."""
    full = abs((a1 - a0) - 2 * math.pi) < 1e-6
    bm = bmesh.new()
    rings = []
    count = nu if full else nu + 1
    for i in range(count):
        a = a0 + (a1 - a0) * i / nu
        rr = r * (1.0 + (taper - 1.0) * (i / max(1, count - 1)))
        c = Vector((R * math.cos(a), 0, R * math.sin(a)))
        radial = Vector((math.cos(a), 0, math.sin(a)))
        ring = []
        for j in range(nv):
            b = 2 * math.pi * j / nv
            off = radial * math.cos(b) * rr + Vector((0, 1, 0)) * math.sin(b) * rr
            p = c + off
            if plane == "XY":
                p = Vector((p.x, p.z, p.y))
            ring.append(bm.verts.new(p))
        rings.append(ring)
    for i in range(len(rings) - (0 if full else 1)):
        ra, rb = rings[i], rings[(i + 1) % len(rings)]
        for j in range(nv):
            bm.faces.new((ra[j], ra[(j + 1) % nv], rb[(j + 1) % nv], rb[j]))
    if not full:
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _finish(name, bm, mat, loc, rot, scale, parent)


def star_prism(name, outer=0.5, inner=0.22, depth=0.15, loc=(0, 0, 0), rot=(0, 0, 0), mat=None,
               parent=None, scale=(1, 1, 1), points=5):
    """Flat five-pointed star facing -Y (towards the camera)."""
    bm = bmesh.new()
    front, back = [], []
    for i in range(points * 2):
        a = math.pi / 2 + i * math.pi / points
        rr = outer if i % 2 == 0 else inner
        x, z = rr * math.cos(a), rr * math.sin(a)
        front.append(bm.verts.new((x, -depth / 2, z)))
        back.append(bm.verts.new((x, depth / 2, z)))
    cf = bm.verts.new((0, -depth / 2 - depth * 0.6, 0))
    cb = bm.verts.new((0, depth / 2 + depth * 0.6, 0))
    n = len(front)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((front[i], front[j], cf))
        bm.faces.new((back[j], back[i], cb))
        bm.faces.new((front[j], front[i], back[i], back[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _finish(name, bm, mat, loc, rot, scale, parent, smooth=False)


def heart(name, size=0.4, loc=(0, 0, 0), mat=None, parent=None, rot=(0, 0, 0)):
    """Puffy heart built from two spheres and a cone, facing -Y."""
    root = empty(name, loc, parent)
    root.rotation_euler = rot
    s = size
    sphere(name + "_l", s * 0.5, (-s * 0.32, 0, s * 0.18), (1, 0.6, 1), mat, root, seg=20, rings=12)
    sphere(name + "_r", s * 0.5, (s * 0.32, 0, s * 0.18), (1, 0.6, 1), mat, root, seg=20, rings=12)
    cone(name + "_c", s * 0.74, s * 0.95, (0, 0, -s * 0.28), (math.pi, 0, 0), (1, 0.45, 1), mat, root, seg=20)
    return root


def text_object(name, body, size=1.0, extrude=0.08, bevel=0.025, loc=(0, 0, 0), mat=None, parent=None):
    cu = bpy.data.curves.new(name, "FONT")
    cu.body = body
    cu.size = size
    cu.extrude = extrude
    cu.bevel_depth = bevel
    cu.bevel_resolution = 2
    cu.align_x = "CENTER"
    cu.align_y = "CENTER"
    cu.space_line = 0.9
    ob = bpy.data.objects.new(name, cu)
    collection().objects.link(ob)
    if mat is not None:
        cu.materials.append(mat)
    ob.parent = parent
    ob.location = loc
    ob.rotation_euler = (math.pi / 2, 0, 0)  # stand upright, facing -Y
    return ob


def no_shadow(ob, recursive: bool = True):
    """Stop an object (and its children) casting shadows - used for floating effects,
    transparent bubbles and on-screen text, which otherwise add shadow noise."""
    obs = [ob] + (list(ob.children_recursive) if recursive else [])
    for o in obs:
        try:
            o.visible_shadow = False
        except AttributeError:
            pass


# ----------------------------------------------------------------------------- animation
def key(ob, path: str, frame: int, value=None):
    if value is not None:
        setattr(ob, path, value)
    ob.keyframe_insert(path, frame=frame)


def key_transform(ob, frame, loc=None, rot=None, scale=None):
    if loc is not None:
        ob.location = loc
        ob.keyframe_insert("location", frame=frame)
    if rot is not None:
        ob.rotation_euler = rot
        ob.keyframe_insert("rotation_euler", frame=frame)
    if scale is not None:
        ob.scale = scale
        ob.keyframe_insert("scale", frame=frame)


def smoothstep(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def pop_scale(t: float, t_in: float, t_out: float | None, dur: float = 0.35) -> float:
    """Bouncy appear/disappear scale factor for overlays and props."""
    if t < t_in:
        return 0.0
    if t_out is not None and t > t_out:
        return 0.0
    k = (t - t_in) / dur
    s = 1.0
    if k < 1.0:
        s = math.sin(k * math.pi * 0.5) * (1 + 0.25 * math.sin(k * math.pi))
    if t_out is not None:
        ko = (t_out - t) / (dur * 0.7)
        if ko < 1.0:
            s *= max(0.0, ko)
    return max(0.0, s)
