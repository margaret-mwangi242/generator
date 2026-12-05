"""Facial expressions: combinations of mouth shape keys, eyelids, eye aim and brows.

Each expression is a dict of controls; apply() sets them (optionally keyframed), and blend()
mixes two expressions so faces change smoothly over time.
"""
from __future__ import annotations

from .lily import LID_OPEN_LO, LID_OPEN_UP

NEUTRAL = dict(smile=0.35, jaw_open=0.0, wide=0.0, oo=0.0, frown=0.0, press=0.0,
               lid_up=0.0, lid_lo=0.0, brow_up=0.0, brow_in=0.0, brow_tilt=0.0, look_x=0.0, look_z=0.0, brow_asym=0.0)

EXPRESSIONS = {
    "neutral": {},
    "smile": dict(smile=1.0, lid_lo=0.25, brow_up=0.15),
    "laugh": dict(smile=1.0, jaw_open=0.75, wide=0.3, lid_up=0.35, lid_lo=0.55, brow_up=0.45, brow_tilt=-0.2),
    "surprised": dict(smile=0.0, jaw_open=0.6, oo=0.55, lid_up=-0.35, brow_up=1.0, brow_tilt=0.1),
    "sad": dict(smile=0.0, frown=0.9, press=0.3, lid_up=0.35, brow_up=0.25, brow_tilt=0.55, look_z=-0.15),
    "curious": dict(smile=0.45, brow_up=0.3, brow_asym=0.9, look_x=0.35, look_z=0.08, lid_lo=0.1),
    "worried": dict(smile=0.0, frown=0.45, press=0.4, brow_up=0.4, brow_tilt=0.45, look_x=-0.2),
}

SHAPES = ("smile", "jaw_open", "wide", "oo", "frown", "press")


def resolve(name_or_dict):
    e = dict(NEUTRAL)
    e.update(EXPRESSIONS.get(name_or_dict, {}) if isinstance(name_or_dict, str) else name_or_dict)
    return e


def blend(a, b, t):
    a, b = resolve(a), resolve(b)
    return {k: a[k] + (b[k] - a[k]) * t for k in a}


def apply(lily, expr, frame=None, blink=0.0, mouth=None):
    """expr: name or control dict. blink 0..1 closes the eyes. mouth: optional viseme overrides."""
    e = resolve(expr)
    if mouth:
        for k, v in mouth.items():
            e[k] = max(e[k], v) if k != "smile" else v
    head = lily["head"]
    kb = head.data.shape_keys.key_blocks
    for k in SHAPES:
        kb[k].value = max(0.0, min(1.0, e[k]))
        if frame is not None:
            kb[k].keyframe_insert("value", frame=frame)
    f = lily["face"]
    # eyelids: lid_up > 0 lowers the upper lid (sleepy/sad/laugh), < 0 widens; blink closes fully
    open_up, open_lo = lily.get("lid_open", (LID_OPEN_UP, LID_OPEN_LO))
    up = open_up + 0.55 * e["lid_up"]
    up = up + (0.16 - up) * blink
    lo = open_lo - 0.45 * e["lid_lo"]
    lo = lo + (0.30 - lo) * blink
    for lid in f["lids_up"]:
        lid.rotation_euler.x = up
    for lid in f["lids_lo"]:
        lid.rotation_euler.x = lo
    for eye in f["eyes"]:
        eye.rotation_euler = (e["look_z"] * 0.5, 0.0, e["look_x"] * 0.5)
    for i, br in enumerate(f["brows"]):
        s = 1 if i == 0 else -1
        asym = e["brow_asym"] * (0.006 if i == 0 else -0.001)
        br.location.z = br["rest_z"] + 0.009 * e["brow_up"] + asym * 1.4
        # tilt: positive raises the inner ends (sad/worried), negative lowers them (cross/laugh squash)
        br.rotation_euler.y = s * 0.5 * e["brow_tilt"]
    if frame is not None:
        for o in f["lids_up"] + f["lids_lo"] + f["eyes"] + f["brows"]:
            o.keyframe_insert("rotation_euler", frame=frame)
        for o in f["brows"]:
            o.keyframe_insert("location", frame=frame)


def init(lily):
    for br in lily["face"]["brows"]:
        br["rest_z"] = br.location.z
