"""Build the installable Blender extension archive.

Usage:  python build.py
Output: dist/dissolve_fx-<version>.zip  (install via Add-ons > Install from Disk)
"""

import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(ROOT, "dissolve_fx")
DIST_DIR = os.path.join(ROOT, "dist")
SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode"}
SKIP_SUFFIXES = (".pyc", ".pyo", ".pyd")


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


def build():
    version = read_version()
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
