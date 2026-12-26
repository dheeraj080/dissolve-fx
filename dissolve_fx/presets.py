"""Built-in colour presets plus user presets stored as editable JSON files."""

import copy
import json
import os
import re
import tempfile

import bpy

from . import core, materials

# Each preset is a complete 'look' (colours + shading settings), not shape
# settings, so it can be applied to any effect without rebuilding geometry.
BUILTIN_PRESETS = {
    "REFERENCE": {
        "name": "Blue / Orange",
        "description": "Warm orange base dissolving into a deep blue crown (reference look)",
        "streak": [(0.0, "#ffd2c4"), (0.08, "#ff6a2a"), (0.20, "#ff8a55"), (0.28, "#24358f"),
                   (0.44, "#4059c4"), (0.62, "#8d93d8"), (0.85, "#e0a6a8")],
        "model": [(0.0, "#ff9a70"), (0.16, "#8a3d4c"), (0.32, "#171d48"), (0.50, "#111a4a"),
                  (1.0, "#2c3f96")],
        "background": "#e4e4ec", "glow": "#ff7a50", "dust": "#1d2f8f",
        "opacity": 0.75, "bright": 1.0, "fade": 0.42, "glow_strength": 1.0,
    },
    "CYBER": {
        "name": "Cyber Night",
        "description": "Neon cyan and violet on a near-black background",
        "streak": [(0.0, "#c9f6ff"), (0.18, "#00d5ff"), (0.45, "#2a1b6e"), (0.68, "#b32ad6"),
                   (1.0, "#ff8fd0")],
        "model": [(0.0, "#48cfe6"), (0.3, "#10143a"), (1.0, "#4a1d72")],
        "background": "#07070f", "glow": "#00bfff", "dust": "#5fd8ff",
        "opacity": 0.80, "bright": 1.05, "fade": 0.35, "glow_strength": 1.1,
    },
    "EMERALD": {
        "name": "Emerald / Gold",
        "description": "Gold streaks with a deep teal crown on a light background",
        "streak": [(0.0, "#fff0c2"), (0.2, "#f2a900"), (0.45, "#0b4a43"), (0.7, "#1f9d86"),
                   (1.0, "#a8ddcd")],
        "model": [(0.0, "#e0a530"), (0.3, "#08231f"), (1.0, "#156354")],
        "background": "#ecebe4", "glow": "#f2b530", "dust": "#0e5e55",
        "opacity": 0.75, "bright": 1.0, "fade": 0.42, "glow_strength": 0.9,
    },
    "MONO": {
        "name": "Monochrome",
        "description": "Graphite and silver study on an off-white background",
        "streak": [(0.0, "#c8c8cc"), (0.45, "#16161a"), (1.0, "#8a8a90")],
        "model": [(0.0, "#a0a0a6"), (0.35, "#101014"), (1.0, "#3a3a42")],
        "background": "#eeeeee", "glow": "#999999", "dust": "#1a1a20",
        "opacity": 0.75, "bright": 1.0, "fade": 0.42, "glow_strength": 0.8,
    },
}

LOOK_KEYS = ("streak", "model", "background", "glow", "dust", "opacity", "bright", "fade",
             "glow_strength")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_VALID_STEM_RE = re.compile(r"^[a-z0-9_]{1,64}$")
_USER_PREFIX = "USER:"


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


# ------------------------------------------------------------------ validation
def sanitize_preset(raw):
    """Return a clean, complete look dict; bad or missing values fall back to defaults."""
    base = copy.deepcopy(BUILTIN_PRESETS["REFERENCE"])
    data = {key: copy.deepcopy(base[key]) for key in LOOK_KEYS}
    if not isinstance(raw, dict):
        return data
    for ramp_key in ("streak", "model"):
        stops = raw.get(ramp_key)
        if not isinstance(stops, (list, tuple)) or len(stops) < 2:
            continue
        clean = []
        for stop in stops:
            if not isinstance(stop, (list, tuple)) or len(stop) < 2:
                continue
            try:
                pos = core.clamp(float(stop[0]), 0.0, 1.0)
            except (TypeError, ValueError):
                continue
            color = str(stop[1])
            if _HEX_RE.match(color):
                clean.append((pos, color.lower()))
        if len(clean) >= 2:
            clean.sort(key=lambda s: s[0])
            data[ramp_key] = clean
    for key in ("background", "glow", "dust"):
        value = raw.get(key)
        if isinstance(value, str) and _HEX_RE.match(value):
            data[key] = value.lower()
    for key, low, high in (("opacity", 0.0, 1.0), ("bright", 0.0, 10.0), ("fade", 0.005, 1.0),
                           ("glow_strength", 0.0, 10.0)):
        try:
            data[key] = core.clamp(float(raw.get(key, data[key])), low, high)
        except (TypeError, ValueError):
            pass
    return data


# ------------------------------------------------------------------ user presets
def _slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug[:48] or "preset"


def load_user_presets():
    """Return [(stem, preset_dict), ...] sorted by display name."""
    items = []
    try:
        names = sorted(os.listdir(PRESET_DIR))
    except OSError:
        return items
    for filename in names:
        if not filename.lower().endswith(".json"):
            continue
        path = os.path.join(PRESET_DIR, filename)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except Exception:
            continue
        if not isinstance(raw, dict):
            continue
        data = sanitize_preset(raw)
        data["name"] = str(raw.get("name") or os.path.splitext(filename)[0])
        data["description"] = str(raw.get("description") or "User preset")
        items.append((os.path.splitext(filename)[0], data))
    items.sort(key=lambda item: item[1]["name"].lower())
    return items


def item_id(stem):
    return _USER_PREFIX + stem


def is_user_preset(preset_id):
    return bool(preset_id) and preset_id.startswith(_USER_PREFIX)


def get_preset(preset_id):
    """Look up a built-in or user preset by its enum identifier."""
    if preset_id in BUILTIN_PRESETS:
        data = copy.deepcopy(BUILTIN_PRESETS[preset_id])
        data.update(sanitize_preset(data))
        return data
    if is_user_preset(preset_id):
        stem = preset_id[len(_USER_PREFIX):]
        for item_stem, data in load_user_presets():
            if item_stem == stem:
                return data
    return None


def preset_items(self, context):
    items = [(key, data["name"], data.get("description", ""))
             for key, data in BUILTIN_PRESETS.items()]
    for stem, data in load_user_presets():
        items.append((item_id(stem), data["name"], data.get("description", "User preset")))
    return items


def save_user_preset(name, data, description="User preset"):
    """Write a preset JSON file and return its enum identifier."""
    name = (name or "").strip() or "My Look"
    data = sanitize_preset(data)
    stem = _slugify(name)
    try:
        os.makedirs(PRESET_DIR, exist_ok=True)
    except OSError:
        pass
    candidate, counter = stem, 2
    while os.path.exists(os.path.join(PRESET_DIR, candidate + ".json")):
        try:
            with open(os.path.join(PRESET_DIR, candidate + ".json"), "r", encoding="utf-8") as handle:
                existing = json.load(handle)
        except Exception:
            existing = {}
        if (isinstance(existing, dict)
                and str(existing.get("name", "")).strip().lower() == name.lower()):
            break  # same name: overwrite the existing preset
        candidate = f"{stem}_{counter}"
        counter += 1
    payload = {"name": name, "description": description, "version": 1}
    payload.update(data)
    target = os.path.join(PRESET_DIR, candidate + ".json")
    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(prefix=f".{candidate}.", suffix=".tmp",
                                         dir=PRESET_DIR)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(temp_path, target)
    except Exception:
        if temp_path:
            try:
                os.remove(temp_path)
            except OSError:
                pass
        raise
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


def apply_look(scene, effect, preset):
    """Apply colours and shading values from a preset dict to an effect."""
    p = core.parts(effect)
    streak, model = p["streak"], p["model"]
    if streak is None or model is None:
        return False
    preset = sanitize_preset(preset)
    st, mt = streak.node_tree, model.node_tree

    _set_value(st.nodes.get("opacity"), "opacity", preset["opacity"])
    _set_value(mt.nodes.get("bright"), "bright", preset["bright"])
    _set_value(mt.nodes.get("fade"), "fade", preset["fade"])
    dust_rgb = st.nodes.get("dust_color")
    if dust_rgb is not None:
        dust_rgb.outputs[0].default_value = materials.linear(preset["dust"])
    for tree, key in ((st, "streak"), (mt, "model")):
        ramp = tree.nodes.get("ramp")
        if ramp is not None:
            materials.set_ramp(ramp, preset[key])
    glow_mat = p["glow_mat"]
    if glow_mat is not None and glow_mat.node_tree is not None:
        _set_value(glow_mat.node_tree.nodes.get("glow"), "glow", preset["glow_strength"])
        color = glow_mat.node_tree.nodes.get("color")
        if color is not None:
            color.outputs[0].default_value = materials.linear(preset["glow"])
    apply_world(scene, effect, preset["background"])
    apply_view(scene)
    return True


def capture_look(effect):
    """Read the current look of an effect into a preset dict (for saving)."""
    data = sanitize_preset(None)
    p = core.parts(effect)
    streak, model = p["streak"], p["model"]

    def read_len(sock):
        return sock.default_value

    if streak is not None and streak.node_tree is not None:
        st = streak.node_tree
        ramp = st.nodes.get("ramp")
        if ramp is not None:
            data["streak"] = [(pos, col) for pos, col in materials.ramp_stops(ramp)]
        for name, key in (("opacity", "opacity"),):
            node = st.nodes.get(name)
            if node is not None:
                data[key] = round(core.clamp(read_len(node.outputs[0]), 0.0, 1.0), 4)
        dust = st.nodes.get("dust_color")
        if dust is not None:
            data["dust"] = materials.to_hex(dust.outputs[0].default_value)
    if model is not None and model.node_tree is not None:
        mt = model.node_tree
        ramp = mt.nodes.get("ramp")
        if ramp is not None:
            data["model"] = [(pos, col) for pos, col in materials.ramp_stops(ramp)]
        for name, key, low, high in (("bright", "bright", 0.0, 10.0), ("fade", "fade", 0.005, 1.0)):
            node = mt.nodes.get(name)
            if node is not None:
                data[key] = round(core.clamp(read_len(node.outputs[0]), low, high), 4)
    glow_mat = p["glow_mat"]
    if glow_mat is not None and glow_mat.node_tree is not None:
        gn = glow_mat.node_tree
        color = gn.nodes.get("color")
        if color is not None:
            data["glow"] = materials.to_hex(color.outputs[0].default_value)
        glow = gn.nodes.get("glow")
        if glow is not None:
            data["glow_strength"] = round(core.clamp(read_len(glow.outputs[0]), 0.0, 10.0), 4)
    world = p["world"]
    if world is not None and world.node_tree:
        bg = next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None)
        if bg is not None:
            data["background"] = materials.to_hex(bg.inputs[0].default_value)
    return sanitize_preset(data)
