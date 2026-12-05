"""Render settings, cinematic lighting rigs and cameras for the prototype."""
from __future__ import annotations

import math

import bpy
from mathutils import Vector

from .mats import hex_rgb


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def render_settings(w, h, samples=32, raytrace=True, fps=24):
    sc = bpy.context.scene
    r = sc.render
    r.engine = "BLENDER_EEVEE"
    r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
    r.fps = fps
    r.film_transparent = False
    e = sc.eevee
    e.taa_render_samples = samples
    e.use_raytracing = raytrace
    try:
        e.ray_tracing_method = "SCREEN"
        e.ray_tracing_options.resolution_scale = "2"
        e.use_fast_gi = True
        e.fast_gi_method = "GLOBAL_ILLUMINATION"
        e.fast_gi_distance = 2.0
    except (AttributeError, TypeError):
        pass
    e.use_shadows = True
    e.shadow_ray_count = 2
    e.shadow_step_count = 6
    e.use_volumetric_shadows = False
    sc.view_settings.view_transform = "AgX"
    for look in ("AgX - Medium High Contrast", "Medium High Contrast", "None"):
        try:
            sc.view_settings.look = look
            break
        except TypeError:
            continue
    sc.view_settings.exposure = 0.0
    r.image_settings.file_format = "PNG"


def world_sky(top="#7FB2E6", horizon="#F4E3C8", strength=1.0):
    w = bpy.data.worlds.new("World")
    bpy.context.scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes["Background"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.5
    ramp.color_ramp.elements[0].color = hex_rgb(horizon)
    ramp.color_ramp.elements[1].position = 0.85
    ramp.color_ramp.elements[1].color = hex_rgb(top)
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = strength
    return w


def area_light(name, loc, target, energy, color="#FFFFFF", size=1.0, shape="DISK"):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = energy
    ld.color = hex_rgb(color)[:3]
    ld.shape = shape
    ld.size = size
    ob = bpy.data.objects.new(name, ld)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = loc
    look_at(ob, target)
    return ob


def sun(name, rot_deg, energy=3.0, color="#FFF1DC", angle=3.0):
    ld = bpy.data.lights.new(name, "SUN")
    ld.energy = energy
    ld.color = hex_rgb(color)[:3]
    ld.angle = math.radians(angle)
    ob = bpy.data.objects.new(name, ld)
    bpy.context.scene.collection.objects.link(ob)
    ob.rotation_euler = [math.radians(a) for a in rot_deg]
    return ob


def look_at(ob, target):
    d = Vector(target) - ob.location
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def camera(name, loc, target, lens=50, dof=None, fstop=2.8):
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.sensor_width = 36
    cd.clip_start = 0.02
    cd.clip_end = 400
    if dof is not None:
        cd.dof.use_dof = True
        cd.dof.focus_distance = dof
        cd.dof.aperture_fstop = fstop
    ob = bpy.data.objects.new(name, cd)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = loc
    look_at(ob, target)
    return ob


def portrait_lights(center, scale=1.0):
    """Classic 3-point portrait rig: warm key high camera-left, cool fill right, warm rim behind."""
    c = Vector(center)
    area_light("Key", c + Vector((-0.9, -1.1, 0.8)) * scale, c, 60 * scale * scale, "#FFE6CC", 0.8 * scale)
    area_light("Fill", c + Vector((1.2, -0.9, 0.1)) * scale, c, 14 * scale * scale, "#CFE0FF", 1.2 * scale)
    area_light("Rim", c + Vector((0.6, 1.0, 0.6)) * scale, c, 55 * scale * scale, "#FFD9A8", 0.5 * scale)
