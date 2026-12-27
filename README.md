# Dissolve FX for Blender

Turn any mesh model into a poster-style **pixel-sort / point-cloud dissolve**: vertical streaks
that are warm at the base and indigo at the crown, a rising cloud of dusty dots, sparks, a soft
floor glow and a light studio background — all rendered with Geometry Nodes and non-destructive
materials. Particles stay as lightweight instances, so even very large streak and dust counts
remain practical to render.

| | |
|---|---|
| **Version** | 4.2.0 |
| **Blender** | 4.2 or newer (tested on 4.2.0 LTS and 5.3; CI also covers 4.5) |
| **Type** | Blender Extension (add-on) |
| **License** | GPL-3.0-or-later |
| **Install file** | `dist/dissolve_fx-4.2.0.zip` |

![Dissolve FX preview](preview.png)

*`preview.png`: the add-on’s output on a procedural temple model (pixel-sort streaks, crown dust, floor glow and poster camera).*

> The effect was designed against a reference poster kept locally in `internal/` for inspiration.
> Those third-party reference images are not redistributed in this repository.

---

## 1. Install

1. Open Blender → **Edit → Preferences → Add-ons**.
2. Click the **⌄** menu (top-right of the Add-ons list) → **Install from Disk…**
3. Select `dist/dissolve_fx-4.2.0.zip`.
4. Make sure **Dissolve FX** is enabled (tick the checkbox). You can also install it from the
   command line:

   ```bash
   blender --command extension install-file -r user_default -e dist/dissolve_fx-4.2.0.zip
   ```

5. In the 3D Viewport press **N** and open the **Dissolve FX** tab in the sidebar.

> Building from source: run `python build.py` in the project root to regenerate
> `dist/dissolve_fx-4.2.0.zip`, then validate it with
> `blender --command extension validate dist/dissolve_fx-4.2.0.zip`.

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

> **How the look stays in sync:** the model and streak materials share one *Brightness* and one
> *Bottom Mist Height*. The streak material’s copies are driven from the model material by
> Blender drivers, so you only ever edit a single slider and both update together.

### 3.4 Presets

- **Built-in looks:** `Blue / Orange` (reference), `Cyber Night`, `Emerald / Gold`, `Monochrome`.
- **Apply Preset** applies the selected look (colours, shading, background, glow) to the active
  effect without touching your shape settings.
- **Save current look:** click **+** next to the preset dropdown, name it, and it is stored as a
  JSON file and selected for you.
- **Delete** a user preset with the **−** button (built-ins cannot be deleted).
- **Presets Folder** opens the folder. Presets are plain JSON — copy them to share, edit the
  colour stops by hand, or keep them in version control. Invalid files are ignored and invalid
  values fall back to safe defaults.

Presets are stored in Blender’s user configuration folder under `dissolve_fx/presets`.

### 3.5 Camera, Render Setup & Output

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

### 3.6 Multiple effects

You can create several effects in one scene. Every effect gets its own uniquely named node group,
materials, glow plane, source collection, camera and **background world**; deleting one never
touches another. A scene can only show one background at a time: **Apply Preset**, **Camera**,
**Render Setup**, or **Show This Effect’s Background** in the Colours & Look panel makes the active
effect’s world current. Removing an effect falls back to another remaining effect’s world.

Create additional effects with **New Effect from Selection**. Copying the generated effect object
by hand is not a supported way to make a second effect; duplicate effect objects are discarded
automatically so two objects can never share and corrupt the same generated data.

### 3.7 Robustness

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

## 5. Project layout

```
dissolve_fx/                  ← the extension package (this is what gets zipped)
  blender_manifest.toml       ← Blender extension manifest (id, version, license, minimum version)
  __init__.py                 ← registration, Scene.dfx_preset property
  core.py                     ← tagging, part lookup, modifier-input compatibility, measure, cleanup
  materials.py                ← model / streak+dust / glow shader trees, colour helpers, drivers
  geometry.py                 ← Geometry Nodes tree + control definitions
  presets.py                  ← built-in presets, user JSON presets, apply/capture look, world/view
  operators.py                ← create, presets, camera, refresh bounds, keyframes, toggle, remove
  ui.py                       ← sidebar panels (draw functions separated for testability)
.github/workflows/tests.yml   ← CI: builds, validates and tests on Blender 4.2, 4.5 and 5.3
build.py                      ← builds dist/dissolve_fx-4.2.0.zip
tests/test_addon.py           ← headless test-suite (27 tests)
dist/                         ← built, validated install archive
legacy/blender_v3.py          ← previous single-file add-on (3.1), kept for reference
preview.png                   ← example render of the add-on
LICENSE.txt / CHANGELOG.md    ← license and release notes
internal/                     ← local reference images (git-ignored, not distributed)
```

### Developer workflow

```bash
# 1. Run the test-suite in an isolated user folder so real presets are untouched
#    PowerShell:
$env:BLENDER_USER_RESOURCES="$env:TEMP\dfx_tests"
blender --background --factory-startup --python tests/test_addon.py

# 2. Build and validate the extension
python build.py
blender --command extension validate dist\dissolve_fx-4.2.0.zip

# 3. End-to-end install test (optional, isolated user folder)
blender --command extension install-file -r user_default -e dist\dissolve_fx-4.2.0.zip
```

The test-suite covers registration (including restricted startup data), creation, modifier inputs
and modifier ordering, driver sync,
geometry controls (Effect Amount, Viewport Density, Erosion), real dust/spark point counts,
per-object Up / Down split (including different object heights and Refresh Bounds after moving a
source), instanced particles (instance counts, per-instance shader flags, no polygon growth), full-range
model colour mapping, built-in and user presets (including malformed files, atomic writes and
delete-path safety), per-effect worlds and the background button, camera framing at extreme
lengths, Refresh Bounds (including preserved controls, keyframes and look), render setup,
keyframe animation, Show Original, rename/missing-part robustness, panel draw functions, multiple
effects, manual-delete orphan cleanup, duplicate protection, invalid input and a `.blend`
save/reload round trip.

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
- Verified with the full 27-test headless suite on **Blender 4.2.0 LTS** and **Blender 5.3.0**
  (Windows). `.github/workflows/tests.yml` runs the same build, extension validation and suite on
  Blender 4.2.0, 4.5.0 and 5.3.0 on Linux for every push and pull request.

---

## 6. License

GPL-3.0-or-later. See `LICENSE.txt`.
