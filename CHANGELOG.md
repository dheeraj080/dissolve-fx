# Changelog

## 4.3.0 — Recipes, scripting & version control (Phase 1 foundation)

- **Pure-Python control registry** (`dissolve_fx/registry.py`): the 14 shape controls and 9 look
  controls are declared once (key, kind, default, range, label, description, binding and node/socket
  mapping). Validation, JSON Schema, Geometry Nodes interface metadata and look apply/capture are
  driven from it. Existing socket labels, modifier identifiers and the `GEO_CONTROLS` /
  `GEO_BY_KEY` helpers keep working unchanged, so the default look and node tree match 4.2.0.
- **Recipe format (`schema: 1`)** (`dissolve_fx/recipe.py`): validated JSON recipes with `shape`
  and `look` sections, strict validation collecting every error with its key path, lenient mode
  for user presets, partial-recipe patch semantics, unknown-key preservation for forward
  compatibility, automatic v0 flat-preset migration, canonical deterministic serialization
  (fixed key order, floats rounded to 6 decimals, sorted ramp stops, LF endings, trailing newline)
  and atomic writes.
- **CLI without Blender:** `python -m dissolve_fx.recipe check|format|migrate|schema`, plus the
  generated and committed `dissolve_fx/recipe.schema.json` for editors and CI.
- **Python API** (`dissolve_fx.api`): `create_effect`, `apply_recipe`, `capture_recipe`,
  `write_recipe`, `read_recipe`, `resolve_recipe`, `reload_recipe`, `list_presets`, `controls`,
  `get_control`, `set_control`, `keyframe_control`, `refresh_bounds` and `remove_effect`.
- **Self-describing effects:** every effect stores its canonical current recipe in `dfx_recipe`
  plus `dfx_recipe_source` and `dfx_recipe_scope`; the snapshot survives bounds refresh, parameter
  edits, preset applies and `.blend` save/reload.
- **Presets as recipes:** built-in looks ship as `dissolve_fx/presets/{REFERENCE,CYBER,EMERALD,MONO}.json`;
  new user presets are written as schema-1 look recipes; existing flat user preset files load via
  migration. Legacy `presets.*` helpers keep their signatures and behavior.
- **Original materials preserved:** solid faces keep each source object's own material(s) through
  `Object Info` / `Realize Instances` instead of being overwritten by the generated model
  material; the effect object's material slots show the source materials for editing. Only
  material-less sources use the generated Model Colours fallback, so existing material-less models
  keep the 4.2.0 gradient look. Streaks, dust, sparks and glow are added on top, and Refresh Bounds
  re-syncs material slots and fallback branches after source material changes.
- **UI and operators:** **Apply Recipe File…**, **Export Recipe…** and **Reload Recipe** buttons in
  the main panel, backed by `dfx.recipe_apply_file`, `dfx.recipe_export` and `dfx.recipe_reload`.
- **Lazy add-on package:** `registry.py` and `recipe.py` import without Blender.
- **Build and CI:** `build.py` regenerates `recipe.schema.json`, strict-validates every packaged
  preset and builds `dist/dissolve_fx-4.3.0.zip`; CI runs the pure-Python suite before building.
- **Tests and docs:** new pure-Python `tests/test_recipe.py` (12 tests) and 12 new Blender tests
  (39 total); README section “Recipes, scripting & version control” and headless examples in
  `examples/`.

## 4.2.0 — Per-object particle split

- **Up / Down Split is evaluated per source object:** every selected mesh is split at its own
  normalized height instead of the combined bounding box, so small or low objects get dust and
  upward streaks on their top and sparks and downward streaks on their bottom. Very flat or thin
  objects can still fall entirely below their split and get sparks and downward streaks only.
  **Erode Model Top**, camera, glow, colour ramps, dust rise and streak lengths keep using the
  combined bounds.
- **Source geometry:** the effect's node tree now joins one `Object Info` branch per source
  object, tagged with that object's own `zmin` and inverse height (`dfx_obj_zmin`,
  `dfx_obj_inv_height`), so per-object values survive Join Geometry and Realize Instances.
  `Refresh Bounds & Camera` recomputes each object's split constants.
- **Tests:** 27 headless tests; adds a per-object split test with tall, low and high subdivided
  boxes checking dust/spark placement and Refresh Bounds after moving/scaling one source.

## 4.1.0 — Correctness & robustness

- **Dust and spark counts are now real counts:** points are distributed only over the upper/lower mesh region, so requested counts are no longer reduced by the area of the other region.
- **Model colour ramp covers the full model again:** solid-model colours map across the whole 0–1 height instead of stopping at ~0.54 of the ramp.
- **Per-effect background worlds:** presets no longer overwrite another effect's background. The active effect's world is made current by Apply Preset, Camera, Render Setup, or the new **Show This Effect's Background** button; Remove Effect falls back to a remaining effect's world.
- **Safer cleanup:** manually deleting an effect object automatically restores its source objects and removes generated parts; copying the effect object no longer creates two owners sharing the same data.
- **Reliable modifier lookup:** the DFX modifier is found by its UID tags, so adding/reordering other Geometry Nodes modifiers no longer redirects the panel or keyframes.
- **Hardened user presets:** atomic JSON writes, valid-JSON-but-malformed files no longer block saving, and delete paths are validated.
- **Instanced particles:** streaks, dust and sparks are kept as Geometry Nodes instances instead of being realized into mesh geometry. Their materials read the per-instance flags (`fx_dot`, `fx_dust`, `fx_spark`) from the instancer, and the streak fade (`fx_t`) from the instance geometry, so render memory no longer grows with the vertex count of every particle.
- **Refresh Bounds & Camera:** a new operator re-measures the source objects after they are edited, moved or scaled and rebuilds the node group and materials in place, updating grids, gradients, glow plane and camera while keeping controls, keyframes and the painted look.
- **Works on Blender 4.2 LTS:** modifier input changes on the Blender 4.x ID-property layout now tag the object so evaluated Geometry Nodes update immediately; the EEVEE engine identifier is detected by assignment instead of a static enum; and startup registration no longer touches restricted `bpy.data` (orphan cleanup runs from `load_post`).
- **CI matrix:** a GitHub Actions workflow builds, validates and runs the headless suite on Blender 4.2.0, 4.5.0 and 5.3.0.
- **Tests:** 26 headless tests, adding real particle-count checks, ramp-range checks, modifier ordering, per-effect worlds and the background button, preset hardening, orphan cleanup, duplicate protection, extreme camera framing, instanced-particle structure, Refresh Bounds round-trip checks (including Edit Mode and hidden sources) and restricted-startup registration. The suite passes on Blender 4.2.0 LTS and 5.3.0.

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
