"""Assemble the complete Lily character (head + face + hair + body + clothes + rig)."""
from __future__ import annotations

import random

import bpy

from . import body as B, lily as L, mats as M


def build_lily(coll=None):
    coll = coll or bpy.context.scene.collection
    skin = M.skin("Lily_skin")
    rig, body = B.build_body(coll, skin)
    head = L.build_head(coll, skin)
    L.mouth_interior(coll, head)
    face = L.build_eyes(coll, head, skin)
    L.build_ears(coll, head, skin)
    hair = L.build_hair(coll, head, random.Random(3))
    head.location = (0, 0.004, B.HEAD_Z)
    bpy.context.view_layer.update()
    B.parent_to_bone(head, rig, "head")
    return {"rig": rig, "body": body, "head": head, "face": face, "hair": hair}
