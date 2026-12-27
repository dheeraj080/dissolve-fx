bl_info = {
    "name": "Dissolve FX",
    "author": "Dissolve FX Contributors",
    "version": (4, 3, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar (N) > Dissolve FX",
    "description": "Pixel-sort streaks, point-cloud dust and floor glow for any mesh model",
    "category": "Object",
}

# Imports are deliberately lazy so the pure-Python modules (registry, recipe) can
# be imported outside Blender, e.g. `python -m dissolve_fx.recipe check recipe.json`.


def get_classes():
    from . import operators, ui
    return (*operators.CLASSES, *ui.CLASSES)


def register():
    import bpy
    from . import core, presets
    bpy.types.Scene.dfx_preset = bpy.props.EnumProperty(
        name="Colour Preset",
        description="Colour preset to apply to the active effect",
        items=presets.preset_items,
    )
    for cls in get_classes():
        bpy.utils.register_class(cls)
    core.register_handlers()


def unregister():
    import bpy
    from . import core
    core.unregister_handlers()
    for cls in reversed(get_classes()):
        bpy.utils.unregister_class(cls)
    if hasattr(bpy.types.Scene, "dfx_preset"):
        del bpy.types.Scene.dfx_preset
