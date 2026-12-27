"""Pure-Python control registry: the single source of truth for every knob.

No ``bpy`` / ``bmesh`` / ``mathutils`` imports here on purpose: ``recipe.py``
validates and serializes recipes with this registry in plain Python (CI, CLI
and external tools) as well as inside Blender.

Each :class:`Control` declares its recipe key (``<section>.<name>``), value
kind, default, range, label, description and how it binds to Blender data:

``gn_input``      live Geometry Nodes modifier input (keyframeable)
``shader_value``  live shader node value / colour / ramp
``node_param``    constant baked into the node tree (structural rebuild)
``option``        choice that selects which nodes are built (structural rebuild)
``scene``         camera / render setting on the scene (explicit sections only)
"""

from dataclasses import dataclass

CURRENT_SCHEMA = 1

KINDS = ("float", "int", "bool", "color", "ramp", "enum", "string")
BINDINGS = ("gn_input", "shader_value", "node_param", "option", "scene")

# Built-in "Blue / Orange" reference look; also the default for every look key.
_REF_STREAK = (
    (0.0, "#ffd2c4"),
    (0.08, "#ff6a2a"),
    (0.20, "#ff8a55"),
    (0.28, "#24358f"),
    (0.44, "#4059c4"),
    (0.62, "#8d93d8"),
    (0.85, "#e0a6a8"),
)
_REF_MODEL = (
    (0.0, "#ff9a70"),
    (0.16, "#8a3d4c"),
    (0.32, "#171d48"),
    (0.50, "#111a4a"),
    (1.0, "#2c3f96"),
)


@dataclass(frozen=True)
class Control:
    key: str                 # full recipe key, e.g. "shape.streak_count"
    kind: str                # one of KINDS
    default: object
    label: str
    description: str
    binding: str             # one of BINDINGS
    section: str             # "shape" | "look" (grows in later releases)
    minimum: float | None = None
    maximum: float | None = None
    subtype: str = 'NONE'    # GN socket subtype for gn_input controls
    choices: tuple = ()
    gn_key: str | None = None     # internal geometry key (legacy short key)
    gn_label: str | None = None   # existing GN socket / interface name
    node: str | None = None       # "material_role:node_name" for look bindings
    ui_group: str | None = None
    advanced: bool = False

    @property
    def name(self):
        return self.key.split(".", 1)[1]


def _shape(name, kind, default, low, high, gn_key, gn_label, description,
           subtype='NONE', ui_group="shape"):
    return Control(
        key=f"shape.{name}", kind=kind, default=default, label=gn_label,
        description=description, binding="gn_input", section="shape",
        minimum=low, maximum=high, subtype=subtype, gn_key=gn_key,
        gn_label=gn_label, ui_group=ui_group,
    )


def _look(name, kind, default, node, label, description, low=None, high=None,
          ui_group="shading"):
    return Control(
        key=f"look.{name}", kind=kind, default=default, label=label,
        description=description, binding="shader_value", section="look",
        minimum=low, maximum=high, node=node, ui_group=ui_group,
    )


# Order matters: it defines the GN interface order (kept identical to 4.2.0 so
# existing modifier inputs / keyframes keep their identifiers) and the order
# keys are written in canonical recipe files.
SHAPE_CONTROLS = (
    _shape("effect_amount", "float", 1.0, 0.0, 1.0, "amount", "Effect Amount",
           "0 = model only, 1 = full effect. Keyframe 0 to 1 to reveal the dissolve.",
           subtype='FACTOR', ui_group="dissolve"),
    _shape("erode_top", "float", 0.0, 0.0, 1.0, "erosion", "Erode Model Top",
           "Dissolves the solid model from the top down. 0 = intact model.",
           subtype='FACTOR', ui_group="dissolve"),
    _shape("seed", "int", 1, 0.0, 1000.0, "seed", "Random Seed",
           "Changes scatter positions, streak lengths and dust placement.",
           ui_group="dissolve"),
    _shape("streak_count", "int", 14000, 0.0, 300000.0, "streaks", "Streak Count",
           "Number of vertical streaks scattered over the model surface.",
           ui_group="streaks"),
    _shape("streak_width", "float", 1.0, 0.0, 10.0, "width", "Streak Width",
           "Thickness of each streak.", ui_group="streaks"),
    _shape("column_spacing", "float", 1.0, 0.0, 5.0, "spacing", "Column Spacing",
           "Grid cell size that snaps streaks into aligned columns.",
           ui_group="streaks"),
    _shape("streak_length_up", "float", 0.28, 0.0, 3.0, "up", "Length Up",
           "Longest upward streak as a fraction of the model height.",
           ui_group="streaks"),
    _shape("streak_length_down", "float", 0.70, 0.0, 3.0, "down", "Length Down",
           "Longest downward streak as a fraction of the model height.",
           ui_group="streaks"),
    _shape("up_down_split", "float", 0.45, 0.0, 1.0, "split", "Up / Down Split",
           "Height (0-1) within each source object above which dust and upward "
           "streaks appear.", subtype='FACTOR', ui_group="streaks"),
    _shape("dust_count", "int", 36000, 0.0, 500000.0, "dust", "Dust Count",
           "Number of point-cloud dots lifted above the model.",
           ui_group="dust"),
    _shape("dust_size", "float", 1.25, 0.0, 10.0, "dust_size", "Dust Size",
           "Radius of the dust dots.", ui_group="dust"),
    _shape("dust_height", "float", 0.45, 0.0, 5.0, "rise", "Dust Height",
           "How high the dust cloud rises, as a fraction of the model height.",
           ui_group="dust"),
    _shape("spark_count", "int", 500, 0.0, 100000.0, "sparks", "Spark Count",
           "Small bright warm dots scattered over the lower part of the model.",
           ui_group="dust"),
    _shape("viewport_density", "float", 0.3, 0.0, 1.0, "viewport", "Viewport Density",
           "Fraction of streaks, dust and sparks kept in the viewport. Renders "
           "always use the full counts.", subtype='FACTOR', ui_group="output"),
)

LOOK_CONTROLS = (
    _look("streak_ramp", "ramp", _REF_STREAK, "streak:ramp", "Streak Colours",
          "Colour ramp mapped from 0 = base of the model to 1 = above the model / dust.",
          ui_group="ramps"),
    _look("model_ramp", "ramp", _REF_MODEL, "model:ramp", "Model Colours",
          "Colour ramp mapped from 0 = base of the solid model to 1 = top. Used "
          "for sources without their own material; models with materials keep them.",
          ui_group="ramps"),
    _look("streak_opacity", "float", 0.75, "streak:opacity", "Streak Opacity",
          "Opacity at the base of each streak. The tip always fades out.",
          0.0, 1.0, ui_group="shading"),
    _look("brightness", "float", 1.0, "model:bright", "Brightness",
          "Brightness of the streaks and of sources without their own material.",
          0.0, 10.0, ui_group="shading"),
    _look("mist_height", "float", 0.42, "model:fade", "Bottom Mist Height",
          "Height (0-1) below which the base fades into the floor glow. Shared "
          "by streaks and sources without their own material.", 0.005, 1.0, ui_group="shading"),
    _look("floor_glow", "float", 1.0, "glow:glow", "Floor Glow",
          "Strength of the soft glow around the base of the model.", 0.0, 10.0,
          ui_group="shading"),
    _look("dust_color", "color", "#1d2f8f", "streak:dust_color", "Dust",
          "Colour of the point-cloud dust dots.", ui_group="colors"),
    _look("glow_color", "color", "#ff7a50", "glow:color", "Glow",
          "Colour of the floor glow plane.", ui_group="colors"),
    _look("background_color", "color", "#e4e4ec", "world:background", "Background",
          "World background colour for this effect.", ui_group="colors"),
)

CONTROLS = SHAPE_CONTROLS + LOOK_CONTROLS

SECTIONS = ("shape", "look")
SECTION_CONTROLS = {"shape": SHAPE_CONTROLS, "look": LOOK_CONTROLS}

BY_KEY = {control.key: control for control in CONTROLS}


def control(section, name):
    """Look up a control by section and short name, or None."""
    for item in SECTION_CONTROLS.get(section, ()):
        if item.name == name:
            return item
    return None


def by_key(key):
    return BY_KEY.get(key)


def section_controls(section):
    return SECTION_CONTROLS.get(section, ())


def gn_controls():
    """Shape controls exposed as live Geometry Nodes modifier inputs, in order."""
    return tuple(c for c in SHAPE_CONTROLS if c.binding == "gn_input")


def legacy_geo_controls():
    """Legacy ``(gn_key, gn_label, default, min, max, subtype, description)`` rows.

    Keeps ``geometry.GEO_CONTROLS`` / ``GEO_BY_KEY`` working for existing callers
    and tests while the registry stays the single source of truth.
    """
    rows = []
    for c in gn_controls():
        rows.append((c.gn_key, c.gn_label, float(c.default), float(c.minimum),
                     float(c.maximum), c.subtype, c.description))
    return tuple(rows)


def _plain(value):
    """Deep copy with tuples converted to lists so defaults serialize like JSON."""
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def default_value(control_):
    """Return a mutable JSON-friendly copy of a control's default value."""
    return _plain(control_.default)


def default_section(section):
    """Complete dict of default values for a section."""
    return {c.name: default_value(c) for c in section_controls(section)}


def default_recipe():
    """Complete default recipe (all sections at their defaults)."""
    return {"schema": CURRENT_SCHEMA,
            **{section: default_section(section) for section in SECTIONS}}
