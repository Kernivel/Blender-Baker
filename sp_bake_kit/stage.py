"""Temporary joined meshes, with the groups spread apart.

Spreading stops a high from reaching another group's low.
"""

import math

import bpy
import numpy as np

from .constants import PLACE_ATTR, SHARP_ATTR, TMP_PREFIX


class StageError(ValueError):
    """Shown to the user as is."""


# --- copies ----------------------------------------------------------------

def _copy_object(scene, ob):
    """Visible copy, in place, without its parent."""
    copy = ob.copy()
    copy.name = TMP_PREFIX + ob.name
    copy.parent = None
    copy.constraints.clear()
    copy.animation_data_clear()
    copy.matrix_world = ob.matrix_world
    copy.hide_viewport = False
    copy.hide_render = False
    # Bake what a render would show
    for mod in copy.modifiers:
        mod.show_viewport = mod.show_render
    scene.collection.objects.link(copy)
    return copy


# --- mesh arrays -----------------------------------------------------------

def _read(items, name, count, kind):
    values = np.empty(count, dtype=kind)
    items.foreach_get(name, values)
    return values


class MeshData:
    """World space arrays of one evaluated mesh."""

    def __init__(self, ob, matrix, mesh, color=None, cut=False):
        loops, faces = len(mesh.loops), len(mesh.polygons)
        corners = _read(mesh.loops, "vertex_index", loops, np.int32)
        starts = _read(mesh.polygons, "loop_start", faces, np.int32)
        points = _read(mesh.vertices, "co", len(mesh.vertices) * 3, np.float32)
        normals = _read(mesh.corner_normals, "vector", loops * 3, np.float32)
        layer = mesh.uv_layers.active
        self.uvs = None
        if layer is not None:
            self.uvs = _read(layer.uv, "vector", loops * 2, np.float32).reshape(-1, 2)

        # Loose vertices may hold broken coordinates
        used, corners = np.unique(corners, return_inverse=True)
        matrix = np.array(matrix)
        points = points.reshape(-1, 3)[used] @ matrix[:3, :3].T + matrix[:3, 3]
        if not np.isfinite(points).all():
            raise StageError("{} has broken vertices".format(ob.name))
        normals = normals.reshape(-1, 3) @ np.linalg.inv(matrix[:3, :3])
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        self.normals = normals / np.maximum(lengths, 1e-12)
        self.points, self.starts = points, starts
        self.corners = corners.reshape(-1).astype(np.int32)
        self.slots = _read(mesh.polygons, "material_index", faces, np.int32)
        self.sharp = None
        if SHARP_ATTR in mesh.attributes:
            values = mesh.attributes[SHARP_ATTR].data
            self.sharp = _read(values, "value", len(values), np.float32)[used]
        self.colors = _read_colors(mesh, color)

        if cut:
            self._cut_ngons(mesh)
        if np.linalg.det(matrix[:3, :3]) < 0.0:
            self._flip_faces()

    def _cut_ngons(self, mesh):
        """Cut large faces like the viewport does.

        Moving a face can change how Blender cuts it.
        """
        counts = np.diff(np.append(self.starts, len(self.corners)))
        if (counts <= 4).all():
            return
        mesh.calc_loop_triangles()
        total = len(mesh.loop_triangles)
        triangles = _read(mesh.loop_triangles, "loops", total * 3, np.int32).reshape(-1, 3)
        faces = _read(mesh.loop_triangles, "polygon_index", total, np.int32)
        from_ngon = counts[faces] > 4
        triangles, faces = triangles[from_ngon], faces[from_ngon]

        small = counts <= 4
        kept = np.repeat(small, counts)
        sizes = np.concatenate([counts[small], np.full(len(triangles), 3)])
        self.starts = np.concatenate([[0], np.cumsum(sizes)[:-1]]).astype(np.int32)
        self.slots = np.concatenate([self.slots[small], self.slots[faces]])
        self._reorder(np.concatenate([np.flatnonzero(kept), triangles.ravel()]))

    def _reorder(self, order):
        self.corners = self.corners[order]
        self.normals = self.normals[order]
        if self.uvs is not None:
            self.uvs = self.uvs[order]
        if self.colors is not None:
            self.colors = self.colors[order]

    def _flip_faces(self):
        """Mirrored objects need their faces turned."""
        counts = np.diff(np.append(self.starts, len(self.corners)))
        order = np.repeat(2 * self.starts + counts - 1, counts) - np.arange(len(self.corners))
        self._reorder(order)


def _read_colors(mesh, name):
    """One color per face corner, or None."""
    attr = mesh.color_attributes.get(name) if name else None
    if attr is None:
        return None
    colors = _read(attr.data, "color", len(attr.data) * 4, np.float32).reshape(-1, 4)
    if attr.domain == "CORNER":
        return colors
    return colors[_read(mesh.loops, "vertex_index", len(mesh.loops), np.int32)]


def read_meshes(context, objs, color=None, cut=False):
    """Object to its MeshData, modifiers included."""
    copies = {ob: _copy_object(context.scene, ob) for ob in objs}
    try:
        context.view_layer.update()
        depsgraph = context.evaluated_depsgraph_get()
        found = {}
        for ob, copy in copies.items():
            evaluated = copy.evaluated_get(depsgraph)
            mesh = evaluated.to_mesh()
            if len(mesh.polygons):
                found[ob] = MeshData(ob, evaluated.matrix_world, mesh, color, cut)
            evaluated.to_mesh_clear()
        return found
    finally:
        for copy in copies.values():
            bpy.data.objects.remove(copy)


def join_meshes(name, parts):
    """One mesh from (MeshData, offset, first slot)."""
    datas = [data for data, _, _ in parts]
    corners, starts, slots, verts, loops = [], [], [], 0, 0
    for data, _, slot in parts:
        corners.append(data.corners + verts)
        starts.append(data.starts + loops)
        slots.append(data.slots + slot)
        verts += len(data.points)
        loops += len(data.corners)
    starts = np.concatenate(starts)
    places = np.concatenate([data.points for data in datas])
    moved = np.concatenate([data.points + offset for data, offset, _ in parts])

    mesh = bpy.data.meshes.new(TMP_PREFIX + name)
    mesh.vertices.add(verts)
    mesh.vertices.foreach_set("co", moved.astype(np.float32).ravel())
    mesh.loops.add(loops)
    mesh.loops.foreach_set("vertex_index", np.concatenate(corners).astype(np.int32))
    mesh.polygons.add(len(starts))
    mesh.polygons.foreach_set("loop_start", starts.astype(np.int32))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(starts), dtype=bool))
    mesh.polygons.foreach_set("material_index", np.concatenate(slots).astype(np.int32))

    if all(data.uvs is not None for data in datas):
        layer = mesh.uv_layers.new(name="UVMap")
        uvs = np.concatenate([data.uvs for data in datas])
        layer.uv.foreach_set("vector", uvs.astype(np.float32).ravel())
    if any(data.sharp is not None for data in datas):
        attr = mesh.attributes.new(SHARP_ATTR, "FLOAT", "POINT")
        attr.data.foreach_set("value", np.concatenate(
            [np.zeros(len(data.points), np.float32) if data.sharp is None else data.sharp
             for data in datas]))
    if all(data.colors is not None for data in datas):
        attr = mesh.color_attributes.new(TMP_PREFIX + "id", "FLOAT_COLOR", "CORNER")
        attr.data.foreach_set("color", np.concatenate(
            [data.colors for data in datas]).ravel())
    # Where each point was before the move
    attr = mesh.attributes.new(PLACE_ATTR, "FLOAT_VECTOR", "POINT")
    attr.data.foreach_set("vector", places.astype(np.float32).ravel())

    mesh.update(calc_edges=True)
    normals = np.concatenate([data.normals for data in datas]).astype(np.float32)
    mesh.normals_split_custom_set(normals.tolist())
    return mesh


def bounds(points):
    """(corner, size) of a list of point arrays."""
    low = np.min([item.min(axis=0) for item in points], axis=0)
    high = np.max([item.max(axis=0) for item in points], axis=0)
    return low, np.maximum(high - low, 1e-6)


def spread_groups(boxes, gap):
    """One grid cell per group."""
    if len(boxes) == 1:
        return [np.zeros(3)]
    cell = max(float(size.max()) for _, size in boxes) + gap
    side = math.ceil(round(len(boxes) ** (1.0 / 3.0), 6))
    offsets = []
    for index, (corner, size) in enumerate(boxes):
        place = np.array([index % side, index // side % side, index // side ** 2])
        offsets.append((place - (side - 1) / 2.0) * cell - corner - size / 2.0)
    return offsets


# --- stage -----------------------------------------------------------------

class Piece:
    """Material slots of one high, once joined."""

    def __init__(self, source, first, count):
        self.source = source
        self.first = first
        self.count = count
        self.joined = None


class Stage:
    """Objects to bake; call remove() when done."""

    def __init__(self, context, pairs, low_data, high_data, extrusion, ray_distance, reach):
        self.low = None
        self.highs = []
        self.pieces = []
        self.ray_distance = ray_distance
        try:
            self._build(context.scene, pairs, low_data, high_data, extrusion, reach)
            context.view_layer.update()
        except Exception:
            self.remove()
            raise

    def _build(self, scene, pairs, low_data, high_data, extrusion, reach):
        boxes = [bounds([low_data[ob].points for ob in lows]
                        + [high_data[ob].points for ob in highs if ob in high_data])
                 for lows, highs in pairs]
        size = max(float(np.linalg.norm(item[1])) for item in boxes)
        if len(pairs) > 1 and self.ray_distance <= 0.0:
            self.ray_distance = size + 2.0 * extrusion
        # Far spreading would cost precision
        gap = max(self.ray_distance, min(reach, 10.0 * size)) + 2.0 * extrusion
        offsets = spread_groups(boxes, gap)

        self.low = self._add_object(scene, join_meshes("low", [
            (low_data[ob], offset, 0) for (lows, _), offset in zip(pairs, offsets)
            for ob in lows]))

        # Highs of one group stay separate objects
        layers = []
        for (_, highs), offset in zip(pairs, offsets):
            present = [ob for ob in highs if ob in high_data]
            for level, ob in enumerate(present):
                if level == len(layers):
                    layers.append([])
                layers[level].append((ob, offset))
        for layer in layers:
            self._add_layer(scene, layer, high_data)

    def _add_layer(self, scene, layer, high_data):
        parts, pieces, first = [], [], 0
        for ob, offset in layer:
            count = max(len(ob.material_slots), int(high_data[ob].slots.max()) + 1, 1)
            parts.append((high_data[ob], offset, first))
            pieces.append(Piece(ob, first, count))
            first += count
        mesh = join_meshes("high", parts)
        for _ in range(first):
            mesh.materials.append(None)
        joined = self._add_object(scene, mesh)
        for piece in pieces:
            piece.joined = joined
        self.highs.append(joined)
        self.pieces.extend(pieces)

    def _add_object(self, scene, mesh):
        ob = bpy.data.objects.new(mesh.name, mesh)
        scene.collection.objects.link(ob)
        return ob

    def remove(self):
        for ob in self.highs + ([self.low] if self.low else []):
            mesh = ob.data
            bpy.data.objects.remove(ob)
            bpy.data.meshes.remove(mesh)
        self.highs, self.pieces, self.low = [], [], None
