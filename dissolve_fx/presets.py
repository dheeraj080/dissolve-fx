"""Colour presets backed by the recipe format: built-in JSON recipes plus user presets.

Built-in looks ship as ``dissolve_fx/presets/<ID>.json`` (schema-1 recipes) and are
packaged inside the extension, so they double as copyable templates. User presets
are saved in Blender's config folder as schema-1 look recipes; legacy flat preset
files still load through the v0 -> v1 migration.

The legacy flat helpers (``BUILTIN_PRESETS``, ``sanitize_preset``, ``get_preset``,
``apply_look``, ``capture_look``, ``save_user_preset`` ...) stay available for the
existing UI/tests while the canonical recipe API lives in ``api.py``.
"""

import copy
import json
import os
import re
import tempfile

import bpy

from . import core, materials, recipe, registry

# Legacy flat look keys (kept for compat helpers and existing files/tests).
LOOK_KEYS = ("streak", "model", "background", "glow", "dust", "opacity", "bright", "fade",
             "glow_strength")
OLD_TO_NEW = {
    "streak": "streak_ramp",
    "model": "model_ramp",
    "background": "background_color",
    "glow": "glow_color",
    "dust": "dust_color",
    "opacity": "streak_opacity",
    "bright": "brightness",
    "fade": "mist_height",
    "glow_strength": "floor_glow",
}
NEW_TO_OLD = {new: old for old, new in OLD_TO_NEW.items()}
_RAMP_KEYS = ("streak_ramp", "model_ramp")

_BUILTIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets")
BUILTIN_ORDER = ("REFERENCE", "CYBER", "EMERALD", "MONO")

_VALID_STEM_RE = re.compile(r"^[a-z0-9_]{1,64}$")
_USER_PREFIX = "USER:"


# ------------------------------------------------------------------ legacy <-> recipe helpers
def old_look_to_recipe(old):
    """Legacy flat look dict -> recipe ``look`` section (only present keys)."""
    look = {}
    if isinstance(old, dict):
        for old_key, new_key in OLD_TO_NEW.items():
            if old_key in old:
                look[new_key] = old[old_key]
    return look


def recipe_to_old(data):
    """Normalized recipe dict -> complete legacy flat look dict (+ name/description)."""
    look = registry.default_section("look")
    if isinstance(data, dict) and isinstance(data.get("look"), dict):
        for key, value in data["look"].items():
            if key in look:
                look[key] = value
    out = {
        "name": data.get("name", "") if isinstance(data, dict) else "",
        "description": data.get("description", "") if isinstance(data, dict) else "",
    }
    for new_key, value in look.items():
        old_key = NEW_TO_OLD.get(new_key)
        if old_key is None:
            continue
        if new_key in _RAMP_KEYS and isinstance(value, (list, tuple)):
            out[old_key] = [(float(pos), color) for pos, color in value]
        else:
            out[old_key] = value
    return out


# ------------------------------------------------------------------ built-in recipes
def _load_builtin_recipes():
    loaded = {}
    for stem in BUILTIN_ORDER:
        path = os.path.join(_BUILTIN_DIR, stem + ".json")
        loaded[stem] = recipe.read_recipe_file(path, strict=True)
    return loaded


BUILTIN_RECIPES = _load_builtin_recipes()
# Legacy view of the built-ins: id -> flat look dict with name/description.
BUILTIN_PRESETS = {stem: recipe_to_old(data) for stem, data in BUILTIN_RECIPES.items()}


# ------------------------------------------------------------------ preset folder
def _preset_dir():
    try:
        path = bpy.utils.user_resource('CONFIG', path="dissolve_fx/presets", create=True)
    except Exception:
        path = None
    if not path:
        path = os.path.join(tempfile.gettempdir(), "dissolve_fx_presets")
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


PRESET_DIR = _preset_dir()


# ------------------------------------------------------------------ legacy sanitize helper
def sanitize_preset(raw):
    """Clean a flat (v0) or recipe-shaped look dict; returns a complete legacy look dict.

    Invalid values fall back to the reference defaults / clamped values, matching
    the lenient recipe validator.
    """
    if isinstance(raw, dict) and ("look" in raw or "schema" in raw):
        look_in = raw.get("look") if isinstance(raw.get("look"), dict) else {}
        try:
            norm = recipe.validate_recipe({"schema": 1, "look": look_in}, strict=False)
        except recipe.RecipeError:
            norm = {"schema": 1, "look": {}}
        return recipe_to_old(norm)
    look = old_look_to_recipe(raw)
    norm = recipe.validate_recipe({"schema": 1, "look": look}, strict=False)
    return recipe_to_old(norm)


# ------------------------------------------------------------------ user presets on disk
def _slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug[:48] or "preset"


def item_id(stem):
    return _USER_PREFIX + stem


def is_user_preset(preset_id):
    return bool(preset_id) and preset_id.startswith(_USER_PREFIX)


def _user_path(stem):
    if not stem or "/" in stem or "\\" in stem or stem in (".", ".."):
        return None
    return os.path.join(PRESET_DIR, stem + ".json")


def load_user_recipe(stem):
    """Read, migrate and leniently validate a user preset file; None if unusable."""
    path = _user_path(stem)
    if path is None:
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            raw = json.load(handle)
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    try:
        norm = recipe.validate_recipe(raw, strict=False)
    except recipe.RecipeError:
        return None
    if not norm.get("name"):
        norm["name"] = str(raw.get("name") or stem)
    if not norm.get("description"):
        norm["description"] = str(raw.get("description") or "User preset")
    return norm


def load_user_presets():
    """Return ``[(stem, legacy_look_dict), ...]`` sorted by display name."""
    items = []
    try:
        names = sorted(os.listdir(PRESET_DIR))
    except OSError:
        return items
    for filename in names:
        if not filename.lower().endswith(".json"):
            continue
        stem = os.path.splitext(filename)[0]
        data = load_user_recipe(stem)
        if data is None:
            continue
        items.append((stem, recipe_to_old(data)))
    items.sort(key=lambda item: item[1]["name"].lower())
    return items


def preset_recipe(preset_id):
    """Normalized recipe dict for a built-in or ``USER:`` preset id, or None."""
    if not preset_id:
        return None
    if preset_id in BUILTIN_RECIPES:
        return copy.deepcopy(BUILTIN_RECIPES[preset_id])
    if is_user_preset(preset_id):
        return load_user_recipe(preset_id[len(_USER_PREFIX):])
    return None


def get_preset(preset_id):
    """Legacy lookup returning a complete flat look dict (or None)."""
    data = preset_recipe(preset_id)
    return recipe_to_old(data) if data is not None else None


def preset_items(self, context):
    items = [(stem, data.get("name", stem), data.get("description", ""))
             for stem, data in BUILTIN_RECIPES.items()]
    for stem, data in load_user_presets():
        items.append((item_id(stem), data["name"], data.get("description", "User preset")))
    return items


def list_presets():
    """Registry-style preset listing for the script API."""
    items = [{"id": stem, "name": data.get("name", stem),
              "description": data.get("description", ""), "builtin": True}
             for stem, data in BUILTIN_RECIPES.items()]
    for stem, data in load_user_presets():
        items.append({"id": item_id(stem), "name": data["name"],
                      "description": data.get("description", "User preset"),
                      "builtin": False})
    return items


def save_user_preset(name, data, description="User preset"):
    """Write a look as a schema-1 recipe preset and return its enum identifier."""
    name = (name or "").strip() or "My Look"
    # Accept a recipe dict (with a look section) or a legacy flat look dict.
    if isinstance(data, dict) and ("look" in data or "schema" in data):
        look_in = data.get("look") if isinstance(data.get("look"), dict) else {}
        desc = str(data.get("description") or description)
    else:
        look_in = old_look_to_recipe(data)
        desc = description
    full_look = registry.default_section("look")
    full_look.update(look_in)
    clean_look = recipe.validate_recipe({"schema": 1, "look": full_look}, strict=False)["look"]
    payload = {"schema": 1, "name": name, "description": desc, "look": clean_look}

    stem = _slugify(name)
    try:
        os.makedirs(PRESET_DIR, exist_ok=True)
    except OSError:
        pass
    candidate, counter = stem, 2
    while os.path.exists(os.path.join(PRESET_DIR, candidate + ".json")):
        try:
            with open(os.path.join(PRESET_DIR, candidate + ".json"), "r",
                      encoding="utf-8-sig") as handle:
                existing = json.load(handle)
        except Exception:
            existing = {}
        if (isinstance(existing, dict)
                and str(existing.get("name", "")).strip().lower() == name.lower()):
            break  # same name: overwrite the existing preset
        candidate = f"{stem}_{counter}"
        counter += 1
    target = os.path.join(PRESET_DIR, candidate + ".json")
    recipe.write_recipe_file(payload, target)
    return item_id(candidate)


def delete_user_preset(preset_id):
    if not is_user_preset(preset_id):
        return False
    stem = preset_id[len(_USER_PREFIX):]
    if not _VALID_STEM_RE.match(stem):
        return False
    path = os.path.join(PRESET_DIR, stem + ".json")
    try:
        os.remove(path)
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ world / view
def _world_background(world):
    if world is None:
        return None
    world.use_nodes = True
    tree = world.node_tree
    background = next((n for n in tree.nodes if n.type == 'BACKGROUND'), None)
    if background is None:
        background = tree.nodes.new("ShaderNodeBackground")
        output = next((n for n in tree.nodes if n.type == 'OUTPUT_WORLD'), None)
        if output is None:
            output = tree.nodes.new("ShaderNodeOutputWorld")
        tree.links.new(background.outputs[0], output.inputs[0])
    return background


def apply_view(scene):
    """Standard view transform so the flat poster colours are not washed out."""
    settings = scene.view_settings
    for attr, value in (("view_transform", 'Standard'), ("look", 'None'),
                        ("exposure", 0.0), ("gamma", 1.0)):
        try:
            setattr(settings, attr, value)
        except Exception:
            pass


def apply_world(scene, effect, background_hex):
    """Write the background into the effect's own world and make it current."""
    uid = effect.get("dfx_uid")
    world = core.find_part(bpy.data.worlds, uid, core.ROLE_WORLD)
    if world is None:
        world = bpy.data.worlds.new(f"DFX {effect.name} - World")
        core.tag(world, uid, core.ROLE_WORLD)
    bg = _world_background(world)
    bg.inputs[0].default_value = materials.linear(background_hex)
    bg.inputs[1].default_value = 1.0
    scene.world = world
    return world


def activate_world(scene, effect):
    """Make the active effect's world current without changing its colours."""
    world = core.parts(effect)["world"]
    if world is not None:
        scene.world = world
    return world


# ------------------------------------------------------------------ look apply / capture
def _set_value(node, name, value):
    if node is None:
        return
    sock = node.outputs[0]
    # A driven socket cannot be written directly; that is fine for 'bright'/'fade'
    # on the streak material because they follow the model material.
    try:
        sock.default_value = value
    except Exception:
        pass


def _look_trees(effect):
    """``role -> node_tree`` for the effect's look materials (missing parts are None)."""
    p = core.parts(effect)
    return {
        "streak": p["streak"].node_tree if p["streak"] is not None else None,
        "model": p["model"].node_tree if p["model"] is not None else None,
        "glow": p["glow_mat"].node_tree if p["glow_mat"] is not None else None,
    }, p["world"]


def _look_node_ref(control):
    role, _, node_name = control.node.partition(":")
    return role, node_name


def apply_look_values(scene, effect, look):
    """Apply recipe look keys (a partial dict is fine) to an effect's materials/world.

    Driven by the control registry's ``node`` references (``<role>:<node name>``).
    """
    trees, world = _look_trees(effect)
    if trees["streak"] is None or trees["model"] is None:
        return False
    controls = {c.name: c for c in registry.section_controls("look")}
    for name, value in look.items():
        control = controls.get(name)
        if control is None:
            continue
        role, node_name = _look_node_ref(control)
        if role == "world":
            apply_world(scene, effect, value)
            continue
        tree = trees.get(role)
        if tree is None:
            continue
        if control.kind == "ramp":
            node = tree.nodes.get(node_name)
            if node is not None:
                materials.set_ramp(node, value)
            continue
        node = tree.nodes.get(node_name)
        if node is None:
            continue
        if control.kind == "color":
            node.outputs[0].default_value = materials.linear(value)
        else:
            _set_value(node, node_name, value)
    apply_view(scene)
    return True


def apply_look(scene, effect, preset):
    """Legacy entry point: apply a complete flat look preset to an effect."""
    clean = sanitize_preset(preset)
    return apply_look_values(scene, effect, old_look_to_recipe(clean))


def capture_look_values(effect, base=None):
    """Read complete recipe look values from an effect's materials/world (live state)."""
    data = registry.default_section("look")
    if isinstance(base, dict):
        for key, value in base.items():
            data[key] = copy.deepcopy(value)
    trees, world = _look_trees(effect)
    background = _world_background(world) if world is not None and world.node_tree else None
    for control in registry.section_controls("look"):
        role, node_name = _look_node_ref(control)
        if role == "world":
            if background is None:
                continue
            data[control.name] = materials.to_hex(background.inputs[0].default_value)
            continue
        tree = trees.get(role)
        if tree is None:
            continue
        node = tree.nodes.get(node_name)
        if node is None:
            continue
        if control.kind == "ramp":
            data[control.name] = materials.ramp_stops(node)
        elif control.kind == "color":
            data[control.name] = materials.to_hex(node.outputs[0].default_value)
        else:
            value = node.outputs[0].default_value
            if control.minimum is not None:
                value = max(value, control.minimum)
            if control.maximum is not None:
                value = min(value, control.maximum)
            data[control.name] = value
    return data


def capture_look(effect):
    """Legacy capture returning a complete flat look dict."""
    return recipe_to_old({"look": capture_look_values(effect)})
