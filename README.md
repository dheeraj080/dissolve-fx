# Dissolve FX for Blender

Turn any mesh model into a poster-style **pixel-sort / point-cloud dissolve**: vertical streaks
that are warm at the base and indigo at the crown, a rising cloud of dusty dots, sparks, a soft
floor glow and a light studio background — all rendered with Geometry Nodes and non-destructive
materials. Particles stay as lightweight instances, so even very large streak and dust counts
remain practical to render.

| | |
|---|---|
| **Version** | 4.3.0 |
| **Blender** | 4.2 or newer (tested on 4.2.0 LTS and 5.3; CI also covers 4.5) |
| **Type** | Blender Extension (add-on) |
| **License** | GPL-3.0-or-later |
| **Install file** | `dist/dissolve_fx-4.3.0.zip` |

![Dissolve FX preview](preview.png)

*`preview.png`: the add-on’s output on a procedural temple model (pixel-sort streaks, crown dust, floor glow and poster camera).*

> The effect was designed against a reference poster kept locally in `internal/` for inspiration.
> Those third-party reference images are not redistributed in this repository.

---

## 1. Install

1. Open Blender → **Edit → Preferences → Add-ons**.
2. Click the **⌄** menu (top-right of the Add-ons list) → **Install from Disk…**
3. Select `dist/dissolve_fx-4.3.0.zip`.
4. Make sure **Dissolve FX** is enabled (tick the checkbox). You can also install it from the
   command line:

   ```bash
   blender --command extension install-file -r user_default -e dist/dissolve_fx-4.3.0.zip
   ```

5. In the 3D Viewport press **N** and open the **Dissolve FX** tab in the sidebar.

> Building from source: run `python build.py` in the project root to regenerate
> `dist/dissolve_fx-4.3.0.zip`, then validate it with
> `blender --command extension validate dist/dissolve_fx-4.3.0.zip`.

---

## 2. Quick start

1. Select a mesh object (or several meshes, or a parent that has mesh children).
2. In the sidebar → **Dissolve FX**, choose a colour preset and click
   **Create Effect from Selection**.
3. Set the viewport to **Rendered** shading (Z → Rendered).
4. Use **Camera** and **Render Setup** for a 1200×1600 poster frame, then render.

The original model is **not destroyed**. It is kept in the automatically created
`DFX Source …` collection, hidden, and restored untouched by **Remove Effect**.

---

## 3. What you get — and how to edit it

Every effect is made of ordinary, user-editable Blender data. Nothing is baked and nothing is
hidden behind a black box.

### 3.1 Shape & Dissolve controls

These are real **Geometry Nodes modifier inputs** (on the `Dissolve FX` modifier of the effect
object). You can edit them in the add-on panel *or* directly in the Modifier tab, and you can
**keyframe** them (hover a slider, press **I**, or right-click → *Insert Keyframe*).

| Control | Range | What it does |
|---|---|---|
| **Effect Amount** | 0–1 | 0 = solid model only, 1 = full effect. Keyframe it to reveal the dissolve. |
| **Erode Model Top** | 0–1 | Dissolves the solid model from the top down. 0 = intact. |
| **Random Seed** | 0–1000 | Changes scatter positions, streak lengths and dust placement. |
| **Streak Count** | 0–300 000 | Number of vertical streaks scattered over the model surface. |
| **Streak Width** | 0–10 | Thickness of each streak. |
| **Column Spacing** | 0–5 | Grid size that snaps streaks into aligned “pixel columns”. |
| **Length Up** | 0–3 | Longest upward streak as a fraction of model height (the crown). |
| **Length Down** | 0–3 | Longest downward streak as a fraction of model height. |
| **Up / Down Split** | 0–1 | Height within **each source object** above which dust and upward streaks appear (the rest gets sparks and downward streaks). |
| **Dust Count** | 0–500 000 | Number of point-cloud dots lifted above the model. |
| **Dust Size** | 0–10 | Radius of the dust dots. |
| **Dust Height** | 0–5 | How high the dust cloud rises (fraction of model height). |
| **Spark Count** | 0–100 000 | Small bright warm dots on the lower part of the model. |
| **Viewport Density** | 0–1 | Fraction of streaks, dust and sparks kept in the viewport for a responsive scene. **Renders always use the full counts.** |

**Keyframing made easy:** *Keyframe Reveal (0 to 1) at Scene Range* inserts two keys on
**Effect Amount** — 0 at the scene start frame and 1 at the scene end frame. Press play or render
the animation to see the effect assemble itself. Combine it with **Erode Model Top** (keyframe
0 → 1) for a full dissolve-away.

### 3.2 Dust & Sparks

Grouped in their own sub-panel: **Dust Count**, **Dust Size**, **Dust Height**, **Spark Count**.
Dust is scattered over the upper part of the model and sparks over the lower part, so each count
is the number of points actually placed (not a count spread over the whole model and mostly
discarded). The upper/lower split is evaluated **per source object**: every selected mesh uses its
own height, so small or low objects still get dust on their top and sparks on their bottom instead
of being classified by the combined bounding box. Very flat or thin objects (where object thickness
is tiny compared with its largest dimension) can fall entirely below their split and receive sparks
and downward streaks only. The camera, glow plane, colour ramps,
dust rise and **Erode Model Top** still use the combined bounds. Use **Refresh Bounds & Camera**
after moving or scaling a source so its split follows the new size. Streaks, dust and sparks are
kept as **Geometry Nodes instances** of a tiny box or icosphere; the effect’s material reads their
per-instance flags in the shader instead of realizing every particle into mesh geometry, which
keeps render memory low.

### 3.3 Colours & Look

All look values live in regular shader node trees (`DFX <effect> - Model`, `… - Streaks`,
`… - Glow`) and are exposed in the panel:

- **Streak Opacity**, **Brightness**, **Bottom Mist Height**, **Floor Glow** sliders.
- **Dust**, **Glow** and **Background** colour pickers.
- **Streak Colours** and **Model Colours** colour ramps (click a stop to recolour, or add/remove
  stops). Streak colours are mapped from 0 = base of the model to 1 = above the model / dust.

Advanced users can open the Shader Editor on any of the generated materials and edit the node
trees directly — the panel reads the same sockets, so changes show up in both places.

**Original materials are kept.** The solid model does not replace the materials of your source
objects: every source object's faces keep that object's own material(s), and the effect object's
material slots expose those same materials so you can keep editing them in the Shader Editor.
Only sources that have no material at all use the generated model material (the **Model Colours**
ramp; **Brightness** and **Bottom Mist Height** also apply to the streaks). Streaks, dust, sparks
and the floor glow are added as extra generated materials on top, and **Erode Model Top** removes
faces without changing the material of the remaining faces. If you add or remove a material on a
source later, click **Refresh Bounds & Camera** (or call `api.refresh_bounds(fx)`) so the effect
switches between the original material and the generated fallback.

> **How the look stays in sync:** the model and streak materials share one *Brightness* and one
> *Bottom Mist Height*. The streak material’s copies are driven from the model material by
> Blender drivers, so you only ever edit a single slider and both update together.

### 3.4 Presets

- **Built-in looks:** `Blue / Orange` (reference), `Cyber Night`, `Emerald / Gold`, `Monochrome`.
- **Apply Preset** applies the selected look (colours, shading, background, glow) to the active
  effect without touching your shape settings or the source objects' own materials.
- **Save current look:** click **+** next to the preset dropdown, name it, and it is stored as a
  JSON file and selected for you.
- **Delete** a user preset with the **−** button (built-ins cannot be deleted).
- **Presets Folder** opens the folder. Presets are plain JSON recipe files (`schema: 1`) — copy
  them to share, edit the colour stops by hand, or keep them in version control. Legacy flat
  preset files (the 4.2 format without `schema`) are migrated automatically when loaded. Invalid
  values fall back to safe defaults in user presets; project recipe files applied through the
  Recipe buttons or Python API are validated strictly (see §5).

Presets are stored in Blender’s user configuration folder under `dissolve_fx/presets`. Built-in
presets ship as the same recipe format in `dissolve_fx/presets/*.json` — copy one as a starting
template for your own recipe.

### 3.5 Recipe files

Next to **Apply Preset**, the main panel has a small recipe workflow for project files:

- **Apply Recipe File…** loads a `schema: 1` `.json` recipe and applies its `shape` and `look`
  sections to the active effect. The file is remembered as the effect’s recipe source.
- **Export Recipe…** writes the active effect’s current shape and look as a canonical recipe
  (default `//recipes/<effect-name>.json`, i.e. inside the saved `.blend`’s folder). The recipe
  is validated before writing and saved atomically.
- **Reload Recipe** (shown when a recipe source is set) re-reads that file from disk and applies
  it again — handy after `git pull` or editing the JSON by hand.

See §5 for the format, CLI and Python API.

### 3.6 Camera, Render Setup & Output

- **Camera** creates (or updates) a 3/4 portrait camera at 1200×1600. The framing automatically
  accounts for **Length Up** and **Dust Height**, so the crown and cloud stay in frame.
- **Render Setup** switches to EEVEE, 1200×1600, 96 render samples, 96 transparent bounces,
  opaque film and the **Standard** view transform (so the flat poster colours are not washed out),
  and refreshes the camera.
- **Viewport Density** keeps interactive editing fast while the final render uses the full counts.
- **Show Original** unhides the source model in the viewport for live editing (it stays hidden in
  renders). Edits to the source mesh update the effect immediately because Geometry Nodes reads
  it live. Click **Hide Original** when you are done.
- **Refresh Bounds & Camera** re-measures the source objects after you reshape, move or scale
  them and rebuilds the generated node group and materials **in place**, updating the grids,
  gradients, glow plane and poster camera. Shape controls, keyframes and the painted look
  (colours, sliders, background) are kept. Use it whenever the overall size or position of the
  model changed and the glow plane or camera framing should follow. Custom shader-node edits
  made by hand in the generated materials are reset to the generated tree.

### 3.7 Multiple effects

You can create several effects in one scene. Every effect gets its own uniquely named node group,
materials, glow plane, source collection, camera and **background world**; deleting one never
touches another. A scene can only show one background at a time: **Apply Preset**, **Camera**,
**Render Setup**, or **Show This Effect’s Background** in the Colours & Look panel makes the active
effect’s world current. Removing an effect falls back to another remaining effect’s world.

Create additional effects with **New Effect from Selection**. Copying the generated effect object
by hand is not a supported way to make a second effect; duplicate effect objects are discarded
automatically so two objects can never share and corrupt the same generated data.

### 3.8 Robustness

Generated datablocks remember which effect they belong to through internal tags, not names. You
can rename the effect object, materials, node group or collection (or move them between
collections) and the panel keeps working. Adding other Geometry Nodes modifiers to the effect
object does not redirect the panel or keyframes. If you delete a material or the modifier by hand,
the panel degrades gracefully instead of breaking.

**Remove Effect** deletes the effect object, node group, materials, glow plane, world and source
collection, and restores each source object’s previous visibility and state. If the effect object
is deleted manually, the add-on detects it, restores the hidden originals and removes the orphaned
generated data automatically.

---

## 4. Typical workflows

**Poster still**

1. Create effect from your model → **Apply Preset** → tune Shape and Look.
2. **Render Setup** → F12. Output is 1200×1600 PNG by default.

**Reveal animation**

1. Set the scene frame range.
2. Click **Keyframe Reveal (0 to 1) at Scene Range**.
3. Optionally reduce **Streak Count** / **Dust Count** if the animation needs to render faster.

**Full dissolve-away**

1. **Effect Amount** stays at 1; keyframe **Erode Model Top** from 0 to 1 across your frame range.
2. Optionally keyframe **Bottom Mist Height** or world colours for an extra fade.

**Custom look shared with a team**

1. Tune colours and look sliders until happy → **+** (save preset) → name it.
2. Copy the JSON file from the presets folder to teammates (or into your studio pipeline).
3. They select the preset and press **Apply Preset**.

**Editing your own model while the effect is live**

1. Click **Show Original**.
2. Edit/sculpt/apply modifiers to the original mesh.
3. Click **Hide Original**; the effect already reflects your changes.
4. If you moved or resized the model, click **Refresh Bounds & Camera** so the glow plane and
   camera framing follow the new outline.

---

## 5. Recipes, scripting & version control

A **recipe** is a plain JSON file describing an effect’s `shape` controls and `look` (colours and
shading). Recipes can be committed next to your `.blend` files, edited in any editor, validated
without Blender and re-applied on load or from a script.

### 5.1 Format

```json
{
  "schema": 1,
  "name": "Hero",
  "description": "Ochre base into a midnight crown",
  "shape": {
    "streak_count": 18000,
    "streak_length_up": 0.32
  },
  "look": {
    "streak_ramp": [
      [0.0, "#ffd2c4"],
      [0.3, "#ff6a2a"],
      [1.0, "#24358f"]
    ],
    "brightness": 1.1,
    "dust_color": "#1d2f8f"
  }
}
```

- `schema` is an integer; the current version is `1`. A file written by a newer schema fails with
  a clear error (`FutureSchemaError`) unless `allow_future=True` is passed to `recipe.validate_recipe`.
- `name` and `description` are optional metadata and travel with the effect’s embedded snapshot.
- **Partial recipes are patches:** `apply_recipe` only changes the sections and keys present in the
  recipe; `capture_recipe` always writes complete `shape` and `look` sections.
- **Unknown keys are preserved** (top level and inside sections) and re-emitted after known keys,
  so a recipe from a newer add-on survives an older round trip. Unknown values never affect the
  effect. `camera`, `render` and `layers` are reserved for later releases; in 4.3.0 they are kept
  as unknown keys and not applied.
- **Canonical output** makes diffs meaningful: fixed key/section order, floats rounded to 6
  decimals, colours lowercase, ramp stops sorted by position, LF line endings, 2-space indent and
  one trailing newline. Writes are atomic (temp file in the target folder → `fsync` → replace).
- **Strict vs lenient:** recipe files and API calls validate strictly and report every problem with
  its key path (e.g. `look.brightness: expected a number`). User presets validate leniently: bad
  values fall back to reference defaults / are clamped.
- **Legacy presets:** flat 4.2 look presets (no `schema`) are migrated automatically on load:
  `streak` → `look.streak_ramp`, `model` → `look.model_ramp`, `opacity` → `look.streak_opacity`,
  `bright` → `look.brightness`, `fade` → `look.mist_height`, `glow_strength` → `look.floor_glow`,
  `dust` → `look.dust_color`, `glow` → `look.glow_color`, `background` → `look.background_color`.

### 5.2 Schema reference

Metadata keys: `schema` (integer, `1`), `name` (string), `description` (string).

**`shape` section** — Geometry Nodes modifier inputs (live, keyframeable):

| Key | Default | Range | What it does |
|---|---|---|---|
| `shape.effect_amount` | `1.0` | 0–1 | 0 = model only, 1 = full effect. Keyframe 0 → 1 to reveal the dissolve. |
| `shape.erode_top` | `0.0` | 0–1 | Dissolves the solid model from the top down. 0 = intact model. |
| `shape.seed` | `1` | 0–1000 (int) | Changes scatter positions, streak lengths and dust placement. |
| `shape.streak_count` | `14000` | 0–300000 (int) | Number of vertical streaks scattered over the model surface. |
| `shape.streak_width` | `1.0` | 0–10 | Thickness of each streak. |
| `shape.column_spacing` | `1.0` | 0–5 | Grid cell size that snaps streaks into aligned columns. |
| `shape.streak_length_up` | `0.28` | 0–3 | Longest upward streak as a fraction of model height. |
| `shape.streak_length_down` | `0.7` | 0–3 | Longest downward streak as a fraction of model height. |
| `shape.up_down_split` | `0.45` | 0–1 | Height (0–1) within each source object above which dust and upward streaks appear. |
| `shape.dust_count` | `36000` | 0–500000 (int) | Number of point-cloud dots lifted above the model. |
| `shape.dust_size` | `1.25` | 0–10 | Radius of the dust dots. |
| `shape.dust_height` | `0.45` | 0–5 | How high the dust cloud rises (fraction of model height). |
| `shape.spark_count` | `500` | 0–100000 (int) | Small bright warm dots scattered over the lower part of the model. |
| `shape.viewport_density` | `0.3` | 0–1 | Fraction of streaks, dust and sparks kept in the viewport; renders always use full counts. |

**`look` section** — shader values (live):

| Key | Default | Range / values | What it does |
|---|---|---|---|
| `look.streak_ramp` | 7 reference stops | list of `[position 0–1, "#rrggbb"]`, at least 2 | Colour ramp mapped from 0 = base of the model to 1 = above the model / dust. |
| `look.model_ramp` | 5 reference stops | list of `[position 0–1, "#rrggbb"]`, at least 2 | Colour ramp mapped from 0 = base of the solid model to 1 = top; used for sources that have no material of their own. |
| `look.streak_opacity` | `0.75` | 0–1 | Opacity at the base of each streak; the tip always fades out. |
| `look.brightness` | `1.0` | 0–10 | Brightness of the streaks and of sources without their own material. |
| `look.mist_height` | `0.42` | 0.005–1 | Height below which the base fades into the floor glow (streaks and sources without their own material). |
| `look.floor_glow` | `1.0` | 0–10 | Strength of the soft glow around the base of the model. |
| `look.dust_color` | `"#1d2f8f"` | `#rrggbb` | Colour of the point-cloud dust dots. |
| `look.glow_color` | `"#ff7a50"` | `#rrggbb` | Colour of the floor glow plane. |
| `look.background_color` | `"#e4e4ec"` | `#rrggbb` | World background colour for this effect. |

The reference ramps are listed in `dissolve_fx/registry.py` and in
`dissolve_fx/presets/REFERENCE.json`. Solid faces whose source objects have their own materials
keep them; the generated Model material (including `model_ramp`) is used for sources without any
material.

### 5.3 Python API (`dissolve_fx.api`)

```python
import bpy
from dissolve_fx import api

model = bpy.context.active_object
fx = api.create_effect(sources=[model], recipe="//recipes/hero.json", name="Hero")
api.set_control(fx, "shape.streak_count", 50000)           # live modifier input
api.keyframe_control(fx, "shape.effect_amount", 1, 0.0)    # keyframes via 4.x/5.x safe helper
api.keyframe_control(fx, "shape.effect_amount", 24, 1.0)
api.apply_recipe(fx, {"look": {"brightness": 0.9}})        # partial look patch
api.write_recipe(fx, "//recipes/hero.json")                # capture + canonical atomic write
```

| Function | Behaviour |
|---|---|
| `create_effect(sources=None, recipe=None, name=None, apply_scene=False, make_active=True)` | Build an effect from mesh sources (default: selected meshes and their mesh children). `recipe` may be `None` (reference look), a preset id, a `.json` path (`//` relative to the saved `.blend`) or a recipe dict. Invalid recipes raise `RecipeError` before anything is created. |
| `apply_recipe(effect, recipe, sections=None, strict=True, rebuild=True)` | Apply a recipe/ref to an existing effect. `sections=None` applies the effect sections present (`shape`, `look`); pass a name/sequence or `"all"` to choose explicitly. Unavailable sections raise `RecipeError`. Returns `"live"` or `"noop"`. Invalid recipes are rejected as a whole. |
| `capture_recipe(effect, sections=None)` | Return the live state as a complete canonical recipe dict. |
| `write_recipe(target, path, sections=None, full=True)` | Write an effect (captured) or recipe dict to `path` canonically and atomically; returns the absolute path. |
| `read_recipe(path, strict=True)` | Read, migrate and validate a recipe file. |
| `resolve_recipe(ref, strict=True)` | Resolve a recipe dict, preset id or file path to a normalized recipe dict. |
| `list_presets()` | Return `[{id, name, description, builtin}, ...]` for built-in and user presets. |
| `controls(effect)` / `get_control(effect, key)` / `set_control(effect, key, value)` | Registry-addressed live access, e.g. `set_control(fx, "look.brightness", 1.2)`. `set_control` validates against the registry and raises `RecipeError` for invalid keys/values. |
| `keyframe_control(effect, key, frame, value=None)` | Insert a keyframe on a live Geometry Nodes input (`shape.*`); optional `value`, otherwise the current value. Other bindings raise `RecipeError`. |
| `reload_recipe(effect, sections=None)` | Re-read `dfx_recipe_source` and apply it again (default: the recorded `dfx_recipe_scope`). |
| `refresh_bounds(effect)` / `remove_effect(effect)` | Re-measure sources and rebuild in place / delete an effect and restore its originals. |

Errors are `api.RecipeError` (the same class as `recipe.RecipeError`, with `.errors =
[(key_path, message), ...]`).

Each effect stores its complete current recipe as canonical JSON in `effect["dfx_recipe"]`, the
last applied file in `effect["dfx_recipe_source"]` and the applied sections in
`effect["dfx_recipe_scope"]`. The snapshot survives `refresh_bounds`, parameter edits, preset
applies and `.blend` save/reload, so saved files remain self-describing even if the source recipe
file is later moved. Applying a dict or preset directly clears the file source.

### 5.4 CLI and JSON Schema (no Blender required)

The registry and recipe modules are pure Python and can be imported without Blender:

```bash
python -m dissolve_fx.recipe check recipes/hero.json            # exit 1 on any error
python -m dissolve_fx.recipe check recipes/*.json --lenient --json
python -m dissolve_fx.recipe format recipes/hero.json           # rewrite canonically in place
python -m dissolve_fx.recipe migrate legacy_preset.json         # print migrated canonical JSON
python -m dissolve_fx.recipe schema                             # print the JSON Schema
```

Run from the repository root (or with the repository on `PYTHONPATH`). `check` reports every
problem with its key path. `dissolve_fx/recipe.schema.json` is generated from the control registry
by `python build.py`, committed, and checked for drift by the tests. For editor completion add to
`.vscode/settings.json`:

```json
{
  "json.schemas": [
    { "fileMatch": ["recipes/**/*.json"], "url": "./dissolve_fx/recipe.schema.json" }
  ]
}
```

### 5.5 Version-control workflow

1. Save the `.blend`, create an effect and tune it.
2. Click **Export Recipe…** (default `//recipes/<effect>.json`) or call `api.write_recipe(fx, path)`.
3. Commit the recipe file next to the `.blend` and review changes as a readable diff.
4. A teammate pulls the repo, opens the `.blend`, selects the effect and clicks **Reload Recipe**
   (or **Apply Recipe File…** to a newly created effect, or calls `api.reload_recipe(fx)`).
5. Edit the recipe in an editor (with schema validation) and reload — no need to rebuild the effect
   by hand. Validate all recipes in CI with `python -m dissolve_fx.recipe check recipes/*.json`.

Creating an effect from a recipe path records it as the source (`api.create_effect(sources, recipe=
"//recipes/hero.json")`), so **Reload Recipe** / `api.reload_recipe(fx)` work immediately. Headless
examples are in `examples/apply_recipe.py` (create/apply a recipe) and `examples/batch_render.py`
(render every effect in a `.blend`).

---

## 6. Project layout

```
dissolve_fx/                  ← the extension package (this is what gets zipped)
  blender_manifest.toml       ← Blender extension manifest (id, version, license, minimum version)
  __init__.py                 ← lazy registration, Scene.dfx_preset property
  registry.py                 ← pure-Python control registry (single source of truth for knobs)
  recipe.py                   ← pure-Python recipe validation, migration, canonical JSON, CLI, schema
  recipe.schema.json          ← generated JSON Schema for recipe editors/CI (committed)
  api.py                      ← scripting API: create/capture/apply recipes, controls, keyframes
  presets/                    ← built-in look recipes: REFERENCE, CYBER, EMERALD, MONO (.json)
  core.py                     ← tagging, part lookup, modifier-input compatibility, measure, cleanup
  materials.py                ← model / streak+dust / glow shader trees, colour helpers, drivers
  geometry.py                 ← Geometry Nodes tree built from registry control metadata
  presets.py                  ← preset compat layer, user JSON presets (schema-1 recipes), look helpers
  operators.py                ← create, presets, recipe file ops, camera, refresh bounds, keyframes, remove
  ui.py                       ← sidebar panels (draw functions separated for testability)
examples/                     ← headless recipes/rendering examples
  apply_recipe.py             ← create or patch an effect from a recipe file
  batch_render.py             ← render every effect in the open .blend to PNG stills
.github/workflows/tests.yml   ← CI: pure tests, build, validate and Blender tests on 4.2, 4.5 and 5.3
build.py                      ← validates presets, regenerates the JSON Schema, builds dist/dissolve_fx-4.3.0.zip
tests/test_addon.py           ← headless Blender test-suite (39 tests)
tests/test_recipe.py          ← pure-Python recipe/registry/CLI test-suite (12 tests, no Blender)
dist/                         ← built, validated install archive
legacy/blender_v3.py          ← previous single-file add-on (3.1), kept for reference
preview.png                   ← example render of the add-on
LICENSE.txt / CHANGELOG.md    ← license and release notes
internal/                     ← local reference images (git-ignored, not distributed)
```

### Developer workflow

```bash
# 1. Pure-Python suite: recipe format, registry and CLI (no Blender needed)
python tests/test_recipe.py

# 2. Run the Blender test-suite in an isolated user folder so real presets are untouched
#    PowerShell:
$env:BLENDER_USER_RESOURCES="$env:TEMP\dfx_tests"
blender --background --factory-startup --python tests/test_addon.py

# 3. Build the extension (regenerates recipe.schema.json and strict-validates every preset)
python build.py
blender --command extension validate dist\dissolve_fx-4.3.0.zip

# 4. End-to-end install test (optional, isolated user folder)
blender --command extension install-file -r user_default -e dist\dissolve_fx-4.3.0.zip
```

The Blender test-suite covers registration (including restricted startup data), creation, modifier
inputs and modifier ordering, driver sync,
geometry controls (Effect Amount, Viewport Density, Erosion), real dust/spark point counts,
per-object Up / Down split (including different object heights and Refresh Bounds after moving a
source), instanced particles (instance counts, per-instance shader flags, no polygon growth), full-range
model colour mapping, built-in and user presets (including malformed files, atomic writes and
delete-path safety), per-effect worlds and the background button, camera framing at extreme
lengths, Refresh Bounds (including preserved controls, keyframes and look), render setup,
keyframe animation, Show Original, rename/missing-part robustness, panel draw functions, multiple
effects, manual-delete orphan cleanup, duplicate protection, invalid input and a `.blend`
save/reload round trip. The recipe tests cover API creation from dicts/presets/files, control
round-trips for every registry entry, keyframing, canonical read/write with `//` resolution,
section-scoped patches, reload, the file operators, snapshot persistence and recipe-shaped user
presets.

### Compatibility notes

- Modifier inputs are accessed through helper functions in `core.py` that support both the
  Blender 4.x modifier ID-property layout (`modifier["Socket_x"]`) and the Blender 5.3
  `modifier.properties.inputs.Socket_x.value` layout. On 4.x a programmatic input write also tags
  the object so evaluated Geometry Nodes update immediately and refresh bounds correctly.
- The EEVEE engine identifier is detected at runtime by trying the assignment
  (`BLENDER_EEVEE_NEXT` on 4.2–4.5, `BLENDER_EEVEE` on 5.x), rather than trusting a static enum.
- Extension registration tolerates Blender’s restricted startup data context: orphan cleanup runs
  after file load instead of during registration, so enabling the add-on on startup cannot fail.
- The Up / Down split is stored as `dfx_obj_zmin` / `dfx_obj_inv_height` attributes written on
  each `Object Info` source branch, so every source object keeps its own height after Join
  Geometry and Realize Instances; `Object Info` outputs are looked up by name because their socket
  order differs between Blender versions.
- Geometry Nodes sockets keep their 4.2.0 names and order; `core.ensure_interface` only appends
  missing inputs, so existing modifier values and keyframes stay attached.
- **Original materials are preserved:** every source object's material assignments survive
  `Object Info` / `Realize Instances` on the solid model, and the effect mesh exposes the source
  materials in its material slots. Only sources without any material receive the generated Model
  Colours material, so existing material-less models keep the 4.2.0 look. Refresh Bounds re-syncs
  the material slots and fallback branches after you add/remove a source material.
- `schema: 1` recipes are supported across the 4.x line: new keys are optional with defaults, and
  pre-recipe flat presets keep loading through the v0 → v1 migration.
- Verified with the 39-test headless Blender suite and the 12-test pure-Python recipe suite on
  **Blender 5.3.0** (Windows); `.github/workflows/tests.yml` runs the recipe suite, build,
  extension validation and Blender suite on Blender 4.2.0, 4.5.0 and 5.3.0 on Linux for every
  push and pull request.

---

## 7. License

GPL-3.0-or-later. See `LICENSE.txt`.
