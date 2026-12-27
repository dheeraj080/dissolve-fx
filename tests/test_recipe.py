"""Pure-Python tests for the recipe format, control registry and CLI.

No Blender / bpy needed:
    python tests/test_recipe.py
"""

import json
import os
import subprocess
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dissolve_fx import recipe, registry  # noqa: E402

RESULTS = []
PRESETS_DIR = os.path.join(ROOT, "dissolve_fx", "presets")
SCHEMA_FILE = os.path.join(ROOT, "dissolve_fx", "recipe.schema.json")


def test(name):
    def decorator(fn):
        RESULTS.append((name, fn))
        return fn
    return decorator


def _errors_raise(raw, **kwargs):
    try:
        recipe.validate_recipe(raw, **kwargs)
    except recipe.RecipeError as exc:
        return exc
    raise AssertionError("expected RecipeError")


def _temp_file(text, name="recipe.json", encoding="utf-8"):
    folder = tempfile.mkdtemp(prefix="dfx_recipe_test_")
    path = os.path.join(folder, name)
    with open(path, "w", encoding=encoding, newline="") as handle:
        handle.write(text)
    return path


# ------------------------------------------------------------------ tests
@test("canonical dump: fixed order, rounded floats, sorted ramps, LF and trailing newline")
def test_canonical_dump():
    raw = {
        "unknown_top": {"b": 1, "a": 2},
        "look": {
            "zzz_unknown": True,
            "dust_color": "#AABBCC",
            "brightness": 1.234567891,
            "streak_ramp": [[0.75, "#FF0000"], [0.1, "#00FF00"], [0.25, "#0000FF"]],
            "model_ramp": [[1, "#111111"], [0, "#222222"]],
        },
        "name": "Order Test",
        "shape": {"dust_count": 10, "effect_amount": 0.1 + 0.2},
        "schema": 1,
        "description": "Café look",
    }
    text = recipe.dump_recipe(raw)
    assert "\r" not in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "Café" in text  # ensure_ascii=False
    assert '"brightness": 1.234568' in text
    order = [text.index(f'"{key}"') for key in
             ("schema", "name", "description", "shape", "look", "unknown_top")]
    assert order == sorted(order), order
    # registry order inside shape and look, unknown keys last
    assert text.index('"effect_amount"') < text.index('"dust_count"')
    present = {"streak_ramp", "model_ramp", "dust_color", "brightness", "zzz_unknown"}
    known = [text.index(f'"{c.name}"') for c in registry.section_controls("look")
             if c.name in present and c.name != "zzz_unknown"]
    assert known == sorted(known)
    assert text.index('"dust_color"') < text.index('"zzz_unknown"') < text.index('"unknown_top"')
    # ramp stops sorted by position, colours lowercased
    assert text.index('"#00ff00"') < text.index('"#0000ff"') < text.index('"#ff0000"')
    assert '"#aabbcc"' in text
    # deterministic
    assert recipe.dump_recipe(raw) == text
    # ints stay ints, zero normalised, rounded float in shape
    parsed = json.loads(text)
    assert parsed["shape"]["dust_count"] == 10 and isinstance(parsed["shape"]["dust_count"], int)
    assert parsed["shape"]["effect_amount"] == 0.3
    assert parsed["look"]["model_ramp"] == [[0.0, "#222222"], [1.0, "#111111"]]
    assert parsed["look"]["zzz_unknown"] is True
    assert parsed["unknown_top"] == {"b": 1, "a": 2}


@test("round-trip: parse(dump(x)) == normalize(x) and repeated dumps are identical")
def test_roundtrip():
    raw = {"schema": 1, "name": "Roundtrip", "look": {"floor_glow": 2.5,
                                                      "glow_color": "#ABCDEF"},
           "shape": {"seed": 7, "streak_count": 1234}}
    once = recipe.dump_recipe(raw)
    norm = recipe.validate_recipe(raw)
    assert recipe.parse_recipe_text(once) == norm
    assert recipe.dump_recipe(recipe.parse_recipe_text(once)) == once
    assert recipe.parse_recipe_text(once + "\n\n") == norm


@test("v0 flat look presets migrate to schema-1 look recipes and migration is idempotent")
def test_v0_migration():
    raw = {"name": "Legacy", "description": "old file", "version": 1,
           "streak": [[0.8, "#AABBCC"], [0.1, "#001122"]],
           "model": [[0.0, "#000000"], [1.0, "#FFFFFF"]],
           "background": "#EEEEEE", "glow": "#FF7A50", "dust": "#1D2F8F",
           "opacity": 0.5, "bright": 1.2, "fade": 0.3, "glow_strength": 0.9}
    norm = recipe.validate_recipe(raw)
    assert norm["schema"] == 1 and "version" not in norm
    look = norm["look"]
    assert look["streak_ramp"] == [[0.1, "#001122"], [0.8, "#aabbcc"]]
    assert look["model_ramp"] == [[0.0, "#000000"], [1.0, "#ffffff"]]
    assert look["background_color"] == "#eeeeee"
    assert look["glow_color"] == "#ff7a50"
    assert look["dust_color"] == "#1d2f8f"
    assert look["streak_opacity"] == 0.5
    assert look["brightness"] == 1.2
    assert look["mist_height"] == 0.3
    assert look["floor_glow"] == 0.9
    for old in ("streak", "model", "background", "glow", "dust", "opacity", "bright",
                "fade", "glow_strength", "version"):
        assert old not in norm
    # idempotent
    again = recipe.validate_recipe(recipe.migrate(raw))
    assert again == norm
    assert recipe.dump_recipe(again) == recipe.dump_recipe(raw)


@test("future schema raises unless allow_future and unknown keys survive the round trip")
def test_future_schema():
    raw = {"schema": 99, "name": "From The Future",
           "future_section": {"warp": 3}, "look": {"brightness": 2}}
    exc = _errors_raise(raw)
    assert isinstance(exc, recipe.FutureSchemaError)
    assert exc.errors[0][0] == "schema" and "99" in exc.errors[0][1]
    assert isinstance(_errors_raise({"schema": 2}), recipe.FutureSchemaError)
    with_warn = []
    norm = recipe.validate_recipe(raw, allow_future=True, warnings=with_warn)
    assert norm["schema"] == 99 and norm["future_section"] == {"warp": 3}
    text = recipe.dump_recipe(raw, allow_future=True)
    parsed = recipe.parse_recipe_text(text, allow_future=True)
    assert parsed == recipe.validate_recipe(raw, allow_future=True)
    assert recipe.dump_recipe(parsed, allow_future=True) == text
    assert '"future_section"' in text
    assert any("future_section" in item for item in with_warn)


@test("strict validation collects all problems with key paths")
def test_strict_errors():
    raw = {
        "schema": 1,
        "name": 123,
        "shape": {"seed": 3.5, "streak_count": -4, "effect_amount": "half"},
        "look": {
            "brightness": "bright",
            "dust_color": "red",
            "floor_glow": 99,
            "streak_ramp": [[0.5, "#ff0000"]],
            "model_ramp": [[1.5, "#nope"], ["x", "#ffffff"], [0.2, "#00ff00"], [0.3, "#0000ff"]],
            "mist_height": None,
        },
        "extra": 1,
    }
    exc = _errors_raise(raw)
    paths = {path for path, _msg in exc.errors}
    for expected in ("name", "shape.seed", "shape.streak_count", "shape.effect_amount",
                     "look.brightness", "look.dust_color", "look.floor_glow",
                     "look.streak_ramp", "look.model_ramp[0]", "look.model_ramp[1]",
                     "look.mist_height"):
        assert expected in paths, (expected, sorted(paths))
    assert "look.brightness" in str(exc)
    assert all(msg for _path, msg in exc.errors)
    # non-dict shape / schema type problems are reported too
    exc2 = _errors_raise({"schema": 1, "shape": [1, 2], "look": [], "name": 5})
    paths2 = {path for path, _ in exc2.errors}
    assert {"shape", "look", "name"} <= paths2
    for bad_schema in ("1", True, 1.5, -1, 0):
        _errors_raise({"schema": bad_schema})
    _errors_raise([1, 2, 3])
    _errors_raise({"schema": 1, "look": {"streak_opacity": True}})


@test("lenient mode clamps, falls back to defaults and reports warnings")
def test_lenient():
    raw = {"schema": 1, "name": "Lenient",
           "shape": {"seed": 3.5, "streak_count": -4, "effect_amount": "half", "extra": 1, "junk": 2},
           "look": {"brightness": "bright", "dust_color": "red", "floor_glow": 99,
                    "mist_height": 0.0,
                    "streak_ramp": [[2.0, "#AABBCC"], [0.5, 123], ["x", "#000000"], [0.1, "#001122"]],
                    "model_ramp": [[0.5, "#ff0000"], "broken"]},
           "mystery": {"keep": True}}
    warnings = []
    norm = recipe.validate_recipe(raw, strict=False, warnings=warnings)
    assert norm["shape"]["seed"] == 1              # non-integer -> default
    assert norm["shape"]["streak_count"] == 0      # clamped up to minimum
    assert norm["shape"]["effect_amount"] == 1.0   # wrong type -> default
    assert norm["shape"]["extra"] == 1 and norm["shape"]["junk"] == 2
    look = norm["look"]
    assert look["brightness"] == 1.0
    assert look["dust_color"] == "#1d2f8f"
    assert look["floor_glow"] == 10.0
    assert look["mist_height"] == 0.005
    # positions clamped to 0..1, bad stops dropped, valid stops kept sorted
    assert look["streak_ramp"] == [[0.1, "#001122"], [1.0, "#aabbcc"]]
    # fewer than two valid stops -> default ramp
    ref_model = registry.default_section("look")["model_ramp"]
    assert isinstance(ref_model, list) and isinstance(ref_model[0], list)
    assert look["model_ramp"] == ref_model
    assert norm["mystery"] == {"keep": True}
    joined = "\n".join(warnings)
    for needle in ("shape.seed", "shape.streak_count", "shape.effect_amount", "shape.extra",
                   "look.brightness", "look.dust_color", "look.floor_glow",
                   "look.streak_ramp", "look.model_ramp", "mystery"):
        assert needle in joined, (needle, warnings)
    # non-dict input and malformed section are rejected even leniently
    _errors_raise("junk", strict=False)
    loose = []
    norm2 = recipe.validate_recipe({"schema": 1, "look": "oops"}, strict=False, warnings=loose)
    assert "look" not in norm2 and any("look" in w for w in loose)


@test("patch semantics: partial recipes keep only present keys; merge_recipes merges sections")
def test_patch_and_merge():
    patch = recipe.validate_recipe({"look": {"brightness": 2}})
    assert list(patch) == ["schema", "look"] and list(patch["look"]) == ["brightness"]
    base = recipe.validate_recipe({
        "schema": 1, "name": "Base", "description": "base desc",
        "shape": {"seed": 9},
        "look": {"brightness": 1.0, "glow_color": "#112233",
                 "streak_ramp": [[0.0, "#000000"], [1.0, "#ffffff"]],
                 "future": {"x": 1}},
        "custom": [1, 2],
    })
    merged = recipe.merge_recipes(base, {"look": {"brightness": 2.5, "new_key": "kept"},
                                         "shape": {"dust_count": 12}})
    assert merged["look"]["brightness"] == 2.5
    assert merged["look"]["glow_color"] == "#112233"
    assert merged["look"]["future"] == {"x": 1}
    assert merged["look"]["new_key"] == "kept"
    assert merged["shape"]["seed"] == 9 and merged["shape"]["dust_count"] == 12
    assert merged["custom"] == [1, 2] and merged["name"] == "Base"
    # ramps are replaced as a whole, not merged element-wise
    replaced = recipe.merge_recipes(base, {"look": {"streak_ramp": [[0.0, "#111111"], [1.0, "#222222"]]}})
    assert replaced["look"]["streak_ramp"] == [[0.0, "#111111"], [1.0, "#222222"]]
    # canonical output places new unknown keys after known keys
    text = recipe.dump_recipe(merged)
    assert text.index('"brightness"') < text.index('"new_key"') < text.index('"custom"')
    # merging never mutates the inputs
    assert base["look"]["brightness"] == 1.0 and "new_key" not in base["look"]


@test("registry sanity: keys, defaults, ranges, bindings and GN round-trips")
def test_registry_sanity():
    keys = [c.key for c in registry.CONTROLS]
    assert len(keys) == len(set(keys)) == 23
    assert registry.SECTIONS == ("shape", "look")
    assert len(registry.section_controls("shape")) == 14
    assert len(registry.section_controls("look")) == 9
    for control in registry.CONTROLS:
        assert control.key == f"{control.section}.{control.name}"
        assert control.kind in registry.KINDS
        assert control.binding in registry.BINDINGS
        assert control.label and control.description, control.key
        assert registry.by_key(control.key) is control
        assert registry.control(control.section, control.name) is control
        if control.kind in ("float", "int"):
            assert isinstance(control.default, (int, float)) and not isinstance(control.default, bool)
            assert control.minimum <= control.default <= control.maximum, control.key
            if control.kind == "int":
                assert isinstance(control.default, int)
        if control.binding == "gn_input":
            assert control.gn_key and control.gn_label and control.subtype in ("NONE", "FACTOR")
        elif control.binding == "shader_value":
            assert control.node and ":" in control.node
        else:
            raise AssertionError(f"unexpected phase-1 binding {control.binding} on {control.key}")
        if control.kind == "ramp":
            assert isinstance(control.default, tuple) and len(control.default) >= 2
        # every default round-trips strictly through normalization unchanged
        norm = recipe.validate_recipe({control.section: {control.name: control.default}})
        value = norm[control.section][control.name]
        if control.kind == "ramp":
            assert value == [list(stop) for stop in control.default], control.key
        else:
            assert value == control.default, (control.key, value, control.default)
    assert len(registry.gn_controls()) == 14
    legacy = registry.legacy_geo_controls()
    assert len(legacy) == 14
    assert legacy[0][:2] == ("amount", "Effect Amount")
    assert legacy[3][:2] == ("streaks", "Streak Count")
    assert legacy[-1][:2] == ("viewport", "Viewport Density")
    # complete default recipe validates strictly and is canonical-stable
    defaults = registry.default_recipe()
    assert recipe.parse_recipe_text(recipe.dump_recipe(defaults)) == defaults
    # every control accepts an alternate value within its range / format
    for control in registry.CONTROLS:
        alt = _alternate_value(control)
        if alt is None:
            continue
        norm = recipe.validate_recipe({control.section: {control.name: alt}})
        assert norm[control.section][control.name] == alt, (control.key, alt)


def _alternate_value(control):
    if control.kind == "float":
        alt = control.maximum if abs(control.default - control.minimum) < 1e-9 else control.minimum
        return round(float(alt), 6)
    if control.kind == "int":
        return int(control.maximum) if control.default != int(control.maximum) else int(control.minimum)
    if control.kind == "color":
        return "#123abc"
    if control.kind == "ramp":
        return [[0.0, "#010203"], [0.4, "#a0b0c0"], [1.0, "#fefefe"]]
    return None


@test("packaged presets: all validate strictly, match expected ids and names and are complete")
def test_packaged_presets():
    expected = {
        "REFERENCE": "Blue / Orange",
        "CYBER": "Cyber Night",
        "EMERALD": "Emerald / Gold",
        "MONO": "Monochrome",
    }
    files = sorted(name for name in os.listdir(PRESETS_DIR) if name.endswith(".json"))
    assert files == sorted(stem + ".json" for stem in expected), files
    look_names = {c.name for c in registry.section_controls("look")}
    for stem, title in expected.items():
        path = os.path.join(PRESETS_DIR, stem + ".json")
        data = recipe.read_recipe_file(path, strict=True)
        assert data["schema"] == 1
        assert data["name"] == title
        assert data["description"]
        assert set(data) == {"schema", "name", "description", "look"}
        assert set(data["look"]) == look_names, (stem, set(data["look"]) ^ look_names)
        # checked-in presets are already in canonical form
        with open(path, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
        assert text == recipe.dumps_canonical(data), stem
        assert "\r" not in text
    ref = recipe.read_recipe_file(os.path.join(PRESETS_DIR, "REFERENCE.json"), strict=True)["look"]
    for control in registry.section_controls("look"):
        value = ref[control.name]
        if control.kind == "ramp":
            assert value == [list(stop) for stop in control.default], control.name
        else:
            assert value == control.default, control.name


@test("json schema: committed recipe.schema.json equals the generated schema")
def test_json_schema():
    generated = recipe.schema_text()
    assert os.path.isfile(SCHEMA_FILE), "run python build.py to generate recipe.schema.json"
    with open(SCHEMA_FILE, "r", encoding="utf-8", newline="") as handle:
        committed = handle.read()
    assert "\r" not in committed
    assert committed == generated, "dissolve_fx/recipe.schema.json is stale; run python build.py"
    schema = json.loads(committed)
    assert schema == recipe.json_schema()
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["schema"]["const"] == recipe.CURRENT_SCHEMA
    for section in registry.SECTIONS:
        props = schema["properties"][section]["properties"]
        assert set(props) == {c.name for c in registry.section_controls(section)}
    for prop in ("schema", "name", "description", "shape", "look"):
        assert prop in schema["properties"]


@test("atomic recipe files: canonical write, BOM read, no temp leftovers, clear errors")
def test_files():
    folder = tempfile.mkdtemp(prefix="dfx_recipe_files_")
    target = os.path.join(folder, "nested", "hero.json")
    data = {"name": "Hero", "look": {"dust_color": "#AABBCC", "streak_ramp": [[1.0, "#FFFFFF"], [0.0, "#000000"]]},
            "shape": {"seed": 5}}
    written = recipe.write_recipe_file(data, target)
    assert written == os.path.abspath(target)
    with open(target, "r", encoding="utf-8", newline="") as handle:
        text = handle.read()
    assert text == recipe.dump_recipe(data)
    assert sorted(os.listdir(os.path.dirname(target))) == ["hero.json"]
    # overwrite in place is atomic and leaves no temp files
    recipe.write_recipe_file({"schema": 1, "look": {"brightness": 2}}, target)
    assert sorted(os.listdir(os.path.dirname(target))) == ["hero.json"]
    assert recipe.read_recipe_file(target)["look"] == {"brightness": 2.0}
    # BOM tolerated
    bom = os.path.join(folder, "bom.json")
    with open(bom, "w", encoding="utf-8-sig", newline="") as handle:
        handle.write('{"schema": 1, "look": {"brightness": 1.5}}')
    assert recipe.read_recipe_file(bom)["look"]["brightness"] == 1.5
    # invalid JSON and missing files raise RecipeError with useful text
    bad = _temp_file("{not json", "bad.json")
    try:
        recipe.read_recipe_file(bad)
    except recipe.RecipeError as exc:
        assert "invalid JSON" in str(exc) and "bad.json" in str(exc)
    else:
        raise AssertionError("expected RecipeError for malformed JSON")
    try:
        recipe.read_recipe_file(os.path.join(folder, "missing.json"))
    except recipe.RecipeError as exc:
        assert "could not read" in str(exc)
    else:
        raise AssertionError("expected RecipeError for missing file")
    # write_recipe_file validates before touching disk
    fresh = os.path.join(folder, "never.json")
    try:
        recipe.write_recipe_file({"schema": 1, "look": {"brightness": "x"}}, fresh)
    except recipe.RecipeError:
        pass
    else:
        raise AssertionError("expected RecipeError for invalid recipe")
    assert not os.path.exists(fresh)


@test("CLI: check, format, migrate and schema")
def test_cli():
    def run(*args):
        proc = subprocess.run([sys.executable, "-m", "dissolve_fx.recipe", *args],
                              cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace")
        return proc.returncode, proc.stdout

    good = _temp_file(json.dumps({"name": "Good", "look": {"brightness": 1.5,
                                                           "dust_color": "#ABCDEF"}}))
    bad = _temp_file(json.dumps({"schema": 1, "look": {"brightness": "nope"}}))
    lenient = _temp_file(json.dumps({"schema": 1, "look": {"brightness": "nope"}}),
                         "lenient.json")
    code, out = run("check", good)
    assert code == 0 and "OK" in out, (code, out)
    code, out = run("check", good, "--lenient")
    assert code == 0, (code, out)
    code, out = run("check", bad)
    assert code == 1 and "FAIL" in out and "look.brightness" in out, (code, out)
    code, out = run("check", lenient, "--lenient")
    assert code == 0 and "warning" in out, (code, out)
    code, out = run("check", bad, "--json")
    assert code == 1
    report = json.loads(out)
    assert report[0]["ok"] is False and report[0]["errors"][0][0] == "look.brightness"
    code, out = run("schema")
    assert code == 0 and recipe.schema_text() == out
    legacy = _temp_file(json.dumps({"name": "Old", "version": 1, "bright": 1.4,
                                    "streak": [[0.5, "#AABBCC"], [0.1, "#001122"]]}), "old.json")
    code, out = run("migrate", legacy)
    assert code == 0
    migrated = json.loads(out)
    assert migrated["schema"] == 1 and migrated["look"]["brightness"] == 1.4
    assert migrated["look"]["streak_ramp"] == [[0.1, "#001122"], [0.5, "#aabbcc"]]
    # format rewrites non-canonical file in place and is idempotent
    code, out = run("format", legacy)
    assert code == 0
    with open(legacy, "r", encoding="utf-8", newline="") as handle:
        once = handle.read()
    assert code == 0 and once == recipe.dumps_canonical(migrated), (out, once)
    code, _ = run("format", legacy)
    with open(legacy, "r", encoding="utf-8", newline="") as handle:
        twice = handle.read()
    assert code == 0 and twice == once
    # strict validators reject a future schema in the CLI
    future = _temp_file(json.dumps({"schema": 7, "look": {"brightness": 1}}), "future.json")
    code, out = run("check", future)
    assert code == 1 and "schema" in out, (code, out)


# ------------------------------------------------------------------ runner
def main():
    print("=" * 70)
    print("Dissolve FX pure-Python recipe tests")
    print("=" * 70)
    passed = failed = 0
    for name, fn in RESULTS:
        try:
            fn()
        except Exception:
            failed += 1
            print(f"[FAIL] {name}")
            traceback.print_exc()
        else:
            passed += 1
            print(f"[PASS] {name}")
    print("-" * 70)
    print(f"{passed} passed, {failed} failed")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
