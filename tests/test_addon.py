"""Headless test-suite for the Dissolve FX add-on.

Run from the project root:
    blender --background --factory-startup --python tests/test_addon.py

The tests use an isolated BLENDER_USER_RESOURCES folder so user presets in your
real Blender configuration are never touched.
"""

import json
import math
import os
import sys
import shutil
import tempfile
import traceback

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import dissolve_fx  # noqa: E402
from dissolve_fx import api, core, geometry, materials, operators, presets, recipe, registry, ui  # noqa: E402

RESULTS = []


# ------------------------------------------------------------------ small helpers
class FakeLayout:
    """Records layout calls; lets us run panel draw code without a window."""

    def __init__(self, calls=None):
        object.__setattr__(self, "calls", calls if calls is not None else [])
        object.__setattr__(self, "scale_y", 1.0)

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return FakeLayout(self.calls)
        return call

    def check_props(self):
        bad = []
        for name, args, kwargs in self.calls:
            if name == "prop" and args:
                owner, prop = args[0], args[1]
                if isinstance(prop, str) and prop.startswith("[") is False and not hasattr(owner, prop):
                    bad.append((type(owner).__name__, prop))
        return bad


def fresh_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for mat in list(bpy.data.materials):
        bpy.data.materials.remove(mat)


def add_box(name, loc, size):
    bpy.ops.mesh.primitive_cube_add(location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (size[0] / 2, size[1] / 2, size[2] / 2)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return obj


def add_cylinder(name, loc, radius, depth):
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=radius, depth=depth, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    return obj


def add_subdivided_box(name, loc, size, cell=0.25):
    """Box whose faces are small enough for a face-center height split to be tight."""
    obj = add_box(name, loc, size)
    cuts = max(1, int(math.ceil(max(size) / cell)) - 1)
    select_only(obj)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.subdivide(number_cuts=cuts)
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj


def make_temple():
    objs = [add_box("base", (0, 0, 0.15), (4.4, 2.8, 0.3)),
            add_box("base2", (0, 0, 0.38), (4.0, 2.4, 0.16))]
    for x in (-1.65, -1.0, -0.35, 0.35, 1.0, 1.65):
        for y in (-0.95, 0.95):
            objs.append(add_cylinder("col", (x, y, 1.5), 0.15, 2.0))
    for y in (-0.33, 0.33):
        for x in (-1.65, 1.65):
            objs.append(add_cylinder("col", (x, y, 1.5), 0.15, 2.0))
    objs.append(add_box("arch", (0, 0, 2.68), (3.9, 2.4, 0.36)))
    bpy.ops.mesh.primitive_cone_add(vertices=3, radius1=2.2, depth=2.4, location=(0, 0, 3.3),
                                    rotation=(math.radians(90), 0, 0))
    roof = bpy.context.active_object
    roof.scale = (1.0, 1.0, 0.5)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    objs.append(roof)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    model = bpy.context.active_object
    model.name = "Temple"
    return model


def select_only(obj):
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def make_effect():
    """Fresh scene with a temple model and a freshly created effect."""
    fresh_scene()
    model = make_temple()
    select_only(model)
    assert bpy.ops.dfx.create() == {'FINISHED'}
    return core.active_effect(bpy.context)


def count_instances(obj, z_above=None):
    """Count top-level GN instances owned by obj (optionally above a world Z)."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    count = 0
    for inst in depsgraph.object_instances:
        if not inst.is_instance or inst.parent is None:
            continue
        if inst.parent.original != obj:
            continue
        if z_above is not None and not inst.matrix_world.translation.z > z_above:
            continue
        count += 1
    return count


def own_poly_count(obj):
    """Polygons in the evaluated mesh itself, ignoring every particle instance."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    count = len(mesh.polygons)
    evaluated.to_mesh_clear()
    return count


def poly_count(obj):
    """Own mesh polygons plus particle instances (instances are no longer realized)."""
    return own_poly_count(obj) + count_instances(obj)


def input_sock(effect, value_key):
    mod = core.get_modifier(effect)
    return mod, core.find_socket(mod.node_group, geometry.GEO_BY_KEY[value_key][1])


def set_param(effect, value_key, value):
    mod, sock = input_sock(effect, value_key)
    core.set_input(mod, sock, value)
    bpy.context.view_layer.update()


def test(name):
    def decorator(fn):
        RESULTS.append((name, fn))
        return fn
    return decorator


# ------------------------------------------------------------------ tests
@test("registration: panels, operators and scene preset property")
def test_registration():
    assert hasattr(bpy.types.Scene, "dfx_preset")
    for name in ("DFX_PT_main", "DFX_PT_shape", "DFX_PT_dust", "DFX_PT_look", "DFX_PT_output"):
        assert hasattr(bpy.types, name), name
    for op in ("dfx.create", "dfx.remove", "dfx.apply_preset", "dfx.preset_save",
               "dfx.preset_delete", "dfx.camera", "dfx.render_setup", "dfx.reset_shape",
               "dfx.keyframe_reveal", "dfx.toggle_source", "dfx.refresh_bounds",
               "dfx.use_world"):
        module, func = op.split(".")
        assert hasattr(getattr(bpy.ops, module), func), op
    ids = [item[0] for item in presets.preset_items(None, None)]
    for key in presets.BUILTIN_PRESETS:
        assert key in ids


@test("handlers: registration survives restricted startup data")
def test_register_handlers_restricted():
    original = core.cleanup_orphans

    def restricted_cleanup():
        raise AttributeError("'_RestrictData' object has no attribute 'objects'")

    core.cleanup_orphans = restricted_cleanup
    try:
        core.register_handlers()  # must not propagate: Blender calls register() in a restricted context
    finally:
        core.cleanup_orphans = original
    assert core._on_load_post in bpy.app.handlers.load_post
    assert core._on_depsgraph_update in bpy.app.handlers.depsgraph_update_post


@test("create: temple model gets tagged, editable parts")
def test_create():
    fresh_scene()
    model = make_temple()
    select_only(model)
    result = bpy.ops.dfx.create()
    assert result == {'FINISHED'}, result
    effect = bpy.context.view_layer.objects.active
    assert effect and effect.get("dfx_role") == core.ROLE_EFFECT
    assert effect.name == "Dissolve FX"
    parts = core.parts(effect)
    for key in ("model", "streak", "glow_mat", "glow", "nodes", "collection", "world"):
        assert parts[key] is not None, key
    assert bpy.context.scene.world == parts["world"]
    assert parts["model"].node_tree is not None
    mod = core.get_modifier(effect)
    assert mod is not None and mod.node_group is parts["nodes"]
    for spec in geometry.GEO_CONTROLS:
        sock = core.find_socket(mod.node_group, spec[1])
        assert sock is not None, spec[1]
    # originals hidden and tagged
    assert model.get("dfx_role") == core.ROLE_SOURCE
    assert model.hide_get() is True and model.hide_render is True
    assert core.sources(effect) == [model]
    # bounds stored as 6 floats
    bounds = effect["dfx_bounds"]
    assert len(bounds) == 6
    # active effect lookup
    assert core.active_effect(bpy.context) == effect
    assert core.active_effect(bpy.context).get("dfx_uid") == effect["dfx_uid"]


@test("modifier inputs: readable, writable, reset")
def test_inputs():
    effect = make_effect()
    mod, sock = input_sock(effect, "up")
    assert abs(core.get_input(mod, sock) - 0.28) < 1e-4
    core.set_input(mod, sock, 0.5)
    assert abs(core.get_input(mod, sock) - 0.5) < 1e-4
    # identifiers are stable and unique
    idents = [core.find_socket(mod.node_group, s[1]).identifier for s in geometry.GEO_CONTROLS]
    assert len(set(idents)) == len(idents)
    # reset operator
    assert bpy.ops.dfx.reset_shape() == {'FINISHED'}
    assert abs(core.get_input(mod, sock) - 0.28) < 1e-4
    # a different value sticks without rebuilding anything
    core.set_input(mod, sock, 1.25)
    assert abs(core.get_input(mod, sock) - 1.25) < 1e-4
    core.set_input(mod, sock, 0.28)


@test("look drivers: streak brightness and mist follow the model material")
def test_drivers():
    effect = make_effect()
    p = core.parts(effect)
    streak_node = p["streak"].node_tree.nodes["bright"]
    model_node = p["model"].node_tree.nodes["bright"]
    model_node.outputs[0].default_value = 2.0
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    ev = p["streak"].evaluated_get(depsgraph)
    assert abs(ev.node_tree.nodes["bright"].outputs[0].default_value - 2.0) < 1e-4
    model_node.outputs[0].default_value = 1.0
    fade_model = p["model"].node_tree.nodes["fade"]
    fade_streak = p["streak"].node_tree.nodes["fade"]
    fade_model.outputs[0].default_value = 0.6
    bpy.context.view_layer.update()
    ev = p["streak"].evaluated_get(bpy.context.evaluated_depsgraph_get())
    assert abs(ev.node_tree.nodes["fade"].outputs[0].default_value - 0.6) < 1e-4
    assert abs(fade_streak.outputs[0].default_value - 0.6) < 1e-4
    fade_model.outputs[0].default_value = 0.42


@test("geometry: Effect Amount reveals particles, Viewport Density scales them, Erosion removes solid")
def test_geometry_controls():
    effect = make_effect()
    bpy.context.view_layer.update()
    full = poly_count(effect)  # viewport density 0.3 by default
    assert full > 10000, full

    set_param(effect, "viewport", 1.0)
    vp_full = poly_count(effect)
    assert vp_full > 50000, vp_full
    set_param(effect, "viewport", 0.15)
    vp_low = poly_count(effect)
    set_param(effect, "viewport", 0.3)
    print(f"    geometry count density0.3={full} density1.0={vp_full} density0.15={vp_low}")
    assert vp_low < full < vp_full, "viewport density does not scale particle instances"

    # Effect Amount 0 hides every particle, leaving only the solid model
    set_param(effect, "amount", 0.0)
    solid_only = poly_count(effect)
    set_param(effect, "erosion", 1.0)
    eroded_zero = poly_count(effect)
    set_param(effect, "erosion", 0.0)
    set_param(effect, "amount", 1.0)
    full_again = poly_count(effect)
    print(f"    solid_only={solid_only} eroded_at_amount0={eroded_zero}")
    assert solid_only < full // 4
    assert eroded_zero < solid_only
    assert abs(full_again - full) < full * 0.02

    # Erosion removes solid faces while particles stay
    set_param(effect, "erosion", 1.0)
    eroded = poly_count(effect)
    set_param(effect, "erosion", 0.0)
    print(f"    eroded_full={eroded}")
    assert eroded < full
    assert eroded > solid_only


@test("particle counts: dust and sparks keep their requested point counts")
def test_particle_counts():
    fresh_scene()
    # Large low slab (most of the surface area) plus a small high block.
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0.5))
    base = bpy.context.active_object
    base.scale = (5, 5, 0.5)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 3.5))
    high = bpy.context.active_object
    bpy.ops.object.select_all(action='DESELECT')
    base.select_set(True)
    high.select_set(True)
    bpy.context.view_layer.objects.active = base
    bpy.ops.object.join()
    select_only(base)
    assert bpy.ops.dfx.create() == {'FINISHED'}
    effect = core.active_effect(bpy.context)
    set_param(effect, "viewport", 1.0)
    set_param(effect, "streaks", 0.0)
    set_param(effect, "dust", 2000.0)
    set_param(effect, "sparks", 1500.0)
    set_param(effect, "rise", 0.0)
    set_param(effect, "amount", 1.0)
    bpy.context.view_layer.update()
    # Split height = 0.45 * 4 = 1.8. The slab tops out at z=1, the high block starts at z=3.
    total = count_instances(effect)
    dust = count_instances(effect, z_above=2.0)
    sparks = total - dust
    # The old scatter-then-filter graph kept almost no dust on this shape.
    print(f"    dust points={dust} (requested 2000), spark points={sparks} (requested 1500)")
    assert abs(dust - 2000) <= 40, dust
    assert abs(sparks - 1500) <= 40, sparks


@test("per-object split: each source object splits at its own height, also after refresh")
def test_per_object_split():
    fresh_scene()
    tall = add_subdivided_box("tall", (-3, 0, 2.0), (1.0, 1.0, 4.0))
    low = add_subdivided_box("low", (0, 0, 0.3), (2.0, 2.0, 0.6))
    high = add_subdivided_box("high", (3, 0, 3.7), (2.0, 2.0, 0.6))
    objs = [tall, low, high]
    bpy.ops.object.select_all(action='DESELECT')
    for obj in objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = tall
    assert bpy.ops.dfx.create() == {'FINISHED'}
    effect = core.active_effect(bpy.context)
    for key, value in (("viewport", 1.0), ("streaks", 0.0), ("rise", 0.0),
                       ("amount", 1.0), ("split", 0.45)):
        set_param(effect, key, value)
    info = core.measure(bpy.context, objs)
    per = {entry["object"]: entry for entry in info["objects"]}
    assert len(per) == 3
    regions = {tall: (-4.0, -2.0), low: (-1.5, 1.5), high: (2.5, 4.5)}
    # Subdivided boxes have faces at most 0.25 tall, so a face assigned by its
    # center can reach at most half a cell across the split threshold.
    tol = 0.16

    def scatter_positions(dust, sparks):
        set_param(effect, "dust", dust)
        set_param(effect, "sparks", sparks)
        bpy.context.view_layer.update()
        out = []
        for inst in bpy.context.evaluated_depsgraph_get().object_instances:
            if inst.is_instance and inst.parent is not None and inst.parent.original == effect:
                out.append(inst.matrix_world.translation.copy())
        return out

    def by_object(points):
        grouped = {obj: [] for obj in objs}
        for p in points:
            for obj, (lo, hi) in regions.items():
                if lo < p.x < hi:
                    grouped[obj].append(p.z)
                    break
        return grouped

    # Combined split would be z = 1.8: the low box sits entirely below it and the
    # high box entirely above it. Per-object split gives both boxes dust and sparks.
    dust_points = scatter_positions(3000.0, 0.0)
    grouped = by_object(dust_points)
    assert abs(len(dust_points) - 3000) <= 45, len(dust_points)
    for obj in objs:
        entry = per[obj]
        cut = entry["zmin"] + 0.45 * entry["height"]
        zs = grouped[obj]
        assert len(zs) > 100, (obj.name, len(zs))
        assert min(zs) > cut - tol, (obj.name, min(zs), cut)
        print(f"    dust {obj.name}: {len(zs)} points, min z {min(zs):.3f} vs split {cut:.3f}")

    spark_points = scatter_positions(0.0, 1500.0)
    grouped = by_object(spark_points)
    assert abs(len(spark_points) - 1500) <= 45, len(spark_points)
    for obj in objs:
        entry = per[obj]
        cut = entry["zmin"] + 0.45 * entry["height"]
        zs = grouped[obj]
        assert len(zs) > 50, (obj.name, len(zs))
        assert max(zs) < cut + tol, (obj.name, max(zs), cut)
        print(f"    sparks {obj.name}: {len(zs)} points, max z {max(zs):.3f} vs split {cut:.3f}")

    # Moving/scaling one source and refreshing updates only its own split constants.
    assert bpy.ops.dfx.toggle_source() == {'FINISHED'}
    low.scale = (2.0, 2.0, 2.0)
    low.location.z = 0.6
    bpy.context.view_layer.update()
    assert bpy.ops.dfx.toggle_source() == {'FINISHED'}
    bpy.context.view_layer.update()
    assert low.hide_get() is True
    assert bpy.ops.dfx.refresh_bounds() == {'FINISHED'}
    bpy.context.view_layer.update()
    info = core.measure(bpy.context, objs)
    per = {entry["object"]: entry for entry in info["objects"]}
    low_height = per[low]["height"]
    assert abs(low_height - 1.2) < 1e-4, low_height
    new_cut = per[low]["zmin"] + 0.45 * low_height
    grouped = by_object(scatter_positions(3000.0, 0.0))
    zs = grouped[low]
    assert len(zs) > 100, len(zs)
    assert min(zs) > new_cut - tol, (min(zs), new_cut)
    print(f"    refreshed low: {len(zs)} dust points, min z {min(zs):.3f} vs split {new_cut:.3f}")


@test("instancing: particles stay lightweight instances with per-instance shader flags")
def test_instanced_particles():
    effect = make_effect()
    bpy.context.view_layer.update()
    p = core.parts(effect)
    ng = p["nodes"]
    instancers = [n for n in ng.nodes if n.bl_idname == "GeometryNodeInstanceOnPoints"]
    assert len(instancers) == 4, len(instancers)
    realizes = [n for n in ng.nodes if n.bl_idname == "GeometryNodeRealizeInstances"]
    assert len(realizes) == 1, len(realizes)
    # The single Realize Instances node turns the per-source Object Info branches
    # into a mesh so faces can be split/scattered on; the particles themselves are
    # never realized. Each branch is tagged with that object's own zmin/height.
    join = realizes[0].inputs["Geometry"].links[0].from_node
    assert join.bl_idname == "GeometryNodeJoinGeometry", join.bl_idname
    tagged = join.inputs["Geometry"].links[0].from_node
    assert tagged.bl_idname == "GeometryNodeStoreNamedAttribute", tagged.bl_idname
    assert tagged.inputs["Name"].default_value == "dfx_obj_inv_height"
    tag_names = {n.inputs["Name"].default_value for n in ng.nodes
                 if n.bl_idname == "GeometryNodeStoreNamedAttribute"
                 and n.inputs["Name"].default_value.startswith("dfx_")}
    assert tag_names == {"dfx_obj_zmin", "dfx_obj_inv_height"}, tag_names
    obj_infos = [n for n in ng.nodes if n.bl_idname == "GeometryNodeObjectInfo"]
    assert len(obj_infos) == len(core.sources(effect)), len(obj_infos)
    assert all(n.outputs["Geometry"].links for n in obj_infos)
    for inst in instancers:
        shape = inst.inputs["Instance"].links[0].from_node
        assert shape.bl_idname == "GeometryNodeSetMaterial", shape.bl_idname
        assert shape.inputs["Material"].default_value == p["streak"]
    st = p["streak"].node_tree
    attrs = {n.attribute_name: n for n in st.nodes if n.bl_idname == "ShaderNodeAttribute"}
    for name in ("fx_dot", "fx_dust", "fx_spark"):
        assert attrs[name].attribute_type == 'INSTANCER', name
    assert attrs["fx_t"].attribute_type == 'GEOMETRY'

    with_particles = own_poly_count(effect)
    assert count_instances(effect) > 1000
    set_param(effect, "streaks", 0.0)
    set_param(effect, "dust", 0.0)
    set_param(effect, "sparks", 0.0)
    assert count_instances(effect) == 0
    # Thousands of instances added no polygons to the effect mesh itself.
    assert own_poly_count(effect) == with_particles


@test("material ramp: model colours use the full 0..1 height range")
def test_model_ramp_range():
    effect = make_effect()
    parts = core.parts(effect)
    bounds = effect["dfx_bounds"]
    extent = Vector(bounds[3:]) - Vector(bounds[:3])
    height = max(extent.z, max(extent) * 0.3)

    model_ramp = parts["model"].node_tree.nodes["ramp"]
    model_source = model_ramp.inputs[0].links[0].from_node
    assert model_source.bl_idname == "ShaderNodeMath" and model_source.operation == 'DIVIDE'
    assert abs(model_source.inputs[1].default_value - height) < 1e-4

    # Streaks still stretch above the model, so they keep the extended mapping.
    streak_ramp = parts["streak"].node_tree.nodes["ramp"]
    streak_source = streak_ramp.inputs[0].links[0].from_node
    assert streak_source.operation == 'DIVIDE'
    assert abs(streak_source.inputs[1].default_value - 1.85) < 1e-4


@test("modifier lookup: ignores unrelated Geometry Nodes modifiers")
def test_modifier_lookup():
    effect = make_effect()
    original = core.get_modifier(effect)
    other_group = bpy.data.node_groups.new("Unrelated Nodes", "GeometryNodeTree")
    other = effect.modifiers.new("Unrelated", 'NODES')
    other.node_group = other_group
    index = list(effect.modifiers).index(other)
    effect.modifiers.move(index, 0)
    assert effect.modifiers[0] == other
    assert core.get_modifier(effect) == original
    # Panel helpers must still target the DFX modifier and its real inputs.
    mod, sock = input_sock(effect, "up")
    assert mod == original
    core.set_input(mod, sock, 0.9)
    assert bpy.ops.dfx.reset_shape() == {'FINISHED'}
    assert abs(core.get_input(mod, sock) - 0.28) < 1e-4


@test("presets: built-ins apply to ramps, world, glow and dust")
def test_builtin_presets():
    fresh_scene()
    model = make_temple()
    select_only(model)
    bpy.ops.dfx.create()
    effect = core.active_effect(bpy.context)
    scene = bpy.context.scene
    parts = core.parts(effect)
    for key, preset in presets.BUILTIN_PRESETS.items():
        scene.dfx_preset = key
        assert bpy.ops.dfx.apply_preset() == {'FINISHED'}
        got = materials.ramp_stops(parts["streak"].node_tree.nodes["ramp"])
        want = [[round(pos, 5), col] for pos, col in preset["streak"]]
        assert got == want, (key, got, want)
        assert materials.to_hex(parts["glow_mat"].node_tree.nodes["color"].outputs[0].default_value) == preset["glow"]
        assert materials.to_hex(parts["streak"].node_tree.nodes["dust_color"].outputs[0].default_value) == preset["dust"]
        bg = next(n for n in scene.world.node_tree.nodes if n.type == 'BACKGROUND')
        assert materials.to_hex(bg.inputs[0].default_value) == preset["background"]
        assert scene.view_settings.view_transform == 'Standard'
        assert abs(parts["streak"].node_tree.nodes["opacity"].outputs[0].default_value - preset["opacity"]) < 1e-4
        captured = presets.capture_look(effect)
        assert captured["background"] == preset["background"]
        assert captured["dust"] == preset["dust"]
        assert captured["glow"] == preset["glow"]
        assert abs(captured["bright"] - preset["bright"]) < 1e-3
        assert abs(captured["fade"] - preset["fade"]) < 1e-3
        assert abs(captured["glow_strength"] - preset["glow_strength"]) < 1e-3
    scene.dfx_preset = "REFERENCE"
    bpy.ops.dfx.apply_preset()


@test("user presets: save, apply, overwrite, delete, bad files")
def test_user_presets():
    effect = make_effect()
    scene = bpy.context.scene
    assert bpy.ops.dfx.apply_preset() == {'FINISHED'}
    original = presets.capture_look(effect)
    assert bpy.ops.dfx.preset_save(preset_name="Unit Test Look") == {'FINISHED'}
    preset_id = scene.dfx_preset
    assert presets.is_user_preset(preset_id), preset_id
    path = os.path.join(presets.PRESET_DIR, preset_id[len("USER:"):] + ".json")
    assert os.path.isfile(path) and presets.PRESET_DIR in path
    saved = presets.get_preset(preset_id)
    assert saved["name"] == "Unit Test Look"
    assert len(saved["streak"]) == len(original["streak"])

    # change the look, then re-apply the saved preset
    scene.dfx_preset = "MONO"
    bpy.ops.dfx.apply_preset()
    assert presets.capture_look(effect)["background"] == presets.BUILTIN_PRESETS["MONO"]["background"]
    scene.dfx_preset = preset_id
    assert bpy.ops.dfx.apply_preset() == {'FINISHED'}
    again = presets.capture_look(effect)
    assert again["background"] == original["background"]
    assert again["dust"] == original["dust"]

    # saving under the same name overwrites the same file
    ids_before = {item[0] for item in presets.preset_items(None, None)}
    bpy.ops.dfx.preset_save(preset_name="Unit Test Look")
    assert scene.dfx_preset == preset_id
    assert {item[0] for item in presets.preset_items(None, None)} == ids_before

    # a broken JSON file is ignored, bad values are sanitised
    broken = os.path.join(presets.PRESET_DIR, "broken.json")
    with open(broken, "w", encoding="utf-8") as handle:
        handle.write("{not valid json")
    weird = os.path.join(presets.PRESET_DIR, "weird.json")
    with open(weird, "w", encoding="utf-8") as handle:
        json.dump({"name": "Weird", "streak": [[0.5, "nope"]], "background": "red", "opacity": 99,
                   "bright": "x", "model": [[-1, "#ff0000"], [5, "#00ff00"]]}, handle)
    ids = {item[0] for item in presets.preset_items(None, None)}
    assert "USER:broken" not in ids
    assert "USER:weird" in ids
    weird_data = presets.get_preset("USER:weird")
    assert weird_data["background"] == "#e4e4ec" and weird_data["opacity"] == 1.0
    assert weird_data["model"] == [(0.0, "#ff0000"), (1.0, "#00ff00")]
    os.remove(broken)
    os.remove(weird)

    # delete the saved preset
    scene.dfx_preset = preset_id
    assert bpy.ops.dfx.preset_delete() == {'FINISHED'}
    assert scene.dfx_preset == "REFERENCE"
    assert not os.path.exists(path)
    # built-ins cannot be deleted
    scene.dfx_preset = "REFERENCE"
    assert bpy.ops.dfx.preset_delete() == {'CANCELLED'}


@test("user presets: malformed files, atomic writes and delete path safety")
def test_preset_hardening():
    stem = "preset_hardening_probe"
    marker = os.path.join(presets.PRESET_DIR, "..", "dfx_delete_marker.json")

    def cleanup():
        for name in os.listdir(presets.PRESET_DIR):
            if name.startswith(stem):
                try:
                    os.remove(os.path.join(presets.PRESET_DIR, name))
                except OSError:
                    pass
        try:
            os.remove(marker)
        except OSError:
            pass

    cleanup()
    try:
        # A valid-JSON-but-not-object file must not block saving under the same slug.
        with open(os.path.join(presets.PRESET_DIR, stem + ".json"), "w", encoding="utf-8") as handle:
            handle.write("[]")
        new_id = presets.save_user_preset("Preset Hardening Probe",
                                          presets.BUILTIN_PRESETS["REFERENCE"])
        assert new_id == "USER:" + stem + "_2", new_id
        assert presets.get_preset(new_id)["name"] == "Preset Hardening Probe"
        assert not any(name.endswith(".tmp") for name in os.listdir(presets.PRESET_DIR))

        # Delete must reject path traversal even if a tampered blend sets such an ID.
        with open(marker, "w", encoding="utf-8") as handle:
            json.dump({"name": "marker"}, handle)
        assert presets.delete_user_preset("USER:../dfx_delete_marker") is False
        assert os.path.isfile(marker)
    finally:
        cleanup()


@test("worlds: per-effect backgrounds stay isolated and Remove falls back")
def test_effect_worlds():
    fresh_scene()
    temple = make_temple()
    select_only(temple)
    assert bpy.ops.dfx.create() == {'FINISHED'}
    first = core.active_effect(bpy.context)

    bpy.ops.mesh.primitive_cube_add(size=1, location=(10, 0, 0))
    cube = bpy.context.active_object
    select_only(cube)
    assert bpy.ops.dfx.create() == {'FINISHED'}
    second = core.active_effect(bpy.context)
    scene = bpy.context.scene

    scene.dfx_preset = "CYBER"
    assert bpy.ops.dfx.apply_preset() == {'FINISHED'}
    p1, p2 = core.parts(first), core.parts(second)
    assert p1["world"] != p2["world"]
    assert scene.world == p2["world"]
    assert presets.capture_look(first)["background"] == presets.BUILTIN_PRESETS["REFERENCE"]["background"]
    assert presets.capture_look(second)["background"] == presets.BUILTIN_PRESETS["CYBER"]["background"]

    # Framing the first effect makes its world current without changing the second.
    select_only(first)
    assert bpy.ops.dfx.camera() == {'FINISHED'}
    assert scene.world == p1["world"]
    assert presets.capture_look(second)["background"] == presets.BUILTIN_PRESETS["CYBER"]["background"]

    # The panel offers a button whenever another effect's world is current.
    select_only(second)
    layout = FakeLayout()
    ui.draw_look(layout, bpy.context)
    assert any(name == "operator" and args and args[0] == "dfx.use_world"
               for name, args, kw in layout.calls)
    assert bpy.ops.dfx.use_world() == {'FINISHED'}
    assert scene.world == p2["world"]
    layout = FakeLayout()
    ui.draw_look(layout, bpy.context)
    assert not any(name == "operator" and args and args[0] == "dfx.use_world"
                   for name, args, kw in layout.calls)

    # Removing the first effect falls back to the remaining effect's world.
    select_only(first)
    assert bpy.ops.dfx.remove() == {'FINISHED'}
    assert scene.world == p2["world"]
    bg = next(n for n in scene.world.node_tree.nodes if n.type == 'BACKGROUND')
    assert materials.to_hex(bg.inputs[0].default_value) == presets.BUILTIN_PRESETS["CYBER"]["background"]

    # If the effect world itself was deleted, the button reports a warning instead of crashing.
    bpy.data.worlds.remove(p2["world"])
    assert scene.world is None
    select_only(second)
    assert bpy.ops.dfx.use_world() == {'CANCELLED'}


@test("camera and render setup")
def test_camera_render():
    effect = make_effect()
    scene = bpy.context.scene
    assert bpy.ops.dfx.camera() == {'FINISHED'}
    cam = scene.camera
    assert cam is not None and core.parts(effect)["camera"] == cam
    assert (scene.render.resolution_x, scene.render.resolution_y) == (1200, 1600)
    # calling again updates the same camera instead of duplicating it
    count_before = len([o for o in bpy.data.objects if o.type == 'CAMERA'])
    assert bpy.ops.dfx.camera() == {'FINISHED'}
    assert len([o for o in bpy.data.objects if o.type == 'CAMERA']) == count_before == 1

    # The model, downward streaks, longest crown streak and highest dust must fit,
    # including extreme Length Up / Dust Height / Length Down values.
    bpy.context.view_layer.update()
    b = effect["dfx_bounds"]
    low, high = Vector(b[:3]), Vector(b[3:])
    extent = high - low
    height = max(extent.z, max(extent) * 0.3)
    for up, rise, down in ((0.28, 0.45, 0.70), (0.0, 5.0, 3.0), (3.0, 0.0, 3.0),
                           (3.0, 5.0, 3.0), (0.28, 0.45, 0.0)):
        set_param(effect, "up", up)
        set_param(effect, "rise", rise)
        set_param(effect, "down", down)
        assert bpy.ops.dfx.camera() == {'FINISHED'}
        cam = scene.camera
        top = low.z + height * (1.0 + max(up, rise))
        bottom = low.z - (height * 0.12 if down > 0.0 else 0.0)
        for fx in (0.0, 0.25, 0.5, 0.75, 1.0):
            for fy in (0.0, 0.5, 1.0):
                for z in (bottom, low.z, (low.z + top) / 2.0, top):
                    corner = Vector((low.x + extent.x * fx, low.y + extent.y * fy, z))
                    co = world_to_camera_view(scene, cam, corner)
                    assert -0.02 <= co.x <= 1.02 and -0.02 <= co.y <= 1.02 and co.z > 0, (
                        up, rise, down, corner, co)
    for key, value in (("up", 0.28), ("rise", 0.45), ("down", 0.70)):
        set_param(effect, key, value)
    assert bpy.ops.dfx.camera() == {'FINISHED'}

    # camera framing reacts to longer streaks
    set_param(effect, "up", 0.9)
    bpy.ops.dfx.camera()
    moved = scene.camera.location.copy()
    set_param(effect, "up", 0.28)
    bpy.ops.dfx.camera()
    assert scene.camera.location != moved

    assert bpy.ops.dfx.render_setup() == {'FINISHED'}
    assert scene.render.engine == core.eevee_engine()
    assert scene.view_settings.view_transform == 'Standard'
    assert scene.render.film_transparent is False
    try:
        assert scene.eevee.taa_render_samples >= 96
    except AttributeError:
        pass
    assert scene.cycles.transparent_max_bounces >= 96


@test("refresh bounds: edited sources update grids, glow and camera, keeping controls, keys and look")
def test_refresh_bounds():
    effect = make_effect()
    model = core.sources(effect)[0]
    scene = bpy.context.scene
    p = core.parts(effect)
    ng = p["nodes"]
    old_bounds = list(effect["dfx_bounds"])
    old_extent = Vector(old_bounds[3:]) - Vector(old_bounds[:3])
    node_count = len(ng.nodes)

    scene.dfx_preset = "CYBER"
    assert bpy.ops.dfx.apply_preset() == {'FINISHED'}
    set_param(effect, "up", 0.8)
    set_param(effect, "dust", 42000.0)
    set_param(effect, "streaks", 9000.0)
    set_param(effect, "viewport", 0.6)
    scene.frame_start, scene.frame_end = 1, 24
    scene.frame_set(1)
    assert bpy.ops.dfx.keyframe_reveal() == {'FINISHED'}
    look = presets.capture_look(effect)

    # Edit the source with Show Original on, as the panel suggests.
    assert bpy.ops.dfx.toggle_source() == {'FINISHED'}
    model.location.z += 1.5
    model.scale = (1.6, 1.0, 2.0)
    bpy.context.view_layer.update()
    # Make one more edit in Edit Mode; Refresh Bounds must commit it and exit Edit Mode.
    select_only(model)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(model.data)
    for vert in bm.verts:
        vert.co.z += 0.5
    bmesh.update_edit_mesh(model.data)
    bm.free()
    assert bpy.ops.dfx.refresh_bounds() == {'FINISHED'}
    assert bpy.context.mode == 'OBJECT'
    info = core.measure(bpy.context, [model])
    assert info is not None
    low, high = info["low"], info["high"]
    assert abs((high - low).z - old_extent.z) > 1e-3, "test setup did not change the model size"

    bounds = effect["dfx_bounds"]
    for got, want in zip(bounds, [*low, *high]):
        assert abs(got - want) < 1e-4, (got, want)
    q = core.parts(effect)
    assert q["nodes"] == ng and q["model"] == p["model"] and q["streak"] == p["streak"]
    assert q["glow"] == p["glow"] and q["glow_mat"] == p["glow_mat"]
    assert core.get_modifier(effect).node_group == ng
    assert len(ng.nodes) == node_count, "refreshing should not pile up nodes"

    for key, want in (("up", 0.8), ("dust", 42000.0), ("streaks", 9000.0), ("viewport", 0.6)):
        got = core.get_input(*input_sock(effect, key))
        assert abs(got - want) < 1e-4, (key, got)
    mid = (scene.frame_start + scene.frame_end) // 2
    scene.frame_set(mid)
    bpy.context.view_layer.update()
    assert 0.3 < core.get_input(*input_sock(effect, "amount")) < 0.7
    scene.frame_set(scene.frame_end)
    bpy.context.view_layer.update()
    assert abs(core.get_input(*input_sock(effect, "amount")) - 1.0) < 1e-4

    after = presets.capture_look(effect)
    for key in presets.LOOK_KEYS:
        assert after[key] == look[key], (key, after[key], look[key])
    assert scene.world == q["world"]
    bg = next(n for n in scene.world.node_tree.nodes if n.type == 'BACKGROUND')
    assert materials.to_hex(bg.inputs[0].default_value) == look["background"]

    extent = high - low
    center = (low + high) / 2
    glow = q["glow"]
    xs = [v.co.x for v in glow.data.vertices]
    ys = [v.co.y for v in glow.data.vertices]
    assert abs(max(xs) - extent.x * 1.3) < 1e-4 and abs(min(xs) + extent.x * 1.3) < 1e-4
    assert abs(max(ys) - extent.y * 1.3) < 1e-4
    assert abs(glow.location.x - center.x) < 1e-4 and abs(glow.location.y - center.y) < 1e-4
    assert abs(glow.location.z - (info["zmin"] - info["height"] * 0.03)) < 1e-4
    assert [m for m in glow.data.materials] == [q["glow_mat"]]

    cam = scene.camera
    assert cam is not None and cam == q["camera"]
    top = low.z + info["height"] * (1.0 + 0.8)  # inside the camera's designed crown allowance
    for fx in (0.0, 0.5, 1.0):
        for fy in (0.0, 0.5, 1.0):
            for z in (low.z, top):
                corner = Vector((low.x + extent.x * fx, low.y + extent.y * fy, z))
                co = world_to_camera_view(scene, cam, corner)
                assert -0.02 <= co.x <= 1.02 and -0.02 <= co.y <= 1.02 and co.z > 0, (corner, co)

    # Refresh must also work with the source hidden again, as it normally is.
    assert bpy.ops.dfx.toggle_source() == {'FINISHED'}
    bpy.context.view_layer.update()
    assert model.hide_get() is True
    assert bpy.ops.dfx.refresh_bounds() == {'FINISHED'}
    for got, want in zip(effect["dfx_bounds"], [*low, *high]):
        assert abs(got - want) < 1e-4, (got, want)
    assert presets.capture_look(effect) == after
    assert scene.world == q["world"]

    if effect.animation_data:
        effect.animation_data_clear()
    set_param(effect, "amount", 1.0)
    scene.frame_set(1)


@test("animation: Keyframe Reveal animates Effect Amount from 0 to 1")
def test_keyframes():
    effect = make_effect()
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 24
    scene.frame_set(1)
    set_param(effect, "amount", 1.0)
    set_param(effect, "viewport", 1.0)
    assert bpy.ops.dfx.keyframe_reveal() == {'FINISHED'}
    mod, sock = input_sock(effect, "amount")
    scene.frame_set(1)
    bpy.context.view_layer.update()
    v_start = core.get_input(mod, sock)
    p_start = poly_count(effect)
    scene.frame_set(12)
    bpy.context.view_layer.update()
    v_mid = core.get_input(mod, sock)
    p_mid = poly_count(effect)
    scene.frame_set(24)
    bpy.context.view_layer.update()
    v_end = core.get_input(mod, sock)
    p_end = poly_count(effect)
    print(f"    amount @1={v_start:.3f} ({p_start} polys), @12={v_mid:.3f} ({p_mid} polys), "
          f"@24={v_end:.3f} ({p_end} polys)")
    assert abs(v_start - 0.0) < 1e-4 and abs(v_end - 1.0) < 1e-4
    assert 0.3 < v_mid < 0.6
    assert p_start < p_mid < p_end
    # clean up animation so later tests see the full effect
    if effect.animation_data:
        effect.animation_data_clear()
    set_param(effect, "amount", 1.0)
    scene.frame_set(1)


@test("show original toggle")
def test_toggle_source():
    effect = make_effect()
    model = core.sources(effect)[0]
    assert model.hide_get() is True
    assert bpy.ops.dfx.toggle_source() == {'FINISHED'}
    assert model.hide_get() is False and model.hide_render is True
    assert bool(effect["dfx_show_source"]) is True
    assert bpy.ops.dfx.toggle_source() == {'FINISHED'}
    assert model.hide_get() is True
    assert bool(effect["dfx_show_source"]) is False


@test("rename tolerance and missing-part robustness")
def test_rename_robustness():
    effect = make_effect()
    p = core.parts(effect)
    effect.name = "Hero Effect"
    p["streak"].name = "Custom Streak Material"
    p["nodes"].name = "Custom Nodes"
    p["glow"].name = "Custom Glow"
    p["collection"].name = "Custom Source"
    bpy.context.view_layer.update()
    assert core.active_effect(bpy.context) == effect
    for key in ("model", "streak", "glow_mat", "glow", "nodes", "collection", "world"):
        assert core.parts(effect)[key] is not None, key
    assert bpy.ops.dfx.apply_preset() == {'FINISHED'}
    # deleting a material must not crash the operators or panel drawing
    bpy.data.materials.remove(p["model"])
    assert core.parts(effect)["model"] is None
    layout = FakeLayout()
    ui.draw_look(layout, bpy.context)
    assert any("missing" in str(args).lower() + str(kw).lower()
               for name, args, kw in layout.calls if name == "label")
    assert bpy.ops.dfx.apply_preset() == {'CANCELLED'}
    captured = presets.capture_look(effect)   # still works with the streak material only
    assert captured["dust"] == presets.BUILTIN_PRESETS["REFERENCE"]["dust"]
    # removing the modifier must not crash the panel or the keyframe helper
    mod = core.get_modifier(effect)
    effect.modifiers.remove(mod)
    layout = FakeLayout()
    ui.draw_shape(layout, bpy.context)
    ui.draw_dust(layout, bpy.context)
    ui.draw_output(layout, bpy.context)
    assert bpy.ops.dfx.reset_shape() == {'CANCELLED'}
    assert bpy.ops.dfx.keyframe_reveal() == {'CANCELLED'}
    assert bpy.ops.dfx.refresh_bounds() == {'CANCELLED'}


@test("panel draw smoke test (all states)")
def test_ui_draw():
    fresh_scene()
    layout = FakeLayout()
    ui.draw_main(layout, bpy.context)  # no effect yet: only the create button and hint
    assert any(name == "operator" and args and args[0] == "dfx.create" for name, args, kw in layout.calls)
    prop_calls = [args for name, args, kw in layout.calls if name == "prop"]
    assert len(prop_calls) == 1 and prop_calls[0][1] == "dfx_preset", prop_calls

    model = make_temple()
    select_only(model)
    bpy.ops.dfx.create()
    for draw in (ui.draw_main, ui.draw_shape, ui.draw_dust, ui.draw_look, ui.draw_output):
        layout = FakeLayout()
        draw(layout, bpy.context)
        bad = layout.check_props()
        assert bad == [], (draw.__name__, bad)
        assert layout.calls, draw.__name__
    # operator buttons present where expected
    layout = FakeLayout()
    ui.draw_main(layout, bpy.context)
    ops = {args[0] for name, args, kw in layout.calls if name == "operator" and args}
    assert {"dfx.create", "dfx.apply_preset", "dfx.toggle_source", "dfx.camera",
            "dfx.render_setup", "dfx.refresh_bounds", "dfx.remove"} <= ops, ops
    # user preset shows the delete button
    bpy.context.scene.dfx_preset = "CYBER"
    bpy.ops.dfx.preset_save(preset_name="Layout Test")
    layout = FakeLayout()
    ui.draw_main(layout, bpy.context)
    ops = {args[0] for name, args, kw in layout.calls if name == "operator" and args}
    assert "dfx.preset_delete" in ops
    bpy.ops.dfx.preset_delete()


@test("multiple effects coexist and Remove restores everything")
def test_multiple_and_remove():
    fresh_scene()
    temple = make_temple()
    select_only(temple)
    bpy.ops.dfx.create()
    first = core.active_effect(bpy.context)
    bpy.ops.mesh.primitive_cube_add(location=(4, 0, 1))
    cube = bpy.context.active_object
    cube.name = "Cube"
    select_only(cube)
    bpy.ops.dfx.create()
    second = core.active_effect(bpy.context)
    assert second is not first and first.name == "Dissolve FX"
    p1, p2 = core.parts(first), core.parts(second)
    for key in ("model", "streak", "glow_mat", "glow", "nodes", "collection", "world"):
        assert p1[key] is not None and p2[key] is not None and p1[key] != p2[key], key
    assert core.sources(first) == [temple] and core.sources(second) == [cube]
    assert p1["nodes"].name != p2["nodes"].name
    first_name, second_name = first.name, second.name

    # glow object selects its own effect
    bpy.context.view_layer.objects.active = p2["glow"]
    bpy.context.view_layer.objects.active.select_set(True)
    assert core.active_effect(bpy.context) == second

    # remove second effect
    select_only(second)
    assert bpy.ops.dfx.remove() == {'FINISHED'}
    assert second_name not in bpy.data.objects
    assert cube.name in bpy.data.objects and cube.hide_get() is False
    assert temple.hide_get() is True and first_name in bpy.data.objects
    for key in ("model", "streak", "glow_mat", "glow", "nodes", "collection"):
        assert core.parts(first)[key] is not None, key
    assert core.active_effect(bpy.context) == first
    assert poly_count(first) > 1000

    # keyframed/animated effect can also be removed cleanly
    bpy.ops.dfx.keyframe_reveal()
    select_only(first)
    assert bpy.ops.dfx.remove() == {'FINISHED'}
    assert first_name not in bpy.data.objects
    assert temple.hide_get() is False and temple.hide_render is False
    assert not any(o.get("dfx_uid") for o in bpy.data.objects)
    assert not any(m.get("dfx_uid") for m in bpy.data.materials)
    assert not any(c.get("dfx_uid") for c in bpy.data.collections)
    assert not any(g.get("dfx_uid") for g in bpy.data.node_groups)
    assert not any(w.get("dfx_uid") for w in bpy.data.worlds)
    assert core.active_effect(bpy.context) is None
    # source object survived collection removal and is still in the scene
    assert temple.name in bpy.context.scene.objects


@test("orphan cleanup: manually deleting the effect restores sources and removes parts")
def test_orphan_cleanup():
    effect = make_effect()
    uid = effect["dfx_uid"]
    source = core.sources(effect)[0]
    assert bpy.ops.dfx.camera() == {'FINISHED'}
    scene = bpy.context.scene
    # Simulate the user deleting the generated object directly in the Outliner.
    bpy.data.objects.remove(effect, do_unlink=True)
    bpy.context.view_layer.update()
    assert core.find_effect(uid) is None
    assert source.hide_get() is False and source.hide_render is False
    assert source.get("dfx_role") is None and source.get("dfx_uid") is None
    for store in (bpy.data.objects, bpy.data.meshes, bpy.data.materials,
                  bpy.data.node_groups, bpy.data.collections, bpy.data.cameras,
                  bpy.data.worlds):
        assert not any(item.get("dfx_uid") == uid for item in store), store
    assert scene.world is None
    assert core.active_effect(bpy.context) is None


@test("duplicate protection: copying the effect object keeps one owner per UID")
def test_duplicate_effect():
    effect = make_effect()
    source = core.sources(effect)[0]
    duplicate = effect.copy()
    duplicate.data = effect.data.copy()
    bpy.context.scene.collection.objects.link(duplicate)
    bpy.context.view_layer.update()
    effect_objects = [o for o in bpy.data.objects if o.get("dfx_role") == core.ROLE_EFFECT]
    assert effect_objects == [effect], [o.name for o in effect_objects]
    assert core.parts(effect)["nodes"] is not None
    # The original still cleans up normally after the copy was discarded.
    select_only(effect)
    assert bpy.ops.dfx.remove() == {'FINISHED'}
    assert source.hide_get() is False and not source.get("dfx_uid")


@test("invalid input is rejected without leftovers")
def test_invalid_input():
    fresh_scene()
    assert bpy.ops.dfx.create() == {'CANCELLED'}
    bpy.ops.mesh.primitive_plane_add()
    plane = bpy.context.active_object
    plane.data.clear_geometry()
    select_only(plane)
    assert bpy.ops.dfx.create() == {'CANCELLED'}
    assert not any(o.get("dfx_uid") for o in bpy.data.objects)
    assert not any(m.get("dfx_uid") for m in bpy.data.materials)
    assert not any(g.get("dfx_uid") for g in bpy.data.node_groups)
    assert plane.hide_get() is False


@test("preset modules: sanitize and slug edge cases")
def test_preset_helpers():
    clean = presets.sanitize_preset({"streak": [[0.9, "#AABBCC"], [0.1, "#001122"]], "glow": "#FFFFFF"})
    assert clean["streak"] == [(0.1, "#001122"), (0.9, "#aabbcc")]
    assert clean["glow"] == "#ffffff"
    assert presets.sanitize_preset("junk")["opacity"] == 0.75
    assert presets._slugify("  My  Cool Look!! ") == "my_cool_look"
    assert presets._slugify("!!!") == "preset"
    assert materials.to_hex(materials.linear("#ff7a50")) == "#ff7a50"


@test("save and reload: effect survives a .blend round trip")
def test_roundtrip():
    fresh_scene()
    model = make_temple()
    select_only(model)
    bpy.ops.dfx.create()
    effect = core.active_effect(bpy.context)
    bpy.context.scene.dfx_preset = "EMERALD"
    bpy.ops.dfx.apply_preset()
    bpy.ops.dfx.camera()
    uid = effect["dfx_uid"]
    path = os.path.join(tempfile.gettempdir(), "dfx_roundtrip_test.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    effect = core.find_effect(uid)
    assert effect is not None
    # no active object needed: the scene remembers the active effect
    for obj in bpy.context.view_layer.objects:
        obj.select_set(False)
    bpy.context.view_layer.objects.active = None
    assert core.active_effect(bpy.context) == effect
    for key, part in core.parts(effect).items():
        assert part is not None, key
    layout = FakeLayout()
    ui.draw_look(layout, bpy.context)
    assert layout.check_props() == []
    # driver survived the round trip
    p = core.parts(effect)
    p["model"].node_tree.nodes["bright"].outputs[0].default_value = 1.5
    bpy.context.view_layer.update()
    ev = p["streak"].evaluated_get(bpy.context.evaluated_depsgraph_get())
    assert abs(ev.node_tree.nodes["bright"].outputs[0].default_value - 1.5) < 1e-4
    assert bpy.ops.dfx.remove() == {'FINISHED'}
    try:
        os.remove(path)
    except OSError:
        pass


# ------------------------------------------------------------------ recipe API tests
def _alt_control_value(control):
    """A valid non-default value for a registry control (for round-trip tests)."""
    if control.kind == "float":
        default = float(control.default)
        low, high = float(control.minimum), float(control.maximum)
        if default > low + 1e-9:
            value = low + (default - low) * 0.5
        else:
            value = low + (high - low) * 0.25
        return round(value, 3)
    if control.kind == "int":
        return int(control.default) + 7
    if control.kind == "color":
        return "#123abc"
    if control.kind == "ramp":
        return [[0.0, "#112233"], [0.4, "#a0b0c0"], [1.0, "#fedcba"]]
    raise AssertionError(f"no alternate value for {control.key}")


def _normalized(section, name, value):
    return recipe.validate_recipe({section: {name: value}})[section][name]


def _tmp_dir():
    return tempfile.mkdtemp(prefix="dfx_addon_test_")


def _recipe_errors(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except api.RecipeError as exc:
        return exc
    raise AssertionError("expected api.RecipeError")


@test("api: create from dict, preset id and file; capture matches; invalid input leaves nothing")
def test_api_create_capture():
    fresh_scene()
    model = make_temple()
    raw = {"schema": 1, "name": "Hero", "description": "api test",
           "shape": {"streak_count": 4321, "dust_count": 21000},
           "look": {"brightness": 1.3, "dust_color": "#123456"}}
    fx = api.create_effect(sources=[model], recipe=raw, name="Hero FX")
    assert fx is not None and fx.name == "Hero FX" and fx.get("dfx_role") == core.ROLE_EFFECT
    assert json.loads(fx["dfx_recipe"]) == api.capture_recipe(fx)
    captured = api.capture_recipe(fx)
    assert captured["schema"] == 1 and captured["name"] == "Hero" and captured["description"] == "api test"
    assert captured["shape"] == {**registry.default_section("shape"), **raw["shape"]}
    for key, value in raw["look"].items():
        assert captured["look"][key] == value, (key, captured["look"][key])
    # omitted look keys start from the reference look, not the bare node defaults
    assert captured["look"]["streak_ramp"] == registry.default_section("look")["streak_ramp"]
    assert captured["look"]["background_color"] == registry.default_section("look")["background_color"]
    assert recipe.dump_recipe(captured) == fx["dfx_recipe"]
    assert fx.get("dfx_recipe_source", "") in ("", None)
    assert list(fx["dfx_recipe_scope"]) == ["shape", "look"]
    api.remove_effect(fx)
    assert model.get("dfx_uid") is None and model.hide_get() is False

    # preset id: look-only, shape stays at defaults
    fx2 = api.create_effect(sources=[model], recipe="EMERALD")
    for key, value in presets.BUILTIN_RECIPES["EMERALD"]["look"].items():
        assert api.get_control(fx2, f"look.{key}") == value, key
    assert api.capture_recipe(fx2)["shape"] == registry.default_section("shape")
    assert fx2.get("dfx_recipe_source", "") in ("", None)
    api.remove_effect(fx2)

    # file path (strict validation applies)
    folder = _tmp_dir()
    try:
        path = os.path.join(folder, "hero.json")
        assert api.write_recipe(raw, path) == os.path.abspath(path)
        fx3 = api.create_effect(sources=[model], recipe=path)
        assert fx3["dfx_recipe_source"] == path
        assert api.capture_recipe(fx3) == captured
        assert json.loads(fx3["dfx_recipe"]) == captured
        api.remove_effect(fx3)

        # unknown keys/metadata only recipe is preserved in the snapshot too
        fx4 = api.create_effect(sources=[model], recipe={"schema": 1, "name": "Meta",
                                                         "future_section": {"a": 1}})
        snap = json.loads(fx4["dfx_recipe"])
        assert snap["name"] == "Meta" and snap["future_section"] == {"a": 1}
        assert api.capture_recipe(fx4)["look"] == registry.default_section("look")
        api.remove_effect(fx4)
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    # recipe=None reproduces the reference look
    fx5 = api.create_effect(sources=[model], recipe=None)
    assert api.capture_recipe(fx5)["look"] == registry.default_section("look")
    api.remove_effect(fx5)

    # invalid input fails before creating anything and leaves no leftovers
    existing = [o for o in bpy.data.objects if o.get("dfx_role") == core.ROLE_EFFECT]
    for bad in ({"schema": 1, "look": {"brightness": "nope"}},
                {"schema": 1, "shape": {"seed": 1.5}},
                "NOT_A_PRESET", os.path.join(folder, "missing.json")):
        _recipe_errors(api.create_effect, sources=[model], recipe=bad)
    assert [o for o in bpy.data.objects if o.get("dfx_role") == core.ROLE_EFFECT] == existing
    assert model.get("dfx_uid") is None and model.hide_get() is False


@test("api: set_control/get_control/controls round-trip every registry control")
def test_api_controls():
    effect = make_effect()
    mod = core.get_modifier(effect)
    ng = mod.node_group
    for control in registry.CONTROLS:
        alt = _alt_control_value(control)
        want = _normalized(control.section, control.name, alt)
        assert api.get_control(effect, control.key) == _normalized(
            control.section, control.name, api.get_control(effect, control.key))
        returned = api.set_control(effect, control.key, alt)
        assert returned == want, (control.key, returned, want)
        assert api.get_control(effect, control.key) == want, (control.key, api.get_control(effect, control.key), want)
        assert api.controls(effect)[control.key] == want, control.key
        if control.binding == "gn_input":
            sock = core.find_socket(ng, control.gn_label)
            assert sock is not None, control.gn_label
            assert abs(core.get_input(mod, sock) - float(want)) < 1e-4, (control.key, core.get_input(mod, sock))
        else:
            live = recipe.validate_recipe({"look": presets.capture_look_values(effect)})
            assert live["look"][control.name] == want, (control.key, live["look"][control.name], want)
        snapshot = json.loads(effect["dfx_recipe"])
        assert snapshot[control.section][control.name] == want, control.key
    # everything is visible through one controls() call
    all_values = api.controls(effect)
    assert set(all_values) == {control.key for control in registry.CONTROLS}
    assert api.capture_recipe(effect)["shape"] == {c.name: all_values[c.key]
                                                    for c in registry.section_controls("shape")}
    assert api.capture_recipe(effect)["look"] == {c.name: all_values[c.key]
                                                  for c in registry.section_controls("look")}

    # invalid values raise and leave the live value untouched
    before = api.get_control(effect, "shape.seed")
    exc = _recipe_errors(api.set_control, effect, "shape.seed", -5)
    assert exc.errors[0][0] == "shape.seed" and api.get_control(effect, "shape.seed") == before
    for key, bad in (("shape.effect_amount", 2.0), ("shape.seed", 1.5), ("shape.streak_count", "many"),
                     ("look.brightness", "x"), ("look.brightness", 99), ("look.dust_color", "red"),
                     ("look.streak_ramp", [[0.0, "#000000"]]),
                     ("look.streak_ramp", [[2.0, "#000000"], [1.0, "#ffffff"]]),
                     ("look.floor_glow", None), ("shape.nope", 1), ("look.nope", 1)):
        _recipe_errors(api.set_control, effect, key, bad)
    _recipe_errors(api.get_control, effect, "shape.nope")
    _recipe_errors(api.controls, None)
    _recipe_errors(api.set_control, None, "shape.seed", 1)
    # the rejected batch did not change anything
    assert api.capture_recipe(effect)["shape"]["seed"] == before
    assert 0.0 <= api.get_control(effect, "look.brightness") <= 10.0


@test("api: keyframe_control animates Geometry Nodes inputs and rejects other bindings")
def test_api_keyframes():
    effect = make_effect()
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 20
    scene.frame_set(1)
    assert api.keyframe_control(effect, "shape.effect_amount", 1, 0.0) == 0.0
    assert api.keyframe_control(effect, "shape.effect_amount", 20, 1.0) == 1.0
    scene.frame_set(1)
    bpy.context.view_layer.update()
    assert abs(api.get_control(effect, "shape.effect_amount") - 0.0) < 1e-4
    scene.frame_set(10)
    bpy.context.view_layer.update()
    mid = api.get_control(effect, "shape.effect_amount")
    assert 0.3 < mid < 0.7, mid
    scene.frame_set(20)
    bpy.context.view_layer.update()
    assert abs(api.get_control(effect, "shape.effect_amount") - 1.0) < 1e-4
    # value=None keys the current value (int controls pick the current integer)
    scene.frame_set(5)
    bpy.context.view_layer.update()
    current = api.get_control(effect, "shape.streak_count")
    assert api.keyframe_control(effect, "shape.streak_count", 5) == int(current)
    scene.frame_set(12)
    bpy.context.view_layer.update()
    assert abs(api.get_control(effect, "shape.streak_count") - int(current)) < 1e-4
    # only gn_input bindings can be keyframed
    for key, value in (("look.brightness", 1.0), ("look.dust_color", "#112233"),
                       ("look.streak_ramp", [[0.0, "#000000"], [1.0, "#ffffff"]])):
        _recipe_errors(api.keyframe_control, effect, key, 1, value)
    _recipe_errors(api.keyframe_control, effect, "shape.effect_amount", 1, 2.0)
    _recipe_errors(api.keyframe_control, effect, "shape.nope", 1, 1.0)
    if effect.animation_data:
        effect.animation_data_clear()
    scene.frame_set(1)
    api.set_control(effect, "shape.effect_amount", 1.0)


@test("api: write_recipe/read_recipe are canonical and atomic; // resolves after saving .blend")
def test_api_write_read():
    effect = make_effect()
    folder = _tmp_dir()
    try:
        # unsaved .blend: a '//' path raises a clear error
        exc = _recipe_errors(api.write_recipe, effect, "//nope.json")
        assert "save the .blend" in str(exc), str(exc)
        assert api.apply_recipe(effect, {"schema": 1, "name": "Saved Recipe",
                                         "description": "written by test",
                                         "look": {"dust_color": "#112233"}}) == "live"
        api.set_control(effect, "shape.seed", 42)
        api.set_control(effect, "look.streak_ramp",
                        [[0.0, "#102030"], [0.5, "#a0b0c0"], [1.0, "#fedcba"]])
        blend = os.path.join(folder, "scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend)
        expected = api.capture_recipe(effect)
        written = api.write_recipe(effect, "//recipes/hero.json")
        target = os.path.join(folder, "recipes", "hero.json")
        assert written == os.path.abspath(target) and os.path.isfile(target)
        with open(target, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
        assert "\r" not in text and text.endswith("\n") and not text.endswith("\n\n")
        assert text == recipe.dumps_canonical(expected), "capture != canonical file text"
        assert sorted(os.listdir(os.path.dirname(target))) == ["hero.json"]
        assert not any(name.endswith(".tmp") for name in os.listdir(folder))
        data = api.read_recipe("//recipes/hero.json")
        assert data == expected and data["schema"] == 1 and data["name"] == "Saved Recipe"
        assert data["shape"]["seed"] == 42 and data["look"]["dust_color"] == "#112233"

        # read back into a second effect: identical snapshot and captured recipe
        cube = add_box("Second Model", (4, 0, 0.5), (1, 1, 1))
        second = api.create_effect(sources=[cube], recipe="//recipes/hero.json")
        assert second["dfx_recipe_source"] == "//recipes/hero.json"
        assert api.capture_recipe(second) == expected
        assert second["dfx_recipe"] == effect["dfx_recipe"]
        api.remove_effect(second)

        # dict targets validate and write canonically too
        dict_path = os.path.join(folder, "dict.json")
        assert api.write_recipe({"name": "Dict", "shape": {"seed": 3}}, dict_path) == os.path.abspath(dict_path)
        loaded = api.read_recipe(dict_path)
        assert loaded == recipe.validate_recipe({"name": "Dict", "shape": {"seed": 3}})
        dict_bad = os.path.join(folder, "bad.json")
        _recipe_errors(api.write_recipe, {"schema": 1, "look": {"brightness": "x"}}, dict_bad)
        assert not os.path.exists(dict_bad)
        _recipe_errors(api.write_recipe, "not-an-effect-or-dict", dict_bad)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@test("api: apply_recipe patches sections atomically; scene sections stay untouched")
def test_api_apply_sections():
    effect = make_effect()
    scene = bpy.context.scene
    base = {"schema": 1, "name": "Base", "shape": {"streak_count": 4321, "dust_count": 21000},
            "look": {"brightness": 1.3, "glow_color": "#123456"},
            "future_top": {"keep": [1, 2]}}
    assert api.apply_recipe(effect, base) == "live"
    snap = json.loads(effect["dfx_recipe"])
    assert snap["future_top"] == {"keep": [1, 2]} and snap["name"] == "Base"

    # look-only patch keeps shape, other look keys and metadata
    assert api.apply_recipe(effect, {"look": {"streak_opacity": 0.42,
                                              "unknown_look_key": 5}}) == "live"
    assert api.get_control(effect, "shape.streak_count") == 4321
    assert api.get_control(effect, "look.brightness") == 1.3
    assert api.get_control(effect, "look.streak_opacity") == 0.42
    cap = api.capture_recipe(effect)
    assert cap["look"]["unknown_look_key"] == 5 and cap["future_top"] == {"keep": [1, 2]}
    assert cap["name"] == "Base" and cap["look"]["glow_color"] == "#123456"
    assert cap["shape"]["streak_count"] == 4321
    assert effect.get("dfx_recipe_source", "") in ("", None)

    # shape-only patch keeps the look
    assert api.apply_recipe(effect, {"shape": {"seed": 77}}) == "live"
    assert api.get_control(effect, "shape.seed") == 77
    assert api.get_control(effect, "shape.streak_count") == 4321
    assert api.get_control(effect, "look.streak_opacity") == 0.42

    # explicit sections restrict which effect sections are applied
    both = {"shape": {"streak_count": 55}, "look": {"brightness": 2.2}}
    assert api.apply_recipe(effect, both, sections=("look",)) == "live"
    assert api.get_control(effect, "look.brightness") == 2.2
    assert api.get_control(effect, "shape.streak_count") == 4321
    assert api.apply_recipe(effect, both, sections="shape") == "live"
    assert api.get_control(effect, "shape.streak_count") == 55
    assert api.get_control(effect, "look.brightness") == 2.2

    # an invalid recipe is rejected as a whole: no half-applied values
    before = api.capture_recipe(effect)
    _recipe_errors(api.apply_recipe, effect, {"shape": {"seed": 999},
                                              "look": {"brightness": "nope"}})
    assert api.get_control(effect, "shape.seed") == 77
    assert api.capture_recipe(effect) == before

    # camera/render are not available sections in this release: explicit requests fail clearly
    prior = (scene.render.resolution_x, scene.render.resolution_y, scene.render.engine)
    scene_recipe = {"schema": 1, "camera": {"lens": 50}, "render": {"resolution_x": 640},
                    "look": {"brightness": 1.5}}
    for bad in ("camera", "render", ("look", "camera"), ("bogus",)):
        exc = _recipe_errors(api.apply_recipe, effect, scene_recipe, sections=bad)
        assert "camera" in str(exc) or "render" in str(exc) or "bogus" in str(exc), str(exc)
    assert api.get_control(effect, "look.brightness") == 2.2  # section check happens before applying
    # default apply ignores and preserves unknown scene sections without touching the scene
    assert api.apply_recipe(effect, scene_recipe) == "live"
    assert api.get_control(effect, "look.brightness") == 1.5
    cap = api.capture_recipe(effect)
    assert cap["camera"] == {"lens": 50} and cap["render"] == {"resolution_x": 640}
    assert (scene.render.resolution_x, scene.render.resolution_y, scene.render.engine) == prior
    assert api.apply_recipe(effect, scene_recipe, sections="all") == "live"
    assert (scene.render.resolution_x, scene.render.resolution_y, scene.render.engine) == prior
    # a metadata/unknown-only recipe is a no-op for an existing effect
    assert api.apply_recipe(effect, {"name": "Only Metadata", "future": 1}) == "noop"
    assert api.capture_recipe(effect)["name"] == "Base"
    # bad recipe refs / effect objects
    _recipe_errors(api.apply_recipe, effect, "NO_SUCH_PRESET")
    _recipe_errors(api.apply_recipe, effect, {"schema": 1, "look": {"brightness": "x"}})
    _recipe_errors(api.apply_recipe, None, base)
    _recipe_errors(api.capture_recipe, None)
    _recipe_errors(api.resolve_recipe, "NO_SUCH_PRESET")


@test("api: reload_recipe re-reads the file, honours recorded scope and errors clearly")
def test_api_reload():
    effect = make_effect()
    folder = _tmp_dir()
    try:
        path = os.path.join(folder, "live.json")
        recipe.write_recipe_file({"schema": 1, "name": "Live",
                                  "shape": {"streak_count": 1234},
                                  "look": {"brightness": 0.7}}, path)
        assert api.apply_recipe(effect, path) == "live"
        assert effect["dfx_recipe_source"] == path
        assert list(effect["dfx_recipe_scope"]) == ["shape", "look"]
        assert api.get_control(effect, "shape.streak_count") == 1234
        assert api.get_control(effect, "look.brightness") == 0.7
        # edit on disk, reload picks the new values up
        recipe.write_recipe_file({"schema": 1, "name": "Live",
                                  "shape": {"streak_count": 4321, "seed": 9},
                                  "look": {"brightness": 1.4, "dust_color": "#aabbcc"}}, path)
        assert api.reload_recipe(effect) == "live"
        assert api.get_control(effect, "shape.streak_count") == 4321
        assert api.get_control(effect, "shape.seed") == 9
        assert api.get_control(effect, "look.brightness") == 1.4
        assert api.get_control(effect, "look.dust_color") == "#aabbcc"
        assert json.loads(effect["dfx_recipe"])["name"] == "Live"

        # recorded scope: applying look-only remembers ["look"], reload only re-applies look
        recipe.write_recipe_file({"schema": 1, "shape": {"seed": 33}, "look": {"brightness": 0.5}}, path)
        assert api.apply_recipe(effect, path, sections=("look",)) == "live"
        assert list(effect["dfx_recipe_scope"]) == ["look"]
        assert api.get_control(effect, "look.brightness") == 0.5
        assert api.get_control(effect, "shape.seed") == 9
        recipe.write_recipe_file({"schema": 1, "shape": {"seed": 44}, "look": {"brightness": 0.9}}, path)
        assert api.reload_recipe(effect) == "live"
        assert api.get_control(effect, "look.brightness") == 0.9
        assert api.get_control(effect, "shape.seed") == 9
        # explicit sections override the recorded scope
        assert api.reload_recipe(effect, sections="shape") == "live"
        assert api.get_control(effect, "shape.seed") == 44

        # invalid file: clear error, nothing changes
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"schema": 1, "look": {"brightness": "broken"}}')
        exc = _recipe_errors(api.reload_recipe, effect)
        assert "look.brightness" in str(exc)
        assert api.get_control(effect, "shape.seed") == 44
        assert api.get_control(effect, "look.brightness") == 0.9
        # missing file
        os.remove(path)
        exc = _recipe_errors(api.reload_recipe, effect)
        assert "not found" in str(exc) or "could not read" in str(exc), str(exc)
        # no source recorded
        fresh = make_effect()
        exc = _recipe_errors(api.reload_recipe, fresh)
        assert "no recipe file source" in str(exc)
        _recipe_errors(api.reload_recipe, None)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@test("operators: recipe export, apply file and reload work and are registered")
def test_recipe_operators():
    registered = {cls.bl_idname for cls in operators.CLASSES}
    assert {"dfx.recipe_apply_file", "dfx.recipe_export", "dfx.recipe_reload"} <= registered

    effect = make_effect()
    folder = _tmp_dir()
    try:
        api.set_control(effect, "shape.seed", 21)
        api.set_control(effect, "look.glow_color", "#0a0b0c")
        # export to an explicit path
        path = os.path.join(folder, "exported.json")
        assert bpy.ops.dfx.recipe_export(filepath=path) == {'FINISHED'}
        data = api.read_recipe(path)
        assert data["shape"]["seed"] == 21 and data["look"]["glow_color"] == "#0a0b0c"
        assert sorted(os.listdir(folder)) == ["exported.json"]

        # change the effect, then apply the exported file: values are restored and source set
        api.set_control(effect, "shape.seed", 99)
        api.set_control(effect, "look.glow_color", "#ffffff")
        assert effect.get("dfx_recipe_source") in ("", None)
        assert bpy.ops.dfx.recipe_apply_file(filepath=path) == {'FINISHED'}
        assert api.get_control(effect, "shape.seed") == 21
        assert api.get_control(effect, "look.glow_color") == "#0a0b0c"
        assert effect["dfx_recipe_source"] == path

        # reload reads edits from disk
        data["shape"]["seed"] = 55
        recipe.write_recipe_file(data, path)
        assert bpy.ops.dfx.recipe_reload() == {'FINISHED'}
        assert api.get_control(effect, "shape.seed") == 55

        # invalid files are rejected without changing values or the recorded source
        bad = os.path.join(folder, "bad.json")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write('{"schema": 1, "look": {"brightness": "broken"}}')
        assert bpy.ops.dfx.recipe_apply_file(filepath=bad) == {'CANCELLED'}
        assert api.get_control(effect, "shape.seed") == 55
        assert effect["dfx_recipe_source"] == path

        # default export path is //recipes/<effect>.json once the .blend is saved
        blend = os.path.join(folder, "scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend)
        assert bpy.ops.dfx.recipe_export() == {'FINISHED'}
        default_target = os.path.join(folder, "recipes", "dissolve_fx.json")
        assert os.path.isfile(default_target), os.listdir(folder)
        assert api.read_recipe(default_target)["shape"]["seed"] == 55

        # unframed effects without a source: reload poll is false, export still works
        fresh = make_effect()
        assert not bpy.ops.dfx.recipe_reload.poll()
        assert bpy.ops.dfx.recipe_export(filepath=os.path.join(folder, "fresh.json")) == {'FINISHED'}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@test("snapshot: dfx_recipe survives refresh_bounds and a .blend save/reload round trip")
def test_recipe_snapshot_persistence():
    effect = make_effect()
    raw = {"schema": 1, "name": "Persist", "description": "snapshot test",
           "shape": {"streak_count": 2222, "dust_count": 31000},
           "look": {"brightness": 1.25, "glow_color": "#223344"},
           "future_top": {"x": [1, 2]}}
    assert api.apply_recipe(effect, raw) == "live"
    api.set_control(effect, "shape.seed", 17)
    before_snap = effect["dfx_recipe"]
    before_cap = api.capture_recipe(effect)
    assert before_snap == recipe.dumps_canonical(before_cap)
    assert json.loads(before_snap)["future_top"] == {"x": [1, 2]}

    # move the source and refresh bounds: values, snapshot extras and metadata survive
    model = core.sources(effect)[0]
    model.location.z += 0.5
    bpy.context.view_layer.update()
    api.refresh_bounds(effect)
    assert effect["dfx_recipe"] == before_snap
    assert api.capture_recipe(effect) == before_cap
    assert api.get_control(effect, "shape.streak_count") == 2222
    assert api.get_control(effect, "shape.seed") == 17
    assert api.get_control(effect, "look.brightness") == 1.25
    assert api.get_control(effect, "look.glow_color") == "#223344"

    uid = effect["dfx_uid"]
    folder = _tmp_dir()
    try:
        path = os.path.join(folder, "snapshot.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        reloaded = next(obj for obj in bpy.data.objects
                        if obj.get("dfx_uid") == uid and obj.get("dfx_role") == core.ROLE_EFFECT)
        assert reloaded["dfx_recipe"] == before_snap
        assert api.capture_recipe(reloaded) == before_cap
        assert json.loads(reloaded["dfx_recipe"])["future_top"] == {"x": [1, 2]}
        assert api.get_control(reloaded, "shape.streak_count") == 2222
        # the snapshot also makes the effect self-describing via write_recipe (no source needed)
        exported = api.write_recipe(reloaded, os.path.join(folder, "exported.json"))
        assert api.read_recipe(exported) == before_cap
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@test("presets: built-ins come from JSON recipes and saved user presets are schema-1 recipes")
def test_recipe_presets_compat():
    presets_dir = os.path.join(ROOT, "dissolve_fx", "presets")
    for stem in presets.BUILTIN_ORDER:
        path = os.path.join(presets_dir, stem + ".json")
        assert os.path.isfile(path), path
        data = recipe.read_recipe_file(path, strict=True)
        assert data == presets.BUILTIN_RECIPES[stem]
    assert presets.BUILTIN_ORDER == ("REFERENCE", "CYBER", "EMERALD", "MONO")
    assert presets.BUILTIN_PRESETS["REFERENCE"]["background"] == "#e4e4ec"
    listing = api.list_presets()
    builtin = {item["id"]: item for item in listing if item["builtin"]}
    assert set(builtin) == set(presets.BUILTIN_ORDER)
    assert all(item["description"] for item in builtin.values())
    # preset ids resolve to complete normalized recipes
    for stem in presets.BUILTIN_ORDER:
        resolved = api.resolve_recipe(stem)
        assert resolved == presets.BUILTIN_RECIPES[stem]
    assert api.resolve_recipe("REFERENCE")["look"] == registry.default_section("look")

    # new user presets are written as schema-1 look recipes
    saved = presets.save_user_preset("Recipe Format Probe",
                                     presets.BUILTIN_PRESETS["CYBER"])
    try:
        assert saved.startswith("USER:recipe_format_probe")
        user_path = os.path.join(presets.PRESET_DIR, saved[len("USER:"):] + ".json")
        with open(user_path, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
        data = json.loads(text)
        assert text == recipe.dumps_canonical(data)
        assert data["schema"] == 1 and data["name"] == "Recipe Format Probe"
        assert set(data) == {"schema", "name", "description", "look"}
        assert data["look"] == presets.BUILTIN_RECIPES["CYBER"]["look"]
        assert api.resolve_recipe(saved)["look"] == data["look"]
        user_items = [item for item in api.list_presets() if item["id"] == saved]
        assert len(user_items) == 1 and user_items[0]["builtin"] is False
        # saving a full recipe dict takes its look and description
        saved2 = presets.save_user_preset(
            "Recipe Look Probe",
            {"schema": 1, "description": "from recipe",
             "look": {"brightness": 1.75, "glow_color": "#102030"}})
        assert presets.get_preset(saved2)["bright"] == 1.75
        assert presets.get_preset(saved2)["glow"] == "#102030"
        assert presets.get_preset(saved2)["description"] == "from recipe"
        assert presets.delete_user_preset(saved2) is True
    finally:
        presets.delete_user_preset(saved)
    assert not os.path.exists(os.path.join(presets.PRESET_DIR,
                                           saved[len("USER:"):] + ".json"))


@test("ui: recipe buttons and source label are shown for the active effect")
def test_recipe_ui():
    effect = make_effect()
    folder = _tmp_dir()
    try:
        layout = FakeLayout()
        ui.draw_main(layout, bpy.context)
        assert layout.check_props() == []
        ops = {args[0] for name, args, kw in layout.calls if name == "operator" and args}
        assert {"dfx.recipe_apply_file", "dfx.recipe_export"} <= ops, ops
        assert "dfx.recipe_reload" not in ops
        assert not any("Recipe:" in str(args) + str(kw)
                       for name, args, kw in layout.calls if name == "label")

        path = os.path.join(folder, "hero.json")
        api.write_recipe(effect, path)
        assert api.apply_recipe(effect, path) == "live"
        layout = FakeLayout()
        ui.draw_main(layout, bpy.context)
        assert layout.check_props() == []
        ops = {args[0] for name, args, kw in layout.calls if name == "operator" and args}
        assert {"dfx.recipe_apply_file", "dfx.recipe_export", "dfx.recipe_reload"} <= ops, ops
        labels = [str(args) + str(kw) for name, args, kw in layout.calls if name == "label"]
        assert any("Recipe:" in label and "hero.json" in label for label in labels), labels
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _material_face_counts(obj):
    """Resolved material name -> polygon count on the evaluated geometry."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        counts = {}
        for poly in mesh.polygons:
            index = poly.material_index
            mat = mesh.materials[index] if index < len(mesh.materials) else None
            name = mat.name if mat is not None else None
            counts[name] = counts.get(name, 0) + 1
        return counts
    finally:
        evaluated.to_mesh_clear()


def _painted_box(name, loc, size, material_name):
    obj = add_box(name, loc, size)
    mat = bpy.data.materials.new(material_name)
    mat.use_nodes = True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.7, 0.2, 0.1, 1.0)
    obj.data.materials.append(mat)
    return obj, mat


@test("materials: solid model keeps its original material instead of being replaced")
def test_preserve_original_material():
    fresh_scene()
    model, mat = _painted_box("Painted Model", (0, 0, 1), (2, 2, 2), "Painted Surface")
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    select_only(model)
    assert bpy.ops.dfx.create() == {'FINISHED'}
    effect = core.active_effect(bpy.context)
    parts = core.parts(effect)
    assert parts["model"] is not None and parts["streak"] is not None
    # The original material is exposed on the effect and still on the source untouched.
    assert list(effect.data.materials) == [mat]
    assert list(model.data.materials) == [mat]
    assert mat.node_tree.nodes["Principled BSDF"].as_pointer() == bsdf.as_pointer()
    assert abs(bsdf.inputs["Base Color"].default_value[0] - 0.7) < 1e-4
    # Solid faces use the original material; particles stay separate instances using the streak material.
    counts = _material_face_counts(effect)
    assert counts == {"Painted Surface": len(model.data.polygons)}, counts
    assert parts["model"].name not in counts, counts
    depsgraph = bpy.context.evaluated_depsgraph_get()
    instance_count, instance_materials = 0, set()
    for inst in depsgraph.object_instances:
        if not inst.is_instance or inst.parent is None or inst.parent.original != effect:
            continue
        instance_count += 1
        for inst_mat in inst.object.data.materials:
            if inst_mat is not None:
                instance_materials.add(inst_mat.name)
    assert instance_count > 0, instance_count
    assert instance_materials == {parts["streak"].name}, instance_materials

    # With only the solid visible the polygon and material counts match the source exactly.
    for key in ("shape.streak_count", "shape.dust_count", "shape.spark_count"):
        api.set_control(effect, key, 0)
    counts = _material_face_counts(effect)
    assert counts == {"Painted Surface": len(model.data.polygons)}, counts

    # Presets and Refresh Bounds keep the original material, including while eroding.
    assert bpy.ops.dfx.apply_preset() == {'FINISHED'}
    api.refresh_bounds(effect)
    assert list(effect.data.materials) == [mat]
    for key in ("shape.streak_count", "shape.dust_count", "shape.spark_count"):
        api.set_control(effect, key, 0)
    api.set_control(effect, "shape.erode_top", 1.0)
    counts = _material_face_counts(effect)
    assert set(counts) == {"Painted Surface"}, counts
    assert 0 < counts["Painted Surface"] <= len(model.data.polygons), counts


@test("materials: multiple sources keep their own materials; material-less ones use the ramp")
def test_preserve_original_materials_multiple_sources():
    fresh_scene()
    painted, mat_a = _painted_box("Painted", (-1.5, 0, 1), (1, 1, 2), "Paint A")
    plain = add_box("Plain", (1.5, 0, 1), (1, 1, 2))
    zero = {"shape": {"streak_count": 0, "dust_count": 0, "spark_count": 0}}
    effect = api.create_effect(sources=[painted, plain], recipe=zero)
    parts = core.parts(effect)
    assert list(effect.data.materials) == [mat_a]
    counts = _material_face_counts(effect)
    assert counts.get("Paint A") == len(painted.data.polygons), counts
    assert counts.get(parts["model"].name) == len(plain.data.polygons), counts

    # Assigning a material to a material-less source takes effect on Refresh Bounds,
    # which also exposes both original materials on the effect mesh.
    mat_b = bpy.data.materials.new("Paint B")
    mat_b.use_nodes = True
    plain.data.materials.append(mat_b)
    api.refresh_bounds(effect)
    assert list(effect.data.materials) == [mat_a, mat_b]
    counts = _material_face_counts(effect)
    assert counts.get("Paint B") == len(plain.data.polygons), counts
    assert parts["model"].name not in counts, counts

    # Removing all materials from a source falls back to the generated Model Colours material.
    painted.data.materials.clear()
    api.refresh_bounds(effect)
    assert list(effect.data.materials) == [mat_b]
    counts = _material_face_counts(effect)
    assert counts.get(parts["model"].name) == len(painted.data.polygons), counts
    assert counts.get("Paint B") == len(plain.data.polygons), counts

    # Changing the model ramp does not replace or alter the remaining original material.
    api.apply_recipe(effect, {"look": {"model_ramp": [[0.0, "#ff0000"], [1.0, "#00ff00"]]}})
    assert list(plain.data.materials) == [mat_b]
    counts = _material_face_counts(effect)
    assert counts.get("Paint B") == len(plain.data.polygons), counts
    assert "Paint A" not in counts, counts


# ------------------------------------------------------------------ runner
def main():
    print("=" * 70)
    print("Dissolve FX test-suite")
    print("Presets folder:", presets.PRESET_DIR)
    print("=" * 70)
    dissolve_fx.register()
    passed = failed = 0
    try:
        for name, fn in RESULTS:
            try:
                fn()
            except Exception:
                failed += 1
                print(f"[FAIL] {name}")
                traceback.print_exc()
            else:
                passed += 1
                print(f"[PASS] {name}")
    finally:
        try:
            dissolve_fx.unregister()
        except Exception:
            traceback.print_exc()
    print("-" * 70)
    print(f"{passed} passed, {failed} failed")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
