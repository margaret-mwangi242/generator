"""Shared benchmark configuration helpers (operate on the open scene in memory; nothing is saved).
Set bench_cfg.frames to the frames under test before using cull()."""
import bpy

frames = []
sc = bpy.context.scene
e = sc.eevee
gr = bpy.data.objects.get("Garden_ground")


def grass_mod():
    return next(m for m in gr.modifiers if m.type == "PARTICLE_SYSTEM" and "Grass" in m.name)


BASE = dict(samples=e.taa_render_samples, rays=e.shadow_ray_count, steps=e.shadow_step_count,
            shres=getattr(e, "shadow_resolution_scale", 1.0), rt=e.use_raytracing,
            res=(sc.render.resolution_x, sc.render.resolution_y), engine=sc.render.engine,
            rts=e.ray_tracing_options.resolution_scale)
GV = gr.vertex_groups["grass"]
GRASS_W = {v.index: next((g.weight for g in v.groups if g.group == GV.index), 0.0) for v in gr.data.vertices}
GRASS_COUNT = grass_mod().particle_system.settings.count
_lod_on = [False]


def lod(on):
    """Distant-grass level of detail: thin the grass beyond ~6 m from the acting area (where a clump
    covers a few pixels), keeping the near density identical (count scaled by the remaining weight)."""
    if on == _lod_on[0]:
        return
    ps = grass_mod().particle_system.settings
    tot_old = tot_new = 0.0
    for v in gr.data.vertices:
        w = GRASS_W[v.index]
        if on:
            d = ((v.co.x - 0.5) ** 2 + ((v.co.y - 0.8) * 1.4) ** 2) ** 0.5
            k = 1.0 if d < 6 else max(0.12, (6.0 / d) ** 3)
            w2 = w * k
        else:
            w2 = w
        GV.add([v.index], w2, "REPLACE")
        tot_old += w
        tot_new += w2
    ps.count = int(GRASS_COUNT * (tot_new / tot_old)) if on else GRASS_COUNT
    _lod_on[0] = on
    print(f"@@LOD {on} grass count {ps.count}", flush=True)


_cull_on = [False]


def cull(on):
    """Camera culling: no grass where no camera of these frames can see it (+25% frame margin so shadows
    and edges stay intact). Count scaled so the visible density is unchanged."""
    from bpy_extras.object_utils import world_to_camera_view
    if on == _cull_on[0]:
        return
    ps = grass_mod().particle_system.settings
    if not on:
        for v in gr.data.vertices:
            GV.add([v.index], GRASS_W[v.index], "REPLACE")
        ps.count = GRASS_COUNT
        _cull_on[0] = False
        return
    vis = set()
    mw = gr.matrix_world
    for f in frames:
        sc.frame_set(f)
        cam = sc.camera
        for v in gr.data.vertices:
            if v.index in vis:
                continue
            c = world_to_camera_view(sc, cam, mw @ v.co)
            if c.z > 0 and -0.25 < c.x < 1.25 and -0.25 < c.y < 1.25:
                vis.add(v.index)
    tot_old = tot_new = 0.0
    for v in gr.data.vertices:
        try:
            w = GV.weight(v.index)                 # combines with LOD if that is already applied
        except RuntimeError:
            w = 0.0
        w2 = w if v.index in vis else 0.0
        GV.add([v.index], w2, "REPLACE")
        tot_old += w
        tot_new += w2
    ps.count = int(ps.count * tot_new / tot_old)
    _cull_on[0] = True
    print(f"@@CULL grass count {ps.count}", flush=True)


def grass_low(on):
    """Lower-poly grass clump (Decimate), to measure how sensitive the cost is to blade geometry."""
    ob = bpy.data.objects["GrassClump"]
    m = ob.modifiers.get("BenchLow")
    if on and m is None:
        m = ob.modifiers.new("BenchLow", "DECIMATE")
        m.ratio = 0.5
    elif not on and m is not None:
        ob.modifiers.remove(m)


def compositor_denoise(on):
    """Eevee has no built-in denoiser: OpenImageDenoise via the compositor (Blender 5 node-group API)."""
    if not on:
        sc.render.use_compositing = False
        return
    ng = bpy.data.node_groups.get("BenchDenoise")
    if ng is None:
        ng = bpy.data.node_groups.new("BenchDenoise", "CompositorNodeTree")
        rl = ng.nodes.new("CompositorNodeRLayers")
        dn = ng.nodes.new("CompositorNodeDenoise")
        try:
            dn.prefilter = "ACCURATE"
        except Exception:  # noqa: BLE001
            pass
        ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        go = ng.nodes.new("NodeGroupOutput")
        ng.links.new(rl.outputs["Image"], dn.inputs["Image"])
        ng.links.new(dn.outputs["Image"], go.inputs[0])
    sc.compositing_node_group = ng
    sc.render.use_compositing = True


def cycles(samples):
    sc.render.engine = "CYCLES"
    c = sc.cycles
    c.device = "CPU"
    c.samples = samples
    c.use_adaptive_sampling = True
    c.adaptive_threshold = 0.03
    c.use_denoising = True
    c.denoiser = "OPENIMAGEDENOISE"
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces = 4, 2, 2, 4
    c.transparent_max_bounces = 4
    c.use_fast_gi = False
    sc.render.use_persistent_data = True


_pseed = [None]


def reset():
    e.taa_render_samples = BASE["samples"]
    e.shadow_ray_count, e.shadow_step_count = BASE["rays"], BASE["steps"]
    if hasattr(e, "shadow_resolution_scale"):
        e.shadow_resolution_scale = BASE["shres"]
    e.use_raytracing = BASE["rt"]
    e.ray_tracing_options.resolution_scale = BASE["rts"]
    sc.render.resolution_x, sc.render.resolution_y = BASE["res"]
    sc.render.engine = BASE["engine"]
    compositor_denoise(False)
    if _cull_on[0]:
        cull(False)
        _lod_on[0] = False
    lod(False)
    grass_low(False)
    gn_grass(False)
    bpy.data.objects["GrassClump"].modifiers["Wind"].show_render = True
    grass_mod().show_render = True
    if _pseed[0] is not None:
        grass_mod().particle_system.seed = _pseed[0]
    bpy.data.objects["GrassClump"].visible_shadow = True


def apply(cfg):
    reset()
    for part in cfg.split("+"):
        if part.startswith("s") and part[1:].isdigit():
            e.taa_render_samples = int(part[1:])
        elif part == "shlo":
            e.shadow_ray_count, e.shadow_step_count = 1, 4
            if hasattr(e, "shadow_resolution_scale"):
                e.shadow_resolution_scale = 0.5
        elif part == "grassnoshadow":
            bpy.data.objects["GrassClump"].visible_shadow = False
        elif part == "nograss":
            grass_mod().show_render = False
        elif part == "nort":
            e.use_raytracing = False
        elif part == "r360":
            sc.render.resolution_x, sc.render.resolution_y = 640, 360
        elif part == "r1080":
            sc.render.resolution_x, sc.render.resolution_y = 1920, 1080
        elif part == "lod":
            lod(True)
        elif part == "cull":
            cull(True)
        elif part == "grasslow":
            grass_low(True)
        elif part == "nowind":
            bpy.data.objects["GrassClump"].modifiers["Wind"].show_render = False
        elif part in ("gn", "gncull", "gnlod", "gncl", "gnreal", "gnclreal"):
            gn_grass(True, use_cull=part in ("gncull", "gncl", "gnclreal"), use_lod=part in ("gnlod", "gncl", "gnclreal"),
                     realize=part in ("gnreal", "gnclreal"))
        elif part.startswith("pseed"):           # same particle grass, different random layout (calibration)
            ps = grass_mod().particle_system
            if _pseed[0] is None:
                _pseed[0] = ps.seed
            ps.seed = int(part[5:])
        elif part == "dn":
            compositor_denoise(True)
        elif part == "rt4":
            e.ray_tracing_options.resolution_scale = "4"
        elif part.startswith("cyc"):
            cycles(int(part[3:]))
        elif part != "base":
            raise SystemExit(f"unknown config part {part}")


# ----------------------------------------------------------------------------- Geometry Nodes grass
def _gn_tree(density, d0=8.0, kmin=0.15):
    """Grass as Geometry Nodes: identical distribution every frame (fixed seed), with optional
    per-frame camera culling (active camera, +15 % frustum and +0.6 m margin for shadows/edges) and
    optional distance thinning (stable per-point random value, survivors scaled up to keep coverage)."""
    ng = bpy.data.node_groups.get("BenchGNGrass")
    if ng:
        return ng
    ng = bpy.data.node_groups.new("BenchGNGrass", "GeometryNodeTree")
    io = ng.interface
    io.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    io.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes, ng.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")
    sw = {}
    for nm in ("CULL", "LOD", "REAL"):                      # switches, toggled from Python
        b = N.new("FunctionNodeInputBool")
        b.name = nm
        sw[nm] = b.outputs[0]

    def math(op, a, b=None, kind="ShaderNodeMath"):
        m = N.new(kind)
        m.operation = op
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                m.inputs[i].default_value = v
            else:
                L.new(v, m.inputs[i])
        return m.outputs[0]

    def boolop(op, a, b=None):
        m = N.new("FunctionNodeBooleanMath")
        m.operation = op
        L.new(a, m.inputs[0])
        if b is not None:
            L.new(b, m.inputs[1])
        return m.outputs[0]

    def cmp(op, a, b):
        c = N.new("FunctionNodeCompare")
        c.data_type, c.operation = "FLOAT", op
        for i, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                c.inputs[i].default_value = v
            else:
                L.new(v, c.inputs[i])
        return c.outputs[0]

    na = N.new("GeometryNodeInputNamedAttribute")
    na.data_type = "FLOAT"
    na.inputs["Name"].default_value = "grass"
    dist = N.new("GeometryNodeDistributePointsOnFaces")
    dist.distribute_method = "RANDOM"
    dist.inputs["Seed"].default_value = 3
    L.new(gi.outputs["Geometry"], dist.inputs["Mesh"])
    L.new(math("MULTIPLY", na.outputs["Attribute"], density), dist.inputs["Density"])
    # camera space position
    acam = N.new("GeometryNodeInputActiveCamera")
    oi = N.new("GeometryNodeObjectInfo")
    oi.transform_space = "RELATIVE"
    L.new(acam.outputs[0], oi.inputs["Object"])
    inv = N.new("FunctionNodeInvertMatrix")
    L.new(oi.outputs["Transform"], inv.inputs[0])
    tp = N.new("FunctionNodeTransformPoint")
    L.new(N.new("GeometryNodeInputPosition").outputs[0], tp.inputs["Vector"])
    L.new(inv.outputs[0], tp.inputs["Transform"])
    sep = N.new("ShaderNodeSeparateXYZ")
    L.new(tp.outputs[0], sep.inputs[0])
    depth = math("MULTIPLY", sep.outputs["Z"], -1.0)
    ci = N.new("GeometryNodeCameraInfo")
    L.new(acam.outputs[0], ci.inputs["Camera"])
    sensor = ci.outputs["Sensor"]
    if sensor.type == "VECTOR":
        ss = N.new("ShaderNodeSeparateXYZ")
        L.new(sensor, ss.inputs[0])
        sensor = ss.outputs["X"]
    tan_x = math("DIVIDE", math("MULTIPLY", sensor, 0.5), ci.outputs["Focal Length"])
    aspect = sc.render.resolution_y / sc.render.resolution_x
    lim_x = math("ADD", math("MULTIPLY", math("MULTIPLY", depth, tan_x), 1.15), 0.6)
    lim_y = math("ADD", math("MULTIPLY", math("MULTIPLY", math("MULTIPLY", depth, tan_x), aspect), 1.15), 0.6)
    in_x = cmp("LESS_THAN", math("ABSOLUTE", sep.outputs["X"]), lim_x)
    in_y = cmp("LESS_THAN", math("ABSOLUTE", sep.outputs["Y"]), lim_y)
    front = cmp("GREATER_THAN", depth, -0.6)
    vis = boolop("AND", boolop("AND", in_x, in_y), front)
    keep_cull = boolop("OR", vis, boolop("NOT", sw["CULL"]))
    # distance thinning
    dlen = N.new("ShaderNodeVectorMath")
    dlen.operation = "LENGTH"
    L.new(tp.outputs[0], dlen.inputs[0])
    ratio = math("DIVIDE", d0, math("MAXIMUM", dlen.outputs["Value"], 0.01))
    keep_p = math("MINIMUM", math("MAXIMUM", math("POWER", ratio, 2.0), kmin), 1.0)
    rv = N.new("FunctionNodeRandomValue")
    rv.data_type = "FLOAT"
    rv.inputs["Seed"].default_value = 17
    lod_keep = cmp("LESS_THAN", rv.outputs[0], keep_p)
    keep_lod = boolop("OR", lod_keep, boolop("NOT", sw["LOD"]))
    keep = boolop("AND", keep_cull, keep_lod)
    dg = N.new("GeometryNodeDeleteGeometry")
    dg.domain = "POINT"
    L.new(dist.outputs["Points"], dg.inputs["Geometry"])
    L.new(boolop("NOT", keep), dg.inputs["Selection"])
    # instances: +X along the surface normal (as the particle system did), random spin about it,
    # size = 1.5 * (1 - 0.5 * rand), LOD survivors scaled by min(2, sqrt(1/keep_p))
    clump = N.new("GeometryNodeObjectInfo")
    clump.inputs["Object"].default_value = bpy.data.objects["GrassClump"]
    clump.inputs["As Instance"].default_value = True
    iop = N.new("GeometryNodeInstanceOnPoints")
    L.new(dg.outputs[0], iop.inputs["Points"])
    L.new(clump.outputs["Geometry"], iop.inputs["Instance"])
    al = N.new("FunctionNodeAlignRotationToVector")
    al.axis = "Y"                                          # the particle system stands clumps on local Y
    L.new(dist.outputs["Normal"], al.inputs["Vector"])
    spin_r = N.new("FunctionNodeRandomValue")
    spin_r.data_type = "FLOAT"
    spin_r.inputs["Min"].default_value, spin_r.inputs["Max"].default_value = 0.0, 6.2832
    spin_r.inputs["Seed"].default_value = 5
    aa = N.new("FunctionNodeAxisAngleToRotation")
    aa.inputs["Axis"].default_value = (0.0, 1.0, 0.0)
    L.new(spin_r.outputs[0], aa.inputs["Angle"])
    rr = N.new("FunctionNodeRotateRotation")
    rr.rotation_space = "LOCAL"
    L.new(al.outputs[0], rr.inputs["Rotation"])
    L.new(aa.outputs[0], rr.inputs["Rotate By"])
    tilt_r = N.new("FunctionNodeRandomValue")               # random tilt (particles: rotation_factor_random 0.15)
    tilt_r.data_type = "FLOAT_VECTOR"
    tilt_r.inputs["Min"].default_value = (-0.4, 0.0, -0.4)
    tilt_r.inputs["Max"].default_value = (0.4, 0.0, 0.4)
    tilt_r.inputs["Seed"].default_value = 11
    te = N.new("FunctionNodeEulerToRotation")
    L.new(tilt_r.outputs[0], te.inputs[0])
    rt = N.new("FunctionNodeRotateRotation")
    rt.rotation_space = "LOCAL"
    L.new(rr.outputs[0], rt.inputs["Rotation"])
    L.new(te.outputs[0], rt.inputs["Rotate By"])
    L.new(rt.outputs[0], iop.inputs["Rotation"])
    size_r = N.new("FunctionNodeRandomValue")
    size_r.data_type = "FLOAT"
    size_r.inputs["Seed"].default_value = 9
    size = math("MULTIPLY", math("SUBTRACT", 1.0, math("MULTIPLY", size_r.outputs[0], 0.5)), 1.5)
    comp = math("MINIMUM", math("SQRT", math("DIVIDE", 1.0, keep_p)), 2.0)
    lodf = math("ADD", 1.0, math("MULTIPLY", sw["LOD"], math("SUBTRACT", comp, 1.0)))
    L.new(math("MULTIPLY", size, lodf), iop.inputs["Scale"])
    real = N.new("GeometryNodeRealizeInstances")          # optional: one merged mesh instead of instances
    L.new(iop.outputs[0], real.inputs["Geometry"])
    L.new(sw["REAL"], real.inputs["Selection"])
    L.new(real.outputs[0], go.inputs[0])                   # instances only (the ground renders itself)
    return ng


def gn_grass(on, use_cull=False, use_lod=False, realize=False):
    """GN grass lives on its own object sharing the ground mesh (so the flower particles are untouched)."""
    gob = bpy.data.objects.get("BenchGNGrass")
    m = gob.modifiers.get("BenchGNGrass") if gob else None
    if not on:
        if gob:
            gob.hide_render = gob.hide_viewport = True
        grass_mod().show_render = grass_mod().show_viewport = True
        return
    if gob is None:
        gob = bpy.data.objects.new("BenchGNGrass", gr.data)
        for vg in gr.vertex_groups:                          # same names/order -> same weights (stored on the mesh)
            if vg.name not in gob.vertex_groups:
                gob.vertex_groups.new(name=vg.name)
        gob.matrix_world = gr.matrix_world.copy()
        sc.collection.objects.link(gob)
    gob.hide_render = gob.hide_viewport = False
    if m is None:
        # density so the expected count equals the particle system's 110 000 on the same weight map
        tot = 0.0
        for p in gr.data.polygons:
            tot += p.area * sum(GRASS_W[i] for i in p.vertices) / len(p.vertices)
        ng = _gn_tree(GRASS_COUNT / tot)
        m = gob.modifiers.new("BenchGNGrass", "NODES")
        m.node_group = ng
    nodes = m.node_group.nodes
    nodes["CULL"].boolean, nodes["LOD"].boolean, nodes["REAL"].boolean = bool(use_cull), bool(use_lod), bool(realize)
    grass_mod().show_render = grass_mod().show_viewport = False
    gob.update_tag()


def gn_count(frame):
    sc.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    return sum(1 for i in dg.object_instances if i.is_instance and i.object.original.name == "GrassClump")
