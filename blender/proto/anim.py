"""Choreography for the 20-second Lily demonstration.

0.0-5.2  wide tracking shot: Lily walks along the stepping stones (real walk cycle: legs, knees,
         feet, arm swing, hip bob and twist), pigtails swing with spring physics
5.2-10.4 medium shot: she stops, turns towards us (head leads the body), notices, smiles, waves
10.4-14.2 three-quarter shot: a butterfly flutters past, she follows it with head and eyes (curious,
         surprised), then laughs
14.2-20  close-up: big smile, blinks, waves goodbye
"""
from __future__ import annotations

import math
import random

import bpy
from mathutils import Vector

from . import expressions as X, poses as P

FPS = 24
DUR = 20.0
FRAMES = int(DUR * FPS)
PATH_Y0, PATH_SLOPE = -0.3, 0.05
X0, X1 = -3.2, 0.0
T_STRIDE = 1.0


def ss(a, b, t):
    if b == a:
        return 1.0 if t >= b else 0.0
    u = min(1.0, max(0.0, (t - a) / (b - a)))
    return u * u * (3 - 2 * u)


def path_y(x):
    return PATH_Y0 + PATH_SLOPE * x


# ----------------------------------------------------------------------------- locomotion schedule
def walk_amp(t):
    return ss(0.6, 1.1, t) * (1 - ss(4.6, 5.25, t))


def integrate():
    """Per frame: x, phase, amp (speed and leg phase both scale with amp, so feet don't slide)."""
    dt = 1.0 / FPS
    amps = [walk_amp(f / FPS) for f in range(FRAMES + 1)]
    raw = [0.0]
    for a in amps[:-1]:
        raw.append(raw[-1] + a * a * dt)
    k = (X1 - X0) / raw[-1]
    xs = [X0 + r * k for r in raw]
    ph = [0.0]
    for a in amps[:-1]:
        ph.append(ph[-1] + 2 * math.pi / T_STRIDE * a * dt)
    return xs, ph, amps


def heading(t):
    return math.pi / 2 * (1 - ss(5.25, 6.25, t))       # +90 deg = facing +X, 0 = facing the camera


# ----------------------------------------------------------------------------- expressions schedule
EXPR_KEYS = [(0.0, "neutral"), (5.0, "neutral"), (5.6, "curious"), (6.6, "smile"), (8.0, "smile"), (8.4, "laugh"),
             (9.3, "laugh"), (9.8, "smile"), (10.5, "smile"), (10.9, "curious"), (12.4, "curious"),
             (12.75, "surprised"), (13.3, "surprised"), (13.7, "laugh"), (14.6, "laugh"), (15.3, "smile"),
             (DUR, "smile")]
BLINKS = [1.8, 4.1, 6.35, 10.1, 14.9, 16.9, 18.8]
WAVES = [(7.3, 10.2), (17.0, 19.7)]


def expr_at(t):
    for (t0, e0), (t1, e1) in zip(EXPR_KEYS, EXPR_KEYS[1:]):
        if t0 <= t <= t1:
            return X.blend(e0, e1, ss(t0, t1, t))
    return X.resolve(EXPR_KEYS[-1][1])


def blink_at(t):
    v = 0.0
    for b in BLINKS:
        d = abs(t - b)
        if d < 0.09:
            v = max(v, 1 - d / 0.09)
    return v


# ----------------------------------------------------------------------------- butterfly
BF_PTS = [(2.6, -1.4, 1.5), (1.4, -1.0, 1.15), (0.55, -0.85, 1.0), (0.2, -0.7, 0.98), (-0.25, -0.75, 1.05),
          (-0.5, -0.55, 1.2), (-0.2, -0.95, 1.25), (-1.6, -0.2, 1.7), (-3.5, 0.8, 2.4)]
BF_T0, BF_T1 = 10.2, 14.6


def catmull(pts, u):
    n = len(pts) - 1
    s = min(n - 1e-6, max(0.0, u * n))
    i = int(s)
    t = s - i
    p0 = Vector(pts[max(0, i - 1)])
    p1, p2 = Vector(pts[i]), Vector(pts[i + 1])
    p3 = Vector(pts[min(n, i + 2)])
    return 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3)


def butterfly_pos(t):
    u = (t - BF_T0) / (BF_T1 - BF_T0)
    if u < 0 or u > 1:
        return None
    p = catmull(BF_PTS, u)
    p.z += 0.05 * math.sin(t * 9.0) + 0.03 * math.sin(t * 4.3)
    return p


def animate_butterfly(bf, wings, fps=FPS):
    body = bf
    for f in range(1, FRAMES + 1):
        t = (f - 1) / fps
        p = butterfly_pos(t)
        if p is None:
            p = Vector(BF_PTS[0]) if t < BF_T0 else Vector(BF_PTS[-1])
        q = butterfly_pos(t + 0.05)
        body.location = p
        if q is not None:
            d = q - p
            body.rotation_euler = (0, 0, math.atan2(d.x, -d.y) + math.pi)
        body.keyframe_insert("location", frame=f)
        body.keyframe_insert("rotation_euler", frame=f)
        flap = 0.15 + 1.05 * abs(math.sin(2 * math.pi * 7.5 * t))
        for s, w in zip((1, -1), wings):
            w.rotation_euler = (0, -s * flap, 0)
            w.keyframe_insert("rotation_euler", frame=f)


# ----------------------------------------------------------------------------- main bake
def bake(lily, rng=None):
    rng = rng or random.Random(5)
    rig = lily["rig"]
    X.init(lily)
    xs, phs, amps = integrate()
    pig = lily["hair"]["pigtails"]
    spring = [[0.0, 0.0, 0.0, 0.0] for _ in pig]          # angle x, vel x, angle y, vel y
    prev_pos = [None for _ in pig]
    prev_vel = [Vector() for _ in pig]
    sacc = [(0.0, 0.0)]
    sacc_t = [0.0]
    while sacc_t[-1] < DUR:
        sacc_t.append(sacc_t[-1] + rng.uniform(0.7, 1.4))
        sacc.append((rng.uniform(-0.07, 0.07), rng.uniform(-0.05, 0.04)))
    dt = 1.0 / FPS
    for f in range(1, FRAMES + 1):
        t = (f - 1) / FPS
        i = f - 1
        x, ph, amp = xs[i], phs[i], amps[i]
        # --- body placement + facing
        rig.location = (x, path_y(x), -0.014 * amp * abs(math.sin(ph)) + 0.004 * amp)
        rig.rotation_euler = (0, 0, heading(t))
        rig.keyframe_insert("location", frame=f)
        rig.keyframe_insert("rotation_euler", frame=f)
        # --- arms: rest or waving
        P.clear(rig)
        w_wave = 0.0
        wave_t = 0.0
        for (a, b) in WAVES:
            w_wave = max(w_wave, ss(a, a + 0.4, t) * (1 - ss(b - 0.4, b, t)))
            if a <= t <= b:
                wave_t = t - a
        osc = math.sin(2 * math.pi * 2.1 * wave_t)
        P.arms(rig, {"upperarm.R": (-0.62, -0.28, 0.52), "forearm.R": (-0.12 + 0.30 * osc, -0.22, 1.0),
                     "hand.R": (-0.12 + 0.48 * osc, -0.25, 1.0), "fingers.R": (-0.12 + 0.55 * osc, -0.25, 1.0)},
               w_wave)
        # --- walk cycle (character frame: lateral axis X, forward -Y)
        A = 0.43 * amp
        sn, cs = math.sin(ph), math.cos(ph)
        kneeL = 0.62 * max(0.0, cs) ** 1.4 * amp + 0.04 * amp
        kneeR = 0.62 * max(0.0, -cs) ** 1.4 * amp + 0.04 * amp
        P.turn(rig, "pelvis", (0, 0, 1), 0.07 * amp * sn)
        P.turn(rig, "pelvis", (0, 1, 0), 0.035 * amp * cs)
        P.turn(rig, "chest", (0, 0, 1), -0.10 * amp * sn)
        P.turn(rig, "thigh.L", (1, 0, 0), -A * sn)
        P.turn(rig, "thigh.R", (1, 0, 0), A * sn)
        P.turn(rig, "shin.L", (1, 0, 0), kneeL)
        P.turn(rig, "shin.R", (1, 0, 0), kneeR)
        P.turn(rig, "foot.L", (1, 0, 0), -0.55 * kneeL + 0.18 * A * sn)
        P.turn(rig, "foot.R", (1, 0, 0), -0.55 * kneeR - 0.18 * A * sn)
        if amp > 0.01:
            P.turn(rig, "upperarm.L", (1, 0, 0), 0.75 * A * sn)
            P.turn(rig, "upperarm.R", (1, 0, 0), -0.75 * A * sn)
            P.turn(rig, "forearm.L", (1, 0, 0), -0.25 * amp)
            P.turn(rig, "forearm.R", (1, 0, 0), -0.25 * amp)
        # --- idle life: breathing, weight shift
        breath = math.sin(2 * math.pi * t / 3.2)
        P.turn(rig, "chest", (1, 0, 0), -0.018 * breath)
        P.turn(rig, "pelvis", (0, 1, 0), 0.02 * math.sin(2 * math.pi * t / 4.7) * (1 - amp))
        # --- head: lead the turn, follow the butterfly, laugh, tilt when curious
        e = expr_at(t)
        yaw = pitch = roll = 0.0
        lead = heading(t + 0.35) - heading(t)
        yaw += -lead * 0.9
        bp = butterfly_pos(t)
        look_w = ss(BF_T0 + 0.5, BF_T0 + 1.1, t) * (1 - ss(13.4, 13.9, t))
        if bp is not None and look_w > 0:
            hp = rig.matrix_world @ Vector((0, 0, 0.87))
            d = bp - hp
            yaw += look_w * math.atan2(d.x, -d.y) * 0.75
            pitch += look_w * math.atan2(d.z, math.hypot(d.x, d.y)) * 0.6
            e["look_x"] = e["look_x"] * (1 - look_w) + look_w * max(-0.6, min(0.6, math.atan2(d.x, -d.y) * 0.5))
            e["look_z"] = look_w * max(-0.3, min(0.4, math.atan2(d.z, math.hypot(d.x, d.y)) * 0.6))
        laugh = max(0.0, e["jaw_open"] - 0.3) * (1.0 if e["smile"] > 0.6 else 0.0)
        pitch += 0.10 * laugh + 0.015 * math.sin(2 * math.pi * t / 2.9) * (1 - amp)
        roll += 0.10 * e["brow_asym"] + 0.03 * math.sin(2 * math.pi * t / 5.3)
        P.turn(rig, "neck", (0, 0, 1), yaw * 0.4)
        P.turn(rig, "head", (0, 0, 1), yaw * 0.6)
        P.turn(rig, "head", (1, 0, 0), -pitch)
        P.turn(rig, "head", (0, 1, 0), roll)
        if laugh > 0:
            P.turn(rig, "chest", (1, 0, 0), 0.03 * laugh * math.sin(2 * math.pi * 4.5 * t))
        P.key_all(rig, f)
        # --- eyes: small saccades on top of the expression's gaze
        k = max(j for j, st in enumerate(sacc_t) if st <= t)
        sx, sz = sacc[k]
        idle_eyes = (1 - look_w)
        e["look_x"] += sx * idle_eyes
        e["look_z"] += sz * idle_eyes
        X.apply(lily, e, frame=f, blink=blink_at(t))
        # --- pigtails: damped springs driven by the root's acceleration (secondary motion)
        bpy.context.view_layer.update()
        for j, pg in enumerate(pig):
            pos = pg.matrix_world.translation.copy()
            if prev_pos[j] is None:
                prev_pos[j] = pos
            vel = (pos - prev_pos[j]) / dt
            acc = (vel - prev_vel[j]) / dt
            prev_pos[j], prev_vel[j] = pos, vel
            loc_acc = pg.matrix_world.to_3x3().inverted() @ acc
            st = spring[j]
            tx = max(-0.5, min(0.5, -0.035 * loc_acc.y))
            ty = max(-0.5, min(0.5, 0.035 * loc_acc.x))
            for (ia, iv, tgt) in ((0, 1, tx), (2, 3, ty)):
                st[iv] += (-55.0 * (st[ia] - tgt) - 5.5 * st[iv]) * dt
                st[ia] += st[iv] * dt
            pg.rotation_euler = (st[0] + 0.03 * math.sin(2 * math.pi * t / 2.3 + j), st[2], 0)
            pg.keyframe_insert("rotation_euler", frame=f)
    return xs


# ----------------------------------------------------------------------------- cameras
def cameras(stage, lily_xs):
    import bpy as _b
    sc = _b.context.scene
    shots = []
    # 1: wide tracking
    c1 = stage.camera("Shot1_wide_track", (X0 + 0.8, -2.85, 0.92), (X0, path_y(X0), 0.56), lens=32, dof=3.0, fstop=4.0)
    for f in range(1, int(5.4 * FPS) + 1, 2):
        x = lily_xs[f - 1]
        c1.location = (x * 0.9 + 0.85, -2.85 + 0.2 * f / (5.4 * FPS), 0.92)
        stage.look_at(c1, (x + 0.22, path_y(x), 0.56))
        c1.data.dof.focus_distance = (Vector((x, path_y(x), 0.6)) - c1.location).length
        c1.keyframe_insert("location", frame=f)
        c1.keyframe_insert("rotation_euler", frame=f)
        c1.data.dof.keyframe_insert("focus_distance", frame=f)
    shots.append((1, c1))
    # 2: medium frontal, slow push in
    c2 = stage.camera("Shot2_medium", (0.35, -2.6, 0.86), (0, -0.3, 0.68), lens=40, dof=2.3, fstop=2.8)
    f0, f1 = int(5.2 * FPS) + 1, int(10.4 * FPS)
    for f, y in ((f0, -2.6), (f1, -2.25)):
        c2.location.y = y
        stage.look_at(c2, (0, -0.3, 0.68))
        c2.data.dof.focus_distance = (Vector((0, -0.3, 0.7)) - c2.location).length
        c2.keyframe_insert("location", frame=f)
        c2.keyframe_insert("rotation_euler", frame=f)
        c2.data.dof.keyframe_insert("focus_distance", frame=f)
    shots.append((f0, c2))
    # 3: three-quarter, gentle orbit while the butterfly passes
    c3 = stage.camera("Shot3_threequarter", (-1.05, -1.75, 1.0), (0, -0.3, 0.8), lens=50, dof=2.0, fstop=2.4)
    f0, f1 = int(10.4 * FPS) + 1, int(14.2 * FPS)
    for f, (x, y) in ((f0, (-1.1, -1.75)), (f1, (-0.8, -1.95))):
        c3.location.x, c3.location.y = x, y
        stage.look_at(c3, (0, -0.3, 0.82))
        c3.data.dof.focus_distance = (Vector((0, -0.3, 0.84)) - c3.location).length
        c3.keyframe_insert("location", frame=f)
        c3.keyframe_insert("rotation_euler", frame=f)
        c3.data.dof.keyframe_insert("focus_distance", frame=f)
    shots.append((f0, c3))
    # 4: close-up, slow push in
    c4 = stage.camera("Shot4_closeup", (0.2, -1.4, 0.92), (0, -0.3, 0.83), lens=60, dof=1.1, fstop=2.0)
    f0, f1 = int(14.2 * FPS) + 1, FRAMES
    for f, y in ((f0, -1.42), (f1, -1.25)):
        c4.location.y = y
        stage.look_at(c4, (0.0, -0.3, 0.80))
        c4.data.dof.focus_distance = (Vector((0, -0.38, 0.86)) - c4.location).length
        c4.keyframe_insert("location", frame=f)
        c4.keyframe_insert("rotation_euler", frame=f)
        c4.data.dof.keyframe_insert("focus_distance", frame=f)
    shots.append((f0, c4))
    for k, (f, c) in enumerate(shots):
        m = sc.timeline_markers.new(f"shot{k + 1}", frame=f)
        m.camera = c
    sc.camera = c1
    return shots
