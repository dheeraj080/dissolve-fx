"""Scripting API for Dissolve FX: build effects from recipes, apply/capture them, drive controls.

This module is the single programmatic entry point; UI operators are thin wrappers
around it. Recipes are validated by the pure-Python ``recipe`` module and every
effect keeps a canonical snapshot in ``effect["dfx_recipe"]`` so saved ``.blend``
files stay self-describing.

Example::

    from dissolve_fx import api

    fx = api.create_effect(sources=[obj], recipe="//recipes/hero.json")
    api.set_control(fx, "shape.streak_count", 50000)
    api.keyframe_control(fx, "shape.effect_amount", 1, 0.0)
    api.keyframe_control(fx, "shape.effect_amount", 24, 1.0)
    api.apply_recipe(fx, {"look": {"brightness": 0.9}})
    api.write_recipe(fx, "//recipes/hero.json")
"""

import copy
import json
import os

import bpy

from . import core, geometry, materials, presets, registry
from . import recipe as _recipe

RecipeError = _recipe.RecipeError

# Sections that modify the effect itself (applied by default).
EFFECT_SECTIONS = ("shape", "look")
# Sections that modify the scene; explicit opt-in only (added in a later release).
SCENE_SECTIONS = ()
META_KEYS = ("schema", "name", "description")


class _Unset:
    pass


_UNSET = _Unset()


# ------------------------------------------------------------------ helpers: recipe references
def _looks_like_path(ref):
    return (ref.startswith("//") or "/" in ref or "\\" in ref
            or ref.lower().endswith(".json"))


def resolve_path(path):
    """Resolve a recipe path ('//' is relative to the saved .blend)."""
    if not isinstance(path, str) or not path.strip():
        raise RecipeError([("path", "expected a file path string")])
    if path.startswith("//"):
        if not bpy.data.filepath:
            raise RecipeError([("path", "cannot resolve a '//' path: save the .blend file first")])
        return os.path.abspath(bpy.path.abspath(path))
    return os.path.abspath(path)


def _resolve_recipe_ref(ref, strict=True):
    """Return ``(normalized recipe dict, source path or None)``."""
    if isinstance(ref, dict):
        return _recipe.validate_recipe(ref, strict=strict), None
    if isinstance(ref, str):
        if _looks_like_path(ref):
            path = resolve_path(ref)
            if not os.path.isfile(path):
                raise RecipeError([("path", f"recipe file not found: {ref}")])
            return _recipe.read_recipe_file(path, strict=strict), ref
        data = presets.preset_recipe(ref)
        if data is None:
            raise RecipeError([("", f"unknown preset or recipe: {ref!r}")])
        return _recipe.validate_recipe(data, strict=strict), None
    raise RecipeError([("", "recipe must be a dict, a preset id or a .json path")])


def _effect_sections(sections):
    """Normalize a sections argument to a tuple of known effect section names."""
    if sections is None or sections == "all":
        return tuple(EFFECT_SECTIONS)
    if isinstance(sections, str):
        sections = (sections,)
    available = EFFECT_SECTIONS + SCENE_SECTIONS
    chosen = []
    for name in sections:
        if name not in available:
            raise RecipeError([("sections", f"unknown recipe section {name!r}; available: "
                                             f"{', '.join(available)}")])
        if name in EFFECT_SECTIONS and name not in chosen:
            chosen.append(name)
    return tuple(chosen)


# ------------------------------------------------------------------ helpers: snapshots
def _read_snapshot(effect):
    text = effect.get("dfx_recipe") if effect is not None else None
    if not text:
        return None
    try:
        data = json.loads(text)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _store_snapshot(effect, data):
    text = _recipe.dumps_canonical(data)
    effect["dfx_recipe"] = text
    return text


def _clear_prop(idblock, key):
    try:
        del idblock[key]
    except (KeyError, TypeError):
        pass


# ------------------------------------------------------------------ helpers: live capture
def _shape_live(effect):
    """Complete shape dict: snapshot/defaults overlaid with live modifier input values."""
    snap = _read_snapshot(effect) or {}
    out = registry.default_section("shape")
    base = snap.get("shape") if isinstance(snap.get("shape"), dict) else {}
    for key, value in base.items():
        if key in out:
            out[key] = copy.deepcopy(value)
    mod = core.get_modifier(effect)
    ng = mod.node_group if mod is not None else None
    if ng is not None:
        for control in registry.SECTION_CONTROLS["shape"]:
            if control.binding != "gn_input":
                continue
            sock = core.find_socket(ng, control.gn_label)
            if sock is not None:
                out[control.name] = core.get_input(mod, sock)
    return out


def _capture_live(effect, sections):
    """Complete live values for the requested effect sections (no metadata/extras)."""
    snap = _read_snapshot(effect) or {}
    out = {"schema": _recipe.CURRENT_SCHEMA}
    for section in EFFECT_SECTIONS:
        if section not in sections:
            continue
        if section == "shape":
            raw = _shape_live(effect)
        else:
            base = snap.get(section) if isinstance(snap.get(section), dict) else None
            raw = presets.capture_look_values(effect, base=base)
        norm = _recipe.validate_recipe({section: raw}, strict=False)
        out[section] = norm.get(section, {})
    return out


def _sync_snapshot(effect):
    """Refresh the embedded canonical snapshot from live values, keeping metadata/extras."""
    snap = _read_snapshot(effect) or {}
    live = _capture_live(effect, EFFECT_SECTIONS)
    merged = _recipe.merge_recipes(snap, live)
    return _store_snapshot(effect, merged)


# ------------------------------------------------------------------ helpers: applying recipes
def _shape_errors(effect, shape):
    errors = []
    mod = core.get_modifier(effect)
    ng = mod.node_group if mod is not None else None
    if ng is None:
        return [(f"shape.{name}", "the Dissolve FX Geometry Nodes modifier is missing")
                for name in shape if registry.control("shape", name) is not None]
    for name in shape:
        control = registry.control("shape", name)
        if control is None:
            continue
        if control.binding == "gn_input" and core.find_socket(ng, control.gn_label) is None:
            errors.append((f"shape.{name}",
                           f"modifier input '{control.gn_label}' is missing"))
    return errors


def _apply_patch(context, effect, data, chosen, source=_UNSET, scope=_UNSET):
    """Apply the chosen effect sections of a validated recipe to ``effect``."""
    scene = context.scene
    shape = data.get("shape") if "shape" in chosen and isinstance(data.get("shape"), dict) else {}
    look = data.get("look") if "look" in chosen and isinstance(data.get("look"), dict) else {}
    known_shape = {k: v for k, v in shape.items() if registry.control("shape", k) is not None}
    known_look = {k: v for k, v in look.items() if registry.control("look", k) is not None}

    # Pre-check every part before writing anything, so a failure never half-applies.
    errors = []
    if known_shape:
        errors.extend(_shape_errors(effect, known_shape))
    if known_look:
        p = core.parts(effect)
        if (p["streak"] is None or p["model"] is None
                or p["streak"].node_tree is None or p["model"].node_tree is None):
            errors.append(("look", "the effect materials are missing"))
    if errors:
        raise RecipeError(errors)

    if known_shape:
        mod = core.get_modifier(effect)
        ng = mod.node_group
        for name, value in known_shape.items():
            control = registry.control("shape", name)
            sock = core.find_socket(ng, control.gn_label)
            core.set_input(mod, sock, float(value))
        try:
            effect.update_tag()
        except Exception:
            pass

    if known_look:
        if not presets.apply_look_values(scene, effect, known_look):
            raise RecipeError([("look", "the effect materials are missing")])

    # Update the embedded snapshot: metadata/extras from the recipe, then actual live values.
    old_snap = _read_snapshot(effect) or {}
    applied = {"schema": _recipe.CURRENT_SCHEMA}
    for meta in ("name", "description"):
        if meta in data:
            applied[meta] = data[meta]
    for section in chosen:
        if section in data and isinstance(data[section], dict):
            applied[section] = copy.deepcopy(data[section])
    for key, value in data.items():
        if key in META_KEYS or key in EFFECT_SECTIONS:
            continue
        applied[key] = copy.deepcopy(value)
    merged = _recipe.merge_recipes(old_snap, applied)
    live = _capture_live(effect, EFFECT_SECTIONS)
    merged = _recipe.merge_recipes(merged, live)
    _store_snapshot(effect, merged)

    if source is not _UNSET:
        if source:
            effect["dfx_recipe_source"] = source
        else:
            _clear_prop(effect, "dfx_recipe_source")
    if scope is not _UNSET:
        effect["dfx_recipe_scope"] = [name for name in scope if name in EFFECT_SECTIONS]
    return "live"


# ------------------------------------------------------------------ building an effect
def _build_effect(context, sources, info, name):
    """Create the effect object and all generated datablocks (no recipe applied yet)."""
    scene = context.scene
    uid = core.new_uid()

    mesh = bpy.data.meshes.new(name)
    materials.sync_source_materials(mesh, sources)
    effect = bpy.data.objects.new(name, mesh)
    core.tag(effect, uid, core.ROLE_EFFECT)
    core.tag(mesh, uid, core.ROLE_MESH_EFFECT)
    core.track_effect(uid, effect)
    scene.collection.objects.link(effect)
    effect["dfx_bounds"] = [*info["low"], *info["high"]]
    effect["dfx_show_source"] = 0

    coll = bpy.data.collections.new(f"DFX Source {effect.name}")
    core.tag(coll, uid, core.ROLE_COLLECTION)
    scene.collection.children.link(coll)
    for obj in sources:
        coll.objects.link(obj)

    solid = materials.make_model_material(f"DFX {effect.name} - Model", uid,
                                          info["zmin"], info["height"])
    streak = materials.make_streak_material(f"DFX {effect.name} - Streaks", uid,
                                            info["zmin"], info["height"])
    materials.link_look_drivers(streak, solid)

    ng = geometry.build_tree(f"DFX {effect.name} - Nodes", info, solid, streak, uid)
    mod = effect.modifiers.new("Dissolve FX", 'NODES')
    mod.node_group = ng

    # Floor glow plane
    center = (info["low"] + info["high"]) / 2
    extent = info["high"] - info["low"]
    glow_mat = materials.make_glow_material(f"DFX {effect.name} - Glow", uid, "#ff7a50")
    glow = materials.make_glow_object(f"DFX Glow {effect.name}", glow_mat, center,
                                      extent.x * 1.3, extent.y * 1.3,
                                      info["zmin"] - info["height"] * 0.03, uid)
    scene.collection.objects.link(glow)

    # Hide the originals, remembering their previous visibility
    for obj in sources:
        obj["dfx_prev_hide_viewport"] = int(obj.hide_get())
        obj["dfx_prev_hide_render"] = int(obj.hide_render)
        core.tag(obj, uid, core.ROLE_SOURCE)
        try:
            obj.hide_set(True)
        except Exception:
            pass
        obj.hide_render = True

    # Many see-through layers overlap, so raise the transparency limits
    try:
        scene.cycles.transparent_max_bounces = max(scene.cycles.transparent_max_bounces, 96)
    except Exception:
        pass
    try:
        scene.eevee.taa_render_samples = max(scene.eevee.taa_render_samples, 96)
    except Exception:
        pass
    return effect


def _select_effect(context, scene, effect):
    core.set_active(scene, effect)
    try:
        bpy.ops.object.select_all(action='DESELECT')
    except Exception:
        for obj in context.selected_objects:
            obj.select_set(False)
    try:
        effect.select_set(True)
        context.view_layer.objects.active = effect
    except Exception:
        pass


# ------------------------------------------------------------------ public API
def create_effect(sources=None, recipe=None, name=None, apply_scene=False, make_active=True):
    """Build a new Dissolve FX effect from mesh ``sources`` and an optional recipe.

    ``sources`` defaults to the selected meshes (and their mesh children).
    ``recipe`` may be None (reference look), a preset id, a ``.json`` path
    (``//`` is relative to the saved .blend) or a recipe dict. ``camera`` /
    ``render`` sections are only applied when ``apply_scene=True``.
    Returns the effect object.
    """
    context = bpy.context
    scene = context.scene
    if sources is None:
        source_objects = core.gather_sources(context)
    else:
        source_objects = []
        for obj in sources:
            if (obj is not None and getattr(obj, "type", None) == 'MESH'
                    and not obj.get("dfx_uid") and obj not in source_objects):
                source_objects.append(obj)
    if not source_objects:
        raise ValueError("Select a mesh model with faces first (convert curves/text to mesh)")

    # Resolve and validate the recipe before creating anything, so bad input leaves no leftovers.
    if recipe is None:
        data = {"schema": _recipe.CURRENT_SCHEMA,
                "look": registry.default_section("look")}
        source_ref = None
    else:
        data, source_ref = _resolve_recipe_ref(recipe, strict=True)

    info = core.measure(context, source_objects)
    if info is None:
        raise ValueError("The selected mesh objects have no measurable faces")

    effect = _build_effect(context, source_objects, info, name or "Dissolve FX")
    try:
        # New effects start from the reference look; recipe look keys override it.
        presets.apply_look_values(scene, effect, registry.default_section("look"))
        chosen = [section for section in EFFECT_SECTIONS if section in data]
        _apply_patch(context, effect, data, chosen,
                     source=source_ref or "", scope=chosen)
        _ = apply_scene  # scene sections (camera/render) are added in a later release
    except Exception:
        core.remove_effect(scene, effect)
        raise

    if make_active:
        _select_effect(context, scene, effect)
    return effect


def apply_recipe(effect, recipe, sections=None, strict=True, rebuild=True):
    """Apply a recipe (dict, preset id or .json path) to an existing effect.

    By default only the effect sections present in the recipe are applied
    (``shape``, ``look``). Pass ``sections`` explicitly (a name, a sequence or
    ``"all"``) to restrict or include scene sections. A partial recipe only
    changes the keys it contains. Returns ``"live"`` when values were applied,
    ``"noop"`` when the recipe had no applicable sections.
    """
    if effect is None or effect.get("dfx_role") != core.ROLE_EFFECT:
        raise RecipeError([("", "expected a Dissolve FX effect object")])
    data, source = _resolve_recipe_ref(recipe, strict=strict)
    if sections is None or sections == "all":
        requested = None
    else:
        requested = _effect_sections(sections)
    chosen = [section for section in EFFECT_SECTIONS
              if section in data and (requested is None or section in requested)]
    scene_chosen = [s for s in SCENE_SECTIONS if s in data and (requested is None or s in requested)]
    if not chosen and not scene_chosen:
        if source:
            effect["dfx_recipe_source"] = source
        return "noop"
    _ = rebuild  # structural rebuilds are introduced with node_param/option controls
    return _apply_patch(bpy.context, effect, data, chosen,
                        source=source or "", scope=chosen)


def capture_recipe(effect, sections=None):
    """Return the effect's current state as a complete canonical recipe dict."""
    if effect is None or effect.get("dfx_role") != core.ROLE_EFFECT:
        raise RecipeError([("", "expected a Dissolve FX effect object")])
    wanted = _effect_sections(sections)
    snap = _read_snapshot(effect) or {}
    live = _capture_live(effect, wanted)

    out = {"schema": _recipe.CURRENT_SCHEMA}
    for meta in ("name", "description"):
        if isinstance(snap.get(meta), str):
            out[meta] = snap[meta]
    for section in EFFECT_SECTIONS:
        if section not in wanted:
            continue
        section_data = dict(live[section])
        old_section = snap.get(section) if isinstance(snap.get(section), dict) else {}
        known = {c.name for c in registry.section_controls(section)}
        for key, value in old_section.items():
            if key not in known:
                section_data[key] = copy.deepcopy(value)
        out[section] = section_data
    for key, value in snap.items():
        if key in META_KEYS or key in EFFECT_SECTIONS:
            continue
        out[key] = copy.deepcopy(value)
    return _recipe.canonical_order(out)


def write_recipe(target, path, sections=None, full=True):
    """Write an effect (captured) or a recipe dict to ``path`` in canonical form.

    ``//`` paths resolve relative to the saved .blend. Returns the absolute path written.
    """
    _ = full
    if (target is not None and hasattr(target, "get")
            and target.get("dfx_role") == core.ROLE_EFFECT):
        data = capture_recipe(target, "all" if sections is None else sections)
    elif isinstance(target, dict):
        data = _recipe.validate_recipe(target, strict=True)
    else:
        raise RecipeError([("", "write_recipe expects an effect object or a recipe dict")])
    resolved = resolve_path(path)
    _recipe.write_recipe_file(data, resolved, strict=True)
    return resolved


def read_recipe(path, strict=True):
    """Read, migrate and validate a recipe file (``//`` relative to the saved .blend)."""
    return _recipe.read_recipe_file(resolve_path(path), strict=strict)


def resolve_recipe(ref, strict=True):
    """Resolve a recipe reference (dict, preset id or path) to a normalized recipe dict."""
    data, _source = _resolve_recipe_ref(ref, strict=strict)
    return data


def list_presets():
    """List built-in and user presets: ``[{id, name, description, builtin}, ...]``."""
    return presets.list_presets()


def _normalize_control(control, value):
    norm = _recipe.validate_recipe({control.section: {control.name: value}}, strict=True)
    return norm[control.section][control.name]


def _require_control(key):
    control = registry.by_key(key)
    if control is None:
        hint = ", ".join(sorted(registry.BY_KEY)[:4]) + ", ..."
        raise RecipeError([("key", f"unknown control {key!r} (examples: {hint})")])
    return control


def _require_effect(effect):
    if effect is None or effect.get("dfx_role") != core.ROLE_EFFECT:
        raise RecipeError([("", "expected a Dissolve FX effect object")])


def controls(effect):
    """Return all live control values as ``{"section.key": value}``."""
    _require_effect(effect)
    live = _capture_live(effect, EFFECT_SECTIONS)
    out = {}
    for section in EFFECT_SECTIONS:
        for name, value in live.get(section, {}).items():
            out[f"{section}.{name}"] = value
    return out


def get_control(effect, key):
    """Return one live control value (registry key such as ``"shape.streak_count"``)."""
    control = _require_control(key)
    _require_effect(effect)
    live = _capture_live(effect, (control.section,))
    return live[control.section][control.name]


def set_control(effect, key, value):
    """Validate and write one control value; returns the normalized value.

    Live Geometry Nodes inputs and shader look values update immediately. The
    effect's recipe snapshot is updated; a file source is left untouched.
    """
    control = _require_control(key)
    _require_effect(effect)
    normalized = _normalize_control(control, value)
    _apply_patch(bpy.context, effect, {control.section: {control.name: normalized}},
                 (control.section,))
    return normalized


def keyframe_control(effect, key, frame, value=None):
    """Insert a keyframe on a live Geometry Nodes input (``gn_input`` controls only).

    Uses the 4.x / 5.x compatible modifier input path. Returns the keyed value.
    """
    control = _require_control(key)
    _require_effect(effect)
    if control.binding != "gn_input":
        raise RecipeError([(key, "only live Geometry Nodes inputs can be keyframed "
                                f"through the API (binding is {control.binding!r})")])
    mod = core.get_modifier(effect)
    ng = mod.node_group if mod is not None else None
    sock = core.find_socket(ng, control.gn_label) if ng is not None else None
    if mod is None or sock is None:
        raise RecipeError([(key, "the Dissolve FX Geometry Nodes modifier or input is missing")])
    if value is None:
        current = float(core.get_input(mod, sock))
        normalized = _normalize_control(control, int(round(current)) if control.kind == "int"
                                        else current)
    else:
        normalized = _normalize_control(control, value)
    core.keyframe_input(mod, sock, int(frame), float(normalized))
    try:
        effect.update_tag()
    except Exception:
        pass
    _sync_snapshot(effect)
    return normalized


def reload_recipe(effect, sections=None):
    """Re-read ``dfx_recipe_source`` and apply it again (e.g. after ``git pull``)."""
    _require_effect(effect)
    source = effect.get("dfx_recipe_source")
    if not source:
        raise RecipeError([("", "this effect has no recipe file source; nothing to reload")])
    if sections is None:
        recorded = effect.get("dfx_recipe_scope")
        try:
            sections = list(recorded) if recorded else None
        except TypeError:
            sections = None
    return apply_recipe(effect, source, sections=sections)


def refresh_bounds(effect, context=None):
    """Re-measure the effect's sources and rebuild its generated data in place."""
    _require_effect(effect)
    from . import operators  # local import: operators imports this module
    error = operators.refresh_effect_bounds(context or bpy.context, effect)
    if error:
        raise ValueError(error)
    return effect


def remove_effect(effect):
    """Delete an effect and restore its source objects' previous visibility."""
    _require_effect(effect)
    core.remove_effect(bpy.context.scene, effect)
