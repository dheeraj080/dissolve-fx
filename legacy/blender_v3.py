bl_info = {
    "name": "Pixel Sort & Point Cloud Dissolve",
    "author": "Gemini, rebuilt with Claude",
    "version": (3, 1, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar (N) > Dissolve FX",
    "description": "Vertical pixel-sort streaks, rising dust and glow for any mesh model",
    "category": "Object",
}

import math
import bpy
import bmesh
from mathutils import Vector

# ---------------------------------------------------------------- colours
# Each stop: (position, "#hex"). 0 = base of model, ~0.55 = top of model, 1 = top of dust.
PRESETS = {
    "REFERENCE": {
        "streak": [(0.0, "#ffd2c4"), (0.08, "#ff6a2a"), (0.20, "#ff8a55"), (0.28, "#24358f"),
                   (0.44, "#4059c4"), (0.62, "#8d93d8"), (0.85, "#e0a6a8")],
        "model": [(0.0, "#ff9a70"), (0.16, "#8a3d4c"), (0.32, "#171d48"), (0.50, "#111a4a"),
                  (1.0, "#2c3f96")],
        "background": "#e4e4ec", "glow": "#ff7a50", "dust": "#1d2f8f",
    },
    "CYBER": {
        "streak": [(0.0, "#c9f6ff"), (0.18, "#00d5ff"), (0.45, "#2a1b6e"), (0.68, "#b32ad6"),
                   (1.0, "#ff8fd0")],
        "model": [(0.0, "#48cfe6"), (0.3, "#10143a"), (1.0, "#4a1d72")],
        "background": "#07070f", "glow": "#00bfff", "dust": "#5fd8ff",
    },
    "EMERALD": {
        "streak": [(0.0, "#fff0c2"), (0.2, "#f2a900"), (0.45, "#0b4a43"), (0.7, "#1f9d86"),
                   (1.0, "#a8ddcd")],
        "model": [(0.0, "#e0a530"), (0.3, "#08231f"), (1.0, "#156354")],
        "background": "#ecebe4", "glow": "#f2b530", "dust": "#0e5e55",
    },
    "MONO": {
        "streak": [(0.0, "#c8c8cc"), (0.45, "#16161a"), (1.0, "#8a8a90")],
        "model": [(0.0, "#a0a0a6"), (0.35, "#101014"), (1.0, "#3a3a42")],
        "background": "#eeeeee", "glow": "#999999", "dust": "#1a1a20",
    },
}

# (node name, label, default)
GEO_CONTROLS = [
    ("streaks", "Streak Count", 14000.0),
    ("width", "Streak Width", 1.0),
    ("spacing", "Column Spacing", 1.0),
    ("up", "Length Up", 0.28),
    ("down", "Length Down", 0.70),
    ("split", "Up / Down Split (0-1)", 0.45),
    ("dust", "Dust Count", 36000.0),
    ("dust_size", "Dust Size", 1.25),
    ("rise", "Dust Height", 0.45),
    ("sparks", "Spark Count", 500.0),
    ("erosion", "Erode Model Top (0-1)", 0.0),
    ("seed", "Random Seed", 1.0),
]
MAT_CONTROLS = [
    ("opacity", "Streak Opacity", 0.75),
    ("bright", "Brightness", 1.0),
    ("fade", "Bottom Mist Height", 0.42),
]


def linear(hex_code):
    def conv(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return tuple(conv(int(hex_code[i:i + 2], 16) / 255) for i in (1, 3, 5)) + (1.0,)


def set_ramp(node, stops):
    elements = node.color_ramp.elements
    while len(elements) > 1:
        elements.remove(elements[-1])
    elements[0].position = stops[0][0]
    elements[0].color = linear(stops[0][1])
    for position, color in stops[1:]:
        elements.new(position).color = linear(color)


# ---------------------------------------------------------------- node helpers
class Tree:
    def __init__(self, tree):
        self.tree = tree

    def node(self, kind, inputs=None, **props):
        n = self.tree.nodes.new(kind)
        for key, value in props.items():
            setattr(n, key, value)
        for key, value in (inputs or {}).items():
            sockets = [s for s in n.inputs if s.enabled]
            socket = sockets[key] if isinstance(key, int) else next(s for s in sockets if s.name == key)
            if isinstance(value, bpy.types.NodeSocket):
                self.tree.links.new(value, socket)
            else:
                socket.default_value = value
        return n

    def out(self, kind, inputs=None, output=0, **props):
        n = self.node(kind, inputs, **props)
        return [s for s in n.outputs if s.enabled][output]

    def math(self, op, a, b=0.0):
        return self.out("ShaderNodeMath", {0: a, 1: b}, operation=op)

    def value(self, name, label, default):
        n = self.node("ShaderNodeValue", name=name, label=label)
        n.outputs[0].default_value = default
        return n.outputs[0]

    def arrange(self):
        """Lay nodes out in columns so the tree is readable."""
        depth, rows = {}, {}

        def level(n):
            if n not in depth:
                depth[n] = 0
                depth[n] = max((level(l.from_node) + 1 for s in n.inputs for l in s.links), default=0)
            return depth[n]

        for n in self.tree.nodes:
            d = level(n)
            rows[d] = rows.get(d, 0) + 1
            n.location = (d * 220, -rows[d] * 180)


# ---------------------------------------------------------------- materials
def new_material(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.node_tree.nodes.clear()
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'DITHERED'
    return mat, Tree(mat.node_tree)


def finish_material(t, color, alpha):
    emission = t.out("ShaderNodeEmission", {"Color": color})
    clear = t.out("ShaderNodeBsdfTransparent")
    mix = t.out("ShaderNodeMixShader", {0: alpha, 1: clear, 2: emission})
    t.node("ShaderNodeOutputMaterial", {"Surface": mix})
    t.arrange()


def make_material(name, is_model, zmin, height):
    mat, t = new_material(name)
    position = t.out("ShaderNodeNewGeometry", output=0)
    z = t.out("ShaderNodeSeparateXYZ", {0: position}, output=2)
    local = t.math('DIVIDE', t.math('SUBTRACT', z, zmin), height)  # 0..1 over the model
    ramp = t.node("ShaderNodeValToRGB", {0: t.math('DIVIDE', local, 1.85)},
                  name="ramp", label="Model Colours" if is_model else "Streak Colours")

    bright = t.value("bright", "Brightness", 1.0)
    fade = t.value("fade", "Bottom Mist Height", 0.42)
    # 0 just below the base, 1 above the mist
    mist = t.out("ShaderNodeMapRange",
                 {"Value": local, "From Min": -0.12, "From Max": fade},
                 interpolation_type='SMOOTHSTEP')

    if is_model:
        # Built-in shading, so no lamps are needed and details stay readable
        normal = t.out("ShaderNodeNewGeometry", output=1)
        light = t.out("ShaderNodeVectorMath", {0: normal, 1: Vector((-0.45, -0.7, 0.55)).normalized()},
                      operation='DOT_PRODUCT')
        shade = t.math('ADD', t.math('MULTIPLY', t.math('MAXIMUM', light, 0.0), 1.3), 0.45)
        strength = t.math('MULTIPLY', shade, bright)
        alpha = mist
    else:
        strength = bright
        along = t.out("ShaderNodeAttribute", output=2, attribute_name="fx_t")
        tail = t.math('POWER', t.math('SUBTRACT', 1.0, along), 0.8)
        opacity = t.value("opacity", "Streak Opacity", 0.75)
        kind = t.out("ShaderNodeAttribute", output=2, attribute_name="fx_dot")
        body = t.math('MULTIPLY', tail, opacity)
        body = t.math('MAXIMUM', body, kind)  # dots stay solid
        alpha = t.math('MULTIPLY', body, mist)

    ramp_color = ramp.outputs["Color"]
    if not is_model:
        # Dust keeps a deep, readable colour instead of following the streak ramp
        dust_rgb = t.node("ShaderNodeRGB", name="dust_color", label="Dust Colour")
        dust_rgb.outputs[0].default_value = linear(PRESETS["REFERENCE"]["dust"])
        dust = t.out("ShaderNodeAttribute", output=2, attribute_name="fx_dust")
        ramp_color = t.out("ShaderNodeMix",
                           {"Factor": dust, "A": ramp_color, "B": dust_rgb.outputs[0]},
                           data_type='RGBA')

    color = t.out("ShaderNodeVectorMath", {0: ramp_color, "Scale": strength},
                  operation='SCALE')
    spark = t.out("ShaderNodeAttribute", output=2, attribute_name="fx_spark")
    color = t.out("ShaderNodeMix", {"Factor": spark, "A": color, "B": (1.0, 0.72, 0.5, 1.0)},
                  data_type='RGBA')
    finish_material(t, color, alpha)
    return mat


def make_glow(name, center, sx, sy, z, color):
    mat, t = new_material(name)
    uv = t.out("ShaderNodeTexCoord", output=0)  # generated: 0..1 across the plane
    offset = t.out("ShaderNodeVectorMath", {0: uv, 1: (0.5, 0.5, 0.0)}, operation='SUBTRACT')
    flat = t.out("ShaderNodeVectorMath", {0: offset, 1: (2.0, 2.0, 0.0)}, operation='MULTIPLY')
    radius = t.out("ShaderNodeVectorMath", {0: flat}, operation='LENGTH')
    falloff = t.math('POWER', t.math('MAXIMUM', t.math('SUBTRACT', 1.0, radius), 0.0), 1.6)
    strength = t.value("glow", "Floor Glow", 1.0)
    rgb = t.node("ShaderNodeRGB", name="color", label="Glow Colour")
    rgb.outputs[0].default_value = linear(color)
    finish_material(t, rgb.outputs[0], t.math('MULTIPLY', falloff, strength))

    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(-sx, -sy, 0), (sx, -sy, 0), (sx, sy, 0), (-sx, sy, 0)], [], [(0, 1, 2, 3)])
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = (center.x, center.y, z)
    return obj


# ---------------------------------------------------------------- geometry
def build_tree(name, collection, info, solid_mat, streak_mat):
    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    ng.is_modifier = True
    ng.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    t = Tree(ng)
    v = {key: t.value(key, label, default) for key, label, default in GEO_CONTROLS}
    size, height, zmin, area = info["size"], info["height"], info["zmin"], info["area"]

    source = t.out("GeometryNodeCollectionInfo", {"Collection": collection},
                   transform_space='RELATIVE')
    mesh = t.out("GeometryNodeRealizeInstances", {0: source})

    def position():
        return t.out("GeometryNodeInputPosition")

    def local_height():
        z = t.out("ShaderNodeSeparateXYZ", {0: position()}, output=2)
        return t.math('DIVIDE', t.math('SUBTRACT', z, zmin), height)

    def random(low, high, salt):
        return t.out("FunctionNodeRandomValue",
                     {"Min": low, "Max": high, "Seed": t.math('ADD', v["seed"], salt)},
                     data_type='FLOAT')

    def store(geo, attr, value, domain='POINT'):
        return t.out("GeometryNodeStoreNamedAttribute",
                     {"Geometry": geo, "Name": attr, "Value": value},
                     data_type='FLOAT', domain=domain)

    def scatter(count, salt):
        density = t.math('DIVIDE', count, area)
        points = t.out("GeometryNodeDistributePointsOnFaces",
                       {"Mesh": mesh, "Density": density, "Seed": t.math('ADD', v["seed"], salt)})
        # Snap X/Y onto a grid: this gives the aligned "pixel column" look
        cell = t.math('MULTIPLY', v["spacing"], size * 0.011)
        step = t.out("ShaderNodeCombineXYZ", {0: cell, 1: cell, 2: size * 0.0005})
        snapped = t.out("ShaderNodeVectorMath", {0: position(), 1: step}, operation='SNAP')
        return t.out("GeometryNodeSetPosition", {"Geometry": points, "Position": snapped})

    def select(geo, keep):
        return t.out("GeometryNodeSeparateGeometry", {"Geometry": geo, "Selection": keep},
                     domain='POINT')

    def instance(points, shape, scale):
        inst = t.out("GeometryNodeInstanceOnPoints",
                     {"Points": points, "Instance": shape, "Scale": scale})
        return t.out("GeometryNodeRealizeInstances", {0: inst})

    # Unit box from z=0 to z=1; fx_t fades it from base to tip
    cube = t.out("GeometryNodeMeshCube", {"Size": (1.0, 1.0, 1.0)})
    box = t.out("GeometryNodeTransform", {"Geometry": cube, "Translation": (0.0, 0.0, 0.5)})
    box = store(box, "fx_t", t.out("ShaderNodeSeparateXYZ", {0: position()}, output=2))

    # --- streaks
    points = scatter(v["streaks"], 0.0)
    above = t.out("FunctionNodeCompare", {0: local_height(), 1: v["split"]},
                  data_type='FLOAT', operation='GREATER_THAN')
    width = t.math('MULTIPLY', v["width"], size * 0.0032)
    streaks = []
    for upward, salt in ((True, 11.0), (False, 23.0)):
        keep = above if upward else t.out("FunctionNodeBooleanMath", {0: above}, operation='NOT')
        chosen = select(points, keep)
        r = t.math('POWER', random(0.0, 1.0, salt), 1.6 if upward else 0.7)
        length = t.math('MULTIPLY', t.math('MULTIPLY', r, v["up" if upward else "down"]), height)
        if not upward:  # do not run far below the floor
            room = t.math('MULTIPLY', t.math('ADD', local_height(), 0.12), height)
            length = t.math('MULTIPLY', t.math('MINIMUM', length, room), -1.0)
        scale = t.out("ShaderNodeCombineXYZ", {0: width, 1: width, 2: length})
        streaks.append(instance(chosen, box, scale))

    # --- dust and sparks
    ball = t.out("GeometryNodeMeshIcoSphere", {"Radius": 1.0, "Subdivisions": 1})
    dot = t.math('MULTIPLY', v["dust_size"], size * 0.0027)

    top = select(scatter(v["dust"], 37.0), above)
    lift = t.math('POWER', random(0.0, 1.0, 41.0), 1.3)
    offset = t.math('MULTIPLY', t.math('MULTIPLY', lift, v["rise"]), height)
    top = t.out("GeometryNodeSetPosition",
                {"Geometry": top, "Offset": t.out("ShaderNodeCombineXYZ", {2: offset})})
    radius = t.math('MULTIPLY', t.math('MULTIPLY', dot, random(0.4, 1.2, 43.0)),
                    t.math('SUBTRACT', 1.0, t.math('MULTIPLY', lift, 0.5)))
    # a few dust grains get a warm tint, like the speckles in the reference
    top = store(top, "fx_spark", t.math('POWER', random(0.0, 1.0, 47.0), 6.0))
    dust = store(instance(top, ball, radius), "fx_dot", 1.0)
    dust = store(dust, "fx_dust", 1.0)

    low = select(scatter(v["sparks"], 53.0), t.out("FunctionNodeBooleanMath", {0: above}, operation='NOT'))
    sparks = instance(low, ball, t.math('MULTIPLY', dot, random(0.5, 1.0, 59.0)))
    sparks = store(store(sparks, "fx_dot", 1.0), "fx_spark", 1.0)

    # --- solid model, optionally eroded towards the top
    chance = t.math('MULTIPLY', t.math('POWER', t.math('MAXIMUM', local_height(), 0.0), 2.0), v["erosion"])
    gone = t.out("FunctionNodeCompare", {0: random(0.0, 1.0, 71.0), 1: chance},
                 data_type='FLOAT', operation='LESS_THAN')
    solid = t.out("GeometryNodeDeleteGeometry", {"Geometry": mesh, "Selection": gone}, domain='FACE')
    solid = t.out("GeometryNodeSetMaterial", {"Geometry": solid, "Material": solid_mat})

    particles = t.node("GeometryNodeJoinGeometry")
    for geo in streaks + [dust, sparks]:
        ng.links.new(geo, particles.inputs[0])
    particles = t.out("GeometryNodeSetMaterial",
                      {"Geometry": particles.outputs[0], "Material": streak_mat})

    join = t.node("GeometryNodeJoinGeometry")
    ng.links.new(solid, join.inputs[0])
    ng.links.new(particles, join.inputs[0])
    t.node("NodeGroupOutput", {0: join.outputs[0]})
    t.arrange()
    return ng


# ---------------------------------------------------------------- scene setup
def gather_sources(context):
    found = []
    for obj in context.selected_objects:
        for o in [obj, *obj.children_recursive]:
            if o.type == 'MESH' and not o.get("dfx") and not o.get("dfx_part") and o not in found:
                found.append(o)
    return found


def measure(context, objects):
    depsgraph = context.evaluated_depsgraph_get()
    low, high, area = Vector((1e18,) * 3), Vector((-1e18,) * 3), 0.0
    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.transform(evaluated.matrix_world)
        area += sum(f.calc_area() for f in bm.faces)
        for vert in bm.verts:
            for i in range(3):
                low[i] = min(low[i], vert.co[i])
                high[i] = max(high[i], vert.co[i])
        bm.free()
        evaluated.to_mesh_clear()
    if area <= 0:
        return None
    size = max(high - low)
    return {"low": low, "high": high, "area": area, "size": size,
            "zmin": low.z, "height": max(high.z - low.z, size * 0.3)}


def apply_scene_look(scene, preset):
    scene.world = scene.world or bpy.data.worlds.new("World")
    world = scene.world
    world.use_nodes = True
    background = next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None)
    if background is None:
        background = world.node_tree.nodes.new("ShaderNodeBackground")
        output = world.node_tree.nodes.new("ShaderNodeOutputWorld")
        world.node_tree.links.new(background.outputs[0], output.inputs[0])
    background.inputs[0].default_value = linear(PRESETS[preset]["background"])
    background.inputs[1].default_value = 1.0
    # AgX / Filmic would wash the colours out
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0


def parts(effect):
    nodes = effect.modifiers["DissolveFX"].node_group.nodes
    solid = bpy.data.materials.get(effect.get("dfx_solid", ""))
    streak = bpy.data.materials.get(effect.get("dfx_streak", ""))
    glow = bpy.data.objects.get(effect.get("dfx_glow", ""))
    return nodes, solid, streak, glow


def apply_colors(scene, effect, preset):
    _, solid, streak, glow = parts(effect)
    set_ramp(solid.node_tree.nodes["ramp"], PRESETS[preset]["model"])
    set_ramp(streak.node_tree.nodes["ramp"], PRESETS[preset]["streak"])
    dust = streak.node_tree.nodes.get("dust_color")
    if dust:
        dust.outputs[0].default_value = linear(PRESETS[preset]["dust"])
    if glow:
        glow.active_material.node_tree.nodes["color"].outputs[0].default_value = linear(PRESETS[preset]["glow"])
    apply_scene_look(scene, preset)


def active_effect(context):
    obj = context.active_object
    if obj and obj.get("dfx") and "DissolveFX" in obj.modifiers:
        return obj
    if obj and obj.get("dfx_part"):
        return bpy.data.objects.get(obj.get("dfx_owner", ""))
    return next((o for o in context.scene.objects if o.get("dfx") and "DissolveFX" in o.modifiers), None)


# ---------------------------------------------------------------- operators
class DFX_OT_create(bpy.types.Operator):
    bl_idname = "object.dfx_create"
    bl_label = "Create Effect from Selection"
    bl_description = "Build the effect from the selected meshes (and their children)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        sources = gather_sources(context)
        info = measure(context, sources) if sources else None
        if info is None:
            self.report({'WARNING'}, "Select a mesh model (convert curves/text to mesh first)")
            return {'CANCELLED'}
        scene, preset = context.scene, context.scene.dfx_preset

        collection = bpy.data.collections.new("DFX Source")
        for obj in sources:
            collection.objects.link(obj)

        solid = make_material("DFX Model", True, info["zmin"], info["height"])
        streak = make_material("DFX Streaks", False, info["zmin"], info["height"])
        effect = bpy.data.objects.new("Dissolve FX", bpy.data.meshes.new("Dissolve FX"))
        scene.collection.objects.link(effect)
        modifier = effect.modifiers.new("DissolveFX", 'NODES')
        modifier.node_group = build_tree("DFX Nodes", collection, info, solid, streak)

        center = (info["low"] + info["high"]) / 2
        extent = info["high"] - info["low"]
        glow = make_glow("DFX Glow", center, extent.x * 1.3, extent.y * 1.3,
                         info["zmin"] - info["height"] * 0.03, PRESETS[preset]["glow"])
        scene.collection.objects.link(glow)
        glow["dfx_part"], glow["dfx_owner"] = True, effect.name

        effect["dfx"] = True
        effect["dfx_solid"], effect["dfx_streak"] = solid.name, streak.name
        effect["dfx_glow"], effect["dfx_coll"] = glow.name, collection.name
        effect["dfx_bounds"] = [*info["low"], *info["high"]]
        hidden = []
        for obj in sources:
            if not obj.hide_render:
                hidden.append(obj.name)
                obj.hide_set(True)
                obj.hide_render = True
        effect["dfx_hidden"] = "\n".join(hidden)

        apply_colors(scene, effect, preset)
        # Many see-through layers overlap, so raise the limits
        scene.cycles.transparent_max_bounces = max(scene.cycles.transparent_max_bounces, 96)
        scene.eevee.taa_render_samples = max(scene.eevee.taa_render_samples, 96)

        bpy.ops.object.select_all(action='DESELECT')
        effect.select_set(True)
        context.view_layer.objects.active = effect
        self.report({'INFO'}, "Effect created. Switch the viewport to Rendered mode to see it")
        return {'FINISHED'}


class DFX_OT_colors(bpy.types.Operator):
    bl_idname = "object.dfx_colors"
    bl_label = "Apply Colour Preset"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = active_effect(context)
        if not effect:
            return {'CANCELLED'}
        apply_colors(context.scene, effect, context.scene.dfx_preset)
        return {'FINISHED'}


class DFX_OT_camera(bpy.types.Operator):
    bl_idname = "object.dfx_camera"
    bl_label = "Frame Poster Camera"
    bl_description = "Add a 3/4 portrait camera framed like a poster"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = active_effect(context)
        if not effect:
            return {'CANCELLED'}
        b = effect["dfx_bounds"]
        low, high = Vector(b[:3]), Vector(b[3:])
        extent = high - low
        height = max(extent.z, max(extent) * 0.3)
        high.z = low.z + height * 1.6
        target = (low + high) / 2
        radius = (high - low).length / 2

        data = bpy.data.cameras.new("DFX Camera")
        data.lens = 110
        data.sensor_fit = 'VERTICAL'
        data.sensor_height = 36
        distance = radius * 1.05 / math.tan(math.atan(36 / 2 / data.lens) * 0.82)
        data.clip_start, data.clip_end = distance / 1000, distance * 10
        camera = bpy.data.objects.new("DFX Camera", data)
        direction = Vector((0.62, -0.72, 0.34)).normalized()
        camera.location = target + direction * distance
        camera.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
        context.scene.collection.objects.link(camera)
        context.scene.camera = camera
        context.scene.render.resolution_x = 1200
        context.scene.render.resolution_y = 1600
        return {'FINISHED'}


class DFX_OT_remove(bpy.types.Operator):
    bl_idname = "object.dfx_remove"
    bl_label = "Remove Effect"
    bl_description = "Delete the effect and show the original model again"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = active_effect(context)
        if not effect:
            return {'CANCELLED'}
        for name in effect.get("dfx_hidden", "").split("\n"):
            obj = bpy.data.objects.get(name)
            if obj:
                obj.hide_render = False
                obj.hide_set(False)
        nodes_group = effect.modifiers["DissolveFX"].node_group
        _, solid, streak, glow = parts(effect)
        collection = bpy.data.collections.get(effect.get("dfx_coll", ""))
        if glow:
            glow_mat, glow_mesh = glow.active_material, glow.data
            bpy.data.objects.remove(glow)
            bpy.data.meshes.remove(glow_mesh)
            bpy.data.materials.remove(glow_mat)
        mesh = effect.data
        bpy.data.objects.remove(effect)
        bpy.data.meshes.remove(mesh)
        bpy.data.node_groups.remove(nodes_group)
        for mat in (solid, streak):
            if mat:
                bpy.data.materials.remove(mat)
        if collection:
            bpy.data.collections.remove(collection)
        return {'FINISHED'}


# ---------------------------------------------------------------- UI
class DFX_PT_panel(bpy.types.Panel):
    bl_label = "Dissolve FX"
    bl_idname = "DFX_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Dissolve FX"

    def draw(self, context):
        layout = self.layout
        layout.prop(context.scene, "dfx_preset", text="Preset")
        layout.operator("object.dfx_create", icon='PARTICLES')
        effect = active_effect(context)
        if not effect:
            return
        nodes, solid, streak, glow = parts(effect)
        row = layout.row()
        row.operator("object.dfx_colors", text="Apply Preset", icon='COLOR')
        row.operator("object.dfx_camera", text="Camera", icon='CAMERA_DATA')

        box = layout.box()
        box.label(text="Shape")
        for key, label, _ in GEO_CONTROLS:
            box.prop(nodes[key].outputs[0], "default_value", text=label)

        box = layout.box()
        box.label(text="Look")
        if streak and solid:
            for key, label, _ in MAT_CONTROLS:
                socket = streak.node_tree.nodes[key].outputs[0]
                box.prop(socket, "default_value", text=label)
            if glow:
                gn = glow.active_material.node_tree.nodes
                box.prop(gn["glow"].outputs[0], "default_value", text="Floor Glow")
                box.prop(gn["color"].outputs[0], "default_value", text="Glow Colour")
            world = context.scene.world
            bg = next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None) if world else None
            if bg:
                box.prop(bg.inputs[0], "default_value", text="Background")
            for mat, title in ((streak, "Streak colours (left = base)"), (solid, "Model colours")):
                box.label(text=title)
                box.template_color_ramp(mat.node_tree.nodes["ramp"], "color_ramp", expand=False)
            dust_node = streak.node_tree.nodes.get("dust_color")
            if dust_node:
                box.prop(dust_node.outputs[0], "default_value", text="Dust Colour")
            # Keep the model's brightness and mist in step with the streaks
            box.label(text="Model brightness / mist:")
            for key in ("bright", "fade"):
                box.prop(solid.node_tree.nodes[key].outputs[0], "default_value",
                         text=solid.node_tree.nodes[key].label)
        layout.operator("object.dfx_remove", icon='TRASH')


classes = (DFX_OT_create, DFX_OT_colors, DFX_OT_camera, DFX_OT_remove, DFX_PT_panel)


def register():
    bpy.types.Scene.dfx_preset = bpy.props.EnumProperty(
        name="Colour Preset",
        items=[('REFERENCE', "Blue / Orange", ""), ('CYBER', "Cyber Night", ""),
               ('EMERALD', "Emerald / Gold", ""), ('MONO', "Monochrome", "")],
        default='REFERENCE',
    )
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.dfx_preset


if __name__ == "__main__":
    register()
