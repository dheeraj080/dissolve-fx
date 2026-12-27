bl_info = {
    "name": "Dissolve FX",
    "author": "Dissolve FX Contributors",
    "version": (4, 2, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar (N) > Dissolve FX",
    "description": "Pixel-sort streaks, point-cloud dust and floor glow for any mesh model",
    "category": "Object",
}

import bpy

from . import core, geometry, materials, operators, presets, ui

CLASSES = (*operators.CLASSES, *ui.CLASSES)


def register():
    bpy.types.Scene.dfx_preset = bpy.props.EnumProperty(
        name="Colour Preset",
        description="Colour preset to apply to the active effect",
        items=presets.preset_items,
    )
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    core.register_handlers()


def unregister():
    core.unregister_handlers()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    if hasattr(bpy.types.Scene, "dfx_preset"):
        del bpy.types.Scene.dfx_preset
