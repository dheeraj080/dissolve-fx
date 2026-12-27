"""Geometry Nodes tree that turns a source mesh into streaks, dust and sparks."""

import bpy

from . import core, registry
from .materials import Tree

# (key, label, default, min, max, subtype, description) derived from the control
# registry so the Geometry Nodes interface, recipe validation and UI all share one
# source of truth. Order matches the 4.2.0 interface so socket identifiers stay stable.
GEO_CONTROLS = registry.legacy_geo_controls()
GEO_BY_KEY = {spec[0]: spec for spec in GEO_CONTROLS}


def source_has_material(obj):
    """True when any material slot of a source object holds a material."""
    for slot in getattr(obj, "material_slots", ()):
        if slot.material is not None:
            return True
    data = getattr(obj, "data", None)
    return any(mat is not None for mat in getattr(data, "materials", ()))


def build_tree(name, info, solid_mat, streak_mat, uid, ng=None):
    """Create the DFX geometry tree, or rebuild an existing group's nodes in place.

    Rebuilding in place keeps the node group identity, its interface sockets and
    therefore modifier input values/keyframes when bounds are refreshed.
    ``info["objects"]`` supplies each source object with its own zmin/height so
    the up/down split is evaluated per object.
    """
    if ng is None:
        ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
        ng.is_modifier = True
        core.tag(ng, uid, core.ROLE_NODES)

        ng.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
        for key, label, default, low, high, subtype, description in GEO_CONTROLS:
            sock = ng.interface.new_socket(name=label, in_out='INPUT', socket_type='NodeSocketFloat',
                                           description=description)
            sock.default_value = default
            sock.min_value = low
            sock.max_value = high
            if subtype != 'NONE':
                sock.subtype = subtype
        ng.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    else:
        # Append sockets added since the effect was created (existing identifiers
        # and their modifier values / keyframes are never touched).
        core.ensure_interface(ng, [
            (label, default, low, high, subtype, description)
            for _key, label, default, low, high, subtype, description in GEO_CONTROLS
        ])
        ng.nodes.clear()

    t = Tree(ng)
    group_in = t.node("NodeGroupInput")
    v = {key: group_in.outputs[label] for key, label, *_ in GEO_CONTROLS}
    size, height, zmin, area = info["size"], info["height"], info["zmin"], info["area"]

    # ------------------------------------------------------------ helpers
    def position():
        return t.out("GeometryNodeInputPosition")

    def store(geo, attr, value, domain='POINT'):
        return t.out("GeometryNodeStoreNamedAttribute",
                     {"Geometry": geo, "Name": attr, "Value": value},
                     data_type='FLOAT', domain=domain)

    def named_float(name):
        node = t.node("GeometryNodeInputNamedAttribute", {"Name": name}, data_type='FLOAT')
        return node.outputs["Attribute"]

    def local_height():
        """Combined 0..1 height: erosion and the floor clamp keep using it."""
        z = t.out("ShaderNodeSeparateXYZ", {0: position()}, output=2)
        return t.math('DIVIDE', t.math('SUBTRACT', z, zmin), height)

    def object_local_height():
        """0..1 height inside the point's own source object (constant per object)."""
        z = t.out("ShaderNodeSeparateXYZ", {0: position()}, output=2)
        return t.math('MULTIPLY',
                      t.math('SUBTRACT', z, named_float("dfx_obj_zmin")),
                      named_float("dfx_obj_inv_height"))

    local = local_height()  # one shared 0..1 height field, evaluated in each consumer's domain
    local_split = object_local_height()

    # Build the source geometry from one Object Info branch per source object,
    # tagging each branch with that object's own zmin and inverse height so the
    # values survive Join Geometry / Realize Instances as point attributes.
    # Faces keep their source object's own materials; only objects that have no
    # material at all fall back to the generated Model Colours material.
    branches = t.node("GeometryNodeJoinGeometry")
    for item in info.get("objects", []):
        source = item["object"]
        info_node = t.node("GeometryNodeObjectInfo", {"Object": source},
                           transform_space='RELATIVE')
        # Output order differs between Blender versions, so look up by name.
        geo = info_node.outputs["Geometry"]
        if not source_has_material(source):
            geo = t.out("GeometryNodeSetMaterial", {"Geometry": geo, "Material": solid_mat})
        geo = store(geo, "dfx_obj_zmin", float(item["zmin"]))
        geo = store(geo, "dfx_obj_inv_height", 1.0 / float(item["height"]))
        ng.links.new(geo, branches.inputs[0])
    mesh = t.out("GeometryNodeRealizeInstances", {0: branches.outputs[0]})

    def random(low, high, salt):
        return t.out("FunctionNodeRandomValue",
                     {"Min": low, "Max": high, "Seed": t.math('ADD', v["seed"], salt)},
                     data_type='FLOAT')

    def scaled_count(base):
        """Use the full count for renders; scale by Viewport Density in the viewport."""
        scaled = t.math('MULTIPLY', base, v["viewport"])
        return t.out("GeometryNodeSwitch",
                     {"Switch": is_viewport, "False": base, "True": scaled}, input_type='FLOAT')

    def region_area(geo):
        """Surface area of a mesh region, measured in the face domain."""
        stat = t.node("GeometryNodeAttributeStatistic", {"Geometry": geo},
                      data_type='FLOAT', domain='FACE')
        ng.links.new(t.out("GeometryNodeInputMeshFaceArea"), stat.inputs["Attribute"])
        return stat.outputs["Sum"]

    def scatter(base, salt, target_mesh, target_area):
        # Distribute over the target region only, so the requested count is the
        # number of points actually kept (not a count spread over the whole model
        # and then mostly discarded by a height filter).
        density = t.math('DIVIDE', scaled_count(base),
                         t.math('MAXIMUM', target_area, 1e-9))
        points = t.out("GeometryNodeDistributePointsOnFaces",
                       {"Mesh": target_mesh, "Density": density,
                        "Seed": t.math('ADD', v["seed"], salt)})
        # Snap X/Y onto a grid: this gives the aligned "pixel column" look
        cell = t.math('MULTIPLY', v["spacing"], size * 0.011)
        step = t.out("ShaderNodeCombineXYZ", {0: cell, 1: cell, 2: size * 0.0005})
        snapped = t.out("ShaderNodeVectorMath", {0: position(), 1: step}, operation='SNAP')
        return t.out("GeometryNodeSetPosition", {"Geometry": points, "Position": snapped})

    def cull(geo, salt):
        """Drop random points while Effect Amount is below 1 (reveal animation)."""
        gone = t.math('GREATER_THAN', random(0.0, 1.0, salt), v["amount"])
        return t.out("GeometryNodeDeleteGeometry", {"Geometry": geo, "Selection": gone}, domain='POINT')

    def select(geo, keep):
        return t.out("GeometryNodeSeparateGeometry", {"Geometry": geo, "Selection": keep},
                     domain='POINT')

    # Split faces once (per source object) so dust/scatter regions have known areas for exact counts.
    face_above = t.out("FunctionNodeCompare", {0: local_split, 1: v["split"]},
                       data_type='FLOAT', operation='GREATER_THAN')
    regions = t.node("GeometryNodeSeparateGeometry",
                     {"Geometry": mesh, "Selection": face_above}, domain='FACE')
    mesh_above = regions.outputs["Selection"]
    mesh_below = regions.outputs["Inverted"]
    area_above = region_area(mesh_above)
    area_below = region_area(mesh_below)

    def instance(points, shape, scale):
        # Keep particles instanced: the source shapes are tiny and their material
        # reads instance attributes in the shader. Realizing them would multiply
        # the geometry by every box / icosphere and dominate render memory.
        return t.out("GeometryNodeInstanceOnPoints",
                     {"Points": points, "Instance": shape, "Scale": scale})

    is_viewport = t.out("GeometryNodeIsViewport")

    # Unit box from z=0 to z=1; fx_t fades it from base to tip
    cube = t.out("GeometryNodeMeshCube", {"Size": (1.0, 1.0, 1.0)})
    box = t.out("GeometryNodeTransform", {"Geometry": cube, "Translation": (0.0, 0.0, 0.5)})
    box = store(box, "fx_t", t.out("ShaderNodeSeparateXYZ", {0: position()}, output=2))
    box = t.out("GeometryNodeSetMaterial", {"Geometry": box, "Material": streak_mat})

    # --- streaks
    points = cull(scatter(v["streaks"], 0.0, mesh, area), 3.0)
    above = t.out("FunctionNodeCompare", {0: local_split, 1: v["split"]},
                  data_type='FLOAT', operation='GREATER_THAN')
    width = t.math('MULTIPLY', v["width"], size * 0.0032)
    streaks = []
    for upward, salt in ((True, 11.0), (False, 23.0)):
        keep = above if upward else t.out("FunctionNodeBooleanMath", {0: above}, operation='NOT')
        chosen = select(points, keep)
        r = t.math('POWER', random(0.0, 1.0, salt), 1.6 if upward else 0.7)
        length = t.math('MULTIPLY', t.math('MULTIPLY', r, v["up" if upward else "down"]), height)
        if not upward:  # do not run far below the floor
            room = t.math('MULTIPLY', t.math('ADD', local, 0.12), height)
            length = t.math('MULTIPLY', t.math('MINIMUM', length, room), -1.0)
        scale = t.out("ShaderNodeCombineXYZ", {0: width, 1: width, 2: length})
        streaks.append(instance(chosen, box, scale))

    # --- dust and sparks
    ball = t.out("GeometryNodeMeshIcoSphere", {"Radius": 1.0, "Subdivisions": 1})
    ball = t.out("GeometryNodeSetMaterial", {"Geometry": ball, "Material": streak_mat})
    dot = t.math('MULTIPLY', v["dust_size"], size * 0.0027)

    top = cull(scatter(v["dust"], 37.0, mesh_above, area_above), 39.0)
    lift = t.math('POWER', random(0.0, 1.0, 41.0), 1.3)
    offset = t.math('MULTIPLY', t.math('MULTIPLY', lift, v["rise"]), height)
    top = t.out("GeometryNodeSetPosition",
                {"Geometry": top, "Offset": t.out("ShaderNodeCombineXYZ", {2: offset})})
    radius = t.math('MULTIPLY', t.math('MULTIPLY', dot, random(0.4, 1.2, 43.0)),
                    t.math('SUBTRACT', 1.0, t.math('MULTIPLY', lift, 0.5)))
    # a few dust grains get a warm tint, like the speckles in the reference
    top = store(top, "fx_spark", t.math('POWER', random(0.0, 1.0, 47.0), 6.0))
    top = store(top, "fx_dot", 1.0)
    top = store(top, "fx_dust", 1.0)
    dust = instance(top, ball, radius)

    low = cull(scatter(v["sparks"], 53.0, mesh_below, area_below), 57.0)
    low = store(low, "fx_dot", 1.0)
    low = store(low, "fx_spark", 1.0)
    sparks = instance(low, ball, t.math('MULTIPLY', dot, random(0.5, 1.0, 59.0)))

    # --- solid model, optionally eroded towards the top
    chance = t.math('MULTIPLY', t.math('POWER', t.math('MAXIMUM', local, 0.0), 2.0),
                    v["erosion"])
    gone = t.out("FunctionNodeCompare", {0: random(0.0, 1.0, 71.0), 1: chance},
                 data_type='FLOAT', operation='LESS_THAN')
    solid = t.out("GeometryNodeDeleteGeometry", {"Geometry": mesh, "Selection": gone}, domain='FACE')

    particles = t.node("GeometryNodeJoinGeometry")
    for geo in streaks + [dust, sparks]:
        ng.links.new(geo, particles.inputs[0])

    join = t.node("GeometryNodeJoinGeometry")
    ng.links.new(solid, join.inputs[0])
    ng.links.new(particles.outputs[0], join.inputs[0])
    t.node("NodeGroupOutput", {0: join.outputs[0]})
    t.arrange()
    return ng
