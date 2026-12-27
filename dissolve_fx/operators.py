"""Operators: thin wrappers over the scripting API, camera, render setup and cleanup."""

import math
import os
import tempfile
import traceback

import bpy
from mathutils import Vector

from . import api, core, geometry, materials, presets

DEFAULT_PRESET = "REFERENCE"


def _default_recipe_path(effect):
    stem = presets._slugify(effect.name) if effect is not None else "recipe"
    if bpy.data.filepath:
        return f"//recipes/{stem}.json"
    return os.path.join(tempfile.gettempdir(), "dfx_recipes", stem + ".json")


# ------------------------------------------------------------------ creation
class DFX_OT_create(bpy.types.Operator):
    bl_idname = "dfx.create"
    bl_label = "Create Effect from Selection"
    bl_description = ("Build the Dissolve FX effect from the selected meshes (and their mesh "
                      "children). The originals are kept and hidden; use Show Original to edit them")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        sources = core.gather_sources(context)
        preset_id = context.scene.dfx_preset
        if presets.preset_recipe(preset_id) is None:
            preset_id = DEFAULT_PRESET
        try:
            api.create_effect(sources=sources, recipe=preset_id, make_active=True)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        except api.RecipeError as exc:
            self.report({'WARNING'}, f"Could not build the effect: {exc}")
            return {'CANCELLED'}
        except Exception as exc:
            traceback.print_exc()
            self.report({'ERROR'}, f"Could not build the effect: {exc}")
            return {'CANCELLED'}
        self.report({'INFO'}, "Effect created. Switch the viewport to Rendered shading to see it")
        return {'FINISHED'}


# ------------------------------------------------------------------ presets
class DFX_OT_apply_preset(bpy.types.Operator):
    bl_idname = "dfx.apply_preset"
    bl_label = "Apply Preset"
    bl_description = "Apply the selected preset's colours, glow, background and shading values"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        preset = presets.get_preset(context.scene.dfx_preset) or presets.get_preset(DEFAULT_PRESET)
        if not presets.apply_look(context.scene, effect, preset):
            self.report({'WARNING'}, "Effect materials are missing, cannot apply the preset")
            return {'CANCELLED'}
        core.set_active(context.scene, effect)
        return {'FINISHED'}


class DFX_OT_preset_save(bpy.types.Operator):
    bl_idname = "dfx.preset_save"
    bl_label = "Save Look as Preset"
    bl_description = "Save the active effect's current colours and shading as a reusable user preset"

    preset_name: bpy.props.StringProperty(name="Preset Name", default="My Look", maxlen=60)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=340)

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        data = presets.capture_look(effect)
        try:
            new_id = presets.save_user_preset(self.preset_name, data)
        except Exception as exc:
            self.report({'ERROR'}, f"Could not save preset: {exc}")
            return {'CANCELLED'}
        try:
            context.scene.dfx_preset = new_id
        except Exception:
            pass
        self.report({'INFO'}, f"Preset '{self.preset_name.strip() or 'My Look'}' saved")
        return {'FINISHED'}


class DFX_OT_preset_delete(bpy.types.Operator):
    bl_idname = "dfx.preset_delete"
    bl_label = "Delete User Preset"
    bl_description = "Delete the selected user preset from disk (built-in presets cannot be deleted)"

    def execute(self, context):
        preset_id = context.scene.dfx_preset
        if not presets.is_user_preset(preset_id):
            self.report({'WARNING'}, "Only user presets can be deleted")
            return {'CANCELLED'}
        if not presets.delete_user_preset(preset_id):
            self.report({'WARNING'}, "Preset file could not be removed")
            return {'CANCELLED'}
        context.scene.dfx_preset = DEFAULT_PRESET
        self.report({'INFO'}, "User preset deleted")
        return {'FINISHED'}


class DFX_OT_open_presets_folder(bpy.types.Operator):
    bl_idname = "dfx.open_presets_folder"
    bl_label = "Open Presets Folder"
    bl_description = "Open the folder where user presets are stored as JSON files"

    def execute(self, context):
        try:
            os.makedirs(presets.PRESET_DIR, exist_ok=True)
            bpy.ops.wm.path_open(filepath=presets.PRESET_DIR)
        except Exception:
            self.report({'INFO'}, f"Presets folder: {presets.PRESET_DIR}")
        return {'FINISHED'}


# ------------------------------------------------------------------ recipe files
class DFX_OT_recipe_apply_file(bpy.types.Operator):
    bl_idname = "dfx.recipe_apply_file"
    bl_label = "Apply Recipe File"
    bl_description = ("Apply a schema-1 recipe (.json) to the active effect: shape, look and "
                      "any unknown keys are updated; the file is remembered for Reload Recipe")
    bl_options = {'REGISTER', 'UNDO'}

    filepath: bpy.props.StringProperty(name="Recipe File", subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        if core.active_effect(context) is None:
            self.report({'WARNING'}, "Select or create a Dissolve FX effect first")
            return {'CANCELLED'}
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            self.report({'WARNING'}, "Select or create a Dissolve FX effect first")
            return {'CANCELLED'}
        path = (self.filepath or "").strip()
        if not path:
            self.report({'WARNING'}, "No recipe file selected")
            return {'CANCELLED'}
        try:
            mode = api.apply_recipe(effect, path)
        except api.RecipeError as exc:
            self.report({'WARNING'}, f"Recipe not applied: {exc}")
            return {'CANCELLED'}
        if mode == "noop":
            self.report({'WARNING'}, "Recipe has no shape or look values to apply")
            return {'CANCELLED'}
        core.set_active(context.scene, effect)
        self.report({'INFO'}, f"Applied recipe {os.path.basename(path)}")
        return {'FINISHED'}


class DFX_OT_recipe_export(bpy.types.Operator):
    bl_idname = "dfx.recipe_export"
    bl_label = "Export Recipe"
    bl_description = ("Save the active effect's current shape and look as a canonical schema-1 "
                      "recipe (.json) that can be committed to version control")
    bl_options = {'REGISTER', 'UNDO'}

    filepath: bpy.props.StringProperty(name="Recipe File", subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        effect = core.active_effect(context)
        if effect is None:
            self.report({'WARNING'}, "Select or create a Dissolve FX effect first")
            return {'CANCELLED'}
        if not self.filepath:
            self.filepath = _default_recipe_path(effect)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            self.report({'WARNING'}, "Select or create a Dissolve FX effect first")
            return {'CANCELLED'}
        path = (self.filepath or "").strip() or _default_recipe_path(effect)
        try:
            written = api.write_recipe(effect, path)
        except api.RecipeError as exc:
            self.report({'WARNING'}, f"Recipe not exported: {exc}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Recipe exported to {written}")
        return {'FINISHED'}


class DFX_OT_recipe_reload(bpy.types.Operator):
    bl_idname = "dfx.recipe_reload"
    bl_label = "Reload Recipe"
    bl_description = "Re-read the effect's recipe file from disk and apply it again"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        effect = core.active_effect(context)
        return bool(effect is not None and effect.get("dfx_recipe_source"))

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        try:
            mode = api.reload_recipe(effect)
        except api.RecipeError as exc:
            self.report({'WARNING'}, f"Recipe not reloaded: {exc}")
            return {'CANCELLED'}
        if mode == "noop":
            self.report({'WARNING'}, "Recipe has no shape or look values to apply")
            return {'CANCELLED'}
        self.report({'INFO'}, "Recipe reloaded from disk")
        return {'FINISHED'}


# ------------------------------------------------------------------ editing helpers
class DFX_OT_reset_shape(bpy.types.Operator):
    bl_idname = "dfx.reset_shape"
    bl_label = "Reset Shape Controls"
    bl_description = "Reset every Shape, Dust and Performance control to its default value"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = core.active_effect(context)
        mod = core.get_modifier(effect)
        ng = mod.node_group if mod else None
        if ng is None:
            return {'CANCELLED'}
        for spec in geometry.GEO_CONTROLS:
            sock = core.find_socket(ng, spec[1])
            if sock is not None:
                core.set_input(mod, sock, spec[2])
        return {'FINISHED'}


class DFX_OT_keyframe_reveal(bpy.types.Operator):
    bl_idname = "dfx.keyframe_reveal"
    bl_label = "Keyframe Reveal (0 to 1)"
    bl_description = ("Animate Effect Amount from 0 (model only) at the scene start frame to "
                      "1 (full effect) at the scene end frame")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = core.active_effect(context)
        mod = core.get_modifier(effect)
        ng = mod.node_group if mod else None
        if ng is None:
            return {'CANCELLED'}
        sock = core.find_socket(ng, geometry.GEO_BY_KEY["amount"][1])
        if sock is None:
            return {'CANCELLED'}
        scene = context.scene
        start = scene.frame_start
        end = scene.frame_end if scene.frame_end > start else start + 48
        core.keyframe_input(mod, sock, start, 0.0)
        core.keyframe_input(mod, sock, end, 1.0)
        core.set_input(mod, sock, 1.0)
        try:
            scene.frame_set(scene.frame_current)
        except Exception:
            pass
        self.report({'INFO'}, f"Effect Amount keyframed 0 (frame {start}) to 1 (frame {end})")
        return {'FINISHED'}


class DFX_OT_toggle_source(bpy.types.Operator):
    bl_idname = "dfx.toggle_source"
    bl_label = "Show / Hide Original"
    bl_description = ("Show the original source model in the viewport for editing (it stays hidden "
                      "in renders), or hide it again")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        show = not bool(effect.get("dfx_show_source"))
        for src in core.sources(effect):
            try:
                src.hide_set(not show)
            except Exception:
                pass
            src.hide_render = True
        effect["dfx_show_source"] = int(show)
        return {'FINISHED'}


# ------------------------------------------------------------------ camera / render
def create_or_update_camera(context, effect):
    scene = context.scene
    bounds = effect.get("dfx_bounds")
    if not bounds or len(bounds) < 6:
        return None
    presets.activate_world(scene, effect)
    low, high = Vector(bounds[:3]), Vector(bounds[3:])
    extent = high - low
    height = max(extent.z, max(extent) * 0.3)

    # Include the streak crown and dust in the frame
    mod = core.get_modifier(effect)
    ng = mod.node_group if mod else None

    def value(key):
        sock = core.find_socket(ng, geometry.GEO_BY_KEY[key][1])
        return core.get_input(mod, sock) if sock is not None else geometry.GEO_BY_KEY[key][2]

    up, rise = value("up"), value("rise")
    top = low.z + height * (1.0 + up * 0.95 + rise * 0.9 + 0.06)
    low = low.copy()
    high = high.copy()
    high.z = max(high.z, top)
    target = (low + high) / 2
    radius = (high - low).length / 2

    uid = effect.get("dfx_uid")
    camera = core.parts(effect)["camera"]
    if camera is None:
        data = bpy.data.cameras.new("DFX Camera")
        camera = bpy.data.objects.new("DFX Camera", data)
        core.tag(camera, uid, core.ROLE_CAMERA)
        core.tag(data, uid, core.ROLE_CAMERA)
        scene.collection.objects.link(camera)
    data = camera.data
    data.lens = 110
    data.sensor_fit = 'VERTICAL'
    data.sensor_height = 36
    distance = radius * 1.05 / math.tan(math.atan(18.0 / data.lens) * 0.82)
    data.clip_start, data.clip_end = distance / 1000.0, distance * 10.0
    direction = Vector((0.62, -0.72, 0.34)).normalized()
    camera.location = target + direction * distance
    camera.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
    scene.camera = camera
    scene.render.resolution_x = 1200
    scene.render.resolution_y = 1600
    scene.render.resolution_percentage = 100
    return camera


def refresh_effect_bounds(context, effect):
    """Re-measure the live sources and rebuild generated data in place."""
    sources = core.sources(effect)
    if not sources:
        return "The effect has no source objects to measure"
    context.view_layer.update()
    info = core.measure(context, sources)
    if info is None:
        return "The source objects have no measurable faces"
    p = core.parts(effect)
    mod = core.get_modifier(effect)
    ng = mod.node_group if mod else None
    uid = effect.get("dfx_uid")
    if (ng is None or ng.get("dfx_uid") != uid
            or ng.get("dfx_role") != core.ROLE_NODES):
        return "The Dissolve FX Geometry Nodes modifier is missing"
    if p["collection"] is None or p["model"] is None or p["streak"] is None:
        return "The effect source collection or materials are missing"

    # Keep the painted look, then rebuild geometry/materials with new constants.
    look = presets.capture_look(effect)
    geometry.build_tree(ng.name, info, p["model"], p["streak"], uid, ng=ng)
    materials.sync_source_materials(effect.data, sources)
    materials.rebuild_model_material(p["model"], info["zmin"], info["height"])
    materials.rebuild_streak_material(p["streak"], info["zmin"], info["height"])
    materials.link_look_drivers(p["streak"], p["model"])

    center = (info["low"] + info["high"]) / 2
    extent = info["high"] - info["low"]
    if p["glow"] is not None:
        materials.update_glow_object(p["glow"], center, extent.x * 1.3, extent.y * 1.3,
                                     info["zmin"] - info["height"] * 0.03)
    effect["dfx_bounds"] = [*info["low"], *info["high"]]
    presets.apply_look(context.scene, effect, look)
    create_or_update_camera(context, effect)
    core.set_active(context.scene, effect)
    return None


class DFX_OT_refresh_bounds(bpy.types.Operator):
    bl_idname = "dfx.refresh_bounds"
    bl_label = "Refresh Bounds & Camera"
    bl_description = ("Re-measure the source mesh after editing, moving or scaling it, keeping "
                      "controls, keyframes and painted look; updates grids, glow, gradients and the "
                      "poster camera (custom shader node edits are reset)")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        # Commit any mesh edits before measuring the live sources.
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        error = refresh_effect_bounds(context, effect)
        if error:
            self.report({'WARNING'}, error)
            return {'CANCELLED'}
        self.report({'INFO'}, "Bounds, glow, materials and camera refreshed")
        return {'FINISHED'}


class DFX_OT_use_world(bpy.types.Operator):
    bl_idname = "dfx.use_world"
    bl_label = "Show Effect Background"
    bl_description = "Make the active effect's own background world current in this scene"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        if presets.activate_world(context.scene, effect) is None:
            self.report({'WARNING'}, "This effect has no background world; re-apply a preset")
            return {'CANCELLED'}
        core.set_active(context.scene, effect)
        return {'FINISHED'}


class DFX_OT_camera(bpy.types.Operator):
    bl_idname = "dfx.camera"
    bl_label = "Frame Poster Camera"
    bl_description = "Create or update the 3/4 portrait camera and frame the effect in 1200x1600"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        if create_or_update_camera(context, effect) is None:
            self.report({'WARNING'}, "This effect has no stored bounds; recreate it")
            return {'CANCELLED'}
        return {'FINISHED'}


class DFX_OT_render_setup(bpy.types.Operator):
    bl_idname = "dfx.render_setup"
    bl_label = "Apply Poster Render Setup"
    bl_description = ("Set up EEVEE, a 1200x1600 frame, high transparency quality, the Standard "
                      "colour view and the poster camera")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        scene = context.scene
        try:
            scene.render.engine = core.eevee_engine()
        except Exception:
            pass
        scene.render.resolution_x = 1200
        scene.render.resolution_y = 1600
        scene.render.resolution_percentage = 100
        scene.render.film_transparent = False
        try:
            scene.eevee.taa_render_samples = max(scene.eevee.taa_render_samples, 96)
        except Exception:
            pass
        try:
            scene.cycles.transparent_max_bounces = max(scene.cycles.transparent_max_bounces, 96)
        except Exception:
            pass
        presets.apply_view(scene)
        create_or_update_camera(context, effect)
        self.report({'INFO'}, f"Poster render setup applied ({scene.render.engine})")
        return {'FINISHED'}


# ------------------------------------------------------------------ remove
class DFX_OT_remove(bpy.types.Operator):
    bl_idname = "dfx.remove"
    bl_label = "Remove Effect"
    bl_description = ("Delete the effect, its materials, glow and node group, and show the "
                      "original model again")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        effect = core.active_effect(context)
        if effect is None:
            return {'CANCELLED'}
        core.remove_effect(context.scene, effect)
        return {'FINISHED'}


CLASSES = (
    DFX_OT_create,
    DFX_OT_apply_preset,
    DFX_OT_preset_save,
    DFX_OT_preset_delete,
    DFX_OT_open_presets_folder,
    DFX_OT_recipe_apply_file,
    DFX_OT_recipe_export,
    DFX_OT_recipe_reload,
    DFX_OT_reset_shape,
    DFX_OT_keyframe_reveal,
    DFX_OT_toggle_source,
    DFX_OT_refresh_bounds,
    DFX_OT_use_world,
    DFX_OT_camera,
    DFX_OT_render_setup,
    DFX_OT_remove,
)
