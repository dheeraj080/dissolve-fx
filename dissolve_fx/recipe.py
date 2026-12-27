"""Pure-Python recipe format for Dissolve FX: validation, migration and canonical JSON.

No ``bpy`` / ``bmesh`` / ``mathutils`` imports here on purpose so recipes can be
validated, formatted and schema-checked in plain Python (CI, pre-commit hooks,
editors) without Blender.

A recipe is a JSON object with an integer ``schema`` plus optional sections
(``shape``, ``look``). Sections and keys may be omitted: an incomplete recipe is
a patch that only changes the values it contains. Unknown keys are preserved and
re-emitted so files written by newer versions survive an older round-trip.
"""

import argparse
import copy
import json
import math
import os
import re
import sys
import tempfile

from . import registry

CURRENT_SCHEMA = registry.CURRENT_SCHEMA
SECTIONS = registry.SECTIONS
META_KEYS = ("schema", "name", "description")

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_SCHEMA_URL = "https://json-schema.org/draft/2020-12/schema"

# Legacy flat look preset keys -> schema-1 look keys (v0 -> v1 migration).
LEGACY_LOOK_MAP = (
    ("streak", "streak_ramp"),
    ("model", "model_ramp"),
    ("background", "background_color"),
    ("glow", "glow_color"),
    ("dust", "dust_color"),
    ("opacity", "streak_opacity"),
    ("bright", "brightness"),
    ("fade", "mist_height"),
    ("glow_strength", "floor_glow"),
)
_LEGACY_LOOK_NAMES = tuple(old for old, _new in LEGACY_LOOK_MAP)


class RecipeError(ValueError):
    """Invalid recipe data. ``errors`` is a list of ``(key_path, message)``."""

    def __init__(self, errors, message=None):
        if isinstance(errors, str):
            errors = [("", errors)]
        self.errors = [(str(path), str(msg)) for path, msg in errors]
        super().__init__(message or format_errors(self.errors))


class FutureSchemaError(RecipeError):
    """The recipe was written by a newer schema version than this add-on knows."""


def format_errors(errors):
    return "\n".join(f"{path}: {msg}" if path else str(msg) for path, msg in errors)


# ------------------------------------------------------------------ migration
def _migrate_0_to_1(data):
    """Flat look preset (v0) -> schema-1 recipe with a look section."""
    out = {"schema": 1}
    for meta in ("name", "description"):
        if meta in data:
            out[meta] = data[meta]
    look = {}
    for old, new in LEGACY_LOOK_MAP:
        if old in data:
            look[new] = data[old]
    if look:
        out["look"] = look
    for key, value in data.items():
        if key in ("name", "description", "version") or key in _LEGACY_LOOK_NAMES:
            continue
        out[key] = value
    return out


# chain of pure upgrade steps: {from_schema: function(data) -> data}
_MIGRATIONS = {}


def migrate(raw, allow_future=False):
    """Return a deep copy of ``raw`` upgraded to the current schema.

    Missing ``schema`` is treated as a v0 flat look preset when it contains
    legacy flat keys or only metadata; data that already uses recipe sections
    is treated as schema 1.
    """
    if not isinstance(raw, dict):
        raise RecipeError([("", "recipe must be a JSON object")])
    data = copy.deepcopy(raw)
    schema = data.get("schema")
    if schema is None:
        if any(section in data for section in SECTIONS):
            data["schema"] = 1
        else:
            data = _migrate_0_to_1(data)
        schema = data["schema"]
    if isinstance(schema, bool) or not isinstance(schema, int):
        raise RecipeError([("schema", "expected an integer schema version")])
    if schema > CURRENT_SCHEMA:
        if not allow_future:
            raise FutureSchemaError(
                [("schema", f"recipe uses schema {schema}, newer than the supported "
                            f"version {CURRENT_SCHEMA}; upgrade Dissolve FX")])
        return data
    while data["schema"] < CURRENT_SCHEMA:
        step = _MIGRATIONS.get(data["schema"])
        if step is None:
            raise RecipeError([("schema", f"no migration from schema {data['schema']}")])
        data = step(data)
    return data


# ------------------------------------------------------------------ validation
def _clamp(value, low, high):
    if low is not None and value < low:
        value = low
    if high is not None and value > high:
        value = high
    return value


def _as_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def _invalid(control, value, path, message, strict, errors, warnings):
    if strict:
        errors.append((path, message))
    else:
        warnings.append(f"{path}: {message} (using default {control.default!r})")
    return registry.default_value(control)


def _normalize_ramp(control, value, path, strict, errors, warnings):
    default = registry.default_value(control)
    if not isinstance(value, (list, tuple)):
        return _invalid(control, value, path, "expected a list of [position, colour] stops",
                        strict, errors, warnings)
    clean = []
    for index, stop in enumerate(value):
        stop_path = f"{path}[{index}]"
        if (not isinstance(stop, (list, tuple)) or len(stop) != 2):
            if strict:
                errors.append((stop_path, "expected a [position, colour] pair"))
            else:
                warnings.append(f"{stop_path}: expected a [position, colour] pair (dropped)")
            continue
        raw_pos, raw_color = stop
        pos = _as_number(raw_pos)
        if pos is None:
            if strict:
                errors.append((stop_path, "position must be a number"))
            else:
                warnings.append(f"{stop_path}: position must be a number (stop dropped)")
            continue
        if pos < 0.0 or pos > 1.0:
            if strict:
                errors.append((stop_path, f"position {pos:g} is outside 0..1"))
                pos = _clamp(pos, 0.0, 1.0)
            else:
                clamped = _clamp(pos, 0.0, 1.0)
                warnings.append(f"{stop_path}: position {pos:g} clamped to {clamped:g}")
                pos = clamped
        if not isinstance(raw_color, str) or not _HEX_RE.match(raw_color):
            if strict:
                errors.append((stop_path, "colour must be a #rrggbb string"))
            else:
                warnings.append(f"{stop_path}: colour must be a #rrggbb string (stop dropped)")
            continue
        pos = round(pos, 6)
        clean.append([0.0 if pos == 0 else pos, raw_color.lower()])
    if len(clean) < 2:
        message = "ramp needs at least 2 valid stops"
        if strict:
            errors.append((path, message))
        else:
            warnings.append(f"{path}: {message} (using default ramp)")
        return default
    norm = [[pos, color.lower()] for pos, color in clean]
    norm.sort(key=lambda stop: stop[0])
    return norm


def _normalize_value(control, value, path, strict, errors, warnings):
    kind = control.kind
    if kind in ("float", "int"):
        number = _as_number(value)
        if number is None:
            expected = "a number" if kind == "float" else "an integer"
            return _invalid(control, value, path, f"expected {expected}", strict, errors, warnings)
        if kind == "int" and abs(number - round(number)) > 1e-6:
            return _invalid(control, value, path, "expected an integer", strict, errors, warnings)
        if kind == "int":
            number = float(round(number))
        low, high = control.minimum, control.maximum
        if (low is not None and number < low) or (high is not None and number > high):
            if strict:
                errors.append((path, f"value {number:g} is outside {low:g}..{high:g}"))
            else:
                clamped = _clamp(number, low, high)
                warnings.append(f"{path}: value {number:g} clamped to {clamped:g}")
                number = clamped
        if kind == "int":
            return int(round(number))
        result = round(float(number), 6)
        return 0.0 if result == 0 else result
    if kind == "bool":
        if isinstance(value, bool):
            return value
        return _invalid(control, value, path, "expected true or false", strict, errors, warnings)
    if kind == "color":
        if isinstance(value, str) and _HEX_RE.match(value):
            return value.lower()
        return _invalid(control, value, path, "expected a #rrggbb colour string",
                        strict, errors, warnings)
    if kind == "enum":
        if value in control.choices:
            return value
        choices = ", ".join(str(choice) for choice in control.choices)
        return _invalid(control, value, path, f"expected one of: {choices}",
                        strict, errors, warnings)
    if kind == "string":
        if isinstance(value, str):
            return value
        return _invalid(control, value, path, "expected a string", strict, errors, warnings)
    if kind == "ramp":
        return _normalize_ramp(control, value, path, strict, errors, warnings)
    return _invalid(control, value, path, f"unsupported control kind {kind!r}",
                    strict, errors, warnings)


def validate_recipe(raw, strict=True, allow_future=False, warnings=None):
    """Migrate and validate ``raw``, returning a normalized recipe dict.

    Only sections and keys present in the input are kept (patch semantics).
    Unknown keys are preserved (with a warning). With ``strict=True`` every
    value problem is collected and raised as one :class:`RecipeError`; with
    ``strict=False`` invalid values fall back to defaults / clamped values and
    are reported through ``warnings``.
    """
    if warnings is None:
        warnings = []
    errors = []
    data = migrate(raw, allow_future=allow_future)
    schema = data.get("schema")
    out = {"schema": schema}

    for meta in ("name", "description"):
        if meta not in data:
            continue
        value = data[meta]
        if isinstance(value, str):
            out[meta] = value
        elif strict:
            errors.append((meta, "expected a string"))
        elif value is not None:
            warnings.append(f"{meta}: expected a string (converted)")
            out[meta] = str(value)

    sections_out = {}
    extras = {}
    for key, value in data.items():
        if key in META_KEYS:
            continue
        if key in SECTIONS:
            if not isinstance(value, dict):
                message = "section must be a JSON object"
                if strict:
                    errors.append((key, message))
                else:
                    warnings.append(f"{key}: {message} (ignored)")
                continue
            clean = {}
            known = set()
            for control in registry.section_controls(key):
                known.add(control.name)
                if control.name in value:
                    clean[control.name] = _normalize_value(
                        control, value[control.name], f"{key}.{control.name}",
                        strict, errors, warnings)
            for sub, sub_value in value.items():
                if sub in known:
                    continue
                clean[sub] = copy.deepcopy(sub_value)
                warnings.append(f"{key}.{sub}: unknown key preserved")
            sections_out[key] = clean
        else:
            extras[key] = copy.deepcopy(value)
            warnings.append(f"{key}: unknown top-level key preserved")

    if strict and errors:
        raise RecipeError(errors)

    for section in SECTIONS:
        if section in sections_out:
            out[section] = sections_out[section]
    for key, value in extras.items():
        out[key] = value
    return out


def merge_recipes(base, patch):
    """Merge ``patch`` over ``base`` one section/key at a time (ramps replaced whole)."""
    out = copy.deepcopy(base) if isinstance(base, dict) else {}
    if not isinstance(patch, dict):
        return out
    for key, value in patch.items():
        if key == "schema":
            out["schema"] = value
        elif key in SECTIONS and isinstance(value, dict):
            section = out.get(key)
            if not isinstance(section, dict):
                section = {}
                out[key] = section
            for sub, sub_value in value.items():
                section[sub] = copy.deepcopy(sub_value)
        else:
            out[key] = copy.deepcopy(value)
    if "schema" not in out:
        out["schema"] = CURRENT_SCHEMA
    return out


# ------------------------------------------------------------------ canonical output
def canonical_order(data):
    """Reorder a normalized recipe: metadata, sections in registry order, extras last."""
    ordered = {}
    if "schema" in data:
        ordered["schema"] = data["schema"]
    for meta in ("name", "description"):
        if meta in data:
            ordered[meta] = data[meta]
    for section in SECTIONS:
        value = data.get(section)
        if not isinstance(value, dict):
            continue
        controls = registry.section_controls(section)
        known = {control.name for control in controls}
        ordered_section = {}
        for control in controls:
            if control.name in value:
                ordered_section[control.name] = value[control.name]
        for key, sub_value in value.items():
            if key not in known:
                ordered_section[key] = sub_value
        ordered[section] = ordered_section
    for key, value in data.items():
        if key in META_KEYS or key in SECTIONS:
            continue
        ordered[key] = value
    return ordered


def dumps_canonical(data):
    """Serialize an already-normalized recipe in canonical form (LF, trailing newline)."""
    return json.dumps(canonical_order(data), indent=2, ensure_ascii=False) + "\n"


def dump_recipe(data, strict=True, allow_future=False):
    """Validate (by default strictly) and return canonical recipe JSON text."""
    norm = validate_recipe(data, strict=strict, allow_future=allow_future)
    return dumps_canonical(norm)


def parse_recipe_text(text, strict=True, allow_future=False, source="<recipe>",
                      warnings=None):
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RecipeError([("", f"invalid JSON in {source}: {exc.msg} "
                                f"(line {exc.lineno}, column {exc.colno})")])
    return validate_recipe(raw, strict=strict, allow_future=allow_future,
                           warnings=warnings)


def read_recipe_file(path, strict=True, allow_future=False, warnings=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            text = handle.read()
    except OSError as exc:
        raise RecipeError([("", f"could not read {path}: {exc}")])
    return parse_recipe_text(text, strict=strict, allow_future=allow_future,
                             source=path, warnings=warnings)


def write_recipe_file(data, path, strict=True, allow_future=True):
    """Write a recipe atomically; returns the absolute path written."""
    text = dump_recipe(data, strict=strict, allow_future=allow_future)
    target = os.path.abspath(path)
    directory = os.path.dirname(target) or "."
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError as exc:
        raise RecipeError([("", f"could not create folder {directory}: {exc}")])
    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(prefix=f".{os.path.basename(target)}.",
                                         suffix=".tmp", dir=directory)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(temp_path, target)
    except OSError as exc:
        if temp_path:
            try:
                os.remove(temp_path)
            except OSError:
                pass
        raise RecipeError([("", f"could not write {target}: {exc}")])
    return target


# ------------------------------------------------------------------ JSON Schema
def _value_schema(control):
    if control.kind == "float":
        schema = {"type": "number"}
        if control.minimum is not None:
            schema["minimum"] = control.minimum
        if control.maximum is not None:
            schema["maximum"] = control.maximum
        return schema
    if control.kind == "int":
        schema = {"type": "integer"}
        if control.minimum is not None:
            schema["minimum"] = int(control.minimum)
        if control.maximum is not None:
            schema["maximum"] = int(control.maximum)
        return schema
    if control.kind == "bool":
        return {"type": "boolean"}
    if control.kind == "color":
        return {"type": "string", "pattern": _HEX_RE.pattern}
    if control.kind == "enum":
        return {"type": "string", "enum": list(control.choices)}
    if control.kind == "string":
        return {"type": "string"}
    if control.kind == "ramp":
        return {
            "type": "array",
            "minItems": 2,
            "items": {
                "type": "array",
                "prefixItems": [
                    {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    {"type": "string", "pattern": _HEX_RE.pattern},
                ],
                "minItems": 2,
                "maxItems": 2,
            },
        }
    return {}


def json_schema():
    """JSON Schema (draft 2020-12) for recipe files, generated from the registry."""
    properties = {
        "schema": {"type": "integer", "const": CURRENT_SCHEMA},
        "name": {"type": "string"},
        "description": {"type": "string"},
    }
    for section in SECTIONS:
        controls = registry.section_controls(section)
        properties[section] = {
            "type": "object",
            "properties": {c.name: _value_schema(c) for c in controls},
            "additionalProperties": True,
        }
    return {
        "$schema": _SCHEMA_URL,
        "title": "Dissolve FX recipe",
        "description": "Versioned, scriptable look and shape recipe for the Dissolve FX Blender add-on.",
        "type": "object",
        "properties": properties,
        "additionalProperties": True,
    }


def schema_text():
    return json.dumps(json_schema(), indent=2) + "\n"


# ------------------------------------------------------------------ CLI
def _cmd_check(args):
    failed = False
    report = []
    for path in args.files:
        warnings = []
        entry = {"path": path, "ok": True, "errors": [], "warnings": warnings}
        try:
            data = read_recipe_file(path, strict=not args.lenient, warnings=warnings)
            entry["recipe"] = data
        except RecipeError as exc:
            entry["ok"] = False
            entry["errors"] = [list(item) for item in exc.errors]
            failed = True
        report.append(entry)
        if not args.as_json:
            if entry["ok"]:
                print(f"OK   {path}")
            else:
                print(f"FAIL {path}")
                for err_path, message in exc_message_pairs(entry["errors"]):
                    print(f"     {err_path}: {message}" if err_path else f"     {message}")
            for warning in warnings:
                print(f"     warning: {warning}")
    if args.as_json:
        print(json.dumps(report, indent=2))
    return 1 if failed else 0


def exc_message_pairs(errors):
    return [(path, message) for path, message in errors]


def _cmd_format(args):
    failed = False
    for path in args.files:
        try:
            data = read_recipe_file(path, strict=True)
            write_recipe_file(data, path)
        except RecipeError as exc:
            failed = True
            print(f"FAIL {path}")
            for err_path, message in exc.errors:
                print(f"     {err_path}: {message}" if err_path else f"     {message}")
        else:
            print(f"FORMATTED {path}")
    return 1 if failed else 0


def _cmd_migrate(args):
    failed = False
    for path in args.files:
        try:
            data = read_recipe_file(path, strict=True)
        except RecipeError as exc:
            failed = True
            print(f"FAIL {path}", file=sys.stderr)
            for err_path, message in exc.errors:
                print(f"     {err_path}: {message}" if err_path else f"     {message}",
                      file=sys.stderr)
        else:
            print(dumps_canonical(data), end="")
    return 1 if failed else 0


def _cmd_schema(_args):
    print(schema_text(), end="")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m dissolve_fx.recipe",
        description="Validate, format and migrate Dissolve FX recipe files (no Blender needed).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="validate recipe files")
    p_check.add_argument("files", nargs="+")
    p_check.add_argument("--lenient", action="store_true",
                         help="fall back to defaults instead of failing")
    p_check.add_argument("--json", dest="as_json", action="store_true",
                         help="print a JSON report")
    p_check.set_defaults(func=_cmd_check)

    p_format = sub.add_parser("format", help="rewrite recipe files in canonical form")
    p_format.add_argument("files", nargs="+")
    p_format.set_defaults(func=_cmd_format)

    p_migrate = sub.add_parser("migrate", help="print the migrated canonical recipe")
    p_migrate.add_argument("files", nargs="+")
    p_migrate.set_defaults(func=_cmd_migrate)

    p_schema = sub.add_parser("schema", help="print the generated JSON Schema")
    p_schema.set_defaults(func=_cmd_schema)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
