"""Modular procedural cartoon characters.

Every character shares one rig layout (root > hips > head/arms, root > legs) so the
animation system works for all of them. Species only add features (ears, beaks,
manes...). Adding a new species = adding one feature function to SPECIES_FEATURES.

Orientation: characters face -Y (towards the camera). +X is screen-right.
"""
from __future__ import annotations

import math

from .util import cone, cylinder, empty, heart, material, mix_hex, sphere, tube_arc

HIP_Z = 0.36
BODY_Z = 0.40      # body centre relative to hips
HEAD_PIVOT_Z = 0.80
HEAD_R = 0.52
HEAD_C = 0.40      # head centre relative to head pivot


def _surface_y(x: float, z: float, r: float, sy: float = 1.0) -> float:
    """y coordinate (front, -Y) of a point on a sphere of radius r at (x, z)."""
    v = r * r - x * x - z * z
    return -math.sqrt(max(0.0, v)) * sy


class Rig(dict):
    """Dict of named parts plus metadata; attribute access for convenience."""
    __getattr__ = dict.get


def build_character(cdef: dict, prefix: str, loc=(0, 0, 0)) -> Rig:
    sp = cdef.get("species", "bunny")
    col = cdef.get("colors", {})
    body_c = col.get("outfit") if sp in ("girl", "boy") else col.get("body", "#FFFFFF")
    skin_c = col.get("skin", col.get("body", "#FFD9BF"))
    belly_c = col.get("belly", "#FFFFFF")
    accent_c = col.get("accent", "#FF6FA8")
    detail_c = col.get("detail", accent_c)

    m_body = material(body_c, 0.6, coat=0.15)
    m_skin = material(skin_c, 0.6, coat=0.1)
    m_head = m_skin if sp in ("girl", "boy") else m_body
    m_belly = material(belly_c, 0.65)
    m_eye = material("#1E1428", 0.08, coat=1.0)
    m_white = material("#FFFFFF", 0.2, emission=0.6)
    m_cheek = material("#FF8FA8", 0.7, alpha=0.85)
    m_mouth = material("#7A1F2B", 0.5)
    m_tongue = material("#FF6F7F", 0.5)
    m_dark = material(mix_hex(body_c if sp not in ("girl", "boy") else skin_c, "#2A1A12", 0.75), 0.5)

    scale_all = {"elephant": 1.08, "giraffe": 1.0, "duck": 0.92, "frog": 0.95}.get(sp, 1.0)
    root = empty(f"{prefix}_root", loc)
    root.scale = (scale_all,) * 3
    hips = empty(f"{prefix}_hips", (0, 0, HIP_Z), root)
    rig = Rig(root=root, hips=hips, species=sp, prefix=prefix, name=cdef.get("name", sp))

    # ---- body
    body_scale = {"elephant": (1.12, 1.0, 1.0), "panda": (1.08, 1.0, 1.02), "duck": (0.95, 1.0, 1.05),
                  "girl": (0.92, 0.85, 1.0), "boy": (0.92, 0.85, 1.0), "frog": (1.05, 0.95, 0.9)}.get(sp, (1, 0.92, 1.05))
    body = sphere(f"{prefix}_body", 0.46, (0, 0, BODY_Z), body_scale, m_body, hips)
    rig["body"] = body
    if sp == "girl":
        # dress
        cone(f"{prefix}_dress", 0.62, 0.62, (0, 0, 0.12), (0, 0, 0), (1, 0.9, 1), m_body, hips, radius2=0.3)
    if sp not in ("girl", "boy"):
        sphere(f"{prefix}_belly", 0.34, (0, -0.2, BODY_Z - 0.04), (1, 0.62, 1.05), m_belly, hips)
    else:
        # collar/shirt detail
        tube_arc(f"{prefix}_collar", 0.2, 0.04, 0, 2 * math.pi, (0, 0, BODY_Z + 0.4), (0, 0, 0),
                 material(detail_c, 0.5), hips, plane="XY")

    # ---- head
    neck_extra = 0.55 if sp == "giraffe" else 0.0
    head = empty(f"{prefix}_head", (0, 0, HEAD_PIVOT_Z + neck_extra), hips)
    rig["head"] = head
    if sp == "giraffe":
        cylinder(f"{prefix}_neck", 0.17, 0.85, (0, 0, HEAD_PIVOT_Z + 0.2), (0, 0, 0), (1, 1, 1), m_body, hips)
    head_scale = {"frog": (1.25, 0.95, 0.78), "duck": (0.95, 0.95, 0.98), "elephant": (1.08, 0.95, 0.98),
                  "giraffe": (0.88, 0.95, 1.0), "girl": (1, 0.95, 0.97), "boy": (1, 0.95, 0.97)}.get(sp, (1.05, 0.95, 0.95))
    hr = HEAD_R
    sphere(f"{prefix}_skull", hr, (0, 0, HEAD_C), head_scale, m_head, head, seg=32, rings=18)
    sx, sy, sz = head_scale

    def on_head(x, z, out=0.0):
        """front-surface point of the head (x,z relative to head centre)."""
        y = _surface_y(x / sx, z / sz, hr) * sy - out
        return (x, y, HEAD_C + z)

    # ---- eyes (big glossy cartoon eyes with sparkle highlights)
    eye_x, eye_z = (0.2 * sx, 0.06) if sp != "frog" else (0.26, 0.34)
    rig["eyes"] = []
    for side, s in (("l", 1), ("r", -1)):
        if sp == "frog":
            # eyes sit on top bumps
            bump = sphere(f"{prefix}_eyebump_{side}", 0.2, (s * eye_x, -0.12, HEAD_C + 0.3), (1, 1, 1), m_body, head)
            ep = empty(f"{prefix}_eye_{side}", (s * eye_x, -0.27, HEAD_C + 0.33), head)
        else:
            # the monkey's face mask sits on top of the head, so its eyes sit a little further out
            ep = empty(f"{prefix}_eye_{side}", on_head(s * eye_x, eye_z, 0.05 if sp == "monkey" else 0.01), head)
        # pupils + sparkles hang under a "look" pivot so the eyes can glance around
        look = empty(f"{prefix}_look_{side}", (0, 0, 0), ep)
        sphere(f"{prefix}_pupil_{side}", 0.105, (0, 0.03, 0), (0.85, 0.5, 1.15), m_eye, look)
        sphere(f"{prefix}_shine_{side}", 0.032, (0.035, -0.035, 0.045), (1, 0.6, 1), m_white, look, seg=12, rings=8)
        sphere(f"{prefix}_shine2_{side}", 0.016, (-0.03, -0.035, -0.04), (1, 0.6, 1), m_white, look, seg=10, rings=6)
        rig["eyes"].append(ep)
        rig.setdefault("looks", []).append(look)
        # eyelid: head-coloured shell hinged at the top of the eye; scale z 0 = open, 1 = closed
        lid_m = m_body if sp == "frog" else m_head
        lid = empty(f"{prefix}_lid_{side}", (ep.location.x, ep.location.y - 0.006, ep.location.z + 0.13), head)
        sphere(f"{prefix}_lidm_{side}", 0.118, (0, 0, -0.13), (0.98, 0.72, 1.2), lid_m, lid, seg=20, rings=12)
        lid.scale = (1, 1, 0.02)
        rig.setdefault("lids", []).append(lid)
        # eyebrows
        brow = tube_arc(f"{prefix}_brow_{side}", 0.07, 0.014, math.radians(40), math.radians(140),
                        (s * eye_x, 0, 0), (0, 0, 0), m_dark, head, nu=10, nv=6)
        bx, by, bz = on_head(s * eye_x, eye_z + 0.16, 0.0)
        brow.location = (bx, by - 0.005, bz - 0.06)
        rig.setdefault("brows", []).append(brow)

    # ---- cheeks
    for side, s in (("l", 1), ("r", -1)):
        cx, cz = 0.31 * sx, -0.1
        sphere(f"{prefix}_cheek_{side}", 0.075, on_head(s * cx, cz, -0.005), (1, 0.4, 0.7), m_cheek, head, seg=16, rings=10)

    # ---- muzzle / nose / mouth
    mouth_z = -0.17
    muzzle_mouth = None
    if sp in ("bear", "dog", "lion", "cat", "monkey", "panda", "giraffe"):
        mz_scale = {"dog": (1.15, 0.8, 0.85), "lion": (1.0, 0.75, 0.8), "monkey": (1.5, 0.7, 1.2)}.get(sp, (1, 0.7, 0.8))
        mz_col = m_belly if sp != "panda" else material("#FFFFFF", 0.6)
        mzp = on_head(0, -0.13, -0.02)
        sphere(f"{prefix}_muzzle", 0.19, (0, mzp[1] + 0.06, mzp[2]), mz_scale, mz_col, head)
        nose_c = material("#2A1A1A", 0.25, coat=0.6) if sp != "cat" else material(accent_c, 0.3)
        sphere(f"{prefix}_nose", 0.065, (0, mzp[1] - 0.06, mzp[2] + 0.06), (1.3, 0.8, 0.9), nose_c, head, seg=16, rings=10)
        mouth_z = -0.22
        # the mouth sits on the FRONT of the muzzle (otherwise the muzzle hides it)
        mzc = (0, mzp[1] + 0.06, mzp[2])
        mz_r = (0.19 * mz_scale[0], 0.19 * mz_scale[1], 0.19 * mz_scale[2])
        dz = -0.55 * mz_r[2]
        muzzle_mouth = (0, mzc[1] - mz_r[1] * math.sqrt(max(0.0, 1 - (dz / mz_r[2]) ** 2)) - 0.004, mzc[2] + dz)
    elif sp == "bunny":
        sphere(f"{prefix}_nose", 0.045, on_head(0, -0.06, 0.0), (1.3, 0.8, 1), material(accent_c, 0.4), head, seg=16, rings=10)
        mouth_z = -0.18
    elif sp in ("girl", "boy"):
        sphere(f"{prefix}_nose", 0.04, on_head(0, -0.06, 0.0), (1, 0.8, 1), material(mix_hex(skin_c, "#C0603A", 0.25), 0.5), head, seg=12, rings=8)
    elif sp == "duck":
        bp = on_head(0, -0.08, 0.0)
        m_beak = material(accent_c, 0.35, coat=0.3)
        sphere(f"{prefix}_beak_top", 0.2, (0, bp[1] - 0.05, bp[2] + 0.02), (1.0, 0.85, 0.32), m_beak, head)
        # lower beak on a hinge so the duck can open its beak while singing
        jaw = empty(f"{prefix}_jaw", (0, bp[1] + 0.06, bp[2] - 0.03), head)
        sphere(f"{prefix}_beak_bot", 0.17, (0, -0.08, -0.04), (0.9, 0.8, 0.28), m_beak, jaw)
        rig["jaw"] = jaw
        mouth_z = None
    elif sp == "elephant":
        m_tr = m_body
        tp = on_head(0, -0.1, 0.0)
        for i in range(6):
            t = i / 5
            r = 0.13 - 0.05 * t
            sphere(f"{prefix}_trunk_{i}", r, (0, tp[1] - 0.08 * i * (1 - 0.3 * t), tp[2] - 0.12 * i + 0.05 * (t ** 2) * 6 * 0.1),
                   (1, 1, 1), m_tr, head, seg=16, rings=10)
        mouth_z = -0.3
    elif sp == "frog":
        mouth_z = -0.05

    if mouth_z is not None:
        mp = muzzle_mouth if muzzle_mouth else on_head(0, mouth_z, 0.0)
        smile = tube_arc(f"{prefix}_smile", 0.1 if sp != "frog" else 0.2, 0.018, math.radians(200), math.radians(340),
                         (0, mp[1] - 0.005, mp[2] + 0.05), (0, 0, 0), m_mouth, head, nu=16, nv=8)
        rig["smile"] = smile
        mouth = empty(f"{prefix}_mouth", (0, mp[1] + 0.01, mp[2] - 0.02), head)
        sphere(f"{prefix}_mouthhole", 0.075, (0, 0, 0), (1.1, 0.45, 0.8), m_mouth, mouth, seg=16, rings=10)
        sphere(f"{prefix}_tongue", 0.045, (0, -0.012, -0.03), (1.2, 0.5, 0.5), m_tongue, mouth, seg=12, rings=8)
        mouth.scale = (1, 1, 0.15)
        rig["mouth"] = mouth
    else:
        rig["mouth"] = None  # duck: the jaw (lower beak) is animated instead

    # ---- arms
    m_arm = m_body if sp not in ("panda",) else material(accent_c, 0.6)
    m_hand = m_skin if sp in ("girl", "boy") else (m_arm if sp != "monkey" else m_belly)
    rig["arms"] = []
    for side, s in (("l", 1), ("r", -1)):
        ap = empty(f"{prefix}_arm_{side}", (s * 0.4, 0, 0.6), hips)
        if sp == "duck":
            sphere(f"{prefix}_wing_{side}", 0.17, (s * 0.06, 0.04, -0.17), (0.4, 1.0, 1.5), m_body, ap)
        else:
            sphere(f"{prefix}_upper_{side}", 0.12, (s * 0.02, 0, -0.18), (1, 1, 1.9), m_arm, ap)
            sphere(f"{prefix}_hand_{side}", 0.115, (s * 0.03, 0, -0.4), (1, 1, 1), m_hand, ap)
        ap.rotation_euler = (0, -s * 0.25, 0)
        rig["arms"].append(ap)

    # ---- legs
    m_leg = m_body if sp not in ("panda",) else material(accent_c, 0.6)
    if sp in ("girl", "boy"):
        m_leg = m_skin
    m_foot = {"duck": material(accent_c, 0.4), "girl": material(detail_c, 0.4), "boy": material(detail_c, 0.4)}.get(sp, m_leg)
    rig["legs"] = []
    for side, s in (("l", 1), ("r", -1)):
        lp = empty(f"{prefix}_leg_{side}", (s * 0.2, 0, HIP_Z), root)
        if sp != "duck":
            sphere(f"{prefix}_thigh_{side}", 0.14, (0, 0, -0.14), (1, 1, 1.25), m_leg, lp)
        else:
            cylinder(f"{prefix}_shin_{side}", 0.04, 0.3, (0, 0, -0.15), (0, 0, 0), (1, 1, 1), m_foot, lp)
        fs = (1.05, 1.45, 0.6) if sp != "frog" else (1.4, 1.7, 0.45)
        sphere(f"{prefix}_foot_{side}", 0.15, (0, -0.07, -0.29), fs, m_foot, lp)
        rig["legs"].append(lp)

    # ---- species features
    feat = SPECIES_FEATURES.get(sp)
    if feat:
        feat(rig, head, hips, on_head, locals())
    acc = cdef.get("accessory", "none")
    if acc in ACCESSORIES:
        acc_c = detail_c if sp in ("girl", "boy") else (accent_c if sp != "panda" else "#FF6FA8")
        ACCESSORIES[acc](rig, head, hips, on_head, material(acc_c, 0.4, coat=0.3))
    rig["height"] = (2.15 + neck_extra) * scale_all
    return rig


# ----------------------------------------------------------------------------- species features
def _ears_round(rig, head, color_out, color_in, r=0.16, x=0.36, z=0.36):
    p = rig.prefix
    for side, s in (("l", 1), ("r", -1)):
        ep = empty(f"{p}_ear_{side}", (s * x, 0.02, HEAD_C + z), head)
        sphere(f"{p}_earo_{side}", r, (0, 0, 0), (1, 0.6, 1), color_out, ep)
        sphere(f"{p}_eari_{side}", r * 0.6, (0, -0.05, -0.01), (1, 0.4, 1), color_in, ep)
        rig.setdefault("ears", []).append(ep)


def _bunny(rig, head, hips, on_head, L):
    p = rig.prefix
    m_in = material(L["accent_c"], 0.6)
    for side, s in (("l", 1), ("r", -1)):
        ep = empty(f"{p}_ear_{side}", (s * 0.17, 0.02, HEAD_C + 0.4), head)
        ep.rotation_euler = (0, -s * 0.18, 0)
        sphere(f"{p}_earo_{side}", 0.13, (0, 0, 0.36), (0.85, 0.45, 3.0), L["m_body"], ep)
        sphere(f"{p}_eari_{side}", 0.09, (0, -0.045, 0.36), (0.7, 0.3, 2.6), m_in, ep)
        rig.setdefault("ears", []).append(ep)
    sphere(f"{p}_tail", 0.15, (0, 0.42, BODY_Z - 0.15), (1, 1, 1), L["m_belly"], hips)
    # two front teeth
    tp = on_head(0, -0.27, 0.0)
    for s in (1, -1):
        sphere(f"{p}_tooth_{s}", 0.03, (s * 0.028, tp[1] + 0.01, tp[2] + 0.02), (0.9, 0.4, 1.3), material("#FFFFFF", 0.3), head, seg=10, rings=6)


def _bear(rig, head, hips, on_head, L):
    _ears_round(rig, head, L["m_body"], L["m_belly"])
    sphere(f"{rig.prefix}_tail", 0.1, (0, 0.42, BODY_Z - 0.2), (1, 1, 1), L["m_body"], hips)


def _cat(rig, head, hips, on_head, L):
    p = rig.prefix
    m_in = material(mix_hex(L["body_c"], "#FF9EC4", 0.6), 0.6)
    for side, s in (("l", 1), ("r", -1)):
        ep = empty(f"{p}_ear_{side}", (s * 0.3, 0.0, HEAD_C + 0.36), head)
        ep.rotation_euler = (0, -s * 0.35, 0)
        cone(f"{p}_earo_{side}", 0.17, 0.32, (0, 0, 0.1), (0, 0, 0), (1, 0.55, 1), L["m_body"], ep, seg=4 * 4)
        cone(f"{p}_eari_{side}", 0.1, 0.22, (0, -0.05, 0.08), (0, 0, 0), (1, 0.3, 1), m_in, ep, seg=16)
        rig.setdefault("ears", []).append(ep)
    m_wh = material("#FFFFFF", 0.4)
    mp = on_head(0, -0.13, 0.0)
    for s in (1, -1):
        for k, ang in enumerate((0.15, -0.1)):
            cylinder(f"{p}_whisk_{s}_{k}", 0.008, 0.32, (s * 0.25, mp[1] + 0.05, mp[2] + ang * 0.4),
                     (0, math.pi / 2 + s * ang, 0), (1, 1, 1), m_wh, head, seg=6)
    tail = empty(f"{p}_tailp", (0, 0.4, BODY_Z - 0.25), hips)
    tube_arc(f"{p}_tail", 0.3, 0.06, math.radians(-90), math.radians(80), (0, 0.3, 0), (0, 0, math.pi / 2),
             L["m_body"], tail, nu=16, nv=10)
    rig["tail"] = tail
    # tabby stripes on head
    for k in (-1, 0, 1):
        sphere(f"{p}_stripe_{k}", 0.05, on_head(k * 0.12, 0.38, 0.0), (0.6, 0.4, 1.6), material(L["detail_c"], 0.6), head, seg=10, rings=6)


def _dog(rig, head, hips, on_head, L):
    p = rig.prefix
    m_ear = material(L["detail_c"], 0.6)
    for side, s in (("l", 1), ("r", -1)):
        ep = empty(f"{p}_ear_{side}", (s * 0.42, 0.04, HEAD_C + 0.22), head)
        ep.rotation_euler = (0, -s * 0.35, 0)
        sphere(f"{p}_earo_{side}", 0.15, (0, 0, -0.2), (0.75, 0.45, 1.75), m_ear, ep)
        rig.setdefault("ears", []).append(ep)
    # eye patch
    sphere(f"{p}_patch", 0.13, on_head(-0.2, 0.08, -0.005), (1, 0.35, 1.1), m_ear, head)
    tail = empty(f"{p}_tailp", (0, 0.4, BODY_Z - 0.15), hips)
    cone(f"{p}_tail", 0.07, 0.38, (0, 0.05, 0.16), (-0.6, 0, 0), (1, 1, 1), L["m_body"], tail, radius2=0.03)
    rig["tail"] = tail


def _duck(rig, head, hips, on_head, L):
    p = rig.prefix
    for k in range(3):
        sphere(f"{p}_tuft_{k}", 0.07, (0.04 * (k - 1), 0.02, HEAD_C + 0.5 + 0.02 * (1 - abs(k - 1))),
               (0.6, 0.6, 1.4), L["m_body"], head, rot=(0, (k - 1) * 0.4, 0), seg=12, rings=8)
    tail = empty(f"{p}_tailp", (0, 0.4, BODY_Z), hips)
    cone(f"{p}_tail", 0.14, 0.3, (0, 0.05, 0.05), (-1.1, 0, 0), (1, 0.5, 1), L["m_body"], tail)
    rig["tail"] = tail


def _elephant(rig, head, hips, on_head, L):
    p = rig.prefix
    m_in = material(L["accent_c"], 0.6)
    for side, s in (("l", 1), ("r", -1)):
        ep = empty(f"{p}_ear_{side}", (s * 0.5, 0.08, HEAD_C + 0.05), head)
        sphere(f"{p}_earo_{side}", 0.36, (s * 0.1, 0, 0), (0.85, 0.16, 1.0), L["m_body"], ep)
        sphere(f"{p}_eari_{side}", 0.26, (s * 0.1, -0.04, 0), (0.8, 0.1, 0.95), m_in, ep)
        rig.setdefault("ears", []).append(ep)
    tail = empty(f"{p}_tailp", (0, 0.45, BODY_Z - 0.1), hips)
    cylinder(f"{p}_tail", 0.03, 0.3, (0, 0.06, -0.12), (0.4, 0, 0), (1, 1, 1), L["m_body"], tail, seg=8)
    rig["tail"] = tail


def _monkey(rig, head, hips, on_head, L):
    p = rig.prefix
    _ears_round(rig, head, L["m_body"], L["m_belly"], r=0.17, x=0.53, z=0.02)
    # face mask (two eye circles merging into the muzzle)
    for s in (1, -1):
        # flush with the head surface so the eyes stay in front of it
        sphere(f"{p}_mask_{s}", 0.17, on_head(s * 0.15, 0.06, -0.035), (1, 0.22, 1.1), L["m_belly"], head)
    tail = empty(f"{p}_tailp", (0, 0.4, BODY_Z - 0.2), hips)
    tube_arc(f"{p}_tail", 0.25, 0.045, math.radians(-90), math.radians(200), (0, 0.25, 0.15), (0, 0, math.pi / 2),
             L["m_body"], tail, nu=24, nv=8)
    rig["tail"] = tail


def _lion(rig, head, hips, on_head, L):
    p = rig.prefix
    m_mane = material(L["accent_c"], 0.8)
    m_mane2 = material(L["detail_c"], 0.8)
    n = 16
    for i in range(n):
        a = 2 * math.pi * i / n
        r = 0.5
        sphere(f"{p}_mane_{i}", 0.2, (r * math.cos(a) * 1.05, 0.12, HEAD_C + r * math.sin(a)), (1, 0.7, 1),
               m_mane if i % 2 else m_mane2, head, seg=14, rings=10)
    _ears_round(rig, head, L["m_body"], L["m_belly"], r=0.11, x=0.33, z=0.38)
    tail = empty(f"{p}_tailp", (0, 0.42, BODY_Z - 0.2), hips)
    cylinder(f"{p}_tail", 0.035, 0.45, (0, 0.18, 0.12), (-0.9, 0, 0), (1, 1, 1), L["m_body"], tail, seg=8)
    sphere(f"{p}_tailtuft", 0.08, (0, 0.36, 0.26), (1, 1, 1.2), m_mane, tail, seg=12, rings=8)
    rig["tail"] = tail


def _giraffe(rig, head, hips, on_head, L):
    p = rig.prefix
    m_spot = material(L["accent_c"], 0.7)
    m_horn = material(L["detail_c"], 0.5)
    for s in (1, -1):
        cylinder(f"{p}_horn_{s}", 0.035, 0.22, (s * 0.14, 0.05, HEAD_C + 0.5), (0, -s * 0.15, 0), (1, 1, 1), m_horn, head, seg=8)
        sphere(f"{p}_hornball_{s}", 0.06, (s * 0.155, 0.05, HEAD_C + 0.62), (1, 1, 1), m_horn, head, seg=12, rings=8)
        ep = empty(f"{p}_ear_{s}", (s * 0.42, 0.05, HEAD_C + 0.28), head)
        ep.rotation_euler = (0, -s * 1.1, 0)
        sphere(f"{p}_earo_{s}", 0.1, (0, 0, 0.08), (0.6, 0.35, 1.4), L["m_body"], ep, seg=12, rings=8)
        rig.setdefault("ears", []).append(ep)
    spots = [(0.3, -0.25, 0.55), (-0.32, -0.2, 0.35), (0.05, -0.43, 0.25), (-0.15, -0.38, 0.62),
             (0.38, 0.05, 0.3), (-0.4, 0.1, 0.55), (0.12, 0.4, 0.5)]
    for i, (x, y, z) in enumerate(spots):
        sphere(f"{p}_spot_{i}", 0.09, (x, y, z), (1, 1, 0.8), m_spot, hips, seg=12, rings=8)
    for i, z in enumerate((0.95, 1.2)):
        sphere(f"{p}_nspot_{i}", 0.06, (0.08 * (-1) ** i, -0.14, z), (1, 0.6, 1), m_spot, hips, seg=12, rings=8)
    tail = empty(f"{p}_tailp", (0, 0.42, BODY_Z - 0.1), hips)
    cylinder(f"{p}_tail", 0.03, 0.35, (0, 0.06, -0.14), (0.4, 0, 0), (1, 1, 1), L["m_body"], tail, seg=8)
    rig["tail"] = tail


def _frog(rig, head, hips, on_head, L):
    p = rig.prefix
    for i, (x, z) in enumerate([(0.3, 0.5), (-0.25, 0.3), (0.1, 0.2)]):
        sphere(f"{p}_spot_{i}", 0.06, (x, 0.3, z), (1, 0.5, 1), material(L["detail_c"], 0.6), hips, seg=10, rings=6)


def _panda(rig, head, hips, on_head, L):
    p = rig.prefix
    m_black = material(L["accent_c"], 0.6)
    _ears_round(rig, head, m_black, m_black, r=0.15, x=0.36, z=0.38)
    for s in (1, -1):
        sphere(f"{p}_eyepatch_{s}", 0.14, on_head(s * 0.2, 0.04, 0.01), (0.85, 0.35, 1.2), m_black, head,
               rot=(0, -s * 0.5, 0))
    sphere(f"{p}_tail", 0.09, (0, 0.42, BODY_Z - 0.2), (1, 1, 1), m_black, hips)


def _girl(rig, head, hips, on_head, L):
    p = rig.prefix
    m_hair = material(L["col"].get("hair", "#5B3A29"), 0.55, coat=0.2)
    sphere(f"{p}_hair", HEAD_R * 1.06, (0, 0.06, HEAD_C + 0.07), (1.04, 0.96, 0.95), m_hair, head, seg=32, rings=16)
    # bangs
    for k in range(5):
        x = (k - 2) * 0.13
        sphere(f"{p}_bang_{k}", 0.12, on_head(x, 0.32 - abs(k - 2) * 0.03, -0.02), (1.1, 0.5, 0.8), m_hair, head, seg=14, rings=8)
    for s in (1, -1):
        pt = empty(f"{p}_pigtail_{s}", (s * 0.52, 0.05, HEAD_C + 0.08), head)
        sphere(f"{p}_pig_{s}", 0.17, (s * 0.08, 0, -0.08), (0.9, 0.9, 1.2), m_hair, pt, seg=16, rings=10)
        sphere(f"{p}_tie_{s}", 0.06, (s * 0.0, 0, 0.06), (1, 1, 1), material(L["detail_c"], 0.4), pt, seg=12, rings=8)
        rig.setdefault("ears", []).append(pt)


def _boy(rig, head, hips, on_head, L):
    p = rig.prefix
    m_hair = material(L["col"].get("hair", "#2A1E17"), 0.55, coat=0.2)
    sphere(f"{p}_hair", HEAD_R * 1.05, (0, 0.07, HEAD_C + 0.1), (1.03, 0.95, 0.86), m_hair, head, seg=32, rings=16)
    for k in range(4):
        x = (k - 1.5) * 0.14
        sphere(f"{p}_fringe_{k}", 0.1, on_head(x, 0.33, -0.02), (1.2, 0.5, 0.7), m_hair, head, rot=(0, 0.3 * (k - 1.5), 0), seg=12, rings=8)
    _ears_round(rig, head, L["m_skin"], material(mix_hex(L["skin_c"], "#C0603A", 0.2), 0.6), r=0.08, x=0.52, z=0.0)


SPECIES_FEATURES = {"bunny": _bunny, "bear": _bear, "cat": _cat, "dog": _dog, "duck": _duck,
                    "elephant": _elephant, "monkey": _monkey, "lion": _lion, "giraffe": _giraffe,
                    "frog": _frog, "panda": _panda, "girl": _girl, "boy": _boy}


# ----------------------------------------------------------------------------- accessories
def _bow(rig, head, hips, on_head, m):
    p = rig.prefix
    x = 0.3
    b = empty(f"{p}_bow", (x, -0.05, HEAD_C + 0.42), head)
    b.rotation_euler = (0, -0.4, 0)
    for s in (1, -1):
        cone(f"{p}_bowwing_{s}", 0.12, 0.2, (s * 0.1, 0, 0), (0, s * math.pi / 2, 0), (1, 0.45, 1), m, b, seg=16)
    sphere(f"{p}_bowknot", 0.055, (0, -0.01, 0), (1, 0.8, 1), m, b, seg=12, rings=8)


def _scarf(rig, head, hips, on_head, m):
    p = rig.prefix
    tube_arc(f"{p}_scarf", 0.33, 0.08, 0, 2 * math.pi, (0, 0, HEAD_PIVOT_Z - 0.02), (0, 0, 0), m, rig.hips, plane="XY", nu=28)
    sphere(f"{p}_scarfend", 0.1, (0.17, -0.33, HEAD_PIVOT_Z - 0.17), (0.75, 0.35, 1.6), m, rig.hips, rot=(0.2, 0, 0.2))


def _collar(rig, head, hips, on_head, m):
    p = rig.prefix
    tube_arc(f"{p}_collar", 0.31, 0.035, 0, 2 * math.pi, (0, 0, HEAD_PIVOT_Z - 0.04), (0, 0, 0), m, rig.hips, plane="XY", nu=28)
    sphere(f"{p}_tag", 0.055, (0, -0.33, HEAD_PIVOT_Z - 0.12), (1, 0.4, 1), material("#FFD43B", 0.2, metallic=0.8), rig.hips, seg=14, rings=8)


def _hat(rig, head, hips, on_head, m):
    p = rig.prefix
    h = empty(f"{p}_hat", (0.12, 0.02, HEAD_C + 0.45), head)
    h.rotation_euler = (0, -0.25, 0)
    from .util import stripe_material
    cone(f"{p}_hatcone", 0.2, 0.42, (0, 0, 0.18), (0, 0, 0), (1, 1, 1), stripe_material("#FFFFFF", "#FFD43B", 10, f"{p}_hatm"), h, seg=24)
    sphere(f"{p}_pompom", 0.07, (0, 0, 0.41), (1, 1, 1), m, h, seg=12, rings=8)


def _cap(rig, head, hips, on_head, m):
    p = rig.prefix
    c = empty(f"{p}_cap", (0, 0.05, HEAD_C + 0.34), head)
    sphere(f"{p}_capdome", HEAD_R * 1.02, (0, 0, 0), (1.04, 1.0, 0.5), m, c, seg=28, rings=14)
    cylinder(f"{p}_capbrim", 0.28, 0.03, (0, -0.42, -0.1), (0.3, 0, 0), (1, 0.85, 1), m, c, seg=24)
    sphere(f"{p}_capbutton", 0.04, (0, 0, HEAD_R * 0.56), (1, 1, 1), material("#FFFFFF", 0.4), c, seg=10, rings=6)


def _crown(rig, head, hips, on_head, m):
    p = rig.prefix
    gold = material("#FFD43B", 0.25, metallic=0.7)
    c = empty(f"{p}_crown", (0, 0.04, HEAD_C + 0.48), head)
    cylinder(f"{p}_crownband", 0.2, 0.1, (0, 0, 0), (0, 0, 0), (1, 1, 1), gold, c, seg=24)
    for i in range(5):
        a = 2 * math.pi * i / 5
        cone(f"{p}_crownpt_{i}", 0.05, 0.14, (0.19 * math.cos(a), 0.19 * math.sin(a), 0.11), (0, 0, 0), (1, 1, 1), gold, c, seg=8)
        sphere(f"{p}_gem_{i}", 0.025, (0.19 * math.cos(a), 0.19 * math.sin(a), 0.19), (1, 1, 1), m, c, seg=8, rings=6)


def _bowtie(rig, head, hips, on_head, m):
    p = rig.prefix
    b = empty(f"{p}_bowtie", (0, -0.36, HEAD_PIVOT_Z - 0.08), rig.hips)
    for s in (1, -1):
        cone(f"{p}_btwing_{s}", 0.1, 0.16, (s * 0.08, 0, 0), (0, s * math.pi / 2, 0), (1, 0.5, 1), m, b, seg=16)
    sphere(f"{p}_btknot", 0.045, (0, -0.01, 0), (1, 0.8, 1), m, b, seg=12, rings=8)


def _flower(rig, head, hips, on_head, m):
    p = rig.prefix
    f = empty(f"{p}_flower", (0.3, -0.12, HEAD_C + 0.36), head)
    f.rotation_euler = (math.pi / 2 - 0.3, 0, -0.4)
    pet = material("#FF8FBF", 0.5)
    for i in range(6):
        a = 2 * math.pi * i / 6
        sphere(f"{p}_petal_{i}", 0.06, (0.07 * math.cos(a), 0.07 * math.sin(a), 0), (1, 1, 0.4), pet, f, seg=10, rings=6)
    sphere(f"{p}_fcenter", 0.045, (0, 0, 0.01), (1, 1, 0.6), material("#FFD43B", 0.4), f, seg=10, rings=6)


def _glasses(rig, head, hips, on_head, m):
    p = rig.prefix
    for s in (1, -1):
        ex, ey, ez = on_head(s * 0.2, 0.06, 0.05)
        tube_arc(f"{p}_lens_{s}", 0.12, 0.014, 0, 2 * math.pi, (ex, ey - 0.02, ez), (0, 0, 0), m, head, nu=24, nv=6)
    bx, by, bz = on_head(0, 0.08, 0.05)
    cylinder(f"{p}_bridge", 0.012, 0.16, (bx, by - 0.02, bz), (0, math.pi / 2, 0), (1, 1, 1), m, head, seg=6)


def _none(*_a, **_k):
    return None


ACCESSORIES = {"bow": _bow, "scarf": _scarf, "collar": _collar, "hat": _hat, "cap": _cap, "crown": _crown,
               "bowtie": _bowtie, "flower": _flower, "glasses": _glasses, "pigtails": _none, "none": _none}


def _fixup_locals():
    """Feature functions receive build_character's locals(); this documents the keys they use."""
    return ("m_body", "m_belly", "m_skin", "accent_c", "detail_c", "body_c", "skin_c", "col")
