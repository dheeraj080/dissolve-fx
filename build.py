"""Build the installable Blender extension archive.

Usage:  python build.py
Output: dist/dissolve_fx-<version>.zip  (install via Add-ons > Install from Disk)

Before zipping it regenerates ``dissolve_fx/recipe.schema.json`` from the control
registry and strictly validates every packaged preset recipe, so a broken recipe
or stale schema fails the build.
"""

import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(ROOT, "dissolve_fx")
PRESETS_DIR = os.path.join(PACKAGE_DIR, "presets")
SCHEMA_PATH = os.path.join(PACKAGE_DIR, "recipe.schema.json")
DIST_DIR = os.path.join(ROOT, "dist")
SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode"}
SKIP_SUFFIXES = (".pyc", ".pyo", ".pyd")

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def read_version():
    manifest = os.path.join(PACKAGE_DIR, "blender_manifest.toml")
    with open(manifest, "r", encoding="utf-8") as handle:
        text = handle.read()
    try:
        import tomllib
        return tomllib.loads(text)["version"]
    except Exception:
        match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
        if not match:
            raise RuntimeError("Could not read version from blender_manifest.toml")
        return match.group(1)


def write_schema():
    """Regenerate dissolve_fx/recipe.schema.json from the control registry."""
    from dissolve_fx import recipe
    text = recipe.schema_text()
    current = None
    if os.path.isfile(SCHEMA_PATH):
        with open(SCHEMA_PATH, "r", encoding="utf-8", newline="") as handle:
            current = handle.read()
    if current != text:
        with open(SCHEMA_PATH, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        print(f"Updated {os.path.relpath(SCHEMA_PATH, ROOT)}")
    return SCHEMA_PATH


def validate_presets():
    """Strictly validate every packaged preset recipe (fails on any error)."""
    from dissolve_fx import recipe
    if not os.path.isdir(PRESETS_DIR):
        raise RuntimeError(f"Presets folder is missing: {PRESETS_DIR}")
    count = 0
    for filename in sorted(os.listdir(PRESETS_DIR)):
        if not filename.lower().endswith(".json"):
            continue
        path = os.path.join(PRESETS_DIR, filename)
        try:
            recipe.read_recipe_file(path, strict=True)
        except recipe.RecipeError as exc:
            raise RuntimeError(f"Invalid preset {filename}: {exc}") from None
        count += 1
    if not count:
        raise RuntimeError("No preset recipes found")
    print(f"Validated {count} preset recipes")
    return count


def build():
    version = read_version()
    write_schema()
    validate_presets()
    # Import after the schema/validation step so the archive includes the regenerated files.
    os.makedirs(DIST_DIR, exist_ok=True)
    target = os.path.join(DIST_DIR, f"dissolve_fx-{version}.zip")
    count = 0
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for folder, dirs, files in os.walk(PACKAGE_DIR):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for filename in sorted(files):
                if filename.endswith(SKIP_SUFFIXES):
                    continue
                full_path = os.path.join(folder, filename)
                arcname = os.path.relpath(full_path, PACKAGE_DIR).replace(os.sep, "/")
                archive.write(full_path, arcname)
                count += 1
    size_kb = os.path.getsize(target) / 1024.0
    print(f"Built {target}  ({count} files, {size_kb:.1f} KB)")
    return target


if __name__ == "__main__":
    try:
        build()
    except Exception as exc:  # pragma: no cover
        print(f"Build failed: {exc}", file=sys.stderr)
        sys.exit(1)
