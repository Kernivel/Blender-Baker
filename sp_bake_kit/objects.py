"""Mesh data reading and scene object handling."""

import bpy
import numpy as np

from .constants import TMP_PREFIX


def plasticity_face_ids(mesh):
    """polygon index -> Plasticity face id, or None when the mesh has none.

    The ranges in mesh["groups"] are expressed in loop index space, not polygon
    space: we walk the groups following poly.loop_start, exactly as the
    Plasticity bridge does when it writes them.
    """
    groups = mesh.get("groups")
    face_ids = mesh.get("face_ids")
    if not groups or not face_ids:
        return None

    result = [0] * len(mesh.polygons)
    gi = 0
    g_start = groups[0]
    g_count = groups[1]
    for poly in mesh.polygons:
        while gi + 1 < len(face_ids) and poly.loop_start >= g_start + g_count:
            gi += 1
            g_start = groups[gi * 2]
            g_count = groups[gi * 2 + 1]
        result[poly.index] = face_ids[gi]
    return result


def write_corner_colors(mesh, face_colors_srgb):
    """Write a temporary CORNER colour attribute from an (n_faces, 3) sRGB array."""
    name = TMP_PREFIX + "id"
    if name in mesh.color_attributes:
        mesh.color_attributes.remove(mesh.color_attributes[name])
    attr = mesh.color_attributes.new(name=name, type="FLOAT_COLOR", domain="CORNER")

    n_poly = len(mesh.polygons)
    totals = np.empty(n_poly, dtype=np.int32)
    mesh.polygons.foreach_get("loop_total", totals)

    rgba = np.ones((n_poly, 4), dtype=np.float32)
    rgba[:, :3] = face_colors_srgb
    per_loop = np.repeat(rgba, totals, axis=0)
    attr.data.foreach_set("color", per_loop.ravel())
    return name


def resolve_targets(context, p):
    """(low poly, list of high polys, error message or None)."""
    low = p.low_object or context.active_object
    if low is None or low.type != "MESH":
        return None, [], "No low poly mesh set"
    if p.high_collection:
        highs = [o for o in p.high_collection.all_objects
                 if o.type == "MESH" and o is not low]
    else:
        highs = [o for o in context.selected_objects
                 if o.type == "MESH" and o is not low]
    return low, highs, None


def restore_object_materials(ob, mats):
    """Reset the slots of `ob` to `mats` (materials or material names)."""
    resolved = [bpy.data.materials.get(m) if isinstance(m, str) else m for m in mats]
    if not resolved:
        ob.data.materials.clear()
        return
    while len(ob.material_slots) > len(resolved):
        ob.data.materials.pop()
    while len(ob.material_slots) < len(resolved):
        ob.data.materials.append(None)
    for slot, mat in zip(ob.material_slots, resolved):
        slot.material = mat


def find_layer_collection(layer_collection, collection):
    """The LayerCollection wrapping `collection` in the current view layer.

    The Outliner's eye icon is the LayerCollection's hide_viewport, and it is
    shown by default. The Collection's own hide_viewport (the monitor icon) is
    filtered out of the Outliner unless the user turns that column on, so
    hiding with it strands the collection with no visible way back.
    """
    if layer_collection.collection is collection:
        return layer_collection
    for child in layer_collection.children:
        found = find_layer_collection(child, collection)
        if found is not None:
            return found
    return None
