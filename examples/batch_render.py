"""Render every Dissolve FX effect in the open .blend as a PNG poster still, headless.

Usage:
    blender --background scene.blend --python examples/batch_render.py -- <output-dir> [recipe.json]

If a recipe is given, it is applied to every effect before rendering (only its shape and
look sections are applied). Each effect's own world and poster camera are made current and
the still is written to ``<output-dir>/<effect-slug>.png``. Save the .blend with your
render engine/resolution (e.g. click Render Setup) before running.
"""

import os
import sys

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dissolve_fx import api, core, operators, presets  # noqa: E402


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not args or len(args) > 2:
        raise SystemExit("usage: blender --background scene.blend --python "
                         "examples/batch_render.py -- <output-dir> [recipe.json]")
    output_dir = os.path.abspath(args[0])
    recipe_ref = args[1] if len(args) == 2 else None
    os.makedirs(output_dir, exist_ok=True)
    scene = bpy.context.scene
    effects = core.effects_in_scene(scene)
    if not effects:
        raise SystemExit("No Dissolve FX effects found in this scene")
    for effect in effects:
        if recipe_ref:
            try:
                api.apply_recipe(effect, recipe_ref)
            except api.RecipeError as exc:
                raise SystemExit(f"{effect.name}: recipe error:\n{exc}")
        parts = core.parts(effect)
        if parts["world"] is not None:
            scene.world = parts["world"]
        if operators.create_or_update_camera(bpy.context, effect) is None:
            print(f"Skipping {effect.name!r}: it has no stored bounds; recreate the effect")
            continue
        scene.render.filepath = os.path.join(output_dir, presets._slugify(effect.name) + ".png")
        bpy.ops.render.render(write_still=True)
        print(f"Rendered {effect.name!r} -> {scene.render.filepath}")


if __name__ == "__main__":
    main()
