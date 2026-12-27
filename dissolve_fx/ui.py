"""Sidebar UI. The draw functions are kept separate from the Panel classes so
they can be smoke-tested with a mock layout in headless Blender."""

import os

import bpy

from . import core, geometry, presets


# ------------------------------------------------------------------ helpers
def _prop_input(layout, mod, ng, key, **kwargs):
    spec = geometry.GEO_BY_KEY[key]
    sock = core.find_socket(ng, spec[1])
    if sock is None:
        return
    owner, prop = core.input_ref(mod, sock)
    layout.prop(owner, prop, text=spec[1], **kwargs)


def _prop_node(layout, tree, node_name, text, slider=False):
    node = tree.nodes.get(node_name) if tree else None
    if node is None:
        return
    layout.prop(node.outputs[0], "default_value", text=text, slider=slider)


def _world_background(world):
    if world is None or not world.use_nodes or world.node_tree is None:
        return None
    return next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None)


# ------------------------------------------------------------------ draw functions
def draw_main(layout, context):
    scene = context.scene
    effect = core.active_effect(context)

    row = layout.row(align=True)
    row.prop(scene, "dfx_preset", text="")
    row.operator("dfx.preset_save", text="", icon='ADD')
    if presets.is_user_preset(scene.dfx_preset):
        row.operator("dfx.preset_delete", text="", icon='REMOVE')

    if effect is None:
        layout.operator("dfx.create", icon='PARTICLES')
        layout.label(text="Select a mesh model, then create the effect", icon='INFO')
        return

    row = layout.row(align=True)
    row.scale_y = 1.2
    row.operator("dfx.create", text="New Effect from Selection", icon='ADD')

    box = layout.box()
    col = box.column(align=True)
    col.label(text=f"Active Effect: {effect.name}", icon='MODIFIER')
    row = col.row(align=True)
    row.scale_y = 1.2
    row.operator("dfx.apply_preset", text="Apply Preset", icon='COLOR')
    show = bool(effect.get("dfx_show_source"))
    row.operator("dfx.toggle_source", text="Hide Original" if show else "Show Original",
                 icon='HIDE_OFF' if show else 'HIDE_ON')
    row = col.row(align=True)
    row.operator("dfx.camera", text="Camera", icon='CAMERA_DATA')
    row.operator("dfx.render_setup", text="Render Setup", icon='RENDER_STILL')
    col.operator("dfx.refresh_bounds", text="Refresh Bounds & Camera", icon='FILE_REFRESH')

    row = col.row(align=True)
    row.operator("dfx.recipe_apply_file", text="Apply Recipe File…", icon='FILEBROWSER')
    row.operator("dfx.recipe_export", text="Export Recipe…", icon='EXPORT')
    source = effect.get("dfx_recipe_source")
    if source:
        row = col.row(align=True)
        row.label(text=f"Recipe: {os.path.basename(source)}", icon='FILE')
        row.operator("dfx.recipe_reload", text="Reload Recipe", icon='FILE_REFRESH')
    col.operator("dfx.remove", icon='TRASH')


def draw_shape(layout, context):
    effect = core.active_effect(context)
    mod = core.get_modifier(effect)
    ng = mod.node_group if mod else None
    if ng is None:
        layout.label(text="Geometry Nodes modifier is missing", icon='ERROR')
        return

    box = layout.box()
    box.label(text="Dissolve", icon='TIME')
    col = box.column(align=True)
    for key in ("amount", "erosion", "seed"):
        _prop_input(col, mod, ng, key)
    box.operator("dfx.keyframe_reveal", text="Keyframe Reveal (0 to 1) at Scene Range", icon='TIME')

    box = layout.box()
    box.label(text="Streaks", icon='MODIFIER')
    col = box.column(align=True)
    for key in ("streaks", "width", "spacing", "up", "down", "split"):
        _prop_input(col, mod, ng, key)


def draw_dust(layout, context):
    effect = core.active_effect(context)
    mod = core.get_modifier(effect)
    ng = mod.node_group if mod else None
    if ng is None:
        layout.label(text="Geometry Nodes modifier is missing", icon='ERROR')
        return
    col = layout.column(align=True)
    for key in ("dust", "dust_size", "rise", "sparks"):
        _prop_input(col, mod, ng, key)


def draw_look(layout, context):
    effect = core.active_effect(context)
    p = core.parts(effect)
    streak, model, glow_mat = p["streak"], p["model"], p["glow_mat"]
    if (streak is None or model is None or streak.node_tree is None
            or model.node_tree is None):
        layout.label(text="Effect materials are missing", icon='ERROR')
        return
    st, mt = streak.node_tree, model.node_tree

    box = layout.box()
    box.label(text="Shading", icon='MATERIAL')
    col = box.column(align=True)
    _prop_node(col, st, "opacity", "Streak Opacity", slider=True)
    _prop_node(col, mt, "bright", "Brightness")
    _prop_node(col, mt, "fade", "Bottom Mist Height", slider=True)
    if glow_mat is not None and glow_mat.node_tree is not None:
        _prop_node(col, glow_mat.node_tree, "glow", "Floor Glow")

    box = layout.box()
    box.label(text="Global Colours", icon='COLOR')
    col = box.column(align=True)
    dust = st.nodes.get("dust_color")
    if dust is not None:
        col.prop(dust.outputs[0], "default_value", text="Dust")
    if glow_mat is not None and glow_mat.node_tree is not None:
        glow_color = glow_mat.node_tree.nodes.get("color")
        if glow_color is not None:
            col.prop(glow_color.outputs[0], "default_value", text="Glow")
    world = p["world"]
    if world is not None and context.scene.world != world:
        col.operator("dfx.use_world", text="Show This Effect's Background", icon='WORLD_DATA')
    bg = _world_background(world)
    if bg is not None:
        col.prop(bg.inputs[0], "default_value", text="Background")

    box = layout.box()
    box.label(text="Streak Colours (left = base, right = above model)")
    ramp = st.nodes.get("ramp")
    if ramp is not None:
        box.template_color_ramp(ramp, "color_ramp", expand=False)

    box = layout.box()
    box.label(text="Model Colours (sources without a material)")
    ramp = mt.nodes.get("ramp")
    if ramp is not None:
        box.template_color_ramp(ramp, "color_ramp", expand=False)


def draw_output(layout, context):
    effect = core.active_effect(context)
    mod = core.get_modifier(effect)
    ng = mod.node_group if mod else None
    if ng is not None:
        box = layout.box()
        box.label(text="Viewport Performance", icon='MODIFIER')
        col = box.column(align=True)
        _prop_input(col, mod, ng, "viewport")
    row = layout.row(align=True)
    row.operator("dfx.reset_shape", icon='LOOP_BACK')
    row.operator("dfx.open_presets_folder", text="Presets Folder", icon='FILE_FOLDER')


# ------------------------------------------------------------------ panels
class DFX_PT_main(bpy.types.Panel):
    bl_idname = "DFX_PT_main"
    bl_label = "Dissolve FX"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Dissolve FX"

    def draw(self, context):
        draw_main(self.layout, context)


class _SubPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Dissolve FX"
    bl_parent_id = "DFX_PT_main"

    @classmethod
    def poll(cls, context):
        return core.active_effect(context) is not None


class DFX_PT_shape(_SubPanel, bpy.types.Panel):
    bl_idname = "DFX_PT_shape"
    bl_label = "Shape & Dissolve"

    def draw(self, context):
        draw_shape(self.layout, context)


class DFX_PT_dust(_SubPanel, bpy.types.Panel):
    bl_idname = "DFX_PT_dust"
    bl_label = "Dust & Sparks"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        draw_dust(self.layout, context)


class DFX_PT_look(_SubPanel, bpy.types.Panel):
    bl_idname = "DFX_PT_look"
    bl_label = "Colours & Look"

    def draw(self, context):
        draw_look(self.layout, context)


class DFX_PT_output(_SubPanel, bpy.types.Panel):
    bl_idname = "DFX_PT_output"
    bl_label = "Performance & Output"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        draw_output(self.layout, context)


CLASSES = (
    DFX_PT_main,
    DFX_PT_shape,
    DFX_PT_dust,
    DFX_PT_look,
    DFX_PT_output,
)
