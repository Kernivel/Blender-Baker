"""Turn a Plasticity mesh into a clean high poly for baking.

The Plasticity bridge tessellates **each CAD face separately**: the two faces
meeting along a B-rep edge each carry their own copy of every vertex on it, at
the same position under different indices. The mesh is a pile of unwelded
patches.

That breaks the Bevel node. It raytraces geometry, and a sharp edge between two
unwelded patches is not an edge of the mesh at all -- Blender only sees two
free borders lying next to each other. Welding the patches makes those edges
real, and only then can they be classified sharp or smooth by the angle between
faces, which nothing in the bridge's data states directly.

Two invariants taken from plasticity-retop, which paid for them:

* **The copies to merge sit at distance zero**: the same double, rounded the
  same way twice. A tiny epsilon is enough.
* **The weld must never reach across a real edge**, so the epsilon is capped at
  half the mesh's shortest edge. An edge is the mesh saying its two ends are
  distinct points of the surface; welding across one destroys the triangle
  carrying it.

The pass is too heavy to run on every bake: it produces a permanent high poly
collection, which becomes the bake source.
"""

import bmesh
import bpy
from bpy.types import Operator

from .constants import CONVERTED_KEY, SHARP_ATTR
from .groups import clear_membership
from .objects import find_layer_collection

# Absolute ceiling on the weld, before the shortest-edge cap. The copies we are
# after sit at exactly zero distance; this only absorbs a last-bit difference.
MAX_WELD_EPSILON = 1e-5

# Plasticity's own top-level collections carry no modelling meaning, so the
# mirrored hierarchy collapses them instead of reproducing them.
SKIP_COLLECTIONS = {"inbox", "outbox"}


def convert_mesh(mesh, sharp_angle, keep_normals):
    """Weld patch borders and mark sharp edges.

    Returns (merged vertices, sharp edges, vertices carrying the bevel mask).
    """
    # Plasticity's normals are analytic, better than anything Blender would
    # recompute, so capture them before touching topology. The loop count does
    # not change (no face is removed), so the array re-applies as is.
    saved_normals = None
    if keep_normals and mesh.corner_normals:
        saved_normals = [tuple(loop.vector) for loop in mesh.corner_normals]

    bm = bmesh.new()
    bm.from_mesh(mesh)

    verts_before = len(bm.verts)
    lengths = [e.calc_length() for e in bm.edges]
    shortest = min((length for length in lengths if length > 0.0), default=0.0)
    epsilon = MAX_WELD_EPSILON
    if shortest > 0.0:
        epsilon = min(epsilon, shortest * 0.5)

    # As in patch_data.weld_candidates: only vertices sitting on an edge that
    # Blender leaves unshared can have a twin. A vertex strictly inside a patch
    # already has a face on both sides of each of its edges, so there is nothing
    # to merge it with -- and including it would risk eating the tessellation.
    border = [v for v in bm.verts
              if any(len(e.link_faces) < 2 for e in v.link_edges)]
    if border:
        bmesh.ops.remove_doubles(bm, verts=border, dist=epsilon)
    merged = verts_before - len(bm.verts)

    # Now that patches are welded the face angle means something: a tangent
    # junction (fillet into plane) is flat, a sharp CAD edge is not. This is
    # the only way to tell them apart.
    bm.edges.index_update()
    sharp_verts = set()
    sharp_indices = []
    for edge in bm.edges:
        faces = len(edge.link_faces)
        if faces == 2:
            is_sharp = edge.calc_face_angle(0.0) > sharp_angle
        else:
            # a border still free after welding is a real surface boundary
            is_sharp = faces < 2
        edge.smooth = not is_sharp
        if is_sharp:
            sharp_indices.append(edge.index)
            sharp_verts.add(edge.verts[0].index)
            sharp_verts.add(edge.verts[1].index)

    bm.to_mesh(mesh)
    bm.free()

    # 0/1 mask read by the Bevel node so only sharp edges get a chamfer
    if SHARP_ATTR in mesh.attributes:
        mesh.attributes.remove(mesh.attributes[SHARP_ATTR])
    attr = mesh.attributes.new(SHARP_ATTR, "FLOAT", "POINT")
    values = [1.0 if i in sharp_verts else 0.0 for i in range(len(mesh.vertices))]
    attr.data.foreach_set("value", values)

    for poly in mesh.polygons:
        poly.use_smooth = True

    flags = [False] * len(mesh.edges)
    for index in sharp_indices:
        if index < len(flags):
            flags[index] = True
    mesh.edges.foreach_set("use_edge_sharp", flags)

    # Normals go last and win over the flags: they are what ends up in the
    # normal map, and the bridge's are analytic. Blender may then mark a few
    # more edges sharp than the geometric ones, because it needs them to
    # represent those normals -- harmless, since the chamfer is driven by the
    # pbk_sharp attribute computed from the face angle, not by these flags.
    if saved_normals is not None and len(saved_normals) == len(mesh.loops):
        mesh.normals_split_custom_set(saved_normals)

    return merged, len(sharp_indices), len(sharp_verts)


def mirror_hierarchy(source, target):
    """Rebuild source's collection tree under target, collapsing Inbox/Outbox.

    Returns {source collection: target collection}, covering source itself.
    """
    mapping = {source: target}

    def walk(src, dst):
        for child in src.children:
            if child.name.lower() in SKIP_COLLECTIONS:
                # collapse: its contents land in the parent
                mapping[child] = dst
                walk(child, dst)
                continue
            new = bpy.data.collections.new(child.name)
            dst.children.link(new)
            mapping[child] = new
            walk(child, new)

    walk(source, target)
    return mapping


def prune_empty(collection):
    """Drop mirrored collections that ended up with nothing in them."""
    for child in list(collection.children):
        prune_empty(child)
        if not child.objects and not child.children:
            collection.children.unlink(child)
            bpy.data.collections.remove(child)


class PBK_OT_plasticity_convert(Operator):
    bl_idname = "pbk.plasticity_convert"
    bl_label = "Convert to high poly"
    bl_description = ("Duplicate the Plasticity collection, weld patch borders, mark "
                      "sharp edges, and set the copy as the bake's high poly")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        p = scene.pbk

        source = p.high_collection
        if source is None:
            self.report({"ERROR"}, "Set the Plasticity collection first")
            return {"CANCELLED"}
        if source.get(CONVERTED_KEY):
            self.report({"ERROR"}, "This collection is already a converted high poly")
            return {"CANCELLED"}
        if not any(ob.type == "MESH" for ob in source.all_objects):
            self.report({"ERROR"}, "No mesh in that collection")
            return {"CANCELLED"}

        target = bpy.data.collections.new("{}_HIGH".format(source.name))
        target[CONVERTED_KEY] = True
        scene.collection.children.link(target)
        mapping = mirror_hierarchy(source, target)

        count = merged = sharp = 0
        for src_coll, dst_coll in mapping.items():
            for ob in src_coll.objects:
                if ob.type != "MESH":
                    continue
                copy = ob.copy()
                copy.data = ob.data.copy()
                copy.name = "{}_high".format(ob.name)
                dst_coll.objects.link(copy)
                # The copy takes over the group
                clear_membership(ob)
                counts = convert_mesh(copy.data, p.plasticity_sharp_angle,
                                      p.plasticity_keep_normals)
                merged += counts[0]
                sharp += counts[1]
                count += 1

        prune_empty(target)
        p.high_collection = target

        # Hide through the LayerCollection, not the Collection: that is the eye
        # icon, the one the Outliner always shows, so the source can be brought
        # back without hunting through the filter menu.
        layer = find_layer_collection(context.view_layer.layer_collection, source)
        if layer is not None:
            layer.hide_viewport = True

        self.report({"INFO"}, "{} object(s), {} vertices welded, {} sharp edges".format(
            count, merged, sharp))
        return {"FINISHED"}
