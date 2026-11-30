"""Procedural character animation baked to keyframes.

Every action is a function of time that returns a pose. Rhythmic actions (dance,
jump, clap, turn) are locked to the song's beat using the scene's global start
time, so characters move in time with the music. Blinks, lip-sync (mouth opens per
syllable while the narration speaks) and expressions are layered on top.
"""
from __future__ import annotations

import math
import random

from .characters import HIP_Z
from .util import smoothstep

TAU = 2 * math.pi


def _blinks(rng: random.Random, dur: float) -> list[float]:
    out, t = [], rng.uniform(0.5, 1.8)
    while t < dur:
        out.append(t)
        t += rng.uniform(2.0, 4.2)
    return out


class Pose:
    __slots__ = ("root_loc", "root_rz", "hips_z", "hips_rot", "hips_scale", "head_rot", "arm_rot",
                 "leg_rot", "leg_z", "eye_scale", "mouth", "ear_rot", "tail_rot", "brow")

    def __init__(self, x, y):
        self.root_loc = [x, y, 0.0]
        self.root_rz = 0.0
        self.hips_z = HIP_Z
        self.hips_rot = [0.0, 0.0, 0.0]
        self.hips_scale = [1.0, 1.0, 1.0]
        self.head_rot = [0.0, 0.0, 0.0]
        self.arm_rot = [[0.0, -0.25, 0.0], [0.0, 0.25, 0.0]]   # left (+x), right (-x)
        self.leg_rot = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
        self.leg_z = HIP_Z
        self.eye_scale = 1.0
        self.mouth = 0.15
        self.ear_rot = 0.0
        self.tail_rot = 0.0
        self.brow = 0.0


def _arm_out(pose: Pose, side: int, angle: float, fwd: float = 0.0, inward_z: float = 0.0):
    """side 0=left(+x), 1=right(-x). angle: raise sideways (0=down, pi/2=horizontal)."""
    s = 1 if side == 0 else -1
    pose.arm_rot[side] = [fwd, -s * angle, -s * inward_z]


def _idle(p: Pose, t: float, b: float, ctx):
    p.hips_z += 0.012 * math.sin(TAU * t / 2.4)
    p.hips_scale = [1.0, 1.0, 1.0 + 0.018 * math.sin(TAU * t / 2.4)]
    p.head_rot = [0.04 * math.sin(TAU * t / 3.3), 0.07 * math.sin(TAU * t / 4.1), 0.1 * math.sin(TAU * t / 5.3)]
    a = 0.25 + 0.04 * math.sin(TAU * t / 2.4)
    _arm_out(p, 0, a)
    _arm_out(p, 1, a)


def _locomotion(p: Pose, t: float, b: float, ctx, run=False):
    dur = ctx["dur"]
    T = dur * 0.8
    (x0, y0), (x1, y1) = ctx["path"]
    u = smoothstep(t / T) if T > 0 else 1.0
    p.root_loc[0] = x0 + (x1 - x0) * u
    p.root_loc[1] = y0 + (y1 - y0) * u
    heading = math.atan2(x1 - x0, -(y1 - y0))
    moving = 1.0 - smoothstep((t - T + 0.25) / 0.5)
    p.root_rz = heading * moving
    phase = (TAU if run else math.pi) * b
    amp = (0.95 if run else 0.55) * moving
    sn = math.sin(phase)
    p.leg_rot[0][0] = amp * sn
    p.leg_rot[1][0] = -amp * sn
    _arm_out(p, 0, 0.2, fwd=-amp * 0.8 * sn)
    _arm_out(p, 1, 0.2, fwd=amp * 0.8 * sn)
    p.hips_z += (0.07 if run else 0.045) * abs(sn) * moving
    p.hips_rot = [(0.22 if run else 0.07) * moving, 0.0, 0.08 * sn * moving]
    p.head_rot = [-0.05 * moving, 0.05 * math.sin(phase * 0.5), 0.0]
    if moving < 1.0:
        idle = Pose(0, 0)
        _idle(idle, t, b, ctx)
        p.head_rot = [h * moving + i * (1 - moving) for h, i in zip(p.head_rot, idle.head_rot)]


def _dance(p: Pose, t: float, b: float, ctx):
    sb = math.sin(math.pi * b)
    p.hips_z += 0.07 * abs(sb)
    p.hips_rot = [0.0, 0.15 * sb, 0.3 * math.sin(math.pi * b / 2)]
    m8 = b % 8
    if m8 >= 6:
        p.root_rz += TAU * smoothstep((m8 - 6) / 2)
    _arm_out(p, 0, 1.3 + 1.0 * sb, fwd=-0.2)
    _arm_out(p, 1, 1.3 - 1.0 * sb, fwd=-0.2)
    p.leg_rot[0][0] = -0.35 * max(0.0, sb)
    p.leg_rot[1][0] = -0.35 * max(0.0, -sb)
    p.head_rot = [0.12 * math.sin(TAU * b), 0.15 * sb, 0.0]
    p.hips_scale = [1.0, 1.0, 1.0 + 0.04 * abs(sb)]


def _jump(p: Pose, t: float, b: float, ctx):
    c = (b % 2) / 2
    h, k = 0.0, 0.0
    sx = sz = 1.0
    if 0.15 <= c <= 0.75:
        k = (c - 0.15) / 0.6
        h = 0.75 * math.sin(math.pi * k)
        sz = 1.0 + 0.1 * math.sin(math.pi * k)
        sx = 1.0 - 0.04 * math.sin(math.pi * k)
    elif c < 0.15:
        sq = math.sin(math.pi * c / 0.15) * 0.16
        sz, sx = 1 - sq, 1 + sq * 0.5
    else:
        sq = math.sin(math.pi * min(1.0, (c - 0.75) / 0.15)) * 0.13 if c < 0.9 else 0.0
        sz, sx = 1 - sq, 1 + sq * 0.5
    p.root_loc[2] = h
    p.hips_scale = [sx, sx, sz]
    air = math.sin(math.pi * k) if k else 0.0
    _arm_out(p, 0, 0.3 + 2.1 * air)
    _arm_out(p, 1, 0.3 + 2.1 * air)
    p.leg_rot[0][0] = -0.35 * air
    p.leg_rot[1][0] = -0.35 * air
    p.head_rot = [-0.15 * air, 0.0, 0.0]
    p.ear_rot = 0.35 * air


def _wave(p: Pose, t: float, b: float, ctx):
    _idle(p, t, b, ctx)
    ramp = smoothstep(t / 0.45)
    side = 1 if p.root_loc[0] <= 0 else 0   # wave with the outer arm
    ang = 0.25 + ramp * (2.25 + 0.38 * math.sin(TAU * 2.2 * t))
    _arm_out(p, side, ang, fwd=-0.25 * ramp)
    p.hips_rot[1] = (0.06 if side == 1 else -0.06) * ramp
    p.head_rot[1] += (0.12 if side == 1 else -0.12) * ramp
    p.hips_z += 0.03 * abs(math.sin(math.pi * b))


def _clap(p: Pose, t: float, b: float, ctx):
    close = abs(math.cos(math.pi * b)) ** 6
    for side in (0, 1):
        _arm_out(p, side, 0.0, fwd=-1.25, inward_z=0.35 + 0.65 * close)
    p.hips_z += 0.04 * abs(math.sin(math.pi * b))
    p.head_rot = [0.1 * math.sin(TAU * b), 0.0, 0.0]


def _turn(p: Pose, t: float, b: float, ctx):
    _idle(p, t, b, ctx)
    m4 = b % 4
    spin = smoothstep((m4 - 2.5) / 1.5) if m4 >= 2.5 else 0.0
    p.root_rz += TAU * spin
    arms = 0.35 + 1.0 * math.sin(math.pi * spin)
    _arm_out(p, 0, arms + 0.1 * math.sin(math.pi * b))
    _arm_out(p, 1, arms - 0.1 * math.sin(math.pi * b))
    p.hips_z += 0.03 * abs(math.sin(math.pi * b))


def _sit(p: Pose, t: float, b: float, ctx):
    _idle(p, t, b, ctx)
    drop = -0.27
    p.hips_z = HIP_Z + drop + 0.01 * math.sin(TAU * t / 2.8)
    p.leg_z = HIP_Z + drop
    p.leg_rot[0][0] = p.leg_rot[1][0] = -1.35
    _arm_out(p, 0, 0.35, fwd=-0.35)
    _arm_out(p, 1, 0.35, fwd=-0.35)
    p.head_rot[2] = 0.3 * math.sin(TAU * t / 6.0)


def _look(p: Pose, t: float, b: float, ctx):
    _idle(p, t, b, ctx)
    sweep = math.sin(TAU * t / 3.6)
    sweep = math.copysign(abs(sweep) ** 0.6, sweep)
    p.head_rot = [-0.08, 0.05 * sweep, 0.55 * sweep]
    p.hips_rot[2] = 0.2 * sweep
    ramp = smoothstep(t / 0.5)
    side = 1 if p.root_loc[0] <= 0 else 0
    _arm_out(p, side, 0.35 * ramp + 0.25, fwd=-2.3 * ramp, inward_z=0.5 * ramp)


def _sleep(p: Pose, t: float, b: float, ctx):
    _sit(p, t, b, ctx)
    breath = math.sin(TAU * t / 3.2)
    p.hips_scale = [1.0 + 0.015 * breath, 1.0, 1.0 + 0.03 * breath]
    p.head_rot = [0.18, 0.32, 0.0]
    p.eye_scale = 0.08


ACTIONS = {"idle": _idle, "walk": _locomotion, "run": lambda p, t, b, c: _locomotion(p, t, b, c, run=True),
           "dance": _dance, "jump": _jump, "wave": _wave, "clap": _clap, "turn": _turn, "sit": _sit,
           "look_around": _look, "sleep": _sleep}


def path_for(action: str, x: float, y: float, side_hint: float) -> tuple:
    if action == "run":
        d = 1.8
    elif action == "walk":
        d = 1.2
    else:
        return ((x, y), (x, y))
    direction = 1 if side_hint <= 0 else -1
    return ((x - direction * d, y + 0.9), (x + direction * d * 0.35, y - 0.2))


def animate_character(rig, spec: dict, scene: dict, seed: int = 0) -> None:
    """Bake keyframes for one character for the whole scene.

    spec: {'action','expression','position':[x,y],'sings':bool}
    scene: {'fps','frames','bpm','global_start','speech':[{'start','end','syllables'}]}
    """
    fps = scene["fps"]
    n = scene["frames"]
    bpm = scene.get("bpm", 110)
    g0 = scene.get("global_start", 0.0)
    action = spec.get("action", "idle")
    expr = spec.get("expression", "happy")
    x, y = spec.get("position", [0.0, 0.0])
    rng = random.Random(seed)
    dur = n / fps
    ctx = {"dur": dur, "path": path_for(action, x, y, x)}
    fn = ACTIONS.get(action, _idle)
    blinks = _blinks(rng, dur)
    speech = scene.get("speech", []) if spec.get("sings") else []
    phase_off = rng.uniform(0, 0.15)  # tiny offset so a group doesn't look robotic
    facing = -0.28 * (1 if x > 0.3 else (-1 if x < -0.3 else 0))
    base_eye = {"sleepy": 0.45, "excited": 1.06, "love": 1.12, "surprised": 1.1}.get(expr, 1.0)
    base_mouth = {"excited": 0.45, "surprised": 0.6, "love": 0.3}.get(expr, 0.15)
    brow_off = {"surprised": 0.045, "excited": 0.025, "sleepy": -0.02}.get(expr, 0.0)
    brow_base = [tuple(br.location) for br in rig.get("brows", [])]
    ears = rig.get("ears", [])
    ear_base = [tuple(e.rotation_euler) for e in ears]
    tail = rig.get("tail")
    tail_base = tuple(tail.rotation_euler) if tail else None
    wag_speed = 3.0 if rig.species == "dog" else 0.8

    for f in range(1, n + 1):
        t = (f - 1) / fps
        b = (g0 + t) * bpm / 60.0 + phase_off
        p = Pose(x, y)
        fn(p, t, b, ctx)
        p.root_rz += facing
        # eyes: blink overlay
        eye = p.eye_scale if action == "sleep" else base_eye
        if action != "sleep":
            for bt in blinks:
                if bt <= t <= bt + 0.16:
                    eye = min(eye, 0.1)
        # mouth: lip-sync while the narration sings this line
        mouth = base_mouth if action != "sleep" else 0.1
        for seg in speech:
            if seg["start"] <= t <= seg["end"]:
                rate = max(1.5, seg["syllables"] / max(0.3, seg["end"] - seg["start"]))
                mouth = 0.25 + 0.85 * abs(math.sin(math.pi * rate * (t - seg["start"])))
                break
        ear_w = 0.1 * math.sin(TAU * t * 1.2 + x) + p.ear_rot

        r = rig.root
        r.location = p.root_loc
        r.keyframe_insert("location", frame=f)
        r.rotation_euler = (0, 0, p.root_rz)
        r.keyframe_insert("rotation_euler", frame=f)
        h = rig.hips
        h.location = (0, 0, p.hips_z)
        h.keyframe_insert("location", frame=f)
        h.rotation_euler = p.hips_rot
        h.keyframe_insert("rotation_euler", frame=f)
        h.scale = p.hips_scale
        h.keyframe_insert("scale", frame=f)
        rig.head.rotation_euler = p.head_rot
        rig.head.keyframe_insert("rotation_euler", frame=f)
        for i, arm in enumerate(rig.arms):
            arm.rotation_euler = p.arm_rot[i]
            arm.keyframe_insert("rotation_euler", frame=f)
        for i, leg in enumerate(rig.legs):
            leg.rotation_euler = p.leg_rot[i]
            leg.keyframe_insert("rotation_euler", frame=f)
            if action in ("sit", "sleep"):
                leg.location = (leg.location[0], leg.location[1], p.leg_z)
                leg.keyframe_insert("location", frame=f)
        for e in rig.eyes:
            e.scale = (1.0 if eye > 0.5 else 1.08, 1.0, eye)
            e.keyframe_insert("scale", frame=f)
        m = rig.get("mouth")
        if m is not None:
            m.scale = (1.0, 1.0, mouth)
            m.keyframe_insert("scale", frame=f)
        for br, base in zip(rig.get("brows", []), brow_base):
            br.location = (base[0], base[1], base[2] + brow_off + (0.02 if mouth > 0.6 else 0.0))
            br.keyframe_insert("location", frame=f)
        for e, base in zip(ears, ear_base):
            e.rotation_euler = (base[0] + ear_w, base[1], base[2])
            e.keyframe_insert("rotation_euler", frame=f)
        if tail is not None:
            tail.rotation_euler = (tail_base[0], tail_base[1], tail_base[2] + 0.45 * math.sin(TAU * wag_speed * t))
            tail.keyframe_insert("rotation_euler", frame=f)


def static_pose(rig, action: str = "idle", t: float = 0.6, x: float = 0.0, y: float = 0.0, expression="happy"):
    """Set a single pose without keyframes (character preview stills)."""
    p = Pose(x, y)
    ACTIONS.get(action, _idle)(p, t, t * 2, {"dur": 3.0, "path": ((x, y), (x, y))})
    rig.root.location = p.root_loc
    rig.root.rotation_euler = (0, 0, p.root_rz)
    rig.hips.location = (0, 0, p.hips_z)
    rig.hips.rotation_euler = p.hips_rot
    rig.head.rotation_euler = p.head_rot
    for i, arm in enumerate(rig.arms):
        arm.rotation_euler = p.arm_rot[i]
    for i, leg in enumerate(rig.legs):
        leg.rotation_euler = p.leg_rot[i]
    if rig.get("mouth") is not None:
        rig.mouth.scale = (1, 1, {"excited": 0.5}.get(expression, 0.15))
