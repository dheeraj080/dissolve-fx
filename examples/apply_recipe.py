"""Create or patch a Dissolve FX effect from a recipe file, headless.

Usage:
    blender --background scene.blend --python examples/apply_recipe.py -- //recipes/hero.json [effect-name]

With no effect in the scene, a new effect is created from the selected meshes (or the
active mesh) using the recipe. With an existing effect, the recipe is applied to it as
a patch (only the sections and keys present in the recipe change).
"""

import os
import sys

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dissolve_fx import api, core  # noqa: E402


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not args or len(args) > 2:
        raise SystemExit("usage: blender --background scene.blend --python "
                         "examples/apply_recipe.py -- <recipe.json> [effect-name]")
    recipe_ref = args[0]
    try:
        effect = core.active_effect(bpy.context)
        if effect is not None:
            mode = api.apply_recipe(effect, recipe_ref)
            print(f"Applied {recipe_ref} to {effect.name!r} ({mode})")
            return
        sources = core.gather_sources(bpy.context)
        if not sources:
            active = bpy.context.active_object
            if active is not None and active.type == 'MESH' and not active.get("dfx_uid"):
                sources = [active]
        if not sources:
            raise SystemExit("Select a mesh object (or make one active) before creating an effect")
        effect = api.create_effect(sources=sources, recipe=recipe_ref,
                                   name=args[1] if len(args) > 1 else None)
        print(f"Created effect {effect.name!r} from {recipe_ref}")
    except api.RecipeError as exc:
        raise SystemExit(f"Recipe error:\n{exc}")


if __name__ == "__main__":
    main()
