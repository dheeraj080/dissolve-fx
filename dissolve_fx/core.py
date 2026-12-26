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
    for mod in effect.modifiers:
        if mod.type == 'NODES' and mod.node_group is not None:
            return mod
    return None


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


def set_input(mod, item, value):
    owner, prop = input_ref(mod, item)
    if owner is mod:
        mod[item.identifier] = value
    else:
        setattr(owner, prop, value)


def keyframe_input(mod, item, frame, value):
    owner, prop = input_ref(mod, item)
    if owner is mod:
        mod[item.identifier] = value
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
    depsgraph = context.evaluated_depsgraph_get()
    low, high, area = Vector((1e18,) * 3), Vector((-1e18,) * 3), 0.0
    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        if mesh is None:
            continue
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.transform(evaluated.matrix_world)
        area += sum(face.calc_area() for face in bm.faces)
        for vert in bm.verts:
            for i in range(3):
                low[i] = min(low[i], vert.co[i])
                high[i] = max(high[i], vert.co[i])
        bm.free()
        evaluated.to_mesh_clear()
    if area <= 0.0 or low.x > high.x:
        return None
    size = max(high - low)
    return {"low": low, "high": high, "area": area, "size": size,
            "zmin": low.z, "height": max(high.z - low.z, size * 0.3)}


# ------------------------------------------------------------------------ cleanup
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
    for attr in ("meshes", "node_groups", "materials", "collections", "cameras"):
        store = getattr(bpy.data, attr)
        for idblock in list(store):
            if idblock.get("dfx_uid") == uid and idblock.get("dfx_role") not in keep:
                try:
                    store.remove(idblock)
                except Exception:
                    pass


def remove_effect(scene, effect, remove_camera=False):
    """Delete an effect and put the original model back the way it was."""
    uid = effect.get("dfx_uid")
    if remove_camera:
        _remove_camera(effect)
    for src in sources(effect):
        try:
            src.hide_render = bool(src.get("dfx_prev_hide_render", False))
            src.hide_set(bool(src.get("dfx_prev_hide_viewport", False)))
        except Exception:
            pass
        untag(src, "dfx_uid", "dfx_role", "dfx_prev_hide_render", "dfx_prev_hide_viewport")
    keep = () if remove_camera else (ROLE_CAMERA,)
    purge_uid(uid, keep=keep)
    if scene.get("dfx_active") == uid:
        del scene["dfx_active"]


# ------------------------------------------------------------------- render helper
def eevee_engine():
    """Return the EEVEE engine identifier for this Blender version."""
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
