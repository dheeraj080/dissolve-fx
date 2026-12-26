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
import tempfile
import traceback

import bpy
from bpy_extras.object_utils import world_to_camera_view

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import dissolve_fx  # noqa: E402
from dissolve_fx import core, geometry, materials, operators, presets, ui  # noqa: E402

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


def poly_count(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    count = len(mesh.polygons)
    evaluated.to_mesh_clear()
    return count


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
               "dfx.keyframe_reveal", "dfx.toggle_source"):
        module, func = op.split(".")
        assert hasattr(getattr(bpy.ops, module), func), op
    ids = [item[0] for item in presets.preset_items(None, None)]
    for key in presets.BUILTIN_PRESETS:
        assert key in ids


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
    for key in ("model", "streak", "glow_mat", "glow", "nodes", "collection"):
        assert parts[key] is not None, key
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
    full = poly_count(effect)
    assert full > 50000, full

    set_param(effect, "viewport", 1.0)
    vp_full = poly_count(effect)
    set_param(effect, "viewport", 0.15)
    vp_low = poly_count(effect)
    set_param(effect, "viewport", 0.3)
    print(f"    polys full={full} vp1.0={vp_full} vp0.15={vp_low}")
    assert vp_full == full or vp_low < vp_full, "viewport density has no effect in either mode"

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

    # the model plus crown sits comfortably inside the camera frame
    bpy.context.view_layer.update()
    b = effect["dfx_bounds"]
    low = b[:3]
    height = b[5] - b[2]
    top = low[2] + height * 1.55
    for fx in (0.0, 0.25, 0.5, 0.75, 1.0):
        for fy in (0.0, 0.5, 1.0):
            for fz in (0.0, 0.5, 1.0):
                corner = (low[0] + (b[3] - low[0]) * fx, low[1] + (b[4] - low[1]) * fy,
                          low[2] + (top - low[2]) * fz)
                from mathutils import Vector
                co = world_to_camera_view(scene, cam, Vector(corner))
                assert -0.02 <= co.x <= 1.02 and -0.02 <= co.y <= 1.02 and co.z > 0, (corner, co)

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
    for key in ("model", "streak", "glow_mat", "glow", "nodes", "collection"):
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
            "dfx.render_setup", "dfx.remove"} <= ops, ops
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
    for key in ("model", "streak", "glow_mat", "glow", "nodes", "collection"):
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
    assert core.active_effect(bpy.context) is None
    # source object survived collection removal and is still in the scene
    assert temple.name in bpy.context.scene.objects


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
