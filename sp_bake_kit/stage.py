"""Temporary copies: one joined low, highs spread apart.

Spreading the groups stops a high from reaching another group's low.
"""

import math

import bpy
import numpy as np

from .constants import BAKE_KEYS, OFFSET_KEY, PART_KEY, TMP_PREFIX

# Free space around each group
GAP = 1.05


class StageError(ValueError):
    """Shown to the user as is."""


# --- copies ----------------------------------------------------------------

def _copy_object(scene, ob):
    """Visible copy, in place, without its parent."""
    copy = ob.copy()
    copy.name = TMP_PREFIX + ob.name
    for key in BAKE_KEYS + (PART_KEY,):
        if key in copy:
            del copy[key]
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


def _remove_object(ob, meshes=()):
    bpy.data.objects.remove(ob)
    for mesh in meshes:
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)


# --- lows ------------------------------------------------------------------

def _read(items, name, count, kind):
    values = np.empty(count, dtype=kind)
    items.foreach_get(name, values)
    return values


class LowData:
    """World space arrays of one evaluated low."""

    def __init__(self, ob, matrix, mesh):
        self.name = ob.name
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

        if np.linalg.det(matrix[:3, :3]) < 0.0:
            self._flip_faces()

    def _flip_faces(self):
        """Mirrored objects need their faces turned."""
        ends = np.append(self.starts[1:], len(self.corners))
        counts = ends - self.starts
        base = np.repeat(self.starts, counts)
        order = 2 * base + np.repeat(counts, counts) - 1 - np.arange(len(self.corners))
        self.corners = self.corners[order]
        self.normals = self.normals[order]
        if self.uvs is not None:
            self.uvs = self.uvs[order]


def read_lows(context, lows):
    """Low to its LowData, modifiers included."""
    copies = {ob: _copy_object(context.scene, ob) for ob in lows}
    try:
        context.view_layer.update()
        depsgraph = context.evaluated_depsgraph_get()
        found = {}
        for ob, copy in copies.items():
            evaluated = copy.evaluated_get(depsgraph)
            mesh = evaluated.to_mesh()
            found[ob] = LowData(ob, evaluated.matrix_world, mesh)
            evaluated.to_mesh_clear()
        return found
    finally:
        for copy in copies.values():
            _remove_object(copy)


def join_lows(parts):
    """One mesh from (LowData, offset) pairs."""
    points = np.concatenate([low.points + offset for low, offset in parts])
    normals = np.concatenate([low.normals for low, _ in parts])
    uvs = np.concatenate([low.uvs for low, _ in parts])
    corners, starts, verts, loops = [], [], 0, 0
    for low, _ in parts:
        corners.append(low.corners + verts)
        starts.append(low.starts + loops)
        verts += len(low.points)
        loops += len(low.corners)
    corners, starts = np.concatenate(corners), np.concatenate(starts)

    mesh = bpy.data.meshes.new(TMP_PREFIX + "low")
    mesh.vertices.add(verts)
    mesh.vertices.foreach_set("co", points.astype(np.float32).ravel())
    mesh.loops.add(loops)
    mesh.loops.foreach_set("vertex_index", corners.astype(np.int32))
    mesh.polygons.add(len(starts))
    mesh.polygons.foreach_set("loop_start", starts.astype(np.int32))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(starts), dtype=bool))
    layer = mesh.uv_layers.new(name="UVMap")
    layer.uv.foreach_set("vector", uvs.astype(np.float32).ravel())
    mesh.update(calc_edges=True)
    mesh.normals_split_custom_set(normals.astype(np.float32).tolist())
    return mesh


def bounds(points):
    """(corner, size) of a list of point arrays."""
    low = np.min([item.min(axis=0) for item in points], axis=0)
    high = np.max([item.max(axis=0) for item in points], axis=0)
    return low, np.maximum(high - low, 1e-6)


# --- stage -----------------------------------------------------------------

class Stage:
    """Objects to bake; call remove() when done."""

    def __init__(self, context, pairs, low_data, extrusion, ray_distance):
        self.low = None
        self.highs = []
        self._meshes = []
        self.ray_distance = ray_distance
        try:
            self._build(context, pairs, low_data, extrusion)
        except Exception:
            self.remove()
            raise

    def _build(self, context, pairs, low_data, extrusion):
        scene = context.scene
        groups = [([low_data[ob] for ob in lows], [self._add_high(scene, ob) for ob in highs])
                  for lows, highs in pairs]
        self._apply_modifiers(context)
        offsets = self._spread(groups, extrusion)

        mesh = join_lows([(low, offset) for (lows, _), offset in zip(groups, offsets)
                          for low in lows])
        self._meshes.append(mesh)
        self.low = bpy.data.objects.new(TMP_PREFIX + "low", mesh)
        scene.collection.objects.link(self.low)

        for (_, highs), offset in zip(groups, offsets):
            for ob in highs:
                ob[OFFSET_KEY] = [float(value) for value in offset]
                matrix = ob.matrix_world.copy()
                matrix.translation = [a + b for a, b in zip(matrix.translation, offset)]
                ob.matrix_world = matrix
        context.view_layer.update()

    def _add_high(self, scene, ob):
        copy = _copy_object(scene, ob)
        self.highs.append(copy)
        return copy

    def _apply_modifiers(self, context):
        """Freeze shapes before anything moves."""
        context.view_layer.update()
        depsgraph = context.evaluated_depsgraph_get()
        frozen = [(ob, bpy.data.meshes.new_from_object(
            ob.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph))
            for ob in self.highs if ob.modifiers]
        for ob, mesh in frozen:
            ob.modifiers.clear()
            ob.data = mesh
            self._meshes.append(mesh)

    def _spread(self, groups, extrusion):
        """One grid cell per group."""
        if len(groups) == 1:
            return [np.zeros(3)]
        boxes = [bounds([low.points for low in lows] + [_box_points(ob) for ob in highs])
                 for lows, highs in groups]
        size = max(float(np.linalg.norm(item[1])) for item in boxes) + 2.0 * extrusion
        if self.ray_distance <= 0.0:
            self.ray_distance = size
        cell = (size + self.ray_distance) * GAP
        side = math.ceil(round(len(groups) ** (1.0 / 3.0), 6))
        offsets = []
        for index, (corner, extent) in enumerate(boxes):
            place = np.array([index % side, index // side % side, index // side ** 2])
            offsets.append((place - (side - 1) / 2.0) * cell - corner - extent / 2.0)
        return offsets

    def remove(self):
        for ob in self.highs + ([self.low] if self.low else []):
            bpy.data.objects.remove(ob)
        for mesh in self._meshes:
            bpy.data.meshes.remove(mesh)
        self.highs, self.low, self._meshes = [], None, []


def _box_points(ob):
    matrix = np.array(ob.matrix_world)
    corners = np.array([tuple(corner) for corner in ob.bound_box])
    return corners @ matrix[:3, :3].T + matrix[:3, 3]
