"""Animated scene props: butterflies, balloons, notes, hearts, shapes, fish..."""
from __future__ import annotations

import math
import random

from .util import (cone, cylinder, empty, heart, ico, material, mix_hex, sphere, star_prism, stripe_material,
                   text_object, tube_arc, box, pop_scale, no_shadow)

TAU = 2 * math.pi
PALETTE = ["#FF5C8A", "#FFB13B", "#FFE14D", "#5BD16A", "#3EC1F7", "#9B5DE5", "#FF8A1F"]


def _frames(ctx):
    return range(1, ctx["frames"] + 1)


def _t(ctx, f):
    return (f - 1) / ctx["fps"]


def _beat(ctx, f):
    return (ctx.get("global_start", 0.0) + _t(ctx, f)) * ctx.get("bpm", 110) / 60.0


def _appear(ob, ctx, base_scale=1.0, start=0.0, end=None, every=1):
    """Pop-in/out scale animation."""
    for f in _frames(ctx):
        if (f - 1) % every and f != ctx["frames"]:
            continue
        s = pop_scale(_t(ctx, f), start, end) * base_scale
        ob.scale = (s, s, s)
        ob.keyframe_insert("scale", frame=f)


def butterflies(ctx, rng, count=3, **_):
    cx = ctx.get("center", 0.0)
    for i in range(count):
        col = PALETTE[(i * 2 + rng.randrange(7)) % len(PALETTE)]
        m = material(col, 0.4, emission=0.15)
        root = empty(f"bfly_{i}", (0, 0, 0))
        body = cylinder(f"bfly_b_{i}", 0.03, 0.22, (0, 0, 0), (math.pi / 2, 0, 0), (1, 1, 1), material("#3A2A3A", 0.5), root, seg=8)
        wings = []
        for s in (1, -1):
            w = empty(f"bfly_w_{i}_{s}", (0, 0, 0), root)
            sphere(f"bfly_wu_{i}_{s}", 0.14, (s * 0.13, -0.03, 0.02), (1, 0.8, 0.12), m, w, seg=12, rings=8)
            sphere(f"bfly_wl_{i}_{s}", 0.09, (s * 0.1, 0.08, -0.01), (1, 0.8, 0.12), m, w, seg=12, rings=8)
            wings.append((w, s))
        ph = rng.uniform(0, TAU)
        rx, ry, h = rng.uniform(1.6, 2.6), rng.uniform(0.3, 0.6), rng.uniform(1.6, 2.6)
        sp = rng.uniform(0.35, 0.6)
        for f in _frames(ctx):
            t = _t(ctx, f)
            a = ph + sp * TAU * t / 3
            # stay behind the characters (y > 0.6) so close-up cameras never fly through a butterfly
            root.location = (cx + rx * math.sin(a), 1.3 + ry * math.cos(a), h + 0.35 * math.sin(2.3 * a))
            root.rotation_euler = (0, 0, math.atan2(math.cos(a) * rx, math.sin(a) * ry))
            root.keyframe_insert("location", frame=f)
            root.keyframe_insert("rotation_euler", frame=f)
            flap = 0.9 * math.sin(TAU * 5 * t + i)
            for w, s in wings:
                w.rotation_euler = (0, s * flap, 0)
                w.keyframe_insert("rotation_euler", frame=f)


def balloons(ctx, rng, count=3, color=None, start=0.0, end=None, parent=None, origin=None, **_):
    cx = ctx.get("center", 0.0)
    group = empty("balloons", origin or (0, 0, 0), parent)
    spread = 0.75
    for i in range(count):
        col = color or PALETTE[i % len(PALETTE)]
        m = material(col, 0.25, coat=0.8)
        x = (i - (count - 1) / 2) * spread + (0 if origin else cx)
        z = 2.6 + 0.25 * ((i * 7) % 3) if not origin else 0.25 * ((i * 7) % 3)
        y = 1.2 if not origin else 0
        root = empty(f"balloon_{i}", (x, y, z), group)
        sphere(f"balloon_s_{i}", 0.3, (0, 0, 0), (1, 1, 1.15), m, root)
        cone(f"balloon_k_{i}", 0.06, 0.08, (0, 0, -0.36), (math.pi, 0, 0), (1, 1, 1), m, root, seg=10)
        cylinder(f"balloon_str_{i}", 0.006, 1.0, (0, 0, -0.88), (0, 0, 0), (1, 1, 1), material("#FFFFFF", 0.6), root, seg=6)
        ph = rng.uniform(0, TAU)
        for f in _frames(ctx):
            if (f - 1) % 2 and f != ctx["frames"]:
                continue
            t = _t(ctx, f)
            root.location = (x + 0.05 * math.sin(t * 1.3 + ph), y, z + 0.1 * math.sin(t * 1.7 + ph))
            root.rotation_euler = (0.06 * math.sin(t + ph), 0.08 * math.sin(t * 1.1 + ph), 0)
            root.keyframe_insert("location", frame=f)
            root.keyframe_insert("rotation_euler", frame=f)
            if end is not None or start > 0:
                s = pop_scale(t, start + i * 0.12, end)
                root.scale = (s, s, s)
                root.keyframe_insert("scale", frame=f)
    return group


def ball(ctx, rng, **_):
    cx = ctx.get("center", 0.0) + ctx.get("spread", 1.0) * 0.5 + 1.1
    m = stripe_material("#FF5C8A", "#FFFFFF", 4.0, "BallStripes")
    b = sphere("ball", 0.32, (cx, -0.6, 0.32), (1, 1, 1), m)
    for f in _frames(ctx):
        bt = _beat(ctx, f)
        h = abs(math.sin(math.pi * bt)) * 0.9
        b.location = (cx, -0.6, 0.32 + h)
        b.rotation_euler = (bt * 0.8, bt * 0.5, 0)
        b.keyframe_insert("location", frame=f)
        b.keyframe_insert("rotation_euler", frame=f)


def flower(name, loc, col, parent=None, size=1.0):
    root = empty(name, loc, parent)
    root.scale = (size,) * 3
    cylinder(name + "_st", 0.025, 0.5, (0, 0, 0.25), (0, 0, 0), (1, 1, 1), material("#3FA33A", 0.6), root, seg=8)
    sphere(name + "_lf", 0.08, (0.07, 0, 0.18), (1.4, 0.4, 0.6), material("#5CC26A", 0.6), root, rot=(0, -0.5, 0), seg=10, rings=6)
    head = empty(name + "_h", (0, 0, 0.52), root)
    head.rotation_euler = (math.pi / 2 - 0.25, 0, 0)
    pm = material(col, 0.5)
    for i in range(6):
        a = TAU * i / 6
        sphere(f"{name}_p{i}", 0.08, (0.1 * math.cos(a), 0.1 * math.sin(a), 0), (1, 1, 0.35), pm, head, seg=10, rings=6)
    sphere(name + "_c", 0.06, (0, 0, 0.015), (1, 1, 0.6), material("#FFD43B", 0.4), head, seg=10, rings=6)
    return root


def flowers(ctx, rng, count=6, **_):
    cx = ctx.get("center", 0.0)
    for i in range(count):
        x = cx + (i - (count - 1) / 2) * 0.75 + rng.uniform(-0.15, 0.15)
        y = -1.1 + rng.uniform(-0.3, 0.3)
        if abs(x - cx) < 0.6:
            y -= 0.4
        fl = flower(f"pflower_{i}", (x, y, 0), PALETTE[i % len(PALETTE)], size=rng.uniform(0.8, 1.1))
        ph = rng.uniform(0, TAU)
        for f in _frames(ctx):
            if (f - 1) % 3 and f != ctx["frames"]:
                continue
            fl.rotation_euler = (0.08 * math.sin(_t(ctx, f) * 2 + ph), 0.05 * math.sin(_t(ctx, f) * 1.6 + ph), 0)
            fl.keyframe_insert("rotation_euler", frame=f)


def stars(ctx, rng, count=5, start=0.0, end=None, parent=None, origin=None, color="#FFD84D", **_):
    cx = ctx.get("center", 0.0)
    group = empty("stars", origin or (0, 0, 0), parent)
    m = material(color, 0.3, emission=0.6, metallic=0.2)
    for i in range(count):
        if origin:
            x, y, z = (i - (count - 1) / 2) * 0.62, 0, 0
        else:
            x, y, z = cx + rng.uniform(-3.2, 3.2), rng.uniform(0.5, 2.0), rng.uniform(2.3, 3.6)
        st = star_prism(f"star_{i}", 0.26, 0.11, 0.1, loc=(x, y, z), mat=m, parent=group)
        ph = rng.uniform(0, TAU)
        for f in _frames(ctx):
            if (f - 1) % 2 and f != ctx["frames"]:
                continue
            t = _t(ctx, f)
            st.rotation_euler = (0, 0.4 * math.sin(t * 1.5 + ph), 0)
            s = (1.0 + 0.15 * math.sin(t * 4 + ph)) * pop_scale(t, start + i * 0.12, end)
            st.scale = (s, s, s)
            st.keyframe_insert("rotation_euler", frame=f)
            st.keyframe_insert("scale", frame=f)
    return group


def bubbles(ctx, rng, count=12, **_):
    cx = ctx.get("center", 0.0)
    m = material("#CFF6FF", 0.05, emission=0.2, alpha=0.45, coat=1.0)
    for i in range(count):
        r = rng.uniform(0.07, 0.17)
        b = sphere(f"bubble_{i}", r, (0, 0, 0), (1, 1, 1), m, seg=16, rings=10)
        no_shadow(b)
        x = cx + rng.uniform(-3.5, 3.5)
        y = rng.uniform(-1.0, 2.5)
        speed = rng.uniform(0.35, 0.7)
        off = rng.uniform(0, 4)
        ph = rng.uniform(0, TAU)
        for f in _frames(ctx):
            if (f - 1) % 2 and f != ctx["frames"]:
                continue
            t = _t(ctx, f)
            z = (off + speed * t) % 4.0
            b.location = (x + 0.12 * math.sin(t * 2 + ph), y, z)
            b.keyframe_insert("location", frame=f)


def rainbow(ctx, rng, **_):
    cx = ctx.get("center", 0.0)
    cols = ["#FF4D4D", "#FF9F1C", "#FFE14D", "#5BD16A", "#3EC1F7", "#9B5DE5"]
    for i, c in enumerate(cols):
        tube_arc(f"rainbow_{i}", 7.0 - i * 0.32, 0.17, 0, math.pi, (cx, 14, 0), (0, 0, 0),
                 material(c, 0.5, emission=0.35), None, nu=48, nv=8)


def apples(ctx, rng, count=3, **_):
    cx = ctx.get("center", 0.0)
    for i in range(count):
        x = cx + 1.4 + i * 0.45
        a = empty(f"apple_{i}", (x, -0.8 + 0.2 * (i % 2), 0.22))
        sphere(f"apple_s_{i}", 0.22, (0, 0, 0), (1, 1, 0.92), material("#E8443A", 0.3, coat=0.7), a)
        cylinder(f"apple_st_{i}", 0.015, 0.12, (0, 0, 0.24), (0.2, 0, 0), (1, 1, 1), material("#6B4A2E", 0.6), a, seg=6)
        sphere(f"apple_lf_{i}", 0.06, (0.06, 0, 0.27), (1.4, 0.4, 0.6), material("#5CC26A", 0.5), a, seg=10, rings=6)


def _note(name, mat, parent=None):
    root = empty(name, (0, 0, 0), parent)
    sphere(name + "_h", 0.11, (0, 0, 0), (1.25, 0.5, 0.95), mat, root, rot=(0, 0.4, 0), seg=14, rings=8)
    cylinder(name + "_s", 0.018, 0.42, (0.11, 0, 0.21), (0, 0, 0), (1, 1, 1), mat, root, seg=8)
    sphere(name + "_f", 0.06, (0.17, 0, 0.36), (1.6, 0.4, 0.6), mat, root, rot=(0, 0.5, 0), seg=10, rings=6)
    return root


def music_notes(ctx, rng, count=4, **_):
    cx = ctx.get("center", 0.0)
    for i in range(count):
        n = _note(f"note_{i}", material(PALETTE[(i * 3) % len(PALETTE)], 0.3, emission=0.4))
        no_shadow(n)
        x0 = cx + rng.uniform(-2.4, 2.4)
        off = rng.uniform(0, 3)
        ph = rng.uniform(0, TAU)
        for f in _frames(ctx):
            if (f - 1) % 2 and f != ctx["frames"]:
                continue
            t = _t(ctx, f)
            k = ((off + 0.45 * t) % 3.0) / 3.0
            n.location = (x0 + 0.3 * math.sin(t * 2 + ph), 0.6, 1.6 + k * 2.2)
            s = math.sin(math.pi * k) * 1.1
            n.scale = (s, s, s)
            n.rotation_euler = (0, 0.3 * math.sin(t * 3 + ph), 0)
            n.keyframe_insert("location", frame=f)
            n.keyframe_insert("scale", frame=f)
            n.keyframe_insert("rotation_euler", frame=f)


def hearts(ctx, rng, count=4, **_):
    cx = ctx.get("center", 0.0)
    for i in range(count):
        h = heart(f"heart_{i}", 0.34, (0, 0, 0), material(["#FF5C8A", "#FF8FBF", "#E8443A"][i % 3], 0.3, emission=0.3))
        no_shadow(h)
        x0 = cx + rng.uniform(-2.6, 2.6)
        off = rng.uniform(0, 3)
        for f in _frames(ctx):
            if (f - 1) % 2 and f != ctx["frames"]:
                continue
            t = _t(ctx, f)
            k = ((off + 0.4 * t) % 3.0) / 3.0
            h.location = (x0 + 0.25 * math.sin(t * 1.7 + i), 0.8, 1.4 + k * 2.4)
            s = math.sin(math.pi * k) * (1 + 0.1 * math.sin(t * 8))
            h.scale = (s, s, s)
            h.keyframe_insert("location", frame=f)
            h.keyframe_insert("scale", frame=f)


def blocks(ctx, rng, **_):
    cx = ctx.get("center", 0.0) - ctx.get("spread", 1.0) * 0.5 - 1.6
    letters = "ABC"
    for i in range(3):
        col = PALETTE[(i * 2) % len(PALETTE)]
        z = 0.25 + (0.5 if i == 2 else 0)
        x = cx + (0.27 if i == 2 else i * 0.55)
        bl = box(f"block_{i}", (0.48, 0.48, 0.48), (x, -0.4, z), (0, 0, 0.15 * (i - 1)), material(col, 0.45, coat=0.5), None, 0.05)
        # the block's unit cube is scaled by 0.48, so child coordinates are in "cube units"
        text_object(f"block_t_{i}", letters[i], 0.75, 0.04, 0.01, (0, -0.52, 0), material("#FFFFFF", 0.4), bl)


def fish_one(name, col, parent=None):
    root = empty(name, (0, 0, 0), parent)
    m = material(col, 0.35, coat=0.6)
    sphere(name + "_b", 0.22, (0, 0, 0), (1.5, 0.55, 1.0), m, root)
    cone(name + "_t", 0.16, 0.24, (-0.38, 0, 0), (0, math.pi / 2, 0), (1, 0.3, 1), m, root, seg=12)
    for s in (1, -1):
        sphere(f"{name}_e{s}", 0.045, (0.18, s * 0.1, 0.05), (1, 1, 1), material("#1E1428", 0.1), root, seg=10, rings=6)
    return root


def fish(ctx, rng, count=4, start=0.0, end=None, parent=None, origin=None, **_):
    cx = ctx.get("center", 0.0)
    group = empty("fishgroup", origin or (0, 0, 0), parent)
    for i in range(count):
        fsh = fish_one(f"fish_{i}", PALETTE[(i * 3 + 1) % len(PALETTE)], group)
        if origin:
            fsh.location = ((i - (count - 1) / 2) * 0.7, 0, 0)
            fsh.rotation_euler = (0, 0, math.pi / 2 * 0 + (0 if i % 2 else math.pi))
            for f in _frames(ctx):
                if (f - 1) % 2 and f != ctx["frames"]:
                    continue
                t = _t(ctx, f)
                s = pop_scale(t, start + i * 0.1, end)
                fsh.scale = (s, s, s)
                fsh.location = ((i - (count - 1) / 2) * 0.7, 0, 0.1 * math.sin(t * 3 + i))
                fsh.keyframe_insert("scale", frame=f)
                fsh.keyframe_insert("location", frame=f)
            continue
        y = rng.uniform(0.8, 3.0)
        z = rng.uniform(1.4, 3.2)
        speed = rng.uniform(0.6, 1.1) * (1 if i % 2 else -1)
        off = rng.uniform(0, 10)
        for f in _frames(ctx):
            if (f - 1) % 2 and f != ctx["frames"]:
                continue
            t = _t(ctx, f)
            x = ((off + speed * t) % 12.0) - 6.0 + cx
            fsh.location = (x, y, z + 0.15 * math.sin(t * 2 + i))
            fsh.rotation_euler = (0, 0, 0 if speed > 0 else math.pi)
            fsh.keyframe_insert("location", frame=f)
            fsh.keyframe_insert("rotation_euler", frame=f)
    return group


def moon(ctx, rng, **_):
    cx = ctx.get("center", 0.0)
    no_shadow(sphere("moon", 1.3, (cx + 5, 22, 9), (1, 1, 1), material("#FFF4C2", 0.6, emission=2.0)))


def sun(ctx, rng, **_):
    cx = ctx.get("center", 0.0)
    root = empty("sun", (cx - 6, 24, 10))
    m = material("#FFD84D", 0.5, emission=2.5)
    sphere("sun_s", 1.4, (0, 0, 0), (1, 1, 1), m, root)
    for i in range(10):
        a = TAU * i / 10
        cone(f"sun_r{i}", 0.25, 0.7, (2.0 * math.cos(a), 0, 2.0 * math.sin(a)), (0, -a + math.pi / 2, 0), (1, 0.4, 1), m, root, seg=8)
    no_shadow(root)   # a sky prop must not cast its shadow onto distant mountains
    for f in (1, ctx["frames"]):
        root.rotation_euler = (0, 0.25 * (f / max(1, ctx["frames"])), 0)
        root.keyframe_insert("rotation_euler", frame=f)


def toothbrush(ctx, rng, rigs=None, **_):
    if not rigs:
        return
    rig = rigs[0]
    arm = rig.arms[1]
    tb = empty("toothbrush", (-0.03, -0.06, -0.48), arm)
    tb.rotation_euler = (math.pi / 2, 0, 0)
    cylinder("tb_handle", 0.035, 0.5, (0, 0, 0.12), (0, 0, 0), (1, 1, 1), material("#3EC1F7", 0.3, coat=0.6), tb, seg=10)
    box("tb_head", (0.07, 0.05, 0.12), (0, 0, 0.42), (0, 0, 0), material("#3EC1F7", 0.3), tb, 0.01)
    box("tb_bristle", (0.06, 0.06, 0.1), (0, -0.05, 0.43), (0, 0, 0), material("#FFFFFF", 0.6), tb, 0.01)


def shapes(ctx, rng, shape="star", count=1, color=None, start=0.0, end=None, parent=None, origin=None, **_):
    group = empty(f"shape_{shape}", origin or (ctx.get("center", 0.0) + 2.2, 0.6, 2.3), parent)
    col = color or {"circle": "#3EC1F7", "square": "#5BD16A", "triangle": "#FFB13B", "star": "#FFD84D",
                    "heart": "#FF5C8A", "rectangle": "#9B5DE5", "oval": "#FF8A1F"}.get(shape, "#FF5C8A")
    m = material(col, 0.3, emission=0.25, coat=0.6)
    if shape == "circle":
        ob = cylinder("shp", 0.55, 0.18, (0, 0, 0), (math.pi / 2, 0, 0), (1, 1, 1), m, group, seg=48)
    elif shape == "square":
        ob = box("shp", (1.0, 0.18, 1.0), (0, 0, 0), (0, 0, 0), m, group, 0.05)
    elif shape == "triangle":
        ob = cylinder("shp", 0.7, 0.18, (0, 0, -0.1), (math.pi / 2, 0, math.pi / 2), (1, 1, 1), m, group, seg=3, smooth=False)
        ob.rotation_euler = (math.pi / 2, math.pi / 2, 0)
    elif shape == "star":
        ob = star_prism("shp", 0.7, 0.3, 0.18, mat=m, parent=group)
    elif shape == "heart":
        ob = heart("shp", 0.9, (0, 0, 0), m, group)
    elif shape == "rectangle":
        ob = box("shp", (1.5, 0.18, 0.85), (0, 0, 0), (0, 0, 0), m, group, 0.05)
    else:
        ob = sphere("shp", 0.6, (0, 0, 0), (1.3, 0.3, 0.9), m, group)
    for f in _frames(ctx):
        if (f - 1) % 2 and f != ctx["frames"]:
            continue
        t = _t(ctx, f)
        s = pop_scale(t, start, end)
        group.scale = (s, s, s)
        group.rotation_euler = (0, 0, 0.35 * math.sin(t * 1.4))
        group.keyframe_insert("scale", frame=f)
        group.keyframe_insert("rotation_euler", frame=f)
    return group


def clouds(ctx, rng, count=4, **_):
    cx = ctx.get("center", 0.0)
    for i in range(count):
        c = cloud(f"pcloud_{i}", (cx + rng.uniform(-8, 8), rng.uniform(12, 20), rng.uniform(5, 8)), rng.uniform(0.9, 1.5), rng)
        x0 = c.location.x
        for f in (1, ctx["frames"]):
            c.location.x = x0 + 0.25 * (f / ctx["fps"])
            c.keyframe_insert("location", frame=f)


def cloud(name, loc, size, rng, col="#FFFFFF"):
    root = empty(name, loc)
    m = material(col, 0.9, emission=0.25)
    for k in range(5):
        x = (k - 2) * 0.55 * size
        r = (0.65 - abs(k - 2) * 0.12) * size
        sphere(f"{name}_{k}", r, (x, 0, r * 0.3 + rng.uniform(-0.05, 0.1)), (1, 0.7, 0.85), m, root, seg=16, rings=10)
    no_shadow(root)
    return root


def zzz(ctx, rig_positions, **_):
    m = material("#7C9CFF", 0.4, emission=0.6)
    for j, (x, h) in enumerate(rig_positions):
        for i in range(3):
            z = text_object(f"zzz_{j}_{i}", "z", 0.35, 0.03, 0.01, (0, 0, 0), m)
            for f in _frames(ctx):
                if (f - 1) % 2 and f != ctx["frames"]:
                    continue
                t = _t(ctx, f)
                k = ((t * 0.35 + i / 3.0) % 1.0)
                z.location = (x + 0.45 + 0.35 * k + 0.1 * math.sin(t * 3 + i), -0.2, h + 0.2 + k * 1.2)
                s = math.sin(math.pi * k) * (0.6 + 0.4 * k)
                z.scale = (s, s, s)
                z.keyframe_insert("location", frame=f)
                z.keyframe_insert("scale", frame=f)


PROP_BUILDERS = {"butterflies": butterflies, "balloons": balloons, "ball": ball, "flowers": flowers, "stars": stars,
                 "bubbles": bubbles, "rainbow": rainbow, "apples": apples, "music_notes": music_notes,
                 "hearts": hearts, "blocks": blocks, "fish": fish, "moon": moon, "sun": sun,
                 "toothbrush": toothbrush, "shapes": shapes, "clouds": clouds}
