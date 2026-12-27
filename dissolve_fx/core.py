"""Shared helpers: identity, part lookup, measurement and cleanup."""

import math
import uuid

import bmesh
import bpy
from mathutils import Vector

# Roles stored on generated datablocks so parts can be found again even if the
# user renames them in the Outliner.
ROLE_EFFECT = "effect"
ROLE_GLOW = "glow"
ROLE_SOURCE = "source"
ROLE_CAMERA = "camera"
ROLE_MAT_MODEL = "mat_model"
ROLE_MAT_STREAK = "mat_streak"
ROLE_MAT_GLOW = "mat_glow"
ROLE_NODES = "node_group"
ROLE_COLLECTION = "collection"
ROLE_WORLD = "world"
ROLE_MESH_EFFECT = "mesh_effect"
ROLE_MESH_GLOW = "mesh_glow"


def new_uid():
    return uuid.uuid4().hex[:12]


def tag(idblock, uid, role):
    idblock["dfx_uid"] = uid
    idblock["dfx_role"] = role
    return idblock


def untag(idblock, *keys):
    for key in keys:
        try:
            del idblock[key]
        except (KeyError, TypeError):
            pass


def find_part(collection, uid, role):
    if not uid:
        return None
    for item in collection:
        if item.get("dfx_uid") == uid and item.get("dfx_role") == role:
            return item
    return None


def find_effect(uid):
    return find_part(bpy.data.objects, uid, ROLE_EFFECT)


def parts(effect):
    """Look up every datablock that belongs to an effect."""
    uid = effect.get("dfx_uid") if effect else None
    return {
        "model": find_part(bpy.data.materials, uid, ROLE_MAT_MODEL),
        "streak": find_part(bpy.data.materials, uid, ROLE_MAT_STREAK),
        "glow_mat": find_part(bpy.data.materials, uid, ROLE_MAT_GLOW),
        "glow": find_part(bpy.data.objects, uid, ROLE_GLOW),
        "nodes": find_part(bpy.data.node_groups, uid, ROLE_NODES),
        "collection": find_part(bpy.data.collections, uid, ROLE_COLLECTION),
        "camera": find_part(bpy.data.objects, uid, ROLE_CAMERA),
        "world": find_part(bpy.data.worlds, uid, ROLE_WORLD),
    }


def sources(effect):
    uid = effect.get("dfx_uid") if effect else None
    if not uid:
        return []
    return [o for o in bpy.data.objects
            if o.get("dfx_uid") == uid and o.get("dfx_role") == ROLE_SOURCE]


def get_modifier(effect):
    """The Geometry Nodes modifier that drives the effect (rename tolerant)."""
    if not effect:
        return None
    uid = effect.get("dfx_uid")
    fallback = None
    for mod in effect.modifiers:
        if mod.type != 'NODES' or mod.node_group is None:
            continue
        group = mod.node_group
        if (uid and group.get("dfx_uid") == uid
                and group.get("dfx_role") == ROLE_NODES):
            return mod
        if fallback is None:
            fallback = mod
    return fallback


def effects_in_scene(scene):
    return [o for o in scene.objects if o.get("dfx_role") == ROLE_EFFECT]


def active_effect(context):
    obj = context.active_object
    if obj is not None:
        role = obj.get("dfx_role")
        if role == ROLE_EFFECT:
            return obj
        if role in (ROLE_GLOW, ROLE_SOURCE, ROLE_CAMERA):
            effect = find_effect(obj.get("dfx_uid"))
            if effect:
                return effect
    for sel in context.selected_objects:
        if sel.get("dfx_role") == ROLE_EFFECT:
            return sel
    effect = find_effect(context.scene.get("dfx_active"))
    if effect:
        return effect
    scene_effects = effects_in_scene(context.scene)
    return scene_effects[0] if scene_effects else None


def set_active(scene, effect):
    if effect:
        scene["dfx_active"] = effect.get("dfx_uid", "")
    elif "dfx_active" in scene:
        del scene["dfx_active"]


# ------------------------------------------------------------------ modifier inputs
# Blender 4.x stores Geometry Nodes modifier values as ID properties on the
# modifier (modifier["Socket_2"]). Blender 5.3 moved them to
# modifier.properties.inputs.Socket_2.value. These helpers hide the difference.

def input_ref(mod, item):
    """Return (owner, property_name) for layout.prop / keyframe_insert."""
    ident = item.identifier
    props = getattr(mod, "properties", None)
    if props is not None:
        inputs = getattr(props, "inputs", None)
        if inputs is not None:
            sock = getattr(inputs, ident, None)
            if sock is not None and hasattr(sock, "value"):
                return sock, "value"
    return mod, f'["{ident}"]'


def get_input(mod, item):
    if mod is None:
        return item.default_value
    owner, prop = input_ref(mod, item)
    if owner is mod:
        try:
            return mod[item.identifier]
        except Exception:
            return item.default_value
    return getattr(owner, prop)


def _tag_modifier_owner(mod):
    # Writing to the modifier's ID property (the Blender 4.x input layout) does
    # not by itself flag the object's geometry as changed, so evaluated geometry
    # would keep stale input values until some unrelated update. Tag it explicitly.
    owner = getattr(mod, "id_data", None)
    if owner is not None and hasattr(owner, "update_tag"):
        owner.update_tag()


def set_input(mod, item, value):
    owner, prop = input_ref(mod, item)
    if owner is mod:
        mod[item.identifier] = value
        _tag_modifier_owner(mod)
    else:
        setattr(owner, prop, value)


def keyframe_input(mod, item, frame, value):
    owner, prop = input_ref(mod, item)
    if owner is mod:
        mod[item.identifier] = value
        _tag_modifier_owner(mod)
        return mod.keyframe_insert(f'["{item.identifier}"]', frame=frame)
    setattr(owner, prop, value)
    return owner.keyframe_insert(prop, frame=frame)


def find_socket(node_group, name):
    if node_group is None:
        return None
    for item in node_group.interface.items_tree:
        if (getattr(item, "item_type", None) == 'SOCKET'
                and getattr(item, "in_out", None) == 'INPUT' and item.name == name):
            return item
    return None


def ensure_interface(node_group, specs):
    """Append any missing Geometry Nodes input sockets to an existing node group.

    ``specs`` rows are ``(name, default, min, max, subtype, description)``.
    Existing interface items are never modified or reordered, so socket
    identifiers and the modifier values / keyframes attached to them stay valid.
    Returns the names of the sockets that were added.
    """
    if node_group is None:
        return []
    existing = set()
    for item in node_group.interface.items_tree:
        if (getattr(item, "item_type", None) == 'SOCKET'
                and getattr(item, "in_out", None) == 'INPUT'):
            existing.add(item.name)
    added = []
    for name, default, low, high, subtype, description in specs:
        if name in existing:
            continue
        sock = node_group.interface.new_socket(name=name, in_out='INPUT',
                                               socket_type='NodeSocketFloat',
                                               description=description)
        sock.default_value = float(default)
        sock.min_value = float(low)
        sock.max_value = float(high)
        if subtype != 'NONE':
            sock.subtype = subtype
        added.append(name)
    return added


# ---------------------------------------------------------------- geometry helpers
def gather_sources(context):
    """Selected mesh objects plus their mesh children, skipping generated parts."""
    found = []

    def add(obj):
        if obj.type != 'MESH' or obj in found:
            return
        if obj.get("dfx_uid"):
            return
        found.append(obj)

    for obj in context.selected_objects:
        add(obj)
        for child in obj.children_recursive:
            add(child)
    return found


def measure(context, objects):
    """Measure the combined bounds and each source object's own bounds.

    The combined values drive the camera, glow, colour ramps, dust rise and
    erosion. Each item in the returned ``objects`` list carries the same
    zmin/height formula applied to a single source object, so the particle split
    can be per object.
    """
    depsgraph = context.evaluated_depsgraph_get()
    low, high, area = Vector((1e18,) * 3), Vector((-1e18,) * 3), 0.0
    objects_info = []
    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        if mesh is None:
            continue
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.transform(evaluated.matrix_world)
        obj_area = sum(face.calc_area() for face in bm.faces)
        if obj_area <= 0.0 or not bm.verts:
            bm.free()
            evaluated.to_mesh_clear()
            continue
        obj_low, obj_high = Vector((1e18,) * 3), Vector((-1e18,) * 3)
        for vert in bm.verts:
            for i in range(3):
                obj_low[i] = min(obj_low[i], vert.co[i])
                obj_high[i] = max(obj_high[i], vert.co[i])
                low[i] = min(low[i], vert.co[i])
                high[i] = max(high[i], vert.co[i])
        obj_size = max(obj_high - obj_low)
        objects_info.append({
            "object": obj,
            "low": obj_low,
            "high": obj_high,
            "zmin": obj_low.z,
            "height": max(obj_high.z - obj_low.z, obj_size * 0.3),
        })
        area += obj_area
        bm.free()
        evaluated.to_mesh_clear()
    if area <= 0.0 or low.x > high.x:
        return None
    size = max(high - low)
    return {"low": low, "high": high, "area": area, "size": size,
            "zmin": low.z, "height": max(high.z - low.z, size * 0.3),
            "objects": objects_info}


# ------------------------------------------------------------------------ cleanup
_TRACKED_UIDS = set()
_PRIMARY_EFFECTS = {}
_CLEANUP_LOCK = False


def track_effect(uid, effect=None):
    """Remember a created effect so a manual delete can trigger cleanup."""
    if uid:
        _TRACKED_UIDS.add(uid)
        if effect is not None:
            _PRIMARY_EFFECTS[uid] = effect.as_pointer()


def _effect_groups():
    groups = {}
    for obj in bpy.data.objects:
        if obj.get("dfx_role") == ROLE_EFFECT and obj.get("dfx_uid"):
            groups.setdefault(obj.get("dfx_uid"), []).append(obj)
    return groups


def _prune_duplicate_effects(groups):
    """Keep one effect object per UID; a copied effect would share every part."""
    kept_alive = set()
    for uid, objects in groups.items():
        primary = _PRIMARY_EFFECTS.get(uid)
        keep = next((obj for obj in objects if obj.as_pointer() == primary), objects[0])
        for obj in objects:
            if obj is not keep:
                try:
                    bpy.data.objects.remove(obj, do_unlink=True)
                except Exception:
                    pass
        _PRIMARY_EFFECTS[uid] = keep.as_pointer()
        kept_alive.add(uid)
    for uid in list(_PRIMARY_EFFECTS):
        if uid not in kept_alive:
            del _PRIMARY_EFFECTS[uid]


def _restore_source(src):
    try:
        src.hide_render = bool(src.get("dfx_prev_hide_render", False))
    except Exception:
        pass
    try:
        src.hide_set(bool(src.get("dfx_prev_hide_viewport", False)))
    except Exception:
        pass
    untag(src, "dfx_uid", "dfx_role", "dfx_prev_hide_render", "dfx_prev_hide_viewport")


def _remove_camera(effect):
    p = parts(effect)
    cam = p["camera"]
    if cam:
        data = cam.data
        bpy.data.objects.remove(cam, do_unlink=True)
        if data and data.users == 0:
            bpy.data.cameras.remove(data)


def purge_uid(uid, keep=()):
    """Remove every datablock tagged with uid, except the given roles."""
    if not uid:
        return
    for obj in list(bpy.data.objects):
        if obj.get("dfx_uid") == uid and obj.get("dfx_role") not in keep:
            bpy.data.objects.remove(obj, do_unlink=True)
    for attr in ("meshes", "node_groups", "materials", "collections", "cameras", "worlds"):
        store = getattr(bpy.data, attr)
        for idblock in list(store):
            if idblock.get("dfx_uid") == uid and idblock.get("dfx_role") not in keep:
                try:
                    store.remove(idblock)
                except Exception:
                    pass


def _restore_scene_world(scene):
    """If the scene lost its effect world, fall back to another effect's world."""
    if scene.world is not None:
        return
    effect = find_effect(scene.get("dfx_active"))
    if effect is None:
        scene_effects = effects_in_scene(scene)
        effect = scene_effects[0] if scene_effects else None
    world = find_part(bpy.data.worlds, effect.get("dfx_uid"), ROLE_WORLD) if effect else None
    if world is not None:
        scene.world = world


def remove_effect(scene, effect, remove_camera=False):
    """Delete an effect and put the original model back the way it was."""
    global _CLEANUP_LOCK
    previous_lock = _CLEANUP_LOCK
    _CLEANUP_LOCK = True
    try:
        uid = effect.get("dfx_uid")
        world = parts(effect)["world"]
        if world is not None and scene.world == world:
            scene.world = None
        if remove_camera:
            _remove_camera(effect)
        for src in sources(effect):
            _restore_source(src)
        keep = () if remove_camera else (ROLE_CAMERA,)
        purge_uid(uid, keep=keep)
        if scene.get("dfx_active") == uid:
            del scene["dfx_active"]
        _restore_scene_world(scene)
        _TRACKED_UIDS.discard(uid)
        _PRIMARY_EFFECTS.pop(uid, None)
    finally:
        _CLEANUP_LOCK = previous_lock


def _all_tagged_uids():
    uids = set()
    for obj in bpy.data.objects:
        uid = obj.get("dfx_uid")
        if uid:
            uids.add(uid)
    for attr in ("meshes", "node_groups", "materials", "collections", "cameras", "worlds"):
        for idblock in getattr(bpy.data, attr):
            uid = idblock.get("dfx_uid")
            if uid:
                uids.add(uid)
    return uids


def cleanup_orphans():
    """Repair effects whose object was deleted by hand.

    Restores orphaned source objects and removes generated datablocks whose
    effect object no longer exists. Returns the cleaned-up effect UIDs.
    """
    global _CLEANUP_LOCK
    if _CLEANUP_LOCK:
        return []
    _CLEANUP_LOCK = True
    try:
        groups = _effect_groups()
        _prune_duplicate_effects(groups)
        all_uids = _all_tagged_uids()
        live = set(_effect_groups())
        orphans = all_uids - live
        if not orphans:
            _TRACKED_UIDS.intersection_update(live)
            return []

        # Detach worlds before removing them so every scene is updated cleanly.
        for scene in bpy.data.scenes:
            world = scene.world
            if world is not None and world.get("dfx_uid") in orphans:
                scene.world = None

        # Restore originals before purging the generated collection.
        for obj in list(bpy.data.objects):
            if obj.get("dfx_role") == ROLE_SOURCE and obj.get("dfx_uid") in orphans:
                _restore_source(obj)

        for uid in orphans:
            purge_uid(uid)
            _TRACKED_UIDS.discard(uid)
        _TRACKED_UIDS.update(live)

        for scene in bpy.data.scenes:
            active_uid = scene.get("dfx_active")
            if active_uid and find_effect(active_uid) is None:
                del scene["dfx_active"]
            _restore_scene_world(scene)
        return sorted(orphans)
    finally:
        _CLEANUP_LOCK = False


@bpy.app.handlers.persistent
def _on_depsgraph_update(scene, depsgraph=None):
    if _CLEANUP_LOCK or not _TRACKED_UIDS:
        return
    for objects in _effect_groups().values():
        if len(objects) > 1:
            cleanup_orphans()
            return
    for uid in tuple(_TRACKED_UIDS):
        if find_effect(uid) is None:
            cleanup_orphans()
            return


@bpy.app.handlers.persistent
def _on_load_post(*args):
    cleanup_orphans()


def _handlers():
    return ((bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update),
            (bpy.app.handlers.load_post, _on_load_post))


def register_handlers():
    # When Blender enables the extension during startup, bpy.data can still be
    # a restricted placeholder; in that case cleanup runs from load_post instead.
    try:
        cleanup_orphans()
    except Exception:
        pass
    for handler_list, handler in _handlers():
        if handler not in handler_list:
            handler_list.append(handler)


def unregister_handlers():
    for handler_list, handler in _handlers():
        try:
            handler_list.remove(handler)
        except ValueError:
            pass
    _TRACKED_UIDS.clear()
    _PRIMARY_EFFECTS.clear()


# ------------------------------------------------------------------- render helper
def eevee_engine():
    """Return the EEVEE engine identifier for this Blender version."""
    # Trying the assignment is the most reliable check: the engine enum can be
    # dynamic, so its static RNA enum items are not guaranteed to list EEVEE.
    scene = getattr(bpy.context, "scene", None)
    if scene is not None and hasattr(scene, "render"):
        previous = scene.render.engine
        for candidate in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
            try:
                scene.render.engine = candidate
            except Exception:
                continue
            if previous != candidate:
                try:
                    scene.render.engine = previous
                except Exception:
                    pass
            return candidate
    try:
        items = {item.identifier for item in
                 bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items}
    except Exception:
        items = set()
    for candidate in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        if candidate in items:
            return candidate
    return 'BLENDER_EEVEE'


def clamp(value, low, high):
    return max(low, min(high, value))
