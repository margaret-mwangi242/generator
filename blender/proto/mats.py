"""Materials for the cinematic prototype (Blender 5.x Principled BSDF, Eevee-friendly)."""
from __future__ import annotations

import bpy


def hex_rgb(h: str, a: float = 1.0):
    h = h.lstrip("#")
    srgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb]
    return (*lin, a)


def _new(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    return m, nt, bsdf


def _set(bsdf, key, val):
    if key in bsdf.inputs:
        bsdf.inputs[key].default_value = val


def principled(name, color, rough=0.5, sss=0.0, sss_radius=(1.0, 0.35, 0.2), coat=0.0, sheen=0.0,
               sheen_tint=None, spec=0.5, metal=0.0, emission=None, alpha=1.0):
    m, nt, b = _new(name)
    _set(b, "Base Color", hex_rgb(color))
    _set(b, "Roughness", rough)
    _set(b, "Metallic", metal)
    _set(b, "Specular IOR Level", spec)
    if sss:
        _set(b, "Subsurface Weight", sss)
        _set(b, "Subsurface Radius", sss_radius)
        _set(b, "Subsurface Scale", 0.02)
    if coat:
        _set(b, "Coat Weight", coat)
        _set(b, "Coat Roughness", 0.08)
    if sheen:
        _set(b, "Sheen Weight", sheen)
        if sheen_tint:
            _set(b, "Sheen Tint", hex_rgb(sheen_tint))
    if emission:
        _set(b, "Emission Color", hex_rgb(emission[0]))
        _set(b, "Emission Strength", emission[1])
    if alpha < 1:
        _set(b, "Alpha", alpha)
    return m


def link(nt, a, out, b, inp):
    nt.links.new(a.outputs[out], b.inputs[inp])


def skin(name, base="#EDB48C", blush="#E57F72"):
    """Skin with subsurface scattering, a soft blush on cheeks/nose/lips from the 'blush' attribute
    and very fine pore-scale bump so highlights break up naturally."""
    m = principled(name, base, rough=0.48, sss=0.25, sss_radius=(1.0, 0.4, 0.25), spec=0.45)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "blush"
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = hex_rgb(base)
    mix.inputs["B"].default_value = hex_rgb(blush)
    link(nt, attr, "Fac", mix, "Factor")
    link(nt, mix, "Result", b, "Base Color")
    lips = nt.nodes.new("ShaderNodeAttribute")
    lips.attribute_name = "lips"
    rmix = nt.nodes.new("ShaderNodeMapRange")
    rmix.inputs["To Min"].default_value = 0.48
    rmix.inputs["To Max"].default_value = 0.3
    link(nt, lips, "Fac", rmix, "Value")
    link(nt, rmix, "Result", b, "Roughness")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 900.0
    noise.inputs["Detail"].default_value = 4.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.012
    bump.inputs["Distance"].default_value = 0.0003
    link(nt, noise, "Fac", bump, "Height")
    link(nt, bump, "Normal", b, "Normal")
    return m


def hair(name, base="#3E1F12", tip="#7A4628"):
    """Stylised hair: rich two-tone colour variation, fine strand bump, soft glossy highlight."""
    m = principled(name, base, rough=0.34, sheen=0.08, sheen_tint="#FFE0C0", spec=0.55, coat=0.2)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (12.0, 12.0, 12.0)
    link(nt, tc, "Object", mp, "Vector")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 1.0
    noise.inputs["Detail"].default_value = 8.0
    link(nt, mp, "Vector", noise, "Vector")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.42
    ramp.color_ramp.elements[0].color = hex_rgb(base)
    ramp.color_ramp.elements[1].position = 0.62
    ramp.color_ramp.elements[1].color = hex_rgb(tip)
    link(nt, noise, "Fac", ramp, "Fac")
    link(nt, ramp, "Color", b, "Base Color")
    streak = nt.nodes.new("ShaderNodeTexWave")
    streak.inputs["Scale"].default_value = 3.0
    streak.inputs["Distortion"].default_value = 4.0
    link(nt, mp, "Vector", streak, "Vector")
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.07
    bump.inputs["Distance"].default_value = 0.0006
    link(nt, streak, "Fac", bump, "Height")
    link(nt, bump, "Normal", b, "Normal")
    return m


def fabric(name, color, weave=420.0, sheen=0.6, rough=0.75, pattern=None):
    """Cotton-like cloth: woven micro bump + sheen; optional soft pattern colour (polka dots)."""
    m = principled(name, color, rough=rough, sheen=sheen, sheen_tint="#FFFFFF", spec=0.3)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    w1 = nt.nodes.new("ShaderNodeTexWave")
    w1.inputs["Scale"].default_value = weave
    w1.bands_direction = "X"
    w2 = nt.nodes.new("ShaderNodeTexWave")
    w2.inputs["Scale"].default_value = weave
    w2.bands_direction = "Z"
    link(nt, tc, "Object", w1, "Vector")
    link(nt, tc, "Object", w2, "Vector")
    mx = nt.nodes.new("ShaderNodeMath")
    mx.operation = "MULTIPLY"
    link(nt, w1, "Fac", mx, 0)
    link(nt, w2, "Fac", mx, 1)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    bump.inputs["Distance"].default_value = 0.0006
    link(nt, mx, "Value", bump, "Height")
    link(nt, bump, "Normal", b, "Normal")
    if pattern:
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.inputs["Scale"].default_value = pattern[1]
        vor.feature = "DISTANCE_TO_EDGE" if False else "F1"
        link(nt, tc, "Object", vor, "Vector")
        cr = nt.nodes.new("ShaderNodeValToRGB")
        cr.color_ramp.interpolation = "EASE"
        cr.color_ramp.elements[0].position = 0.16
        cr.color_ramp.elements[0].color = hex_rgb(pattern[0])
        cr.color_ramp.elements[1].position = 0.2
        cr.color_ramp.elements[1].color = hex_rgb(color)
        link(nt, vor, "Distance", cr, "Fac")
        link(nt, cr, "Color", b, "Base Color")
    return m


def eye_material(name, iris="#4F7A3A", iris_dark="#1F3416", sclera="#F6F2EC"):
    """Eyeball: sclera, radial-fibred iris with darker limbal ring, pupil, all under a glossy coat.
    Uses object coordinates: the eye looks along -Y, iris centred on the -Y pole."""
    m = principled(name, sclera, rough=0.25, coat=1.0, spec=0.6, sss=0.1)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    link(nt, tc, "Object", sep, "Vector")
    # radial distance from the -Y axis (normalised to radius 1 eyeball)
    sq = []
    for comp in ("X", "Z"):
        p = nt.nodes.new("ShaderNodeMath")
        p.operation = "POWER"
        p.inputs[1].default_value = 2.0
        link(nt, sep, comp, p, 0)
        sq.append(p)
    add = nt.nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    link(nt, sq[0], "Value", add, 0)
    link(nt, sq[1], "Value", add, 1)
    r = nt.nodes.new("ShaderNodeMath")
    r.operation = "SQRT"
    link(nt, add, "Value", r, 0)
    # front hemisphere only (y < 0)
    front = nt.nodes.new("ShaderNodeMath")
    front.operation = "LESS_THAN"
    front.inputs[1].default_value = 0.0
    link(nt, sep, "Y", front, 0)
    # iris fibres: noise stretched radially via angle
    ang = nt.nodes.new("ShaderNodeMath")
    ang.operation = "ARCTAN2"
    link(nt, sep, "Z", ang, 0)
    link(nt, sep, "X", ang, 1)
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    link(nt, ang, "Value", comb, "X")
    link(nt, r, "Value", comb, "Y")
    sc = nt.nodes.new("ShaderNodeVectorMath")
    sc.operation = "MULTIPLY"
    sc.inputs[1].default_value = (9.0, 1.2, 1.0)
    link(nt, comb, "Vector", sc, 0)
    fib = nt.nodes.new("ShaderNodeTexNoise")
    fib.inputs["Scale"].default_value = 3.0
    fib.inputs["Detail"].default_value = 6.0
    link(nt, sc, "Vector", fib, "Vector")
    # iris colour: dark ring at the edge, lighter fibres, warm centre
    ir = nt.nodes.new("ShaderNodeValToRGB")
    e = ir.color_ramp.elements
    e[0].position, e[0].color = 0.0, hex_rgb("#C9A24A")
    e[1].position, e[1].color = 1.0, hex_rgb(iris_dark)
    e.new(0.45).color = hex_rgb(iris)
    mixf = nt.nodes.new("ShaderNodeMath")
    mixf.operation = "MULTIPLY_ADD"
    mixf.inputs[1].default_value = 0.35
    link(nt, fib, "Fac", mixf, 0)
    link(nt, r, "Value", mixf, 2)
    link(nt, mixf, "Value", ir, "Fac")
    # radial zones
    zone = nt.nodes.new("ShaderNodeValToRGB")
    z = zone.color_ramp.elements
    zone.color_ramp.interpolation = "LINEAR"
    z[0].position, z[0].color = 0.0, (0, 0, 0, 1)            # pupil
    z[1].position, z[1].color = 0.72, (1, 1, 1, 1)           # sclera
    z.new(0.2).color = (0, 0, 0, 1)
    z.new(0.225).color = (0.5, 0.5, 0.5, 1)                   # iris
    z.new(0.66).color = (0.5, 0.5, 0.5, 1)
    link(nt, r, "Value", zone, "Fac")
    # pupil (black) <- iris colour <- sclera
    m1 = nt.nodes.new("ShaderNodeMix")
    m1.data_type = "RGBA"
    m1.inputs["A"].default_value = (0.005, 0.004, 0.004, 1)
    link(nt, ir, "Color", m1, "B")
    pz = nt.nodes.new("ShaderNodeMath")
    pz.operation = "GREATER_THAN"
    pz.inputs[1].default_value = 0.2
    link(nt, zone, "Color", pz, 0)
    link(nt, pz, "Value", m1, "Factor")
    m2 = nt.nodes.new("ShaderNodeMix")
    m2.data_type = "RGBA"
    link(nt, m1, "Result", m2, "A")
    m2.inputs["B"].default_value = hex_rgb(sclera)
    sz = nt.nodes.new("ShaderNodeMath")
    sz.operation = "GREATER_THAN"
    sz.inputs[1].default_value = 0.66
    link(nt, zone, "Color", sz, 0)
    nf = nt.nodes.new("ShaderNodeMath")
    nf.operation = "SUBTRACT"
    nf.inputs[0].default_value = 1.0
    link(nt, front, "Value", nf, 1)
    mxz = nt.nodes.new("ShaderNodeMath")
    mxz.operation = "MAXIMUM"
    link(nt, sz, "Value", mxz, 0)
    link(nt, nf, "Value", mxz, 1)
    link(nt, mxz, "Value", m2, "Factor")
    link(nt, m2, "Result", b, "Base Color")
    return m
