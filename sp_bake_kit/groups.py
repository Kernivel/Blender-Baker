"""Bake groups: which highs go with which lows."""

import re

import bpy
import numpy as np
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy.types import Operator, PropertyGroup, UIList
from mathutils.bvhtree import BVHTree

from .constants import (
    BAKE_GROUP_KEY,
    BAKE_KEYS,
    BAKE_ROLE_KEY,
    PLASTICITY_FILE_KEY,
    PLASTICITY_ID_KEY,
    RETOP_SOURCE_KEY,
    SUGGEST_KEY,
    SUGGEST_SHARE_KEY,
)
from .objects import resolve_targets

HIGH = "HIGH"
LOW = "LOW"
# High whose low is still to model
MISSING = "MISSING"

# Text after _high is allowed
_HIGH_NAME = re.compile(r"^(.+?)_(?:high|hi|hp)(?:[._ -].*)?$", re.IGNORECASE)
_LOW_NAME = re.compile(r"^(.+?)_(?:low|lo|lp|retop)(?:[._ -].*)?$", re.IGNORECASE)

NEAR_SAMPLES = 200
# Share of the high's diagonal
NEAR_LIMIT = 0.25


# --- membership ------------------------------------------------------------

def base_name(name):
    """Name without its high or low suffix."""
    match = _LOW_NAME.match(name) or _HIGH_NAME.match(name)
    return match.group(1) if match else name


def source_key(ob):
    """Plasticity key of a high, or None."""
    if PLASTICITY_ID_KEY not in ob:
        return None
    return "{}:{}".format(ob.get(PLASTICITY_FILE_KEY, ""), ob[PLASTICITY_ID_KEY])


def group_objects(scene, uid):
    """(highs, lows) of one group."""
    highs, lows = [], []
    for ob in scene.objects:
        if ob.type == "MESH" and ob.get(BAKE_GROUP_KEY) == uid:
            (lows if ob.get(BAKE_ROLE_KEY) == LOW else highs).append(ob)
    return highs, lows


def find_group(p, uid):
    """Index of a group, or -1."""
    for index, group in enumerate(p.bake_groups):
        if group.uid == uid:
            return index
    return -1


def active_group(p):
    if 0 <= p.bake_group_index < len(p.bake_groups):
        return p.bake_groups[p.bake_group_index]
    return None


def clear_membership(ob):
    for key in BAKE_KEYS:
        if key in ob:
            del ob[key]


def assign_object(ob, uid, role):
    clear_membership(ob)
    ob[BAKE_GROUP_KEY] = uid
    ob[BAKE_ROLE_KEY] = role


def create_group(p, name):
    taken = {group.name for group in p.bake_groups}
    unique, index = name, 1
    while unique in taken:
        unique = "{}.{:03d}".format(name, index)
        index += 1
    p.bake_group_next += 1
    group = p.bake_groups.add()
    group.name = unique
    group.uid = p.bake_group_next
    return group


def pending_highs(scene):
    """Highs that still have no low."""
    return [ob for ob in scene.objects if ob.type == "MESH" and SUGGEST_KEY in ob]


def bake_targets(context, p):
    """Like resolve_targets, limited to the group."""
    low, highs, err = resolve_targets(context, p)
    if low is None or low.get(BAKE_ROLE_KEY) != LOW:
        return low, highs, err
    uid = low.get(BAKE_GROUP_KEY)
    if find_group(p, uid) < 0:
        return low, highs, err
    return low, group_objects(context.scene, uid)[0], err


def known_highs(context, p):
    """High collection, else grouped, else selected."""
    if not p.high_collection:
        grouped = [ob for ob in context.scene.objects
                   if ob.type == "MESH" and ob.get(BAKE_ROLE_KEY) == HIGH]
        if grouped:
            return grouped
    return resolve_targets(context, p)[1]


# --- matching --------------------------------------------------------------

def guess_role(ob, p, high_set, low_set):
    """HIGH, LOW, or None when unknown."""
    if ob in low_set or RETOP_SOURCE_KEY in ob or _LOW_NAME.match(ob.name):
        return LOW
    if p.high_collection:
        return HIGH if ob in high_set else None
    if PLASTICITY_ID_KEY in ob or _HIGH_NAME.match(ob.name):
        return HIGH
    return None


def collection_sets(p):
    return (set(p.high_collection.all_objects) if p.high_collection else set(),
            set(p.low_collection.all_objects) if p.low_collection else set())


def split_roles(objs, p):
    """(highs, lows) among these objects."""
    high_set, low_set = collection_sets(p)
    found = {HIGH: [], LOW: []}
    for ob in objs:
        if ob.type != "MESH" or not ob.data.polygons:
            continue
        role = guess_role(ob, p, high_set, low_set)
        if role:
            found[role].append(ob)
    return found[HIGH], found[LOW]


def match_highs(low, by_key, by_name):
    """Highs of a low: link, then name."""
    return by_key.get(low.get(RETOP_SOURCE_KEY)) or by_name.get(base_name(low.name), [])


def fill_groups(scene, p):
    """Group every free low with its highs."""
    highs, lows = split_roles(scene.objects, p)
    by_key, by_name = {}, {}
    for ob in highs:
        key = source_key(ob)
        if key:
            by_key.setdefault(key, []).append(ob)
        by_name.setdefault(base_name(ob.name), []).append(ob)

    count = 0
    for low in lows:
        if BAKE_ROLE_KEY in low:
            continue
        matches = match_highs(low, by_key, by_name)
        uid = next((ob[BAKE_GROUP_KEY] for ob in matches if BAKE_GROUP_KEY in ob), None)
        if uid is None:
            uid = create_group(p, base_name(low.name)).uid
        assign_object(low, uid, LOW)
        for ob in matches:
            if BAKE_GROUP_KEY not in ob:
                assign_object(ob, uid, HIGH)
        count += 1
    return count


def check_highs(context, p):
    """Highs without a low, with fresh suggestions."""
    if not p.bake_groups:
        return []
    highs, _ = split_roles(context.scene.objects, p)
    left = [ob for ob in highs if BAKE_GROUP_KEY not in ob]
    for ob in pending_highs(context.scene):
        if ob not in left:
            clear_membership(ob)
    suggest_groups(context, left)
    return left


# --- nearest low -----------------------------------------------------------

def world_points(mesh, matrix):
    points = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", points)
    matrix = np.array(matrix)
    return points.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]


def build_low_tree(context):
    """One tree for all grouped lows."""
    depsgraph = context.evaluated_depsgraph_get()
    verts, faces, owners = [], [], []
    for low in context.scene.objects:
        if low.type != "MESH" or low.get(BAKE_ROLE_KEY) != LOW:
            continue
        # Modifiers count: mirrors cover more highs
        evaluated = low.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        points = world_points(mesh, low.matrix_world)
        valid = np.isfinite(points).all(axis=1)
        offset = len(verts)
        verts.extend(np.where(valid[:, None], points, 0.0).tolist())
        for poly in mesh.polygons:
            if all(valid[i] for i in poly.vertices):
                faces.append([offset + i for i in poly.vertices])
                owners.append(low[BAKE_GROUP_KEY])
        evaluated.to_mesh_clear()
    return (BVHTree.FromPolygons(verts, faces) if faces else None), owners


def nearest_group(ob, tree, owners):
    """(group uid or 0, share of samples)."""
    points = world_points(ob.data, ob.matrix_world)
    diagonal = float(np.linalg.norm(points.max(0) - points.min(0)))
    picks = np.unique(np.linspace(0, len(points) - 1, NEAR_SAMPLES).astype(int))
    votes, distances = {}, []
    for point in points[picks].tolist():
        _, _, face, distance = tree.find_nearest(point)
        if face is None:
            continue
        votes[owners[face]] = votes.get(owners[face], 0) + 1
        distances.append(distance)
    if not votes or float(np.median(distances)) > diagonal * NEAR_LIMIT:
        return 0, 0.0
    uid = max(votes, key=votes.get)
    return uid, votes[uid] / len(distances)


def suggest_groups(context, highs):
    if not highs:
        return
    tree, owners = build_low_tree(context)
    for ob in highs:
        uid, share = nearest_group(ob, tree, owners) if tree else (0, 0.0)
        ob[SUGGEST_KEY] = uid
        ob[SUGGEST_SHARE_KEY] = share


# --- list ------------------------------------------------------------------

class PBK_BakeGroup(PropertyGroup):
    name: StringProperty(name="Name", default="Group")
    # Objects store this, so renaming works
    uid: IntProperty(name="Id", default=0)


class PBK_UL_bake_groups(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_prop):
        highs, lows = group_objects(context.scene, item.uid)
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False)
        counts = row.row(align=True)
        counts.alert = not highs or not lows
        counts.label(text="{} high / {} low".format(len(highs), len(lows)))


# --- operators -------------------------------------------------------------

def select_objects(context, objs):
    bpy.ops.object.select_all(action="DESELECT")
    shown = [ob for ob in objs if ob.name in context.view_layer.objects]
    for ob in shown:
        ob.select_set(True)
    if shown:
        context.view_layer.objects.active = shown[0]


class GroupPoll:
    @classmethod
    def poll(cls, context):
        return active_group(context.scene.pbk) is not None


class PBK_OT_bake_groups_fill(Operator):
    bl_idname = "pbk.bake_groups_fill"
    bl_label = "Fill groups"
    bl_description = "Match free lows and highs; keep existing groups"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        p = scene.pbk
        count = fill_groups(scene, p)
        if not p.bake_groups:
            self.report({"ERROR"}, "No low poly found, set its collection")
            return {"CANCELLED"}
        left = check_highs(context, p)
        self.report({"INFO"}, "{} low grouped, {} high without low".format(count, len(left)))
        return {"FINISHED"}


class PBK_OT_bake_group_add(Operator):
    bl_idname = "pbk.bake_group_add"
    bl_label = "New group"
    bl_description = "Group the selection; unknown active object becomes the low"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.pbk
        objs = [ob for ob in context.selected_objects if ob.type == "MESH"]
        highs, lows = split_roles(objs, p)
        if not lows and context.active_object in objs:
            lows = [context.active_object]
        highs = [ob for ob in objs if ob not in lows]
        name = base_name(lows[0].name) if lows else "Group"
        uid = create_group(p, name).uid
        for ob in lows:
            assign_object(ob, uid, LOW)
        for ob in highs:
            assign_object(ob, uid, HIGH)
        p.bake_group_index = len(p.bake_groups) - 1
        return {"FINISHED"}


class PBK_OT_bake_group_remove(GroupPoll, Operator):
    bl_idname = "pbk.bake_group_remove"
    bl_label = "Remove group"
    bl_description = "Delete the active group and free its objects"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.pbk
        uid = active_group(p).uid
        for ob in bpy.data.objects:
            if ob.get(BAKE_GROUP_KEY) == uid:
                clear_membership(ob)
        p.bake_groups.remove(p.bake_group_index)
        p.bake_group_index = max(0, p.bake_group_index - 1)
        return {"FINISHED"}


class PBK_OT_bake_group_assign(GroupPoll, Operator):
    bl_idname = "pbk.bake_group_assign"
    bl_label = "Assign selection"
    bl_description = "Put the selected meshes in the active group"
    bl_options = {"REGISTER", "UNDO"}

    role: EnumProperty(name="Role", items=[(HIGH, "High", ""), (LOW, "Low", "")])

    def execute(self, context):
        group = active_group(context.scene.pbk)
        objs = [ob for ob in context.selected_objects if ob.type == "MESH"]
        if not objs:
            self.report({"ERROR"}, "No mesh object selected")
            return {"CANCELLED"}
        for ob in objs:
            assign_object(ob, group.uid, self.role)
        self.report({"INFO"}, "{} object(s) in {}".format(len(objs), group.name))
        return {"FINISHED"}


class PBK_OT_bake_group_clear(Operator):
    bl_idname = "pbk.bake_group_clear"
    bl_label = "Remove selection"
    bl_description = "Take the selected objects out of their group"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        for ob in context.selected_objects:
            clear_membership(ob)
        return {"FINISHED"}


class PBK_OT_bake_group_select(GroupPoll, Operator):
    bl_idname = "pbk.bake_group_select"
    bl_label = "Select group"
    bl_description = "Select the objects of the active group"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        highs, lows = group_objects(context.scene, active_group(context.scene.pbk).uid)
        select_objects(context, lows + highs)
        return {"FINISHED"}


class PBK_OT_bake_group_find(Operator):
    bl_idname = "pbk.bake_group_find"
    bl_label = "Find group"
    bl_description = "Show the group of the active object"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return ob is not None and BAKE_GROUP_KEY in ob

    def execute(self, context):
        p = context.scene.pbk
        index = find_group(p, context.active_object[BAKE_GROUP_KEY])
        if index < 0:
            self.report({"ERROR"}, "That group no longer exists")
            return {"CANCELLED"}
        p.bake_group_index = index
        return {"FINISHED"}


class PBK_OT_bake_pending_select(Operator):
    bl_idname = "pbk.bake_pending_select"
    bl_label = "Select high"
    bl_description = "Select this high poly and its suggested group"
    bl_options = {"REGISTER", "UNDO"}

    object_name: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        p = context.scene.pbk
        ob = context.scene.objects.get(self.object_name)
        if ob is None:
            return {"CANCELLED"}
        select_objects(context, [ob])
        index = find_group(p, ob.get(SUGGEST_KEY))
        if index >= 0:
            p.bake_group_index = index
        return {"FINISHED"}


class PBK_OT_bake_pending_accept(Operator):
    bl_idname = "pbk.bake_pending_accept"
    bl_label = "Accept low"
    bl_description = "The suggested low already covers this high"
    bl_options = {"REGISTER", "UNDO"}

    object_name: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        ob = context.scene.objects.get(self.object_name)
        uid = ob.get(SUGGEST_KEY) if ob else None
        if find_group(context.scene.pbk, uid) < 0:
            self.report({"ERROR"}, "No suggested group, choose one")
            return {"CANCELLED"}
        assign_object(ob, uid, HIGH)
        return {"FINISHED"}


# Blender needs these strings kept alive
_group_items = []


def list_group_items(self, context):
    _group_items[:] = [(str(group.uid), group.name, "")
                       for group in context.scene.pbk.bake_groups]
    return _group_items


class PBK_OT_bake_pending_choose(Operator):
    bl_idname = "pbk.bake_pending_choose"
    bl_label = "Choose low"
    bl_description = "Another low, with a different name, covers this high"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "group"

    object_name: StringProperty(options={"HIDDEN"})
    group: EnumProperty(name="Group", items=list_group_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        ob = context.scene.objects.get(self.object_name)
        if ob is None or not self.group:
            return {"CANCELLED"}
        assign_object(ob, int(self.group), HIGH)
        return {"FINISHED"}


class PBK_OT_bake_pending_missing(Operator):
    bl_idname = "pbk.bake_pending_missing"
    bl_label = "Low not modelled"
    bl_description = "The low was forgotten and must be modelled"
    bl_options = {"REGISTER", "UNDO"}

    object_name: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        ob = context.scene.objects.get(self.object_name)
        if ob is None:
            return {"CANCELLED"}
        ob[BAKE_ROLE_KEY] = MISSING
        return {"FINISHED"}


CLASSES = (
    PBK_UL_bake_groups,
    PBK_OT_bake_groups_fill,
    PBK_OT_bake_group_add,
    PBK_OT_bake_group_remove,
    PBK_OT_bake_group_assign,
    PBK_OT_bake_group_clear,
    PBK_OT_bake_group_select,
    PBK_OT_bake_group_find,
    PBK_OT_bake_pending_select,
    PBK_OT_bake_pending_accept,
    PBK_OT_bake_pending_choose,
    PBK_OT_bake_pending_missing,
)
