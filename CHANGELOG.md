# Changelog

## 4.0.0 — Product release (extension package)

- Repackaged as a Blender 4.2+ extension (`dissolve_fx/` + `blender_manifest.toml`, built to `dist/dissolve_fx-4.0.0.zip`).
- Geometry controls are now real Geometry Nodes modifier inputs: visible and keyframeable in the Modifier tab as well as the sidebar.
- New controls: **Effect Amount** (reveal 0→1), **Viewport Density** (fast viewport, full-quality renders).
- **Keyframe Reveal** operator animates Effect Amount across the scene range.
- **User presets:** save the current look as named JSON presets, overwrite, delete, open the presets folder; built-in presets remain.
- Presets now include shading values (streak opacity, brightness, bottom mist height, floor glow strength) as well as colours.
- New **Render Setup** operator (EEVEE, 1200×1600, high transparency quality, Standard view transform, poster camera).
- Camera is reused/updated instead of duplicated, and now frames the streak crown and dust cloud dynamically.
- **Show Original** toggle for live editing of the source mesh while keeping it hidden from renders.
- Unique names and role/UID tags per effect: multiple effects coexist, datablocks can be renamed or moved, missing parts are handled gracefully.
- One shared set of Brightness / Bottom Mist Height controls (streak material follows the model material through drivers).
- **Reset Shape Controls** operator.
- Cleanup now restores original source visibility states, removes the source collection from the scene, and removes every generated datablock.
- Modular source code (`core`, `materials`, `geometry`, `presets`, `operators`, `ui`) plus a 16-test headless suite.

## 3.1.0

- Tuned the reference look for the included image: deep blue dust colour per preset, earlier blue in the streak ramp, shorter crown, lower dust cloud, more dust, larger floor glow, tighter camera framing.
- Single-file legacy script kept at `legacy/blender_v3.py`.

## 3.0.0

- Vertical pixel-sort streaks, rising dust and glow, four colour presets, poster camera.
