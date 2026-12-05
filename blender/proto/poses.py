"""Pose helpers working in world terms (armature space), so poses read naturally:
aim a bone along a direction, or rotate it about a world axis through its head."""
from __future__ import annotations

import math

import bpy
from mathutils import Matrix, Quaternion, Vector

ORDER = ["root", "pelvis", "spine", "chest", "neck", "head",
         "upperarm.L", "forearm.L", "hand.L", "fingers.L", "upperarm.R", "forearm.R", "hand.R", "fingers.R",
         "thigh.L", "shin.L", "foot.L", "thigh.R", "shin.R", "foot.R"]


def clear(rig):
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)
    bpy.context.view_layer.update()


def aim(rig, bone, direction, twist=0.0):
    """Point the bone's Y axis along direction (armature space)."""
    pb = rig.pose.bones[bone]
    bpy.context.view_layer.update()
    m = pb.matrix.copy()
    cur = (m.to_3x3() @ Vector((0, 1, 0))).normalized()
    q = cur.rotation_difference(Vector(direction).normalized())
    if twist:
        q = Quaternion(Vector(direction).normalized(), twist) @ q
    head = m.translation.copy()
    pb.matrix = Matrix.Translation(head) @ q.to_matrix().to_4x4() @ Matrix.Translation(-head) @ m
    bpy.context.view_layer.update()


def turn(rig, bone, axis, angle):
    """Rotate a bone (and its children) about a world axis through its head."""
    pb = rig.pose.bones[bone]
    bpy.context.view_layer.update()
    m = pb.matrix.copy()
    head = m.translation.copy()
    q = Quaternion(Vector(axis).normalized(), angle)
    pb.matrix = Matrix.Translation(head) @ q.to_matrix().to_4x4() @ Matrix.Translation(-head) @ m
    bpy.context.view_layer.update()


def key_all(rig, frame):
    for pb in rig.pose.bones:
        pb.keyframe_insert("rotation_quaternion", frame=frame)
        pb.keyframe_insert("location", frame=frame)


def rest_pose(lily, frame=None):
    """Relaxed standing pose: arms down by the sides, soft elbows and fingers."""
    rig = lily["rig"]
    clear(rig)
    for s in (1, -1):
        side = "L" if s > 0 else "R"
        aim(rig, f"upperarm.{side}", (s * 0.22, 0.02, -1.0))
        aim(rig, f"forearm.{side}", (s * 0.12, -0.22, -1.0))
        aim(rig, f"hand.{side}", (s * 0.06, -0.15, -1.0))
        aim(rig, f"fingers.{side}", (s * 0.02, -0.35, -1.0))
    if frame is not None:
        key_all(rig, frame)


REST_DIRS = {}
for _s, _side in ((1, "L"), (-1, "R")):
    REST_DIRS[f"upperarm.{_side}"] = (_s * 0.22, 0.02, -1.0)
    REST_DIRS[f"forearm.{_side}"] = (_s * 0.12, -0.22, -1.0)
    REST_DIRS[f"hand.{_side}"] = (_s * 0.06, -0.15, -1.0)
    REST_DIRS[f"fingers.{_side}"] = (_s * 0.02, -0.35, -1.0)


def lerp_dir(a, b, t):
    from mathutils import Vector as V
    v = V(a).normalized().lerp(V(b).normalized(), t)
    return v if v.length > 1e-6 else V(a)


def arms(rig, overrides=None, weight=1.0):
    """Aim both arms: rest pose blended towards overrides {bone: dir} by weight."""
    overrides = overrides or {}
    for side in ("L", "R"):
        for part in ("upperarm", "forearm", "hand", "fingers"):
            b = f"{part}.{side}"
            d = REST_DIRS[b]
            if b in overrides:
                d = lerp_dir(d, overrides[b], weight)
            aim(rig, b, d)
