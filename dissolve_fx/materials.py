"""Materials (shader node trees) for model, streaks/dust and floor glow."""

import bpy
from mathutils import Vector

from . import core


# ---------------------------------------------------------------- colour helpers
def linear(hex_code):
    """'#rrggbb' (sRGB) -> linear RGBA tuple for Blender sockets."""
    def conv(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return tuple(conv(int(hex_code[i:i + 2], 16) / 255) for i in (1, 3, 5)) + (1.0,)


def _to_srgb(c):
    c = core.clamp(c, 0.0, 1.0)
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def to_hex(rgba):
    """Linear RGB(A) -> '#rrggbb'."""
    return "#" + "".join(f"{round(_to_srgb(c) * 255):02x}" for c in rgba[:3])


def set_ramp(node, stops):
    """Fill a Color Ramp node. stops = [(position 0..1, '#hex'), ...]."""
    elements = node.color_ramp.elements
    while len(elements) > 1:
        elements.remove(elements[-1])
    stops = sorted(stops, key=lambda stop: stop[0])
    elements[0].position = core.clamp(stops[0][0], 0.0, 1.0)
    elements[0].color = linear(stops[0][1])
    for position, color in stops[1:]:
        elements.new(core.clamp(position, 0.0, 1.0)).color = linear(color)


def ramp_stops(node):
    return [[round(el.position, 6), to_hex(el.color[:3])] for el in node.color_ramp.elements]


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

    def value(self, name, label, default, description=""):
        n = self.node("ShaderNodeValue", name=name, label=label)
        n.outputs[0].default_value = default
        if description:
            try:
                n.outputs[0].description = description
            except Exception:
                pass
        return n.outputs[0]

    def arrange(self):
        """Lay nodes out in columns so the tree stays readable in the editor."""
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
def source_materials(sources):
    """Original materials of the source objects, unique and in source order."""
    out = []
    for obj in sources:
        slots = getattr(obj, "material_slots", None)
        mats = ([slot.material for slot in slots] if slots is not None
                else list(getattr(getattr(obj, "data", None), "materials", ())))
        for mat in mats:
            if mat is not None and mat not in out:
                out.append(mat)
    return out


def sync_source_materials(mesh, sources):
    """Expose the sources' own materials on the effect mesh without replacing them."""
    mats = source_materials(sources)
    if list(mesh.materials) == mats:
        return mats
    mesh.materials.clear()
    for mat in mats:
        mesh.materials.append(mat)
    return mats


def _reset_material(mat):
    mat.use_nodes = True
    mat.node_tree.nodes.clear()
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = 'DITHERED'
    return Tree(mat.node_tree)


def new_material(name, uid, role):
    mat = bpy.data.materials.new(name)
    tree = _reset_material(mat)
    core.tag(mat, uid, role)
    return mat, tree


def finish_material(t, color, alpha):
    emission = t.out("ShaderNodeEmission", {"Color": color})
    clear = t.out("ShaderNodeBsdfTransparent")
    mix = t.out("ShaderNodeMixShader", {0: alpha, 1: clear, 2: emission})
    t.node("ShaderNodeOutputMaterial", {"Surface": mix})
    t.arrange()


def _height_nodes(t, zmin, height):
    """Shared 'how far up the model is this pixel' (0 at base, 1 at top)."""
    position = t.out("ShaderNodeNewGeometry", output=0)
    z = t.out("ShaderNodeSeparateXYZ", {0: position}, output=2)
    local = t.math('DIVIDE', t.math('SUBTRACT', z, zmin), height)
    return local


def _mist(t, local):
    fade = t.value("fade", "Bottom Mist Height", 0.42,
                   "Height (0-1) below which the base fades into the floor glow. Shared by model and streaks.")
    # 0 just below the base, 1 above the mist
    return t.out("ShaderNodeMapRange",
                 {"Value": local, "From Min": -0.12, "From Max": fade},
                 interpolation_type='SMOOTHSTEP')


def _build_model_material(mat, zmin, height):
    t = Tree(mat.node_tree)
    local = _height_nodes(t, zmin, height)
    # The model spans local 0..1, so every stop on its ramp is reachable.
    ramp = t.node("ShaderNodeValToRGB", {0: local},
                  name="ramp", label="Model Colours")
    bright = t.value("bright", "Brightness", 1.0, "Brightness of the solid model and streaks.")
    alpha = _mist(t, local)

    # Built-in shading, so no lamps are needed and details stay readable
    normal = t.out("ShaderNodeNewGeometry", output=1)
    light = t.out("ShaderNodeVectorMath", {0: normal, 1: Vector((-0.45, -0.7, 0.55)).normalized()},
                  operation='DOT_PRODUCT')
    shade = t.math('ADD', t.math('MULTIPLY', t.math('MAXIMUM', light, 0.0), 1.3), 0.45)
    strength = t.math('MULTIPLY', shade, bright)
    color = t.out("ShaderNodeVectorMath", {0: ramp.outputs["Color"], "Scale": strength},
                  operation='SCALE')
    finish_material(t, color, alpha)
    return mat


def make_model_material(name, uid, zmin, height):
    mat, _ = new_material(name, uid, core.ROLE_MAT_MODEL)
    return _build_model_material(mat, zmin, height)


def rebuild_model_material(mat, zmin, height):
    """Refill an existing model material in place with new height constants."""
    _reset_material(mat)
    return _build_model_material(mat, zmin, height)


def _build_streak_material(mat, zmin, height):
    t = Tree(mat.node_tree)
    local = _height_nodes(t, zmin, height)
    ramp = t.node("ShaderNodeValToRGB", {0: t.math('DIVIDE', local, 1.85)},
                  name="ramp", label="Streak Colours")
    # bright / fade are driven by the model material (see link_look_drivers)
    bright = t.value("bright", "Brightness", 1.0)
    alpha = _mist(t, local)

    # fx_t lives on the streak box vertices (geometry domain). The particle flags
    # live on the scatter points, which become the GN instances' "Instancer"
    # attributes now that dust/sparks/streaks are kept instanced.
    along = t.out("ShaderNodeAttribute", output=2, attribute_name="fx_t")
    tail = t.math('POWER', t.math('SUBTRACT', 1.0, along), 0.8)
    opacity = t.value("opacity", "Streak Opacity", 0.75,
                      "Opacity at the base of each streak. The tip always fades out.")
    kind = t.out("ShaderNodeAttribute", output=2, attribute_name="fx_dot",
                 attribute_type='INSTANCER')
    body = t.math('MULTIPLY', tail, opacity)
    body = t.math('MAXIMUM', body, kind)  # dots stay solid
    alpha = t.math('MULTIPLY', body, alpha)

    # Dust keeps a deep, readable colour instead of following the streak ramp
    dust_rgb = t.node("ShaderNodeRGB", name="dust_color", label="Dust Colour")
    dust_rgb.outputs[0].default_value = linear("#1d2f8f")
    dust = t.out("ShaderNodeAttribute", output=2, attribute_name="fx_dust",
                 attribute_type='INSTANCER')
    ramp_color = t.out("ShaderNodeMix",
                       {"Factor": dust, "A": ramp.outputs["Color"], "B": dust_rgb.outputs[0]},
                       data_type='RGBA')

    color = t.out("ShaderNodeVectorMath", {0: ramp_color, "Scale": bright}, operation='SCALE')
    spark = t.out("ShaderNodeAttribute", output=2, attribute_name="fx_spark",
                  attribute_type='INSTANCER')
    color = t.out("ShaderNodeMix", {"Factor": spark, "A": color, "B": (1.0, 0.72, 0.5, 1.0)},
                  data_type='RGBA')
    finish_material(t, color, alpha)
    return mat


def make_streak_material(name, uid, zmin, height):
    mat, _ = new_material(name, uid, core.ROLE_MAT_STREAK)
    return _build_streak_material(mat, zmin, height)


def rebuild_streak_material(mat, zmin, height):
    """Refill an existing streak material in place with new height constants."""
    _reset_material(mat)
    return _build_streak_material(mat, zmin, height)


def make_glow_material(name, uid, color):
    mat, t = new_material(name, uid, core.ROLE_MAT_GLOW)
    uv = t.out("ShaderNodeTexCoord", output=0)  # generated: 0..1 across the plane
    offset = t.out("ShaderNodeVectorMath", {0: uv, 1: (0.5, 0.5, 0.0)}, operation='SUBTRACT')
    flat = t.out("ShaderNodeVectorMath", {0: offset, 1: (2.0, 2.0, 0.0)}, operation='MULTIPLY')
    radius = t.out("ShaderNodeVectorMath", {0: flat}, operation='LENGTH')
    falloff = t.math('POWER', t.math('MAXIMUM', t.math('SUBTRACT', 1.0, radius), 0.0), 1.6)
    strength = t.value("glow", "Floor Glow", 1.0, "Strength of the soft glow around the base of the model.")
    rgb = t.node("ShaderNodeRGB", name="color", label="Glow Colour")
    rgb.outputs[0].default_value = linear(color)
    finish_material(t, rgb.outputs[0], t.math('MULTIPLY', falloff, strength))
    return mat


def _glow_quad(sx, sy):
    return [(-sx, -sy, 0), (sx, -sy, 0), (sx, sy, 0), (-sx, sy, 0)], [], [(0, 1, 2, 3)]


def make_glow_object(name, mat, center, sx, sy, z, uid):
    mesh = bpy.data.meshes.new(name)
    verts, edges, faces = _glow_quad(sx, sy)
    mesh.from_pydata(verts, edges, faces)
    mesh.materials.append(mat)
    core.tag(mesh, uid, core.ROLE_MESH_GLOW)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = (center.x, center.y, z)
    core.tag(obj, uid, core.ROLE_GLOW)
    return obj


def update_glow_object(glow, center, sx, sy, z):
    """Resize and move an existing glow plane to follow refreshed bounds."""
    mesh = glow.data
    verts, edges, faces = _glow_quad(sx, sy)
    mesh.clear_geometry()
    mesh.from_pydata(verts, edges, faces)
    mesh.update()
    glow.location = (center.x, center.y, z)


def link_look_drivers(streak_mat, model_mat):
    """Make the streak material's brightness/mist follow the model material.

    The user only sees one Brightness and one Bottom Mist Height slider, but
    both materials stay in sync automatically.
    """
    for key in ("bright", "fade"):
        node = streak_mat.node_tree.nodes.get(key)
        if node is None:
            continue
        sock = node.outputs[0]
        try:
            sock.driver_remove("default_value")
        except Exception:
            pass
        fcurve = sock.driver_add("default_value")
        driver = fcurve.driver
        driver.type = 'AVERAGE'
        var = driver.variables.new()
        var.name = "v"
        var.type = 'SINGLE_PROP'
        target = var.targets[0]
        target.id_type = 'MATERIAL'
        target.id = model_mat
        target.data_path = f'node_tree.nodes["{key}"].outputs[0].default_value'
