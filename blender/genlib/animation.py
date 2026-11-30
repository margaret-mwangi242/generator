"""Procedural character animation baked to keyframes (v2).

Pipeline per character:
  1. primary motion  - each action is a function of time -> Pose (beat-locked where rhythmic)
  2. face            - expression presets (eyes, lids, brows, mouth), blinks, glances
  3. lip-sync        - mouth shapes from narration visemes (Windows speech timing) or,
                       when no viseme data exists, an honest per-syllable open/close
  4. secondary motion- damped springs for ears/tails, head lag behind the body,
                       squash & stretch, smooth blending into the action
  5. bake            - keyframes on every frame
"""
from __future__ import annotations

import math
import random

from .characters import HIP_Z
from .face import VISEME_SHAPES, mouth_shape_frame  # noqa: F401
from .util import smoothstep

TAU = 2 * math.pi

# ----------------------------------------------------------------------------- expressions
# lid: 0 open .. 1 closed; brow: lift (m); tilt: inner-brow rotation (+ = sad/worried)
# mouth: (width, open); frown: 0..1; eye: overall eye scale; look: pupil offset (x, z)
EXPRESSIONS = {
    "happy": dict(lid=0.08, brow=0.0, tilt=0.0, mouth=(1.0, 0.15), frown=0.0, eye=1.0, look=(0, 0), head=(0, 0)),
    "excited": dict(lid=0.0, brow=0.03, tilt=-0.1, mouth=(1.1, 0.6), frown=0.0, eye=1.07, look=(0, 0.004), head=(-0.05, 0)),
    "surprised": dict(lid=0.0, brow=0.055, tilt=0.0, mouth=(0.6, 0.85), frown=0.0, eye=1.14, look=(0, 0), head=(-0.08, 0)),
    "sad": dict(lid=0.38, brow=0.012, tilt=0.45, mouth=(0.8, 0.12), frown=1.0, eye=0.96, look=(0, -0.012), head=(0.14, 0)),
    "sleepy": dict(lid=0.58, brow=-0.018, tilt=0.15, mouth=(0.75, 0.1), frown=0.0, eye=1.0, look=(0, -0.01), head=(0.08, 0)),
    "curious": dict(lid=0.12, brow=0.02, tilt=0.0, mouth=(0.55, 0.32), frown=0.0, eye=1.05, look=(0.022, 0.006), head=(0, 0.2)),
    "love": dict(lid=0.25, brow=0.02, tilt=0.15, mouth=(1.0, 0.3), frown=0.0, eye=1.12, look=(0, 0), head=(0, 0.1)),
}

def _blinks(rng: random.Random, dur: float) -> list[float]:
    out, t = [], rng.uniform(0.4, 1.6)
    while t < dur:
        out.append(t)
        if rng.random() < 0.18:           # occasional double blink
            out.append(t + 0.32)
        t += rng.uniform(2.0, 4.0)
    return out


class Pose:
    __slots__ = ("root_loc", "root_rz", "hips_z", "hips_x", "hips_rot", "hips_scale", "head_rot", "arm_rot",
                 "leg_rot", "leg_z", "eye_scale", "ear_rot", "tail_rot", "air")

    def __init__(self, x, y):
        self.root_loc = [x, y, 0.0]
        self.root_rz = 0.0
        self.hips_z = HIP_Z
        self.hips_x = 0.0
        self.hips_rot = [0.0, 0.0, 0.0]
        self.hips_scale = [1.0, 1.0, 1.0]
        self.head_rot = [0.0, 0.0, 0.0]
        self.arm_rot = [[0.0, -0.25, 0.0], [0.0, 0.25, 0.0]]   # left (+x), right (-x)
        self.leg_rot = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
        self.leg_z = HIP_Z
        self.eye_scale = None      # forced eye squash (sleep)
        self.ear_rot = 0.0
        self.tail_rot = 0.0
        self.air = 0.0             # 0..1 how airborne (for wing flaps)


def _arm(pose: Pose, side: int, angle: float, fwd: float = 0.0, inward_z: float = 0.0):
    """side 0=left(+x), 1=right(-x). angle: raise sideways (0=down, pi/2=horizontal)."""
    s = 1 if side == 0 else -1
    pose.arm_rot[side] = [fwd, -s * angle, -s * inward_z]


def _ease_wave(x: float) -> float:
    """sin with softened peaks - reads less mechanical than a pure sine."""
    s = math.sin(x)
    return math.copysign(abs(s) ** 0.8, s)


# ----------------------------------------------------------------------------- actions
def _idle(p: Pose, t, b, ctx):
    breath = math.sin(TAU * t / 2.6)
    p.hips_z += 0.012 * breath
    p.hips_scale = [1.0 - 0.006 * breath, 1.0, 1.0 + 0.02 * breath]
    shift = math.sin(TAU * t / 5.5)                    # slow weight shift
    p.hips_x = 0.025 * shift
    p.hips_rot = [0.0, 0.035 * shift, 0.04 * math.sin(TAU * t / 7.0)]
    p.leg_rot[0][0] = 0.04 * max(0.0, shift)
    p.leg_rot[1][0] = 0.04 * max(0.0, -shift)
    p.head_rot = [0.04 * math.sin(TAU * t / 3.3), 0.08 * math.sin(TAU * t / 4.1 + 1), 0.12 * math.sin(TAU * t / 6.3)]
    a = 0.22 + 0.04 * breath
    _arm(p, 0, a, fwd=0.04 * math.sin(TAU * t / 3.0))
    _arm(p, 1, a, fwd=-0.04 * math.sin(TAU * t / 3.0))


def _locomotion(p: Pose, t, b, ctx, run=False, enter=False):
    delay = ctx.get("delay", 0.0)          # stories: wait off-stage until the cue, then walk in
    waiting = t < delay
    t = max(0.0, t - delay)
    dur = max(0.5, ctx["dur"] - delay)
    T = dur * (0.45 if enter else 0.8)
    (x0, y0), (x1, y1) = ctx["path"]
    u = smoothstep(t / T) if T > 0 else 1.0
    lin = min(1.0, t / T) if T > 0 else 1.0
    u = 0.5 * u + 0.5 * lin                            # mostly steady pace, eased ends
    p.root_loc[0] = x0 + (x1 - x0) * u
    p.root_loc[1] = y0 + (y1 - y0) * u
    heading = math.atan2(x1 - x0, -(y1 - y0)) if (x1, y1) != (x0, y0) else 0.0
    moving = 1.0 - smoothstep((t - T + 0.2) / 0.45)
    p.root_rz = heading * moving
    phase = (TAU if run else math.pi) * b
    if waiting:
        moving = 0.0
    amp = (0.95 if run else 0.6) * moving
    sn = math.sin(phase)
    p.leg_rot[0][0] = amp * sn
    p.leg_rot[1][0] = -amp * sn
    _arm(p, 0, 0.22, fwd=-amp * 0.75 * sn)
    _arm(p, 1, 0.22, fwd=amp * 0.75 * sn)
    bounce = abs(math.sin(phase))                       # two bounces per stride
    p.hips_z += (0.08 if run else 0.05) * bounce * moving
    p.hips_rot = [(0.22 if run else 0.08) * moving, -0.05 * sn * moving, 0.1 * sn * moving]
    p.head_rot = [-0.06 * moving + 0.04 * bounce * moving, 0.04 * sn * moving, -0.06 * sn * moving]
    if moving < 1.0:
        idle = Pose(0, 0)
        if enter:
            _wave(idle, t - T, b, ctx)
        else:
            _idle(idle, t, b, ctx)
        k = 1.0 - moving
        p.head_rot = [h * moving + i * k for h, i in zip(p.head_rot, idle.head_rot)]
        p.arm_rot = [[a * moving + c * k for a, c in zip(pa, ia)] for pa, ia in zip(p.arm_rot, idle.arm_rot)]
        p.hips_z = p.hips_z * moving + idle.hips_z * k


def _dance(p: Pose, t, b, ctx):
    """Changes move every two bars: arm sway -> hip twist -> arm pump -> side step -> spin."""
    sb = math.sin(math.pi * b)
    bar_len = ctx.get("beats", 4)
    move = int(b // (2 * bar_len)) % 5
    p.hips_z += 0.07 * abs(sb)
    p.hips_scale = [1.0 - 0.02 * abs(sb), 1.0, 1.0 + 0.04 * abs(sb)]
    p.head_rot = [0.12 * math.sin(TAU * b), 0.14 * sb, 0.0]
    p.leg_rot[0][0] = -0.3 * max(0.0, sb)
    p.leg_rot[1][0] = -0.3 * max(0.0, -sb)
    if move == 0:      # arms swaying overhead
        p.hips_rot = [0.0, 0.16 * sb, 0.12 * sb]
        _arm(p, 0, 2.3 + 0.35 * sb, fwd=-0.15)
        _arm(p, 1, 2.3 - 0.35 * sb, fwd=-0.15)
    elif move == 1:    # hip twist with arms out
        p.hips_rot = [0.0, 0.08 * sb, 0.42 * math.sin(math.pi * b / 2)]
        _arm(p, 0, 1.35 + 0.25 * sb)
        _arm(p, 1, 1.35 - 0.25 * sb)
    elif move == 2:    # alternating arm pump
        p.hips_rot = [0.05, 0.12 * sb, 0.0]
        _arm(p, 0, 1.2 + 1.0 * sb, fwd=-0.3)
        _arm(p, 1, 1.2 - 1.0 * sb, fwd=-0.3)
    elif move == 3:    # side step
        step = _ease_wave(math.pi * b / 2)
        p.hips_x = 0.22 * step
        p.root_loc[0] += 0.15 * step
        p.hips_rot = [0.0, -0.12 * step, 0.0]
        _arm(p, 0, 0.9 + 0.5 * max(0.0, step), fwd=-0.4)
        _arm(p, 1, 0.9 + 0.5 * max(0.0, -step), fwd=-0.4)
    else:              # spin with a little hop
        m = b % (2 * bar_len)
        spin = smoothstep((m - bar_len) / 2.0) if m >= bar_len else 0.0
        p.root_rz += TAU * spin
        hop = math.sin(math.pi * spin)
        p.root_loc[2] += 0.18 * hop
        _arm(p, 0, 1.4 + 0.6 * hop)
        _arm(p, 1, 1.4 + 0.6 * hop)
        p.hips_rot = [0.0, 0.1 * sb, 0.0]
    p.air = max(0.0, abs(sb) - 0.6)


def _jump(p: Pose, t, b, ctx):
    c = (b % 2) / 2
    h, k = 0.0, 0.0
    sx = sz = 1.0
    crouch = 0.0
    if 0.15 <= c <= 0.75:
        k = (c - 0.15) / 0.6
        h = 0.75 * math.sin(math.pi * k)
        sz = 1.0 + 0.12 * math.sin(math.pi * min(1.0, k * 2.0))   # stretch on the way up
        sx = 1.0 - 0.05 * math.sin(math.pi * k)
    elif c < 0.15:
        crouch = math.sin(math.pi * c / 0.15)
        sz, sx = 1 - 0.17 * crouch, 1 + 0.09 * crouch
    else:
        land = math.sin(math.pi * min(1.0, (c - 0.75) / 0.15)) if c < 0.9 else 0.0
        crouch = land * 0.8
        sz, sx = 1 - 0.14 * land, 1 + 0.07 * land
    p.root_loc[2] = h
    p.hips_z -= 0.08 * crouch
    p.hips_scale = [sx, sx, sz]
    air = math.sin(math.pi * k) if k else 0.0
    # anticipation: arms swing back while crouching, fling up in the air
    _arm(p, 0, 0.3 + 2.2 * air, fwd=0.6 * crouch - 0.2 * air)
    _arm(p, 1, 0.3 + 2.2 * air, fwd=0.6 * crouch - 0.2 * air)
    p.leg_rot[0][0] = -0.4 * air - 0.5 * crouch
    p.leg_rot[1][0] = -0.4 * air - 0.5 * crouch
    p.hips_rot[0] = 0.18 * crouch
    p.head_rot = [-0.18 * air + 0.1 * crouch, 0.0, 0.0]
    p.air = air


def _cheer(p: Pose, t, b, ctx):
    """Celebration: small hops on the beat with both arms up, swinging side to side."""
    c = (b % 1.0)
    hop = math.sin(math.pi * c) if c < 0.6 else 0.0
    p.root_loc[2] = 0.22 * hop
    sb = math.sin(math.pi * b / 2)
    _arm(p, 0, 2.55 + 0.25 * sb, fwd=-0.1)
    _arm(p, 1, 2.55 - 0.25 * sb, fwd=-0.1)
    p.hips_rot = [0.0, 0.12 * sb, 0.1 * sb]
    p.head_rot = [-0.15, 0.12 * sb, 0.0]
    p.hips_scale = [1.0, 1.0, 1.0 + 0.06 * hop]
    p.leg_rot[0][0] = p.leg_rot[1][0] = -0.25 * hop
    p.air = hop


def _wave(p: Pose, t, b, ctx):
    _idle(p, t, b, ctx)
    if t < 0:
        return
    bar = ctx.get("beats", 4) * 60.0 / ctx.get("bpm", 110)
    cycle = (t % (3 * bar)) / bar          # wave for two bars, rest for one
    raise_amt = smoothstep(t / 0.4) * (1.0 - smoothstep((cycle - 2.0) / 0.4) + smoothstep((cycle - 2.7) / 0.3))
    raise_amt = max(0.0, min(1.0, raise_amt))
    side = 1 if p.root_loc[0] <= 0 else 0   # wave with the outer arm
    ang = 0.25 + raise_amt * (2.2 + 0.4 * math.sin(TAU * 2.3 * t))
    _arm(p, side, ang, fwd=-0.3 * raise_amt)
    lean = 0.07 * raise_amt
    p.hips_rot[1] += lean if side == 1 else -lean
    p.head_rot[1] += (0.14 if side == 1 else -0.14) * raise_amt
    p.hips_z += 0.025 * abs(math.sin(math.pi * b))


def _clap(p: Pose, t, b, ctx):
    close = abs(math.cos(math.pi * b)) ** 8
    for side in (0, 1):
        _arm(p, side, 0.0, fwd=-1.3, inward_z=0.35 + 0.65 * close)
    knee = abs(math.cos(math.pi * b)) ** 3
    p.hips_z -= 0.035 * knee                # little knee dip on each clap
    p.leg_rot[0][0] = p.leg_rot[1][0] = -0.12 * knee
    p.head_rot = [0.12 * knee - 0.04, 0.08 * math.sin(math.pi * b / 2), 0.0]
    p.hips_rot = [0.06 * knee, 0.06 * math.sin(math.pi * b / 2), 0.0]


def _turn(p: Pose, t, b, ctx):
    _idle(p, t, b, ctx)
    m4 = b % 4
    antic = smoothstep((m4 - 2.0) / 0.5) * (1 - smoothstep((m4 - 2.5) / 0.2)) if 2.0 <= m4 < 2.7 else 0.0
    spin = smoothstep((m4 - 2.5) / 1.3) if m4 >= 2.5 else 0.0
    p.root_rz += TAU * spin - 0.35 * antic          # wind up, then spin
    hop = math.sin(math.pi * spin)
    p.root_loc[2] += 0.12 * hop
    arms = 0.3 + 1.1 * hop + 0.3 * antic
    _arm(p, 0, arms + 0.1 * math.sin(math.pi * b))
    _arm(p, 1, arms - 0.1 * math.sin(math.pi * b))
    p.hips_z += 0.03 * abs(math.sin(math.pi * b)) - 0.05 * antic
    p.air = hop


def _sit(p: Pose, t, b, ctx):
    _idle(p, t, b, ctx)
    drop = -0.27
    p.hips_x = 0.0
    p.hips_z = HIP_Z + drop + 0.01 * math.sin(TAU * t / 2.8)
    p.leg_z = HIP_Z + drop
    p.leg_rot[0][0] = p.leg_rot[1][0] = -1.35
    p.leg_rot[0][2] = 0.12 * math.sin(TAU * t / 3.0)    # happy feet swing
    p.leg_rot[1][2] = -0.12 * math.sin(TAU * t / 3.0 + 1)
    _arm(p, 0, 0.35, fwd=-0.35)
    _arm(p, 1, 0.35, fwd=-0.35)
    p.head_rot[2] = 0.3 * math.sin(TAU * t / 6.0)


def _look(p: Pose, t, b, ctx):
    _idle(p, t, b, ctx)
    # look left, hold, look right, hold (reads as searching rather than a metronome)
    s = math.sin(TAU * t / 4.0)
    sweep = math.copysign(abs(s) ** 0.35, s)          # flattened sine = quick turn, then hold
    p.head_rot = [-0.08, 0.06 * sweep, 0.55 * sweep]
    p.hips_rot[2] = 0.18 * sweep
    ramp = smoothstep(t / 0.5)
    side = 1 if p.root_loc[0] <= 0 else 0
    _arm(p, side, 0.35 * ramp + 0.25, fwd=-2.3 * ramp, inward_z=0.5 * ramp)
    ctx["_look_dir"] = sweep


def _sleep(p: Pose, t, b, ctx):
    _sit(p, t, b, ctx)
    breath = math.sin(TAU * t / 3.4)
    p.hips_scale = [1.0 + 0.015 * breath, 1.0, 1.0 + 0.035 * breath]
    p.head_rot = [0.2 + 0.03 * breath, 0.32, 0.0]
    p.leg_rot[0][2] = p.leg_rot[1][2] = 0.0
    p.eye_scale = 1.0


def _talk(p: Pose, t, b, ctx):
    """Speaking: small hand gestures, head nods and a little body bounce on the words."""
    _idle(p, t, b, ctx)
    g = math.sin(TAU * 1.7 * t)
    g2 = math.sin(TAU * 1.1 * t + 1.3)
    side = 1 if p.root_loc[0] <= 0 else 0
    _arm(p, side, 0.45 + 0.35 * max(0.0, g), fwd=-0.55 - 0.25 * g2)
    _arm(p, 1 - side, 0.3 + 0.1 * max(0.0, g2), fwd=-0.15)
    p.head_rot[0] += 0.07 * math.sin(TAU * 2.6 * t)
    p.head_rot[1] += 0.06 * g2
    p.hips_z += 0.012 * abs(math.sin(TAU * 2.6 * t))


def _laugh(p: Pose, t, b, ctx):
    """Belly laugh: quick shaking bounce, head thrown back, arms on tummy."""
    _idle(p, t, b, ctx)
    shake = math.sin(TAU * 7.0 * t)
    p.hips_z += 0.025 * abs(shake)
    p.hips_scale = [1.0 + 0.02 * abs(shake), 1.0, 1.0 - 0.02 * abs(shake)]
    p.head_rot = [-0.25 + 0.05 * shake, 0.0, 0.08 * math.sin(TAU * 0.7 * t)]
    _arm(p, 0, 0.15, fwd=-0.6, inward_z=0.5)
    _arm(p, 1, 0.15, fwd=-0.6, inward_z=0.5)


def _point(p: Pose, t, b, ctx):
    """Point the way: one arm straight out to the side, body leaning that way."""
    _idle(p, t, b, ctx)
    ramp = smoothstep(t / 0.4)
    side = 0 if p.root_loc[0] <= 0 else 1          # point away from the stage centre
    _arm(p, side, 1.45 * ramp + 0.2, fwd=-0.25 * ramp)
    s = 1 if side == 0 else -1
    p.head_rot[2] += 0.35 * s * ramp
    p.hips_rot[2] += 0.15 * s * ramp


def _hug(p: Pose, t, b, ctx):
    _idle(p, t, b, ctx)
    ramp = smoothstep(t / 0.5)
    for side in (0, 1):
        _arm(p, side, 0.9 * ramp + 0.2, fwd=-1.1 * ramp, inward_z=0.6 * ramp)
    p.hips_rot[0] += 0.1 * ramp
    p.head_rot[1] += 0.15 * ramp


ACTIONS_EXTRA = {"talk": _talk, "laugh": _laugh, "point": _point, "hug": _hug}


ACTIONS = {"idle": _idle, "walk": _locomotion, "run": lambda p, t, b, c: _locomotion(p, t, b, c, run=True),
           "enter": lambda p, t, b, c: _locomotion(p, t, b, c, enter=True),
           "dance": _dance, "jump": _jump, "cheer": _cheer, "wave": _wave, "clap": _clap, "turn": _turn,
           "sit": _sit, "look_around": _look, "sleep": _sleep, **ACTIONS_EXTRA}


def _lerp_pose(a: Pose, b: Pose, k: float) -> Pose:
    """Blend two poses (k=0 -> a, k=1 -> b) for smooth action changes."""
    out = Pose(0, 0)
    lv = lambda u, v: [x * (1 - k) + y * k for x, y in zip(u, v)]
    out.root_loc = lv(a.root_loc, b.root_loc)
    out.root_rz = a.root_rz * (1 - k) + b.root_rz * k
    out.hips_z = a.hips_z * (1 - k) + b.hips_z * k
    out.hips_x = a.hips_x * (1 - k) + b.hips_x * k
    out.hips_rot = lv(a.hips_rot, b.hips_rot)
    out.hips_scale = lv(a.hips_scale, b.hips_scale)
    out.head_rot = lv(a.head_rot, b.head_rot)
    out.arm_rot = [lv(u, v) for u, v in zip(a.arm_rot, b.arm_rot)]
    out.leg_rot = [lv(u, v) for u, v in zip(a.leg_rot, b.leg_rot)]
    out.leg_z = a.leg_z * (1 - k) + b.leg_z * k
    out.eye_scale = b.eye_scale
    out.ear_rot = a.ear_rot * (1 - k) + b.ear_rot * k
    out.air = a.air * (1 - k) + b.air * k
    return out


def path_for(action: str, x: float, y: float, side_hint: float) -> tuple:
    direction = 1 if side_hint <= 0 else -1
    if action == "run":
        return ((x - direction * 2.2, y + 0.9), (x, y))
    if action == "walk":
        return ((x - direction * 1.6, y + 0.9), (x, y))
    if action == "enter":
        # walk in from the side of the stage to the character's spot
        return ((x - direction * 3.2, y + 1.2), (x, y))
    return ((x, y), (x, y))


# ----------------------------------------------------------------------------- face helpers
def _expr_at(spec, t):
    """Blend between an optional opening expression and the main one."""
    main = EXPRESSIONS.get(spec.get("expression", "happy"), EXPRESSIONS["happy"])
    first = spec.get("expression_start")
    if not first or first not in EXPRESSIONS:
        return main
    until = float(spec.get("expression_start_until", 1.2))
    k = smoothstep((t - until) / 0.35)
    a = EXPRESSIONS[first]
    out = {}
    for key, v in main.items():
        av = a[key]
        if isinstance(v, tuple):
            out[key] = tuple(x * (1 - k) + y * k for x, y in zip(av, v))
        else:
            out[key] = av * (1 - k) + v * k
    return out


class _Spring:
    """Critically-damped-ish spring for floppy secondary motion."""

    def __init__(self, k=60.0, damping=7.0):
        self.x = 0.0
        self.v = 0.0
        self.k = k
        self.c = damping

    def step(self, target, dt):
        for _ in range(4):
            h = dt / 4
            a = self.k * (target - self.x) - self.c * self.v
            self.v += a * h
            self.x += self.v * h
        return self.x


# ----------------------------------------------------------------------------- bake
def animate_character(rig, spec: dict, scene: dict, seed: int = 0) -> None:
    """Bake keyframes for one character for the whole scene.

    spec: {'action','expression','expression_start'?,'position':[x,y],'sings':bool}
    scene: {'fps','frames','bpm','global_start','beats','speech':[{'start','end','syllables','visemes'?}]}
    """
    fps = scene["fps"]
    n = scene["frames"]
    bpm = scene.get("bpm", 110)
    g0 = scene.get("global_start", 0.0)
    action = spec.get("action", "idle")
    x, y = spec.get("position", [0.0, 0.0])
    rng = random.Random(seed)
    dur = n / fps
    ctx = {"dur": dur, "path": path_for(action, x, y, x), "bpm": bpm, "beats": scene.get("beats", 4)}
    fn = ACTIONS.get(action, _idle)
    # optional timeline of actions within the scene (stories): [{'start','end','action','expression','look','path'}]
    segs = []
    for sg in sorted(spec.get("segments") or [], key=lambda q: q["start"]):
        a = sg.get("action") or "idle"
        pth = sg.get("path")
        pth = (tuple(pth[0]), tuple(pth[1])) if pth else path_for(a, x, y, x)
        segs.append(dict(sg, action=a, fn=ACTIONS.get(a, _idle),
                         ctx={"dur": max(0.3, sg["end"] - sg["start"]), "path": pth, "bpm": bpm, "beats": scene.get("beats", 4),
                              "delay": float(sg.get("delay") or 0.0)}))
    uses_sit = action in ("sit", "sleep") or any(sg["action"] in ("sit", "sleep") for sg in segs)
    blinks = _blinks(rng, dur)
    speech = spec["speech"] if "speech" in spec else (scene.get("speech", []) if spec.get("sings") else [])
    phase_off = rng.uniform(0, 0.12)
    facing = -0.28 * (1 if x > 0.3 else (-1 if x < -0.3 else 0))
    brows = rig.get("brows", [])
    brow_base = [tuple(br.location) for br in brows]
    brow_rot = [tuple(br.rotation_euler) for br in brows]
    ears = rig.get("ears", [])
    ear_base = [tuple(e.rotation_euler) for e in ears]
    tail = rig.get("tail")
    tail_base = tuple(tail.rotation_euler) if tail else None
    lids = rig.get("lids", [])
    looks = rig.get("looks", [])
    smile = rig.get("smile")
    smile_loc = tuple(smile.location) if smile else None
    wag_speed = 3.0 if rig.species == "dog" else 0.8
    ear_spring = _Spring(70.0, 6.0)
    tail_spring = _Spring(40.0, 5.0)
    prev_z = None
    prev_vz = 0.0
    hips_rz_lp = None
    glance_t = rng.uniform(1.5, 3.0)
    dt = 1.0 / fps

    for f in range(1, n + 1):
        t = (f - 1) / fps
        b = (g0 + t) * bpm / 60.0 + phase_off
        p = Pose(x, y)
        cur_spec = spec
        looked = False
        if segs:
            i = 0
            while i + 1 < len(segs) and t >= segs[i + 1]["start"]:
                i += 1
            sg = segs[i]
            sg["fn"](p, t - sg["start"], b, sg["ctx"])
            local = t - sg["start"]
            if i > 0 and local < 0.35:
                q = Pose(x, y)
                pv = segs[i - 1]
                pv["fn"](q, t - pv["start"], b, pv["ctx"])
                p = _lerp_pose(q, p, smoothstep(local / 0.35))
            action = sg["action"]
            cur_spec = {"expression": sg.get("expression") or spec.get("expression", "happy")}
            look = sg.get("look")
            if look and action not in ("walk", "run", "enter"):
                want = math.atan2(look[0] - p.root_loc[0], -(look[1] - p.root_loc[1]))
                want = max(-0.75, min(0.75, want))
                p.root_rz = p.root_rz * 0.4 + want * 0.6
                p.head_rot[2] += 0.25 * want
                looked = True
        else:
            fn(p, t, b, ctx)
        # ease into the action over the first 0.3 s (avoids a snap after transitions)
        if not segs and t < 0.3 and action not in ("walk", "run", "enter", "sleep", "sit"):
            k = smoothstep(t / 0.3)
            rest = Pose(x, y)
            _idle(rest, t, b, ctx)
            p.arm_rot = [[r * (1 - k) + a * k for r, a in zip(ra, pa)] for ra, pa in zip(rest.arm_rot, p.arm_rot)]
        if not looked:
            p.root_rz += facing

        # ---- face
        ex = _expr_at(cur_spec, t)
        lid = ex["lid"]
        for bt in blinks:
            if bt <= t <= bt + 0.17 and action != "sleep":
                lid = 1.0
        if action == "sleep":
            lid = 1.0
        width, open_, speaking = mouth_shape_frame(t, dt, speech, ex["mouth"])
        if action == "sleep":
            width, open_ = 0.7, 0.08
        look_x, look_z = ex["look"]
        if ctx.get("_look_dir") is not None:
            look_x = 0.03 * ctx["_look_dir"]
        elif t > glance_t and t < glance_t + 0.9 and not speaking:
            look_x = 0.025 * (1 if (int(glance_t * 10) % 2) else -1)
        if t > glance_t + 0.9:
            glance_t += rng.uniform(2.5, 4.5)

        # ---- secondary motion
        z_now = p.root_loc[2] + p.hips_z
        vz = 0.0 if prev_z is None else (z_now - prev_z) / dt
        accel = (vz - prev_vz) / dt
        prev_z, prev_vz = z_now, vz
        ear_off = ear_spring.step(max(-0.6, min(0.6, -0.012 * accel)), dt) + 0.08 * math.sin(TAU * t * 1.1 + x)
        hrz = p.hips_rot[2] + p.root_rz
        hips_rz_lp = hrz if hips_rz_lp is None else hips_rz_lp + (hrz - hips_rz_lp) * min(1.0, dt * 8)
        tail_off = tail_spring.step(-(hrz - hips_rz_lp) * 2.5, dt)
        p.head_rot[2] -= 0.5 * (hrz - hips_rz_lp)       # head lags behind body turns
        p.head_rot[0] += ex["head"][0]
        p.head_rot[1] += ex["head"][1]
        if rig.species == "duck" and p.air > 0.05:      # wings flap when airborne/bouncing
            flap = 0.6 * p.air * math.sin(TAU * 6 * t)
            for side in (0, 1):
                s = 1 if side == 0 else -1
                p.arm_rot[side][1] += -s * (0.6 * p.air + flap)

        # ---- bake
        r = rig.root
        r.location = p.root_loc
        r.keyframe_insert("location", frame=f)
        r.rotation_euler = (0, 0, p.root_rz)
        r.keyframe_insert("rotation_euler", frame=f)
        h = rig.hips
        h.location = (p.hips_x, 0, p.hips_z)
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
            if uses_sit:
                leg.location = (leg.location[0], leg.location[1], p.leg_z)
                leg.keyframe_insert("location", frame=f)
        eye_s = ex["eye"]
        for e in rig.eyes:
            e.scale = (eye_s, eye_s, eye_s)
            e.keyframe_insert("scale", frame=f)
        for lid_ob in lids:
            lid_ob.scale = (1.0, 1.0, max(0.02, min(1.0, lid)))
            lid_ob.keyframe_insert("scale", frame=f)
        for lk in looks:
            lk.location = (look_x, 0.0, look_z)
            lk.keyframe_insert("location", frame=f)
        m = rig.get("mouth")
        if m is not None:
            m.scale = (width, 1.0, open_)
            m.keyframe_insert("scale", frame=f)
        jaw = rig.get("jaw")
        if jaw is not None:
            jaw.rotation_euler = (0.45 * max(0.0, open_ - 0.1), 0, 0)
            jaw.keyframe_insert("rotation_euler", frame=f)
        if smile is not None:
            # frown = smile arc flipped; big open shapes hide the smile line
            frown = ex["frown"]
            show = 0.0 if (open_ > 0.7 and not speaking and frown < 0.5) else 1.0
            smile.rotation_euler = (0, math.pi * frown, 0)
            smile.location = (smile_loc[0], smile_loc[1], smile_loc[2] - 0.07 * frown)
            smile.scale = (width * show, 1.0, show)
            smile.keyframe_insert("rotation_euler", frame=f)
            smile.keyframe_insert("location", frame=f)
            smile.keyframe_insert("scale", frame=f)
        for i, (br, base) in enumerate(zip(brows, brow_base)):
            s = 1 if i == 0 else -1
            lift = ex["brow"] + (0.02 if open_ > 0.65 else 0.0)
            if cur_spec.get("expression") == "curious" and i == 0:
                lift += 0.03                     # one raised brow
            br.location = (base[0], base[1], base[2] + lift)
            br.rotation_euler = (brow_rot[i][0], brow_rot[i][1] + s * ex["tilt"] * 0.6, brow_rot[i][2])
            br.keyframe_insert("location", frame=f)
            br.keyframe_insert("rotation_euler", frame=f)
        for e, base in zip(ears, ear_base):
            e.rotation_euler = (base[0] + ear_off + 0.3 * p.ear_rot, base[1], base[2])
            e.keyframe_insert("rotation_euler", frame=f)
        if tail is not None:
            tail.rotation_euler = (tail_base[0], tail_base[1],
                                   tail_base[2] + 0.4 * math.sin(TAU * wag_speed * t) + tail_off)
            tail.keyframe_insert("rotation_euler", frame=f)


def static_pose(rig, action: str = "idle", t: float = 0.6, x: float = 0.0, y: float = 0.0, expression="happy"):
    """Set a single pose without keyframes (character preview stills)."""
    p = Pose(x, y)
    ctx = {"dur": 3.0, "path": ((x, y), (x, y)), "bpm": 110, "beats": 4}
    ACTIONS.get(action, _idle)(p, t, t * 2, ctx)
    rig.root.location = p.root_loc
    rig.root.rotation_euler = (0, 0, p.root_rz)
    rig.hips.location = (p.hips_x, 0, p.hips_z)
    rig.hips.rotation_euler = p.hips_rot
    rig.head.rotation_euler = p.head_rot
    for i, arm in enumerate(rig.arms):
        arm.rotation_euler = p.arm_rot[i]
    for i, leg in enumerate(rig.legs):
        leg.rotation_euler = p.leg_rot[i]
    ex = EXPRESSIONS.get(expression, EXPRESSIONS["happy"])
    if rig.get("mouth") is not None:
        rig.mouth.scale = (ex["mouth"][0], 1, ex["mouth"][1])
    for lid in rig.get("lids", []):
        lid.scale = (1, 1, max(0.02, ex["lid"]))
