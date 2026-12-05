"""Choreography for the bunny + Lily demo, driven by demo/timeline.json (voice timing, hops).

Benny: real hop cycle (anticipation crouch -> launch stretch -> airtime with tucked legs and trailing
ears -> landing squash -> recover), springy 3-bone ears, looks around, perks up, points, laughs,
hops for joy. Lily: walks in, calls and waves, listens with nods, claps, laughs, walks off beside him.
Both: lip-sync from the voice audio, blinking, eye darts, head turns towards whoever speaks.
Cameras: establishing crane, hop tracking, walk-in tracking, reaction close-up, over-the-shoulder
both ways, laugh close-up, wide tracking exit.
"""
from __future__ import annotations

import json
import math
import random

import bpy
from mathutils import Vector

from . import anim as A1, bunny as BN, expressions as X, poses as P

ss = A1.ss


class TL:
    def __init__(self, path):
        d = json.loads(open(path, encoding="utf-8").read())
        self.d = d
        self.fps = d["fps"]
        self.total = d["total"]
        self.frames = int(self.total * self.fps)
        self.st = d["starts"]
        self.lines = d["lines"]
        self.hops = d["hops"]
        self.leave = d["leave"]

    def line(self, lid):
        return next(l for l in self.lines if l["id"] == lid)

    def end(self, lid, ver="zira"):
        l = self.line(lid)
        return l["start"] + max(l["dur_kokoro"], l["dur_zira"])

    def mouth(self, who, t, ver="kokoro"):
        for l in self.lines:
            if l["who"] != who:
                continue
            i = int((t - l["start"]) * self.fps)
            m = l["mouth"][ver]
            if 0 <= i < len(m):
                return m[i]
        return None

    def speaking(self, who, t, ver="kokoro"):
        for l in self.lines:
            if l["who"] == who and l["start"] <= t <= l["start"] + l[f"dur_{ver}"]:
                return True
        return False


def keyed_expr(keys, t):
    for (t0, e0), (t1, e1) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            return X.blend(e0, e1, ss(t0, min(t1, t0 + 0.45), t))
    return X.resolve(keys[-1][1])


def heading_keys(keys, t):
    """keys [(t, angle)] eased between."""
    for (t0, a0), (t1, a1) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            return a0 + (a1 - a0) * ss(t0, t1, t)
    return keys[-1][1] if t > keys[-1][0] else keys[0][1]


class Spring:
    def __init__(self, k=60.0, c=6.0):
        self.k, self.c, self.x, self.v = k, c, 0.0, 0.0

    def step(self, target, dt):
        self.v += (-self.k * (self.x - target) - self.c * self.v) * dt
        self.x += self.v * dt
        return self.x


# ----------------------------------------------------------------------------- Benny
def benny_hop_state(tl, t):
    """Returns (hop_u or None, hop dict, progress along travel)"""
    for h in tl.hops:
        if h["t"] <= t < h["t"] + h["dur"]:
            return (t - h["t"]) / h["dur"], h
    return None, None


def benny_x(tl, t, x0=-3.0):
    x = x0
    for h in tl.hops:
        if t >= h["t"] + h["dur"]:
            x += h["dist"]
        elif t >= h["t"]:
            u = (t - h["t"]) / h["dur"]
            x += h["dist"] * ss(0.24, 0.84, u)
    return x


def hop_pose(rig, u, h, amp=1.0):
    """Apply the hop pose for phase u in [0,1). Returns (lift, scale_z)."""
    crouch = ss(0.0, 0.22, u) * (1 - ss(0.22, 0.32, u)) + ss(0.80, 0.86, u) * (1 - ss(0.86, 1.0, u))
    launch = ss(0.22, 0.32, u) * (1 - ss(0.40, 0.55, u))
    air = ss(0.30, 0.38, u) * (1 - ss(0.74, 0.80, u))
    tuck = math.sin(math.pi * min(1.0, max(0.0, (u - 0.32) / 0.46))) if 0.32 < u < 0.78 else 0.0
    height = (0.16 if h["dist"] else 0.12) * amp
    lift = height * math.sin(math.pi * min(1.0, max(0.0, (u - 0.30) / 0.50))) if 0.30 < u < 0.80 else 0.0
    sz = 1.0 - 0.13 * crouch + 0.12 * launch * (1 - tuck * 0.5) - 0.04 * tuck
    # legs
    for s, side in ((1, "L"), (-1, "R")):
        P.turn(rig, f"thigh.{side}", (1, 0, 0), -0.75 * crouch - 0.55 * tuck + 0.35 * launch)
        P.turn(rig, f"shin.{side}", (1, 0, 0), 1.2 * crouch + 0.9 * tuck - 0.2 * launch)
        P.turn(rig, f"foot.{side}", (1, 0, 0), -0.45 * crouch - 0.35 * tuck + 0.55 * launch)
        P.turn(rig, f"upperarm.{side}", (1, 0, 0), 0.7 * crouch - 1.1 * air)
        P.turn(rig, f"upperarm.{side}", (0, 1, 0), -s * 0.35 * air)
    P.turn(rig, "spine", (1, 0, 0), 0.22 * crouch + 0.12 * launch - 0.08 * air)
    P.turn(rig, "head", (1, 0, 0), -0.25 * crouch + 0.15 * launch - 0.1 * air)
    return lift, sz, crouch


def bake_benny(benny, tl, cam_side, rng):
    rig = benny["rig"]
    X.init(benny)
    st = tl.st
    lily_x = 0.85
    CHEAT = 0.35
    head_keys = [(0, math.pi / 2), (6.25, math.pi / 2), (6.8, 0.0), (st["l1"] + 0.15, 0.0),
                 (st["l1"] + 0.7, math.pi / 2 - CHEAT), (tl.leave + 0.3, math.pi / 2 - CHEAT), (tl.leave + 0.9, math.pi * 0.62)]
    expr_keys = [(0, "smile"), (5.9, "smile"), (6.3, "curious"), (st["l1"] + 0.1, "surprised"), (st["l1"] + 0.6, "smile"),
                 (st["b1"], "smile"), (st["l2"], "curious"), (st["l2"] + 0.9, "smile"), (st["b2"], "laugh"),
                 (st["b2"] + 1.4, "smile"), (tl.total, "smile")]
    blinks = [1.5, 4.0, 6.5, st["l1"] + 0.05, 13.8, 17.4, 21.6, 26.5, 29.8]
    ears = {s: [Spring(70, 5.5), Spring(70, 5.5)] for s in ("L", "R")}
    prev_z, prev_vz = None, 0.0
    dt = 1.0 / tl.fps
    sacc_t, sacc = [0.0], [(0, 0)]
    while sacc_t[-1] < tl.total:
        sacc_t.append(sacc_t[-1] + rng.uniform(0.6, 1.3))
        sacc.append((rng.uniform(-0.08, 0.08), rng.uniform(-0.05, 0.05)))
    for f in range(1, tl.frames + 1):
        t = (f - 1) / tl.fps
        x = benny_x(tl, t)
        y = 0.18 + (0.10 * ss(tl.leave, tl.total, t))
        u, h = benny_hop_state(tl, t)
        P.clear(rig)                                   # also resets bone scales (squash is re-applied last)
        for b, d in BN.REST.items():
            P.aim(rig, b, d)
        lift, sz, crouch = 0.0, 1.0, 0.0
        if u is not None:
            lift, sz, crouch = hop_pose(rig, u, h)
        # gestures
        b1 = st["b1"]
        point_w = ss(b1 + 0.15, b1 + 0.45, t) * (1 - ss(b1 + 1.7, b1 + 2.1, t))
        if point_w > 0:      # right paw points forward-up towards the carrot patch
            for bn, d in (("upperarm.R", (-0.35, -0.85, 0.45)), ("forearm.R", (-0.2, -0.9, 0.5)),
                          ("hand.R", (-0.1, -0.9, 0.45)), ("fingers.R", (-0.05, -0.9, 0.4))):
                P.aim(rig, bn, P.lerp_dir(BN.REST[bn], d, point_w))
        idle = 1.0 if u is None else 0.0
        breath = math.sin(2 * math.pi * t / 2.2)
        P.turn(rig, "chest", (1, 0, 0), -0.02 * breath * idle)
        e = keyed_expr(expr_keys, t)
        laugh = ss(st["b2"], st["b2"] + 0.2, t) * (1 - ss(st["b2"] + 1.0, st["b2"] + 1.4, t))
        if laugh > 0 and u is None:
            P.turn(rig, "chest", (1, 0, 0), 0.06 * laugh * math.sin(2 * math.pi * 5 * t))
            P.turn(rig, "head", (1, 0, 0), -0.12 * laugh)
        # head: look around while waiting, then to Lily / to the camera side
        heading = heading_keys(head_keys, t)
        look_around = ss(6.0, 6.3, t) * (1 - ss(st["l1"] - 0.1, st["l1"] + 0.1, t))
        yaw = look_around * 0.45 * math.sin(2 * math.pi * (t - 6.0) / 2.4)
        talking_to_lily = ss(st["l1"] + 0.4, st["l1"] + 0.8, t) * (1 - ss(tl.leave, tl.leave + 0.5, t))
        pitch = -0.12 * talking_to_lily                  # look up at the taller Lily
        P.turn(rig, "neck", (0, 0, 1), yaw * 0.4)
        P.turn(rig, "head", (0, 0, 1), yaw * 0.6)
        P.turn(rig, "head", (1, 0, 0), pitch)
        P.turn(rig, "head", (0, 1, 0), 0.06 * math.sin(2 * math.pi * t / 3.7) * idle + 0.1 * e["brow_asym"])
        # ears: base pose by mood + springs driven by vertical acceleration (flop on landing)
        z = lift
        vz = 0.0 if prev_z is None else (z - prev_z) / dt
        az = (vz - prev_vz) / dt
        prev_z, prev_vz = z, vz
        mood_droop = 0.5 * e["frown"] - 0.25 * e["brow_up"] - 0.1
        for side, g in (("L", 1), ("R", -1)):
            a0 = ears[side][0].step(max(-0.7, min(0.7, -0.012 * az)) + mood_droop * 0.4, dt)
            a1 = ears[side][1].step(a0 * 1.3 + mood_droop * 0.6, dt)
            twitch = 0.25 * max(0.0, math.sin(2 * math.pi * (t - 6.4) / 1.6)) ** 8 * look_around if side == "L" else 0
            P.turn(rig, f"ear0.{side}", (1, 0, 0), a0 * 0.5 - twitch)
            P.turn(rig, f"ear1.{side}", (1, 0, 0), a1 * 0.6)
            P.turn(rig, f"ear2.{side}", (1, 0, 0), a1 * 0.5)
            P.turn(rig, f"ear0.{side}", (0, 1, 0), g * (0.12 + 0.1 * laugh))
        P.key_all(rig, f)
        pb = rig.pose.bones["root"]
        sxy = 1.0 / math.sqrt(max(0.7, sz))
        pb.scale = (sxy, sxy, sz)
        pb.keyframe_insert("scale", frame=f)
        rig.location = (x, y, lift - 0.0)
        rig.rotation_euler = (0, 0, heading)
        rig.keyframe_insert("location", frame=f)
        rig.keyframe_insert("rotation_euler", frame=f)
        # face
        k = max(j for j, s0 in enumerate(sacc_t) if s0 <= t)
        e["look_x"] += sacc[k][0]
        e["look_z"] += sacc[k][1] + 0.12 * talking_to_lily
        mouth = tl.mouth("benny", t)
        X.apply(benny, e, frame=f, blink=A1_blink(blinks, t), mouth=mouth)
    return benny


def A1_blink(blinks, t):
    v = 0.0
    for b in blinks:
        d = abs(t - b)
        if d < 0.09:
            v = max(v, 1 - d / 0.09)
    return v


# ----------------------------------------------------------------------------- Lily
def bake_lily(lily, tl, rng):
    rig = lily["rig"]
    X.init(lily)
    st = tl.st
    fps = tl.fps
    dt = 1.0 / fps
    T_IN0, T_IN1 = 4.6, 7.5
    X_IN0, X_IN1 = 3.0, 0.85
    walk_out = tl.leave + 0.5
    CHEAT = 0.42                          # turn partly towards the camera side while talking (staging cheat)
    head_keys = [(0, -math.pi / 2), (T_IN1 - 0.7, -math.pi / 2), (T_IN1 + 0.1, -math.pi / 2 + CHEAT),
                 (walk_out - 0.3, -math.pi / 2 + CHEAT), (walk_out + 0.5, math.pi * 0.55)]
    expr_keys = [(0, "smile"), (st["l1"], "smile"), (st["b1"], "curious"), (st["b1"] + 1.0, "smile"), (st["l2"], "laugh"),
                 (st["l2"] + 0.8, "smile"), (st["b2"], "laugh"), (st["b2"] + 1.5, "smile"), (tl.total, "smile")]
    blinks = [5.2, 8.9, 10.6, 13.0, 15.9, 18.4, 21.0, 24.5, 28.2]
    amp_f = lambda t: ss(T_IN0, T_IN0 + 0.4, t) * (1 - ss(T_IN1 - 0.6, T_IN1, t)) + ss(walk_out, walk_out + 0.4, t)
    raw, xs, phs = 0.0, [], []
    ph = 0.0
    for f in range(tl.frames + 1):
        t = f / fps
        a = amp_f(t)
        xs.append(raw)
        phs.append(ph)
        raw += a * a * dt
        ph += 2 * math.pi * a * dt
    # walking-in distance scaled to the planned path; walking out continues at the same speed
    in_end = int(T_IN1 * fps)
    k_in = (X_IN0 - X_IN1) / max(1e-6, xs[in_end])
    pig = lily["hair"]["pigtails"]
    springs = [[0.0, 0.0, 0.0, 0.0] for _ in pig]
    prev_pos = [None] * len(pig)
    prev_vel = [Vector() for _ in pig]
    sacc_t, sacc = [0.0], [(0, 0)]
    while sacc_t[-1] < tl.total:
        sacc_t.append(sacc_t[-1] + rng.uniform(0.7, 1.4))
        sacc.append((rng.uniform(-0.07, 0.07), rng.uniform(-0.05, 0.04)))
    for f in range(1, tl.frames + 1):
        t = (f - 1) / fps
        i = f - 1
        amp = amp_f(t)
        heading = heading_keys(head_keys, t)
        if t < walk_out:
            x = X_IN0 - xs[min(i, in_end)] * k_in
            y = 0.0
        else:
            d = (xs[i] - xs[int(walk_out * fps)]) * k_in
            x = X_IN1 + d * 0.55
            y = 0.0 + d * 0.2
        P.clear(rig)
        # arms: wave while calling, clap on "Ooh, yes please!", open hands on "wait for me"
        l1, l2 = st["l1"], st["l2"]
        wave = ss(l1 - 0.3, l1, t) * (1 - ss(l1 + 1.6, l1 + 2.0, t))
        clap = ss(l2 - 0.15, l2 + 0.1, t) * (1 - ss(l2 + 0.9, l2 + 1.2, t))
        wph = 2 * math.pi * 2.0 * (t - l1)
        osc, lag, lag2 = math.sin(wph), math.sin(wph - 0.7), math.sin(wph - 1.2)
        over = {}
        w = 0.0
        if wave > 0:
            over = {"upperarm.L": (0.85, -0.30, -0.12 + 0.03 * osc), "forearm.L": (0.05 + 0.30 * osc, -0.25, 1.0),
                    "hand.L": (0.05 + 0.50 * lag, -0.10, 1.0), "fingers.L": (0.04 + 0.55 * lag2, -0.38, 1.0)}
            w = wave
        elif clap > 0:
            c = 0.5 + 0.5 * math.cos(2 * math.pi * 3.2 * (t - l2))
            over = {"upperarm.L": (0.25, -0.75, -0.55), "upperarm.R": (-0.25, -0.75, -0.55),
                    "forearm.L": (-0.35 * (1 - c) + 0.05, -1.0, 0.25), "forearm.R": (0.35 * (1 - c) - 0.05, -1.0, 0.25),
                    "hand.L": (-0.6, -0.6, 0.35), "hand.R": (0.6, -0.6, 0.35), "fingers.L": (-0.5, -0.6, 0.5),
                    "fingers.R": (0.5, -0.6, 0.5)}
            w = clap
        P.arms(rig, over, w)
        # walk cycle (same mechanics as the solo prototype)
        A = 0.43 * amp
        sn, cs = math.sin(phs[i]), math.cos(phs[i])
        kL = 0.62 * max(0.0, cs) ** 1.4 * amp + 0.04 * amp
        kR = 0.62 * max(0.0, -cs) ** 1.4 * amp + 0.04 * amp
        P.turn(rig, "pelvis", (0, 0, 1), 0.07 * amp * sn)
        P.turn(rig, "chest", (0, 0, 1), -0.10 * amp * sn)
        P.turn(rig, "thigh.L", (1, 0, 0), -A * sn)
        P.turn(rig, "thigh.R", (1, 0, 0), A * sn)
        P.turn(rig, "shin.L", (1, 0, 0), kL)
        P.turn(rig, "shin.R", (1, 0, 0), kR)
        P.turn(rig, "foot.L", (1, 0, 0), -0.55 * kL + 0.18 * A * sn)
        P.turn(rig, "foot.R", (1, 0, 0), -0.55 * kR - 0.18 * A * sn)
        if amp > 0.01:
            P.turn(rig, "upperarm.L", (1, 0, 0), 0.75 * A * sn * (1 - w))
            P.turn(rig, "upperarm.R", (1, 0, 0), -0.75 * A * sn * (1 - w))
        breath = math.sin(2 * math.pi * t / 3.2)
        P.turn(rig, "chest", (1, 0, 0), -0.018 * breath)
        e = keyed_expr(expr_keys, t)
        # head: looks down at Benny (he is small), nods while listening, laughs
        facing_benny = ss(T_IN1 - 1.2, T_IN1, t) * (1 - ss(walk_out - 0.2, walk_out + 0.2, t))
        listen = 1.0 if (st["b1"] < t < st["b1"] + 2.2 or st["b2"] < t < st["b2"] + 2.0) else 0.0
        nod = 0.05 * math.sin(2 * math.pi * 1.6 * t) * listen
        pitch = -0.22 * facing_benny + nod
        laugh = max(0.0, e["jaw_open"] - 0.3) * (1.0 if e["smile"] > 0.6 else 0.0)
        P.turn(rig, "head", (1, 0, 0), -pitch - 0.08 * laugh)
        P.turn(rig, "head", (0, 1, 0), 0.10 * e["brow_asym"] - 0.08 * facing_benny + 0.03 * math.sin(2 * math.pi * t / 5.0))
        if laugh > 0:
            P.turn(rig, "chest", (1, 0, 0), 0.03 * laugh * math.sin(2 * math.pi * 4.5 * t))
        P.key_all(rig, f)
        rig.location = (x, y, -0.014 * amp * abs(sn) + 0.004 * amp)
        rig.rotation_euler = (0, 0, heading)
        rig.keyframe_insert("location", frame=f)
        rig.keyframe_insert("rotation_euler", frame=f)
        k = max(j for j, s0 in enumerate(sacc_t) if s0 <= t)
        e["look_x"] += sacc[k][0]
        e["look_z"] += sacc[k][1] - 0.25 * facing_benny
        X.apply(lily, e, frame=f, blink=A1_blink(blinks, t), mouth=tl.mouth("lily", t))
        bpy.context.view_layer.update()
        for j, pg in enumerate(pig):
            pos = pg.matrix_world.translation.copy()
            if prev_pos[j] is None:
                prev_pos[j] = pos
            vel = (pos - prev_pos[j]) / dt
            acc = (vel - prev_vel[j]) / dt
            prev_pos[j], prev_vel[j] = pos, vel
            la = pg.matrix_world.to_3x3().inverted() @ acc
            sp = springs[j]
            for (ia, iv, tgt) in ((0, 1, max(-0.5, min(0.5, -0.035 * la.y))), (2, 3, max(-0.5, min(0.5, 0.035 * la.x)))):
                sp[iv] += (-55.0 * (sp[ia] - tgt) - 5.5 * sp[iv]) * dt
                sp[ia] += sp[iv] * dt
            pg.rotation_euler = (sp[0] + 0.03 * math.sin(2 * math.pi * t / 2.3 + j), sp[2], 0)
            pg.keyframe_insert("rotation_euler", frame=f)
    return lily


# ----------------------------------------------------------------------------- cameras
def cameras(S, tl, benny, lily):
    sc = bpy.context.scene
    st = tl.st
    fps = tl.fps
    shots = []

    def world_head(rig, f, z):
        sc.frame_set(f)
        return rig.matrix_world @ Vector((0, 0, z))

    def track(cam, f0, f1, pos_fn, tgt_fn, step=2):
        for f in list(range(f0, f1 + 1, step)) + [f1]:
            p, tg = pos_fn(f), tgt_fn(f)
            cam.location = p
            S.look_at(cam, tg)
            cam.data.dof.focus_distance = (tg - p).length
            cam.keyframe_insert("location", frame=f)
            cam.keyframe_insert("rotation_euler", frame=f)
            cam.data.dof.keyframe_insert("focus_distance", frame=f)

    F = lambda t: max(1, int(round(t * fps)) + 1)
    bx = lambda f: benny_x(tl, (f - 1) / fps)
    # 1 establishing crane: high and wide, descending as Benny hops in
    c1 = S.camera("S1_establish", (0, -6, 2.6), (0, 1, 0.4), lens=28, dof=6, fstop=8)
    f0, f1 = 1, F(3.9)
    track(c1, f0, f1, lambda f: Vector((-2.0 + 0.5 * f / f1, -3.9 + 0.7 * f / f1, 1.6 - 0.75 * f / f1)),
          lambda f: Vector((bx(f) + 1.2, 0.6, 0.35)), step=4)
    shots.append((f0, c1))
    # 2 low tracking shot alongside the hops
    c2 = S.camera("S2_hop_track", (0, -1.9, 0.38), (0, 0, 0.3), lens=35, dof=1.9, fstop=3.2)
    f0, f1 = F(3.9), F(7.3)
    track(c2, f0, f1, lambda f: Vector((bx(f) + 0.35, -1.75, 0.36)), lambda f: Vector((bx(f) + 0.15, 0.18, 0.33)))
    shots.append((f0, c2))
    # 3 Lily walks in: tracking from in front of her (3/4 front) so her face reads when she calls;
    #   framed right of centre with looking room towards Benny (frame left)
    c3 = S.camera("S3_lily_in", (0.0, -1.6, 0.92), (0.5, 0, 0.8), lens=45, dof=2.0, fstop=2.8)
    f0, f1 = F(7.3), F(st["l1"] + 2.1)
    lx = lambda f: lily["rig"].matrix_world.translation.x
    def p3(f):
        sc.frame_set(f)
        return Vector((lx(f) - 1.3, -1.55, 0.9))
    def t3(f):
        sc.frame_set(f)
        return Vector((lx(f) - 0.3, 0.05, 0.82))
    track(c3, f0, f1, p3, t3)
    shots.append((f0, c3))
    # 4 reaction close-up on Benny (ears perk, turns to Lily)
    #   camera in front of his (cheated) facing, slow push-in; he sits left of centre, looking frame-right
    c4 = S.camera("S4_benny_react", (0, -1.0, 0.55), (0, 0, 0.5), lens=45, dof=1.0, fstop=2.2)
    f0, f1 = F(st["l1"] + 2.1), F(st["b1"] - 0.15)
    bxe = benny_x(tl, st["b1"])
    def p4(f):
        u = (f - f0) / max(1, f1 - f0)
        d = 1.08 - 0.12 * u
        return Vector((bxe + 0.446 * d, 0.18 - 0.895 * d, 0.58))
    track(c4, f0, f1, p4, lambda f: Vector((bxe + 0.09, 0.18, 0.56)))
    shots.append((f0, c4))
    # 5 over Lily's shoulder onto Benny (he talks and points)
    c5 = S.camera("S5_ots_lily", (1.45, -0.32, 1.02), (bxe, 0.18, 0.5), lens=45, dof=1.9, fstop=2.4)
    f0, f1 = F(st["b1"] - 0.15), F(st["l2"] - 0.25)
    track(c5, f0, f1, lambda f: Vector((1.5, -0.62 + 0.04 * (f - f0) / max(1, f1 - f0), 1.0)),
          lambda f: Vector((bxe, 0.18, 0.5)), step=6)
    shots.append((f0, c5))
    # 6 reverse: low over Benny's shoulder looking up at Lily
    #   from behind Benny's right shoulder on the camera side of the line (no axis jump), looking along +X
    #   into the garden backdrop; Benny soft in the left foreground
    c6 = S.camera("S6_ots_benny", (bxe - 0.6, 0.12, 0.72), (0.85, 0.0, 0.86), lens=40, dof=1.7, fstop=2.4)
    f0, f1 = F(st["l2"] - 0.25), F(st["b2"] - 0.2)
    track(c6, f0, f1, lambda f: Vector((bxe - 0.62 + 0.04 * (f - f0) / max(1, f1 - f0), 0.12, 0.72)),
          lambda f: Vector((0.85, 0.0, 0.86)), step=6)
    shots.append((f0, c6))
    # 7 laugh close-up on Benny (hops for joy), Lily laughing at frame edge
    c7 = S.camera("S7_benny_laugh", (bxe + 0.2, -1.05, 0.6), (bxe + 0.1, 0.18, 0.55), lens=42, dof=1.15, fstop=2.4)
    f0, f1 = F(st["b2"] - 0.2), F(tl.leave + 0.6)
    track(c7, f0, f1, lambda f: Vector((bxe + 0.85, -0.75, 0.6)), lambda f: Vector((bxe + 0.05, 0.18, 0.55)), step=6)
    shots.append((f0, c7))
    # 8 wide tracking exit with the narration, gentle crane up
    c8 = S.camera("S8_exit", (0, -3.6, 1.2), (1, 0.5, 0.5), lens=30, dof=3.6, fstop=5.6)
    f0, f1 = F(tl.leave + 0.6), tl.frames
    def p8(f):
        sc.frame_set(f)
        mx = (benny["rig"].matrix_world.translation.x + lily["rig"].matrix_world.translation.x) / 2
        u = (f - f0) / max(1, f1 - f0)
        return Vector((mx - 0.6, -3.4 + 0.3 * u, 1.0 + 0.9 * u))
    def t8(f):
        sc.frame_set(f)
        mx = (benny["rig"].matrix_world.translation.x + lily["rig"].matrix_world.translation.x) / 2
        return Vector((mx + 0.4, 0.4, 0.5))
    track(c8, f0, f1, p8, t8, step=3)
    shots.append((f0, c8))
    for k, (f, c) in enumerate(shots):
        m = sc.timeline_markers.new(f"shot{k + 1}", frame=f)
        m.camera = c
    sc.camera = c1
    return shots
