"""Reusable procedural 3D environments.

Layout convention: the "stage" where characters perform is around the origin
(|x| < 4, -2 < y < 2). Scenery is scattered outside it so it never hides the cast.
"""
from __future__ import annotations

import math
import random

import bpy

from . import props as P
from .util import (box, cone, cylinder, empty, hex_rgba, ico, material, mix_hex, sphere, star_prism,
                   stripe_material, tube_arc, no_shadow, text_object)

TAU = 2 * math.pi


# ----------------------------------------------------------------------------- sky / light / ground
def setup_world(top: str, horizon: str, strength: float = 1.0):
    w = bpy.data.worlds.new("Sky")
    bpy.context.scene.world = w
    w.color = hex_rgba(horizon)[:3]
    nt = w.node_tree
    bg = nt.nodes.get("Background")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = -0.05
    mr.inputs["From Max"].default_value = 0.65
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = hex_rgba(horizon)
    ramp.color_ramp.elements[1].color = hex_rgba(top)
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = strength
    return w


def sun_light(energy=3.2, color="#FFF4E0", elev=52, azim=-35, angle_deg=8):
    ld = bpy.data.lights.new("Sun", "SUN")
    ld.energy = energy
    ld.color = hex_rgba(color)[:3]
    ld.angle = math.radians(angle_deg)
    ob = bpy.data.objects.new("Sun", ld)
    bpy.context.scene.collection.objects.link(ob)
    ob.rotation_euler = (math.radians(90 - elev), 0, math.radians(azim))
    return ob


def point_light(loc, energy=250, color="#FFD9A0", radius=0.5):
    ld = bpy.data.lights.new("Lamp", "POINT")
    ld.energy = energy
    ld.color = hex_rgba(color)[:3]
    ld.shadow_soft_size = radius
    ob = bpy.data.objects.new("Lamp", ld)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = loc
    return ob


def ground_material(color: str, variation: float = 0.12, scale: float = 0.6, name="Ground"):
    m = bpy.data.materials.new(name)
    m.diffuse_color = hex_rgba(color)
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = scale
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = hex_rgba(mix_hex(color, "#000000", variation))
    ramp.color_ramp.elements[1].color = hex_rgba(mix_hex(color, "#FFFFFF", variation * 0.8))
    nt.links.new(noise.outputs["Fac"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.85
    return m


def ground(color: str, radius=70.0):
    return cylinder("Ground", radius, 0.2, (0, 0, -0.1), (0, 0, 0), (1, 1, 1), ground_material(color), None, seg=64, smooth=False)


def hills(colors, rng, y_min=22, y_max=34, count=5):
    for i in range(count):
        x = -30 + i * (60 / max(1, count - 1)) + rng.uniform(-4, 4)
        y = rng.uniform(y_min, y_max)
        r = rng.uniform(7, 11)
        sphere(f"hill_{i}", r, (x, y, -r * 0.55), (1.4, 1.0, 0.75), ground_material(colors[i % len(colors)], 0.08, 0.3, f"Hill{i}"),
               seg=32, rings=16)


def scatter_positions(rng, n, x_range=(-16, 16), y_range=(-4, 18), keep_out=(4.6, 3.0), min_gap=1.6):
    """Random positions outside the central stage (|x|<keep_out[0] and y<keep_out[1])."""
    out = []
    tries = 0
    while len(out) < n and tries < n * 40:
        tries += 1
        x = rng.uniform(*x_range)
        y = rng.uniform(*y_range)
        if abs(x) < keep_out[0] and y < keep_out[1]:
            continue
        if y < -1 and abs(x) < 9:
            continue  # keep foreground in front of the camera clear
        if any((x - a) ** 2 + (y - b) ** 2 < min_gap ** 2 for a, b in out):
            continue
        out.append((x, y))
    return out


# ----------------------------------------------------------------------------- scenery pieces
def tree_round(name, loc, rng, leaf="#4CC25A", trunk="#9A6A3C", size=1.0):
    root = empty(name, loc)
    root.scale = (size,) * 3
    cylinder(name + "_tr", 0.18, 1.6, (0, 0, 0.8), (0, 0, 0), (1, 1, 1), material(trunk, 0.8), root, seg=12, radius2=0.13)
    m = material(leaf, 0.7)
    m2 = material(mix_hex(leaf, "#FFFFFF", 0.15), 0.7)
    for k, (x, y, z, r) in enumerate([(0, 0, 2.15, 0.85), (0.5, 0.1, 1.85, 0.6), (-0.5, -0.05, 1.9, 0.62), (0.1, -0.2, 2.6, 0.55)]):
        ico(f"{name}_lf{k}", r, (x, y, z), (1, 1, 0.95), m if k % 2 == 0 else m2, root, subdiv=2)
    return root


def tree_pine(name, loc, rng, leaf="#2F9E5A", size=1.0):
    root = empty(name, loc)
    root.scale = (size,) * 3
    cylinder(name + "_tr", 0.15, 0.6, (0, 0, 0.3), (0, 0, 0), (1, 1, 1), material("#8A5A30", 0.8), root, seg=10)
    m = material(leaf, 0.7)
    for k in range(3):
        cone(f"{name}_c{k}", 0.95 - k * 0.22, 1.1, (0, 0, 0.9 + k * 0.62), (0, 0, 0), (1, 1, 1), m, root, seg=16)
    return root


def palm(name, loc, rng, size=1.0):
    root = empty(name, loc)
    root.scale = (size,) * 3
    trunk_m = material("#B98A4E", 0.8)
    bend = rng.uniform(-0.25, 0.25)
    x = 0.0
    for k in range(7):
        z = 0.25 + k * 0.45
        x += bend * 0.12 * k
        cylinder(f"{name}_t{k}", 0.17 - k * 0.012, 0.48, (x, 0, z), (0, bend * 0.3, 0), (1, 1, 1), trunk_m, root, seg=10)
    top = (x, 0, 3.3)
    lm = material("#3FAE4A", 0.6)
    for i in range(7):
        a = TAU * i / 7
        lf = empty(f"{name}_lf{i}", top, root)
        lf.rotation_euler = (0, 0, a)
        sphere(f"{name}_leaf{i}", 0.5, (0.75, 0, -0.25), (1.8, 0.45, 0.12), lm, lf, rot=(0, 0.45, 0), seg=14, rings=8)
    for k in range(3):
        sphere(f"{name}_coco{k}", 0.12, (top[0] + 0.15 * math.cos(k * 2), 0.15 * math.sin(k * 2), 3.15), (1, 1, 1),
               material("#7A4A22", 0.6), root, seg=10, rings=6)
    return root


def mushroom(name, loc, rng, size=1.0, cap="#E8443A"):
    root = empty(name, loc)
    root.scale = (size,) * 3
    cylinder(name + "_st", 0.13, 0.45, (0, 0, 0.22), (0, 0, 0), (1, 1, 1), material("#FFF3E2", 0.7), root, seg=12, radius2=0.1)
    sphere(name + "_cap", 0.38, (0, 0, 0.45), (1, 1, 0.55), material(cap, 0.4, coat=0.5), root)
    wm = material("#FFFFFF", 0.5)
    for k in range(5):
        a = TAU * k / 5 + 0.3
        sphere(f"{name}_dot{k}", 0.06, (0.26 * math.cos(a), 0.26 * math.sin(a), 0.6), (1, 1, 0.5), wm, root, seg=8, rings=6)
    return root


def bush(name, loc, rng, col="#3FAE4A", size=1.0):
    root = empty(name, loc)
    root.scale = (size,) * 3
    m = material(col, 0.75)
    for k in range(3):
        ico(f"{name}_{k}", 0.45 - k * 0.07, ((k - 1) * 0.45, 0, 0.3), (1, 1, 0.85), m, root, subdiv=2)
    return root


def fence(name, x0, x1, y, col="#FFFFFF"):
    m = material(col, 0.6)
    n = int(abs(x1 - x0) / 0.8) + 1
    for i in range(n):
        x = x0 + i * 0.8
        box(f"{name}_p{i}", (0.12, 0.12, 0.9), (x, y, 0.45), (0, 0, 0), m, None, 0.02)
        cone(f"{name}_pt{i}", 0.085, 0.12, (x, y, 0.95), (0, 0, math.pi / 4), (1, 1, 1), m, None, seg=4)
    for z in (0.35, 0.7):
        box(f"{name}_r{z}", (abs(x1 - x0), 0.06, 0.1), ((x0 + x1) / 2, y + 0.07, z), (0, 0, 0), m, None, 0.01)


def flower_field(rng, count, area, cols=P.PALETTE):
    for i in range(count):
        x = rng.uniform(*area[0])
        y = rng.uniform(*area[1])
        if abs(x) < 4.2 and y < 2.5:
            continue
        P.flower(f"ff_{i}", (x, y, 0), rng.choice(cols), size=rng.uniform(0.8, 1.3))


def cloud_layer(rng, count=5, col="#FFFFFF", z=(6, 10)):
    for i in range(count):
        P.cloud(f"cloud_{i}", (rng.uniform(-22, 22), rng.uniform(18, 30), rng.uniform(*z)), rng.uniform(1.2, 2.2), rng, col)


def sky_stars(rng, count=140, col="#FFF6C9"):
    m = material(col, 0.5, emission=4.0)
    for i in range(count):
        a = rng.uniform(-1.2, 1.2)
        el = rng.uniform(0.08, 1.2)
        r = 45
        x, y, z = r * math.sin(a) * math.cos(el), r * math.cos(a) * math.cos(el), r * math.sin(el)
        no_shadow(ico(f"skystar_{i}", rng.uniform(0.06, 0.16), (x, y, z), (1, 1, 1), m, None, subdiv=1, smooth=False))


# ----------------------------------------------------------------------------- environments
def env_forest(e, rng, ctx):
    ground(e["ground"])
    hills(["#4FB860", "#3FA352", "#5CC26A"], rng)
    for i, (x, y) in enumerate(scatter_positions(rng, 22, (-18, 18), (-3, 20))):
        if rng.random() < 0.5:
            tree_round(f"tree_{i}", (x, y, 0), rng, rng.choice(["#4CC25A", "#3FAE4A", "#66CF5E"]), size=rng.uniform(0.9, 1.4))
        else:
            tree_pine(f"pine_{i}", (x, y, 0), rng, size=rng.uniform(0.9, 1.5))
    for i, (x, y) in enumerate(scatter_positions(rng, 9, (-9, 9), (-2.5, 6), (3.6, 1.5), 1.0)):
        mushroom(f"mush_{i}", (x, y, 0), rng, rng.uniform(0.6, 1.2), rng.choice(["#E8443A", "#C77DFF", "#FF8A1F"]))
    flower_field(rng, 16, ((-10, 10), (-2, 8)))
    # magic fireflies
    m = material("#FFF07A", 0.4, emission=6.0)
    for i in range(14):
        ff = ico(f"firefly_{i}", 0.05, (0, 0, 0), (1, 1, 1), m, None, subdiv=1)
        no_shadow(ff)
        x0, y0, z0 = rng.uniform(-7, 7), rng.uniform(0, 7), rng.uniform(0.8, 3.2)
        ph = rng.uniform(0, TAU)
        for f in range(1, ctx["frames"] + 1, 3):
            t = (f - 1) / ctx["fps"]
            ff.location = (x0 + 0.4 * math.sin(t * 0.9 + ph), y0 + 0.3 * math.cos(t * 0.7 + ph), z0 + 0.3 * math.sin(t * 1.3 + ph))
            ff.keyframe_insert("location", frame=f)
    cloud_layer(rng, 4)


def env_garden(e, rng, ctx):
    ground(e["ground"])
    hills(["#6CCB55", "#58B84A", "#7FD86A"], rng)
    fence("fence_back", -12, 12, 7.5)
    flower_field(rng, 60, ((-14, 14), (-3, 7)))
    for i, (x, y) in enumerate(scatter_positions(rng, 7, (-16, 16), (4, 16))):
        tree_round(f"tree_{i}", (x, y, 0), rng, size=rng.uniform(1.0, 1.5))
    for i, (x, y) in enumerate(scatter_positions(rng, 8, (-12, 12), (-2, 7), (4.5, 2.5), 2.0)):
        bush(f"bush_{i}", (x, y, 0), rng, rng.choice(["#3FAE4A", "#4CC25A"]), rng.uniform(0.7, 1.1))
    P.sun(ctx, rng)
    cloud_layer(rng, 5)
    P.butterflies(ctx, rng, 2)


def env_farm(e, rng, ctx):
    ground(e["ground"])
    hills(["#9AD866", "#7FC75A", "#B4E27A"], rng)
    # barn
    red = material("#E04A3A", 0.6)
    white = material("#FFFFFF", 0.6)
    bx, by = -7.5, 10
    box("barn", (4.2, 3.4, 3.0), (bx, by, 1.5), (0, 0, 0), red, None, 0.05)
    roof = box("barn_roof", (3.1, 3.6, 3.1), (bx, by, 3.0), (0, math.pi / 4, 0), material("#8A3A2E", 0.6), None, 0.05)
    roof.scale = (2.2, 3.6, 2.2)
    box("barn_door", (1.6, 0.1, 1.9), (bx, by - 1.72, 0.95), (0, 0, 0), white, None, 0.03)
    box("barn_x1", (2.1, 0.12, 0.12), (bx, by - 1.78, 0.95), (0, 0.85, 0), white, None, 0.01)
    box("barn_x2", (2.1, 0.12, 0.12), (bx, by - 1.78, 0.95), (0, -0.85, 0), white, None, 0.01)
    # silo
    cylinder("silo", 1.0, 4.5, (bx - 3.4, by + 0.8, 2.25), (0, 0, 0), (1, 1, 1), material("#C9D3EA", 0.5), None, seg=24)
    sphere("silo_top", 1.0, (bx - 3.4, by + 0.8, 4.5), (1, 1, 0.7), material("#E04A3A", 0.5))
    fence("fence", -12, 12, 5.5)
    hay = material("#F2C94C", 0.9)
    for i, (x, y) in enumerate([(5.5, 3.5), (7.0, 4.2), (6.2, 6.5), (-5.6, 3.8)]):
        cylinder(f"hay_{i}", 0.6, 1.1, (x, y, 0.6), (math.pi / 2, 0, rng.uniform(0, 1)), (1, 1, 1), hay, None, seg=20)
    for i, (x, y) in enumerate(scatter_positions(rng, 6, (-18, 18), (8, 18))):
        tree_round(f"tree_{i}", (x, y, 0), rng, size=rng.uniform(1.0, 1.5))
    P.sun(ctx, rng)
    cloud_layer(rng, 5)


def env_underwater(e, rng, ctx):
    ground(e["ground"])
    hills(["#E6C98A", "#D9BC7C"], rng, 20, 30, 4)
    weed = material("#2FB36A", 0.6)
    weed2 = material("#5BD16A", 0.6)
    for i, (x, y) in enumerate(scatter_positions(rng, 14, (-12, 12), (-1, 12), (4.2, 2.0), 1.2)):
        root = empty(f"weed_{i}", (x, y, 0))
        segs = []
        parent = root
        for k in range(6):
            s = empty(f"weed_{i}_j{k}", (0, 0, 0.0 if k == 0 else 0.35), parent)
            sphere(f"weed_{i}_s{k}", 0.13 - k * 0.012, (0, 0, 0.17), (1, 0.6, 1.6), weed if k % 2 else weed2, s, seg=10, rings=8)
            segs.append(s)
            parent = s
        ph = rng.uniform(0, TAU)
        for f in range(1, ctx["frames"] + 1, 3):
            t = (f - 1) / ctx["fps"]
            for k, s in enumerate(segs):
                s.rotation_euler = (0, 0.18 * math.sin(t * 1.4 + ph + k * 0.4), 0)
                s.keyframe_insert("rotation_euler", frame=f)
    coral_cols = ["#FF7A59", "#FF5C8A", "#C77DFF", "#FFB13B"]
    for i, (x, y) in enumerate(scatter_positions(rng, 10, (-11, 11), (0, 10), (4.4, 2.0), 1.6)):
        col = material(rng.choice(coral_cols), 0.5)
        base = empty(f"coral_{i}", (x, y, 0))
        for k in range(5):
            br = empty(f"coral_{i}_{k}", (0, 0, 0), base)
            br.rotation_euler = (rng.uniform(-0.25, 0.25), (k - 2) * 0.28 + rng.uniform(-0.1, 0.1), 0)
            ln = rng.uniform(0.6, 1.1)
            cylinder(f"coralc_{i}_{k}", 0.08, ln, (0, 0, ln / 2), (0, 0, 0), (1, 1, 1), col, br, seg=8, radius2=0.06)
            sphere(f"coralb_{i}_{k}", 0.1, (0, 0, ln), (1, 1, 1), col, br, seg=10, rings=6)
    for i, (x, y) in enumerate(scatter_positions(rng, 6, (-8, 8), (-2, 5), (4.0, 1.0), 1.5)):
        star_prism(f"seastar_{i}", 0.3, 0.12, 0.08, (x, y, 0.05), (math.pi / 2, 0, rng.uniform(0, 3)),
                   material(rng.choice(["#FF7A59", "#FFB13B"]), 0.5))
    P.fish(ctx, rng, 5)
    P.bubbles(ctx, rng, 16)
    # light shafts
    shaft = material("#BFF4FF", 0.5, emission=0.4, alpha=0.12)
    for i in range(4):
        no_shadow(cone(f"shaft_{i}", 1.2, 16, (-6 + i * 4.5, 8, 8), (0.25, -0.3 + i * 0.15, 0), (1, 1, 1), shaft, None, seg=16, radius2=0.3))


def env_playground(e, rng, ctx):
    ground(e["ground"])
    hills(["#7FD3A0", "#6CC48F"], rng)
    # rubber mat
    cylinder("mat", 5.5, 0.04, (0, 1, 0.02), (0, 0, 0), (1.3, 1, 1), material("#FFB3C7", 0.8), None, seg=48, smooth=False)
    # slide
    sx, sy = 6.5, 4.0
    post = material("#3EC1F7", 0.4)
    for dx in (-0.5, 0.5):
        for dy in (-0.5, 0.5):
            cylinder(f"slpost_{dx}_{dy}", 0.08, 2.6, (sx + dx, sy + dy, 1.3), (0, 0, 0), (1, 1, 1), post, None, seg=10)
    box("slide_top", (1.2, 1.2, 0.15), (sx, sy, 2.2), (0, 0, 0), material("#FFE14D", 0.4), None, 0.04)
    box("slide_ramp", (0.9, 3.4, 0.12), (sx - 0.05, sy - 2.15, 1.1), (-0.72, 0, 0), material("#FF5C8A", 0.3, coat=0.6), None, 0.04)
    cone("slide_roof", 1.0, 0.9, (sx, sy, 3.05), (0, 0, math.pi / 4), (1, 1, 1), material("#FF8A1F", 0.4), None, seg=4)
    # swings
    wx, wy = -6.8, 4.5
    frame_m = material("#9B5DE5", 0.4)
    for dx in (-1.4, 1.4):
        cylinder(f"swa_{dx}", 0.08, 2.8, (wx + dx, wy - 0.4, 1.3), (0.3, 0, 0), (1, 1, 1), frame_m, None, seg=10)
        cylinder(f"swb_{dx}", 0.08, 2.8, (wx + dx, wy + 0.4, 1.3), (-0.3, 0, 0), (1, 1, 1), frame_m, None, seg=10)
    cylinder("swtop", 0.08, 2.9, (wx, wy, 2.65), (0, math.pi / 2, 0), (1, 1, 1), frame_m, None, seg=10)
    for k, dx in enumerate((-0.6, 0.6)):
        piv = empty(f"swing_{k}", (wx + dx, wy, 2.6))
        for sdx in (-0.25, 0.25):
            cylinder(f"swr_{k}_{sdx}", 0.012, 1.9, (sdx, 0, -0.95), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.6), piv, seg=6)
        box(f"swseat_{k}", (0.6, 0.3, 0.06), (0, 0, -1.9), (0, 0, 0), material("#FFE14D", 0.4), piv, 0.02)
        for f in range(1, ctx["frames"] + 1, 2):
            t = (f - 1) / ctx["fps"]
            piv.rotation_euler = (0.35 * math.sin(t * 2.2 + k * 1.5), 0, 0)
            piv.keyframe_insert("rotation_euler", frame=f)
    for i, (x, y) in enumerate([(4.8, -0.5), (-4.9, 0.5), (8.5, 1.5)]):
        sphere(f"pball_{i}", 0.35, (x, y, 0.35), (1, 1, 1), stripe_material(P.PALETTE[i], "#FFFFFF", 4.0, f"pb{i}"))
    for i, (x, y) in enumerate(scatter_positions(rng, 8, (-18, 18), (7, 18))):
        tree_round(f"tree_{i}", (x, y, 0), rng, size=rng.uniform(1.0, 1.5))
    flower_field(rng, 14, ((-12, 12), (-2, 6)))
    P.sun(ctx, rng)
    cloud_layer(rng, 4)


def env_bedroom(e, rng, ctx):
    floor_m = ground_material(e["ground"], 0.1, 2.0, "Floor")
    box("floor", (18, 22, 0.2), (0, -3, -0.1), (0, 0, 0), floor_m, None, 0.0)
    wall = material("#BFD7FF", 0.85)
    box("wall_back", (18, 0.3, 7.5), (0, 7.5, 3.75), (0, 0, 0), stripe_material("#BFD7FF", "#D7E6FF", 3.0, "Wallpaper"), None, 0.0)
    box("wall_left", (0.3, 12, 7.5), (-8.5, 2, 3.75), (0, 0, 0), wall, None, 0.0)
    box("wall_right", (0.3, 12, 7.5), (8.5, 2, 3.75), (0, 0, 0), wall, None, 0.0)
    # window with night/day sky
    box("window_frame", (3.0, 0.2, 2.4), (-3.6, 7.3, 4.2), (0, 0, 0), material("#FFFFFF", 0.5), None, 0.04)
    box("window_sky", (2.6, 0.22, 2.0), (-3.6, 7.28, 4.2), (0, 0, 0), material(e.get("window", "#8FD3FF"), 0.5, emission=1.2), None, 0.0)
    box("window_bar_v", (0.1, 0.25, 2.0), (-3.6, 7.25, 4.2), (0, 0, 0), material("#FFFFFF", 0.5), None, 0.0)
    box("window_bar_h", (2.6, 0.25, 0.1), (-3.6, 7.25, 4.2), (0, 0, 0), material("#FFFFFF", 0.5), None, 0.0)
    for s in (-1, 1):
        sphere(f"curtain_{s}", 0.6, (-3.6 + s * 1.75, 7.1, 4.0), (0.5, 0.25, 2.3), material("#FF8FBF", 0.8))
    # bed
    box("bed_base", (3.4, 2.2, 0.7), (5.5, 5.4, 0.35), (0, 0, 0), material("#B98A5E", 0.6), None, 0.08)
    box("bed_head", (3.4, 0.3, 1.8), (5.5, 6.5, 0.9), (0, 0, 0), material("#B98A5E", 0.6), None, 0.1)
    box("mattress", (3.2, 2.0, 0.35), (5.5, 5.35, 0.85), (0, 0, 0), stripe_material("#7C9CFF", "#A8C8FF", 4.0, "Blanket"), None, 0.12)
    sphere("pillow", 0.6, (5.5, 6.0, 1.15), (1.6, 0.6, 0.45), material("#FFFFFF", 0.8))
    # rug
    cylinder("rug", 3.6, 0.04, (0, 0.6, 0.02), (0, 0, 0), (1.35, 1, 1), stripe_material("#FFB3C7", "#FFD6E2", 6.0, "Rug", rings=True), None, seg=48, smooth=False)
    # shelf + toys
    box("shelf", (2.4, 0.6, 0.12), (-6.0, 7.0, 2.6), (0, 0, 0), material("#B98A5E", 0.6), None, 0.02)
    for i in range(4):
        box(f"book_{i}", (0.18, 0.45, 0.6), (-6.8 + i * 0.25, 7.0, 2.97), (0, 0.08 * (i - 2), 0), material(P.PALETTE[i], 0.6), None, 0.02)
    sphere("shelf_ball", 0.25, (-5.3, 7.0, 2.91), (1, 1, 1), stripe_material("#FFB13B", "#FFFFFF", 4.0, "ToyBall"))
    # lamp
    cylinder("lamp_base", 0.25, 0.1, (7.6, 3.2, 0.05), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.4), None, seg=16)
    cylinder("lamp_pole", 0.04, 1.6, (7.6, 3.2, 0.85), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.4), None, seg=8)
    cone("lamp_shade", 0.45, 0.5, (7.6, 3.2, 1.75), (0, 0, 0), (1, 1, 1), material("#FFE7A8", 0.6, emission=1.2), None, seg=24, radius2=0.25)
    # hanging stars
    sm = material("#FFD84D", 0.4, emission=0.8)
    for i in range(6):
        x = -6 + i * 2.4
        cylinder(f"hang_{i}", 0.006, 1.2, (x, 6.6, 6.9), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.5), None, seg=6)
        star_prism(f"hstar_{i}", 0.25, 0.1, 0.06, (x, 6.6, 6.2), (0, 0, 0), sm)
    point_light((7.6, 2.6, 2.0), 160 if e.get("night") else 60, "#FFD9A0", 0.4)


def env_candy(e, rng, ctx):
    ground(e["ground"])
    hills(["#FFB3D9", "#C9B6FF", "#A8E6FF", "#FFD6A8"], rng)
    for i, (x, y) in enumerate(scatter_positions(rng, 12, (-16, 16), (-2, 16))):
        kind = i % 4
        root = empty(f"candy_{i}", (x, y, 0))
        s = rng.uniform(0.9, 1.4)
        root.scale = (s, s, s)
        if kind == 0:   # lollipop
            cylinder(f"lp_st_{i}", 0.06, 2.2, (0, 0, 1.1), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.5), root, seg=8)
            cylinder(f"lp_c_{i}", 0.75, 0.18, (0, 0, 2.6), (math.pi / 2, 0, 0), (1, 1, 1),
                     stripe_material(rng.choice(["#FF5C8A", "#7DE3FF", "#9B5DE5"]), "#FFFFFF", 7.0, f"lp{i}", rings=True), root, seg=40, smooth=False)
        elif kind == 1:  # candy cane
            m = stripe_material("#E8443A", "#FFFFFF", 9.0, f"cane{i}")
            cylinder(f"cane_s_{i}", 0.13, 2.4, (0, 0, 1.2), (0, 0, 0), (1, 1, 1), m, root, seg=16)
            tube_arc(f"cane_h_{i}", 0.4, 0.13, 0, math.pi, (0.4, 0, 2.4), (0, 0, 0), m, root, nu=20, nv=12)
        elif kind == 2:  # gumdrops
            for k in range(3):
                col = rng.choice(["#FF5C8A", "#5BD16A", "#FFB13B", "#9B5DE5", "#3EC1F7"])
                sphere(f"gd_{i}_{k}", 0.4, ((k - 1) * 0.8, 0, 0.25), (1, 1, 1.1), material(col, 0.2, coat=1.0), root)
        else:  # cupcake
            cylinder(f"cc_b_{i}", 0.5, 0.6, (0, 0, 0.3), (0, 0, 0), (1, 1, 1), stripe_material("#FFB3C7", "#FF8FBF", 12.0, f"cup{i}"), root, seg=24, radius2=0.62)
            sphere(f"cc_t_{i}", 0.62, (0, 0, 0.7), (1, 1, 0.65), material("#FFF0F7", 0.5), root)
            sphere(f"cc_ch_{i}", 0.13, (0, 0, 1.15), (1, 1, 1), material("#E8443A", 0.2, coat=1), root)
    cloud_layer(rng, 6, "#FFD6EE")
    P.sun(ctx, rng)


def env_jungle(e, rng, ctx):
    ground(e["ground"])
    hills(["#2F8E3E", "#3F9E46", "#4FAE56"], rng)
    for i, (x, y) in enumerate(scatter_positions(rng, 14, (-18, 18), (-3, 18))):
        palm(f"palm_{i}", (x, y, 0), rng, rng.uniform(1.0, 1.5)) if i % 2 else tree_round(f"jtree_{i}", (x, y, 0), rng, "#2FA34A", size=rng.uniform(1.2, 1.7))
    lm = material("#3FBF55", 0.6)
    for i, (x, y) in enumerate(scatter_positions(rng, 12, (-10, 10), (-2.5, 6), (4.0, 1.8), 1.2)):
        root = empty(f"plant_{i}", (x, y, 0))
        for k in range(5):
            a = TAU * k / 5 + rng.uniform(0, 0.5)
            lf = empty(f"plant_{i}_{k}", (0, 0, 0.1), root)
            lf.rotation_euler = (0, 0, a)
            sphere(f"plantlf_{i}_{k}", 0.4, (0.45, 0, 0.35), (1.5, 0.6, 0.12), lm, lf, rot=(0, -0.6, 0), seg=12, rings=8)
    vine = material("#2F8E3E", 0.7)
    for i in range(7):
        x = -9 + i * 3 + rng.uniform(-0.6, 0.6)
        cylinder(f"vine_{i}", 0.04, 4.5, (x, 5.5 + rng.uniform(0, 3), 6.5), (0, 0, 0), (1, 1, 1), vine, None, seg=6)
    flower_field(rng, 14, ((-11, 11), (-2, 8)), ["#FF8A1F", "#FF5C8A", "#FFE14D"])
    P.butterflies(ctx, rng, 2)


def env_space(e, rng, ctx):
    ground(e["ground"])
    crater = material("#9C98B0", 0.85)
    for i, (x, y) in enumerate(scatter_positions(rng, 10, (-14, 14), (-2, 16), (4.4, 2.0), 2.4)):
        r = rng.uniform(0.6, 1.4)
        tube_arc(f"crater_{i}", r, 0.16, 0, TAU, (x, y, 0.02), (0, 0, 0), crater, None, plane="XY", nu=24, nv=8)
    sky_stars(rng, 160)
    # planets
    planets = [("#FF8A5C", 3.2, (-14, 30, 11), True), ("#7DE3FF", 2.0, (12, 28, 13), False), ("#C77DFF", 1.3, (4, 34, 17), False)]
    for i, (col, r, loc, ring) in enumerate(planets):
        sphere(f"planet_{i}", r, loc, (1, 1, 1), material(col, 0.6, emission=0.4), seg=32, rings=16)
        if ring:
            tube_arc(f"pring_{i}", r * 1.6, r * 0.12, 0, TAU, loc, (0.35, 0.2, 0), material("#FFE7A8", 0.5, emission=0.4), None,
                     plane="XY", nu=48, nv=8, scale=(1, 1, 0.25))
    # rocket
    rk = empty("rocket", (7.5, 6, 0))
    cylinder("rk_body", 0.6, 2.6, (0, 0, 1.6), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.35, coat=0.6), rk, seg=24)
    cone("rk_nose", 0.6, 1.1, (0, 0, 3.45), (0, 0, 0), (1, 1, 1), material("#E8443A", 0.35), rk, seg=24)
    sphere("rk_win", 0.28, (0, -0.55, 2.2), (1, 0.4, 1), material("#7DE3FF", 0.1, emission=0.8), rk)
    for k in range(3):
        a = TAU * k / 3
        box(f"rk_fin_{k}", (0.12, 0.7, 0.9), (0.62 * math.cos(a), 0.62 * math.sin(a), 0.5), (0, 0, a + math.pi / 2), material("#E8443A", 0.35), rk, 0.03)
    # floating little stars
    P.stars(ctx, rng, 6)


def env_beach(e, rng, ctx):
    ground(e["ground"])
    sea = bpy.data.materials.new("Sea")
    sea.diffuse_color = hex_rgba("#2EB8E6")
    nt = sea.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = hex_rgba("#2EB8E6")
    bsdf.inputs["Roughness"].default_value = 0.15
    bsdf.inputs["Coat Weight"].default_value = 0.6
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.inputs["Scale"].default_value = 0.8
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    nt.links.new(wave.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    box("sea", (200, 120, 0.2), (0, 72, 0.02), (0, 0, 0), sea, None, 0.0)
    box("foam", (200, 0.5, 0.1), (0, 12.1, 0.06), (0, 0, 0), material("#FFFFFF", 0.6), None, 0.0)
    for i, (x, y) in enumerate([(-8, 6), (9, 5), (-12, 9), (13, 8)]):
        palm(f"palm_{i}", (x, y, 0), rng, rng.uniform(1.1, 1.4))
    # umbrella
    um = empty("umbrella", (6.0, 2.5, 0))
    um.rotation_euler = (0.1, 0, 0)
    cylinder("umb_pole", 0.05, 2.5, (0, 0, 1.25), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.4), um, seg=8)
    cone("umb_top", 1.6, 0.6, (0, 0, 2.5), (0, 0, 0), (1, 1, 1), stripe_material("#FF6B6B", "#FFFFFF", 3.0, "Umb"), um, seg=12)
    box("towel", (1.2, 2.2, 0.03), (6.3, 1.0, 0.02), (0, 0, 0.2), stripe_material("#3EC1F7", "#FFE14D", 5.0, "Towel"), None, 0.0)
    # sandcastle
    sc = empty("castle", (-5.8, 1.8, 0))
    sand = material("#E9C77E", 0.9)
    box("castle_base", (1.8, 1.4, 0.7), (0, 0, 0.35), (0, 0, 0), sand, sc, 0.03)
    for dx in (-0.8, 0.8):
        cylinder(f"tower_{dx}", 0.32, 1.3, (dx, 0, 0.65), (0, 0, 0), (1, 1, 1), sand, sc, seg=16)
        cone(f"towertop_{dx}", 0.36, 0.45, (dx, 0, 1.52), (0, 0, 0), (1, 1, 1), sand, sc, seg=16)
    cylinder("flagpole", 0.015, 0.5, (0.8, 0, 1.95), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.5), sc, seg=6)
    box("flag", (0.3, 0.02, 0.18), (0.95, 0, 2.1), (0, 0, 0), material("#FF5C8A", 0.5), sc, 0.0)
    for i, (x, y) in enumerate(scatter_positions(rng, 7, (-9, 9), (-2.5, 4), (4.0, 1.0), 1.0)):
        star_prism(f"starfish_{i}", 0.22, 0.09, 0.06, (x, y, 0.04), (math.pi / 2, 0, rng.uniform(0, 3)),
                   material(rng.choice(["#FF7A59", "#FFB13B", "#FF5C8A"]), 0.5))
    P.sun(ctx, rng)
    cloud_layer(rng, 4)


# ----------------------------------------------------------------------------- v2 environments
def house(name, loc, rng, wall="#FFE7A8", roof="#E8443A", size=1.0, rot=0.0):
    root = empty(name, loc)
    root.scale = (size,) * 3
    root.rotation_euler = (0, 0, rot)
    box(name + "_w", (2.4, 2.0, 1.8), (0, 0, 0.9), (0, 0, 0), material(wall, 0.7), root, 0.04)
    r = box(name + "_r", (1.0, 2.3, 1.0), (0, 0, 2.0), (0, math.pi / 4, 0), material(roof, 0.6), root, 0.04)
    r.scale = (1.75, 2.25, 1.75)
    box(name + "_d", (0.55, 0.08, 0.95), (0.4, -1.02, 0.48), (0, 0, 0), material("#8A5A30", 0.6), root, 0.03)
    for dx in (-0.6,):
        box(f"{name}_win{dx}", (0.5, 0.06, 0.45), (dx, -1.02, 1.1), (0, 0, 0), material("#FFF3B0", 0.3, emission=0.6), root, 0.02)
    box(name + "_ch", (0.3, 0.3, 0.7), (0.6, 0.4, 2.3), (0, 0, 0), material("#B05A40", 0.7), root, 0.02)
    box(name + "_fb", (0.6, 0.15, 0.15), (-0.6, -1.08, 0.82), (0, 0, 0), material("#8A5A30", 0.6), root, 0.01)
    for k in range(3):
        sphere(f"{name}_fl{k}", 0.07, (-0.78 + k * 0.18, -1.1, 0.95), (1, 1, 1), material(P.PALETTE[(k * 2) % 7], 0.5), root, seg=8, rings=6)
    return root


def env_village(e, rng, ctx):
    ground(e["ground"])
    hills(["#8BD15A", "#7FC75A", "#A6DB72"], rng)
    box("road", (60, 3.2, 0.04), (0, 1.0, 0.02), (0, 0, 0), ground_material("#E8D3A8", 0.08, 2.0, "Road"), None, 0.0)
    walls = ["#FFE7A8", "#BFE3FF", "#FFD1E8", "#D7F5C0", "#FFE0C2"]
    roofs = ["#E8443A", "#3E8EF7", "#9B5DE5", "#FF8A1F", "#3FA33A"]
    xs = [-11.5, -7.5, -3.6, 3.6, 7.5, 11.5]
    for i, x in enumerate(xs):
        house(f"house_{i}", (x, 5.6 + rng.uniform(-0.4, 0.6), 0), rng, walls[i % 5], roofs[(i + 2) % 5], rng.uniform(0.95, 1.2))
    for i, x in enumerate((-9.5, 9.5, -14, 14)):
        house(f"houseb_{i}", (x, 11 + rng.uniform(0, 2), 0), rng, walls[(i + 1) % 5], roofs[i % 5], 1.1, rng.uniform(-0.3, 0.3))
    for i, x in enumerate((-5.5, 5.5, -13, 13)):
        cylinder(f"lamp_{i}", 0.05, 2.4, (x, 2.9, 1.2), (0, 0, 0), (1, 1, 1), material("#3A3A4A", 0.4), None, seg=8)
        sphere(f"lampg_{i}", 0.18, (x, 2.9, 2.45), (1, 1, 1), material("#FFF3B0", 0.3, emission=2.0))
    # village well
    cylinder("well", 0.7, 0.7, (-6.0, 2.6, 0.35), (0, 0, 0), (1, 1, 1), material("#B9B3C9", 0.8), None, seg=20)
    cone("well_roof", 1.0, 0.6, (-6.0, 2.6, 1.9), (0, 0, math.pi / 4), (1, 1, 1), material("#E8443A", 0.5), None, seg=4)
    for dx in (-0.55, 0.55):
        cylinder(f"well_post{dx}", 0.05, 1.3, (-6.0 + dx, 2.6, 1.0), (0, 0, 0), (1, 1, 1), material("#8A5A30", 0.6), None, seg=6)
    for i, (x, y) in enumerate(scatter_positions(rng, 8, (-18, 18), (8, 20))):
        tree_round(f"tree_{i}", (x, y, 0), rng, size=rng.uniform(1.0, 1.4))
    flower_field(rng, 18, ((-12, 12), (-2.5, 3.5)))
    P.sun(ctx, rng)
    cloud_layer(rng, 5)


def env_school(e, rng, ctx):
    box("floor", (18, 22, 0.2), (0, -3, -0.1), (0, 0, 0), ground_material(e["ground"], 0.08, 2.5, "Floor"), None, 0.0)
    box("wall_back", (18, 0.3, 7.5), (0, 7.5, 3.75), (0, 0, 0), material("#FFF1D6", 0.85), None, 0.0)
    box("wall_left", (0.3, 12, 7.5), (-8.5, 2, 3.75), (0, 0, 0), material("#FFE3B8", 0.85), None, 0.0)
    box("wall_right", (0.3, 12, 7.5), (8.5, 2, 3.75), (0, 0, 0), material("#FFE3B8", 0.85), None, 0.0)
    box("board_frame", (6.4, 0.15, 3.0), (0, 7.3, 3.6), (0, 0, 0), material("#B98A5E", 0.6), None, 0.04)
    box("board", (6.0, 0.18, 2.6), (0, 7.27, 3.6), (0, 0, 0), material("#2F5E4A", 0.9), None, 0.0)
    chalk = material("#FFFFFF", 0.6, emission=0.3)
    t = text_object("board_text", "A B C   1 2 3", 0.55, 0.0, 0.0, (0, 7.15, 4.0), chalk)
    t.rotation_euler = (math.pi / 2, 0, 0)
    t2 = text_object("board_text2", "2 + 2 = 4", 0.45, 0.0, 0.0, (0, 7.15, 3.1), material("#FFE14D", 0.6, emission=0.3))
    t2.rotation_euler = (math.pi / 2, 0, 0)
    # alphabet banner
    for i, ch in enumerate("ABCDEFGH"):
        x = -7.0 + i * 0.6 if i < 4 else 4.9 + (i - 4) * 0.6
        b = box(f"banner_{i}", (0.5, 0.06, 0.5), (x, 7.25, 6.2), (0, 0, 0), material(P.PALETTE[i % 7], 0.5), None, 0.03)
        tx = text_object(f"banner_t{i}", ch, 0.36, 0.01, 0.0, (x, 7.18, 6.2), material("#FFFFFF", 0.5))
        tx.rotation_euler = (math.pi / 2, 0, 0)
    # desks (behind the stage)
    desk_m = material("#FFB13B", 0.5)
    leg_m = material("#3E8EF7", 0.4)
    for row, y in enumerate((3.6, 5.3)):
        for col, x in enumerate((-6.0, -3.0, 3.0, 6.0)):
            box(f"desk_{row}_{col}", (1.6, 0.9, 0.08), (x, y, 0.75), (0, 0, 0), desk_m, None, 0.03)
            for dx in (-0.7, 0.7):
                for dy in (-0.35, 0.35):
                    cylinder(f"dl_{row}_{col}_{dx}_{dy}", 0.035, 0.75, (x + dx, y + dy, 0.37), (0, 0, 0), (1, 1, 1), leg_m, None, seg=6)
            box(f"book_{row}_{col}", (0.4, 0.3, 0.06), (x - 0.3, y, 0.82), (0, 0, 0.3), material(P.PALETTE[(row * 4 + col) % 7], 0.6), None, 0.01)
    # globe + clock + window
    cylinder("globe_st", 0.04, 0.7, (7.0, 6.4, 1.1), (0, 0, 0), (1, 1, 1), material("#B98A5E", 0.5), None, seg=8)
    box("globe_tbl", (1.2, 0.8, 0.75), (7.0, 6.4, 0.37), (0, 0, 0), material("#B98A5E", 0.6), None, 0.04)
    gl = sphere("globe", 0.35, (7.0, 6.4, 1.6), (1, 1, 1), stripe_material("#3E8EF7", "#5BD16A", 3.0, "Globe"))
    for f in (1, ctx["frames"]):
        gl.rotation_euler = (0, 0, 0.4 * f / ctx["fps"])
        gl.keyframe_insert("rotation_euler", frame=f)
    cylinder("clock", 0.45, 0.08, (5.2, 7.3, 5.3), (math.pi / 2, 0, 0), (1, 1, 1), material("#FFFFFF", 0.4), None, seg=32)
    box("clock_h", (0.04, 0.02, 0.3), (5.2, 7.22, 5.42), (0, 0, 0), material("#222233", 0.4), None, 0.0)
    box("clock_m", (0.25, 0.02, 0.04), (5.32, 7.22, 5.3), (0, 0, 0), material("#222233", 0.4), None, 0.0)
    box("window", (2.6, 0.2, 2.2), (-6.0, 7.3, 3.6), (0, 0, 0), material("#8FD3FF", 0.4, emission=1.0), None, 0.02)
    point_light((0, -2.5, 5.0), 260, "#FFF0DA", 1.5)


def env_mountains(e, rng, ctx):
    ground(e["ground"])
    snow = material("#FFFFFF", 0.6)
    for i, (x, y, r, h) in enumerate([(-18, 30, 9, 13), (-6, 36, 11, 17), (8, 32, 10, 14), (20, 28, 8, 11), (-26, 24, 6, 8), (28, 34, 9, 12)]):
        col = ["#7E8FB3", "#8C9CC2", "#6F82A8"][i % 3]
        cone(f"mtn_{i}", r, h, (x, y, h / 2 - 0.5), (0, 0, rng.uniform(0, 1)), (1, 1, 1), material(col, 0.8), None, seg=10)
        cone(f"mtn_snow_{i}", r * 0.36, h * 0.36, (x, y, h - 0.5 - h * 0.18 + 0.05), (0, 0, rng.uniform(0, 1)), (1, 1, 1), snow, None, seg=10)
    hills(["#6CC24A", "#5BB548", "#7FD06A"], rng, 14, 22, 6)
    river = box("river", (60, 2.0, 0.05), (0, 9.5, 0.03), (0, 0, 0.08), material("#3EA6F7", 0.15, coat=0.8), None, 0.0)
    for i, (x, y) in enumerate(scatter_positions(rng, 18, (-18, 18), (-3, 16))):
        tree_pine(f"pine_{i}", (x, y, 0), rng, rng.choice(["#2F9E5A", "#2B8A4E"]), rng.uniform(0.9, 1.6))
    rock = material("#9C98B0", 0.85)
    for i, (x, y) in enumerate(scatter_positions(rng, 8, (-10, 10), (-2.5, 6), (4.2, 1.5), 1.2)):
        ico(f"rock_{i}", rng.uniform(0.3, 0.6), (x, y, 0.15), (1.3, 1, 0.7), rock, None, subdiv=1, smooth=False)
    flower_field(rng, 12, ((-11, 11), (-2, 6)))
    P.sun(ctx, rng)
    cloud_layer(rng, 6)


def env_castle(e, rng, ctx):
    ground(e["ground"])
    hills(["#9BE08A", "#B5E89A", "#C9B6FF"], rng)
    stone = material("#E9E2F7", 0.7)
    roof = material("#9B5DE5", 0.5, coat=0.4)
    cx, cy = 0.0, 14.0
    box("castle_wall", (12, 1.4, 4.0), (cx, cy, 2.0), (0, 0, 0), stone, None, 0.05)
    for i in range(12):
        box(f"crenel_{i}", (0.6, 1.4, 0.6), (cx - 5.5 + i, cy, 4.3), (0, 0, 0), stone, None, 0.03)
    for i, x in enumerate((-6.5, -2.2, 2.2, 6.5)):
        tall = 7.5 if abs(x) < 3 else 6.0
        cylinder(f"tower_{i}", 1.1, tall, (cx + x, cy, tall / 2), (0, 0, 0), (1, 1, 1), stone, None, seg=24)
        cone(f"tower_roof_{i}", 1.4, 2.6, (cx + x, cy, tall + 1.3), (0, 0, 0), (1, 1, 1), roof, None, seg=24)
        cylinder(f"flagpole_{i}", 0.03, 1.0, (cx + x, cy, tall + 3.0), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.5), None, seg=6)
        box(f"flag_{i}", (0.6, 0.03, 0.35), (cx + x + 0.32, cy, tall + 3.3), (0, 0, 0), material(P.PALETTE[i * 2 % 7], 0.5), None, 0.0)
        box(f"twin_{i}", (0.45, 0.1, 0.8), (cx + x, cy - 1.08, tall - 1.6), (0, 0, 0), material("#FFF3B0", 0.3, emission=0.8), None, 0.02)
    box("gate", (2.2, 0.2, 2.6), (cx, cy - 0.72, 1.3), (0, 0, 0), material("#8A5A30", 0.6), None, 0.05)
    box("castle_path", (3.0, 12, 0.04), (cx, 7.5, 0.02), (0, 0, 0), ground_material("#F2D9A0", 0.08, 2.0, "Path"), None, 0.0)
    cols = ["#FF4D4D", "#FF9F1C", "#FFE14D", "#5BD16A", "#3EC1F7", "#9B5DE5"]
    for i, c in enumerate(cols):
        tube_arc(f"crainbow_{i}", 9.0 - i * 0.35, 0.18, 0, math.pi, (cx + 6, cy + 8, 0), (0, 0, 0),
                 material(c, 0.5, emission=0.35), None, nu=48, nv=8)
    for i, (x, y) in enumerate(scatter_positions(rng, 8, (-10, 10), (-2.5, 7), (4.0, 1.5), 1.2)):
        mushroom(f"mush_{i}", (x, y, 0), rng, rng.uniform(0.7, 1.2), rng.choice(["#C77DFF", "#FF5C8A", "#3EC1F7"]))
    for i, (x, y) in enumerate(scatter_positions(rng, 8, (-18, 18), (6, 18), (6.5, 6.0))):
        tree_round(f"ctree_{i}", (x, y, 0), rng, rng.choice(["#7FD06A", "#C77DFF", "#FF8FBF"]), size=rng.uniform(1.0, 1.4))
    m = material("#FFF07A", 0.4, emission=5.0)
    for i in range(16):
        sp = ico(f"sparkle_{i}", 0.05, (0, 0, 0), (1, 1, 1), m, None, subdiv=1)
        no_shadow(sp)
        x0, y0, z0 = rng.uniform(-6, 6), rng.uniform(0.5, 6), rng.uniform(0.8, 3.5)
        ph = rng.uniform(0, TAU)
        for f in range(1, ctx["frames"] + 1, 3):
            t = (f - 1) / ctx["fps"]
            sp.location = (x0 + 0.4 * math.sin(t * 0.8 + ph), y0, z0 + 0.4 * math.sin(t * 1.2 + ph))
            sp.keyframe_insert("location", frame=f)
    cloud_layer(rng, 5, "#FFE3F5")


def snowman(name, loc, size=1.0):
    root = empty(name, loc)
    root.scale = (size,) * 3
    w = material("#FFFFFF", 0.6)
    sphere(name + "_b", 0.6, (0, 0, 0.55), (1, 1, 0.95), w, root)
    sphere(name + "_m", 0.45, (0, 0, 1.35), (1, 1, 0.95), w, root)
    sphere(name + "_h", 0.33, (0, 0, 1.95), (1, 1, 1), w, root)
    cone(name + "_n", 0.07, 0.35, (0, -0.42, 1.95), (-math.pi / 2, 0, 0), (1, 1, 1), material("#FF8A1F", 0.5), root, seg=10)
    for s in (1, -1):
        sphere(f"{name}_e{s}", 0.04, (s * 0.12, -0.29, 2.05), (1, 1, 1), material("#222233", 0.3), root, seg=8, rings=6)
    cylinder(name + "_hat", 0.26, 0.4, (0, 0, 2.35), (0, 0, 0), (1, 1, 1), material("#2B2B33", 0.5), root, seg=16)
    cylinder(name + "_brim", 0.38, 0.05, (0, 0, 2.17), (0, 0, 0), (1, 1, 1), material("#2B2B33", 0.5), root, seg=16)
    tube_arc(name + "_scarf", 0.33, 0.07, 0, TAU, (0, 0, 1.68), (0, 0, 0), material("#E8443A", 0.6), root, plane="XY")
    return root


def env_snow(e, rng, ctx):
    ground(e["ground"])
    hills(["#F4F8FF", "#E6EEFA", "#FFFFFF"], rng)
    for i, (x, y) in enumerate(scatter_positions(rng, 16, (-18, 18), (-3, 18))):
        tr = tree_pine(f"pine_{i}", (x, y, 0), rng, "#2B8A4E", rng.uniform(0.9, 1.5))
        cone(f"pine_snow_{i}", 0.55, 0.5, (0, 0, 2.35), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.6), tr, seg=16)
    snowman("snowman", (5.6, 2.4, 0), 1.0)
    sphere("igloo", 1.6, (-7.0, 5.0, 0), (1, 1, 0.75), stripe_material("#FFFFFF", "#E2EEFF", 6.0, "Igloo"))
    cylinder("igloo_door", 0.6, 1.0, (-7.0, 3.6, 0.45), (math.pi / 2, 0, 0), (1, 1, 0.9), material("#BFD7FF", 0.5), None, seg=20)
    cylinder("pond", 2.4, 0.04, (6.0, 8.0, 0.02), (0, 0, 0), (1.4, 1, 1), material("#BFE9FF", 0.05, coat=1.0), None, seg=40, smooth=False)
    m = material("#FFFFFF", 0.5, emission=0.6)
    for i in range(60):
        fl = ico(f"snowflake_{i}", rng.uniform(0.03, 0.06), (0, 0, 0), (1, 1, 1), m, None, subdiv=1)
        no_shadow(fl)
        x, y = rng.uniform(-8, 8), rng.uniform(-2, 8)
        off, sp = rng.uniform(0, 6), rng.uniform(0.4, 0.8)
        for f in range(1, ctx["frames"] + 1, 2):
            t = (f - 1) / ctx["fps"]
            z = 6.0 - ((off + sp * t) % 6.0)
            fl.location = (x + 0.2 * math.sin(t + i), y, z)
            fl.keyframe_insert("location", frame=f)
    cloud_layer(rng, 4, "#F4F8FF")


def env_ocean(e, rng, ctx):
    sea = bpy.data.materials.new("Ocean")
    sea.diffuse_color = hex_rgba("#1F9BE0")
    nt = sea.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = hex_rgba("#1F9BE0")
    bsdf.inputs["Roughness"].default_value = 0.12
    bsdf.inputs["Coat Weight"].default_value = 0.7
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.inputs["Scale"].default_value = 1.2
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.3
    nt.links.new(wave.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    cylinder("ocean", 120, 0.2, (0, 20, -0.25), (0, 0, 0), (1, 1, 1), sea, None, seg=64, smooth=False)
    wood = material("#B98A5E", 0.7)
    box("dock", (9.0, 5.0, 0.25), (0, 0.3, -0.125), (0, 0, 0), stripe_material("#B98A5E", "#A57549", 5.0, "Planks"), None, 0.03)
    for x in (-4.3, -1.5, 1.5, 4.3):
        for y in (-2.0, 2.6):
            cylinder(f"post_{x}_{y}", 0.15, 1.6, (x, y, -0.3), (0, 0, 0), (1, 1, 1), wood, None, seg=10)
    # sailboat bobbing
    boat = empty("boat", (6.5, 9.0, 0))
    box("hull", (3.0, 1.1, 0.7), (0, 0, 0.1), (0, 0, 0), material("#E8443A", 0.4, coat=0.5), boat, 0.2)
    cylinder("mast", 0.06, 3.2, (0, 0, 1.9), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.5), boat, seg=8)
    cone("sail", 1.2, 2.6, (0.55, 0, 1.9), (0, 0, 0), (1, 0.06, 1), material("#FFFFFF", 0.6), boat, seg=3)
    for f in range(1, ctx["frames"] + 1, 3):
        t = (f - 1) / ctx["fps"]
        boat.location = (6.5 + 0.15 * t, 9.0, 0.08 * math.sin(t * 1.6))
        boat.rotation_euler = (0.05 * math.sin(t * 1.3), 0.06 * math.sin(t * 1.1), 0)
        boat.keyframe_insert("location", frame=f)
        boat.keyframe_insert("rotation_euler", frame=f)
    # island with lighthouse
    sphere("island", 4.0, (-12, 26, -2.4), (1.5, 1.0, 0.75), ground_material("#F7DFA0", 0.08, 1.0, "Island"))
    palm("ipalm", (-13.5, 25.5, 0.5), rng, 1.2)
    cylinder("lighthouse", 0.9, 6.5, (-9.5, 27, 3.0), (0, 0, 0), (1, 1, 1), stripe_material("#FFFFFF", "#E8443A", 4.0, "LH"), None, seg=24, radius2=0.6)
    sphere("lh_light", 0.6, (-9.5, 27, 6.6), (1, 1, 1), material("#FFF3B0", 0.3, emission=3.0))
    gull_m = material("#FFFFFF", 0.5)
    for i in range(4):
        g = empty(f"gull_{i}", (0, 0, 0))
        for s in (1, -1):
            sphere(f"gull_w{i}_{s}", 0.25, (s * 0.22, 0, 0), (1.2, 0.3, 0.08), gull_m, g, rot=(0, s * 0.3, 0), seg=10, rings=6)
        no_shadow(g)
        x0, z0, sp = rng.uniform(-10, 10), rng.uniform(5, 8), rng.uniform(0.6, 1.0)
        for f in range(1, ctx["frames"] + 1, 2):
            t = (f - 1) / ctx["fps"]
            g.location = (x0 + sp * t, 14 + 2 * math.sin(t * 0.3 + i), z0 + 0.3 * math.sin(t * 2 + i))
            g.keyframe_insert("location", frame=f)
    P.sun(ctx, rng)
    cloud_layer(rng, 5)



BUILDERS = {"forest": env_forest, "garden": env_garden, "farm": env_farm, "underwater": env_underwater,
            "playground": env_playground, "bedroom": env_bedroom, "candy": env_candy, "jungle": env_jungle,
            "space": env_space, "beach": env_beach, "village": env_village, "school": env_school,
            "mountains": env_mountains, "castle": env_castle, "snow": env_snow, "ocean": env_ocean}


def build_environment(e: dict, ctx: dict, seed: int = 1, night: bool = False):
    """Build sky, lights and scenery. Returns info about the lighting setup."""
    rng = random.Random(seed)
    e = dict(e)
    tod = "night" if night else e.get("time_of_day", "day")
    top, horizon = e["sky_top"], e["sky_horizon"]
    if tod == "night" and e["id"] not in ("space",):
        top, horizon = "#0E1440", "#3A3F8F"
        e["window"] = "#1C2A6B"
        e["night"] = True
    world_strength = {"day": 1.0, "snow": 0.9, "indoor": 0.75, "underwater": 0.55, "space": 0.35, "night": 0.45}.get(tod, 1.0)
    setup_world(top, horizon, world_strength)
    if tod == "night":
        sun_light(0.9, "#9FB4FF", 40, -30, 10)
        point_light((0, -2.5, 4.0), 420, "#FFD9A0", 1.0)
    elif tod == "space":
        sun_light(3.0, "#FFFFFF", 35, -50, 4)
        point_light((0, -3, 3.5), 200, "#C9B6FF", 1.0)
    elif tod == "underwater":
        sun_light(3.8, "#FFF8EC", 60, -25, 4)
    elif tod == "indoor":
        sun_light(2.2, "#FFF0D8", 45, -40, 12)
        point_light((0, -3.0, 4.5), 250, "#FFE7C8", 1.5)
    else:
        sun_light(3.4, "#FFF4E0", 52, -35, 4)
    BUILDERS.get(e["id"], env_garden)(e, rng, ctx)
    if tod == "night" and e["id"] not in ("bedroom", "space"):
        sky_stars(rng, 90)
        P.moon(ctx, rng)
    return {"time_of_day": tod}
