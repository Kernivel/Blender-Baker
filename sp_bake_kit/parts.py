"""Parts: low polys sharing one texture set."""

import json
import re

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import Menu, Operator, PropertyGroup

from .constants import (
    BAKE_GROUP_KEY,
    BAKE_ROLE_KEY,
    ORIG_MATS_KEY,
    PART_KEY,
    PART_MAT_KEY,
    RESOLUTION_ITEMS,
)
from .groups import HIGH, LOW, collection_sets, group_objects, guess_role, select_objects
from .shading import palette

_COPY_NUMBER = re.compile(r"\.\d{3,}$")


# --- membership ------------------------------------------------------------

def find_part(p, uid):
    for part in p.parts:
        if part.uid == uid:
            return part
    return None


def part_lows(scene, uid):
    return [ob for ob in scene.objects
            if ob.type == "MESH" and ob.get(PART_KEY) == uid]


def scene_lows(scene, p):
    """Every low poly the addon knows."""
    high_set, low_set = collection_sets(p)
    return [ob for ob in scene.objects
            if ob.type == "MESH" and ob.data.polygons
            and (ob.get(BAKE_ROLE_KEY) == LOW or PART_KEY in ob
                 or (BAKE_ROLE_KEY not in ob
                     and guess_role(ob, p, high_set, low_set) == LOW))]


def free_lows(scene, p):
    """Lows without a part."""
    return [ob for ob in scene_lows(scene, p) if find_part(p, ob.get(PART_KEY)) is None]


def selected_lows(context, p):
    """Selected lows; a high gives its group's."""
    high_set, low_set = collection_sets(p)
    found = []
    for ob in context.selected_objects:
        if ob.type != "MESH":
            continue
        role = ob.get(BAKE_ROLE_KEY) or guess_role(ob, p, high_set, low_set)
        if role == HIGH and BAKE_GROUP_KEY in ob:
            found.extend(group_objects(context.scene, ob[BAKE_GROUP_KEY])[1])
        elif role in (LOW, None):
            found.append(ob)
    return list(dict.fromkeys(found))


# --- material --------------------------------------------------------------

def set_part_material(ob, mat):
    """Object slots: the mesh keeps its own."""
    if not ob.material_slots:
        ob.data.materials.append(None)
    for slot in ob.material_slots:
        slot.link = "OBJECT"
        slot.material = mat
    _update_preview_backup(ob)


def clear_part_material(ob):
    for slot in ob.material_slots:
        if slot.link == "OBJECT":
            slot.material = None
            slot.link = "DATA"
    _update_preview_backup(ob)


def _update_preview_backup(ob):
    """Stopping the map preview keeps the part."""
    if ORIG_MATS_KEY in ob:
        ob[ORIG_MATS_KEY] = json.dumps(
            [slot.material.name if slot.material else "" for slot in ob.material_slots])


def get_part_material(name, color):
    """Reuse the user's material when it exists."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        mat[PART_MAT_KEY] = True
        paint_material(mat, color)
    return mat


def paint_material(mat, color):
    mat.diffuse_color = (*color, 1.0)
    if PART_MAT_KEY not in mat or mat.node_tree is None:
        return
    for node in mat.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            node.inputs["Base Color"].default_value = (*color, 1.0)


# --- parts -----------------------------------------------------------------

def _rename_material(self, context):
    if self.material and self.name and self.material.name != self.name:
        self.material.name = self.name


def _recolor_material(self, context):
    if self.material:
        paint_material(self.material, self.color)


class PBK_Part(PropertyGroup):
    name: StringProperty(
        name="Name", default="Part", update=_rename_material,
        description="Name of the material and its texture set")
    # Objects store this, so renaming works
    uid: IntProperty(name="Id", default=0)
    material: PointerProperty(name="Material", type=bpy.types.Material)
    color: FloatVectorProperty(
        name="Color", subtype="COLOR", size=3, min=0.0, max=1.0,
        default=(0.8, 0.8, 0.8), update=_recolor_material)
    bake: BoolProperty(
        name="Bake", default=True, description="Produce the maps of this material")
    resolution: EnumProperty(
        name="Resolution", items=RESOLUTION_ITEMS, default="2048",
        description="Size of the maps of this material")


def create_part(p, name):
    taken = {part.name for part in p.parts}
    unique, index = name, 1
    while unique in taken:
        unique = "{}.{:03d}".format(name, index)
        index += 1
    p.part_next += 1
    mat = get_part_material(unique, palette(p.part_next)[-1])
    part = p.parts.add()
    part.uid = p.part_next
    part.name = unique
    part.color = mat.diffuse_color[:3]
    part.material = mat
    part.resolution = p.resolution
    return part


def assign_lows(part, lows):
    if part.material is None:
        part.material = get_part_material(part.name, part.color)
    for ob in lows:
        ob[PART_KEY] = part.uid
        set_part_material(ob, part.material)


def release_low(ob):
    if PART_KEY in ob:
        del ob[PART_KEY]
        clear_part_material(ob)


# --- fill from collections -------------------------------------------------

def collection_paths(root):
    """Object to its collection names, from root."""
    paths = {}

    def walk(coll, path):
        for ob in coll.objects:
            if len(path) >= len(paths.get(ob, ())):
                paths[ob] = path
        for child in coll.children:
            walk(child, path + (child.name,))

    walk(root, ())
    return paths


def split_level(paths):
    """First level where the objects differ."""
    level = 0
    while all(len(path) > level for path in paths) \
            and len({path[level] for path in paths}) == 1:
        level += 1
    return level


def name_parts(paths):
    """Object to part name, when it has one."""
    if not paths:
        return {}
    level = split_level(list(paths.values()))
    return {ob: _COPY_NUMBER.sub("", path[level])
            for ob, path in paths.items() if len(path) > level}


def guess_parts(scene, p):
    """Part names from high, then low collections."""
    paths = collection_paths(scene.collection)
    lows = scene_lows(scene, p)
    by_high, by_low = {}, {}
    for low in lows:
        by_low[low] = paths.get(low, ())
        highs = group_objects(scene, low[BAKE_GROUP_KEY])[0] if BAKE_GROUP_KEY in low else []
        if highs:
            by_high[low] = paths.get(highs[0], ())
    return name_parts(by_high) or name_parts(by_low)


# --- operators -------------------------------------------------------------

class PBK_OT_parts_fill(Operator):
    bl_idname = "pbk.parts_fill"
    bl_label = "Fill from collections"
    bl_description = "One material per main collection; keep existing choices"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        p = scene.pbk
        names = guess_parts(scene, p)
        if not names:
            self.report({"ERROR"}, "No collection splits the low polys")
            return {"CANCELLED"}
        parts = {part.name: part.uid for part in p.parts}
        count = 0
        for ob in free_lows(scene, p):
            name = names.get(ob)
            if name is None:
                continue
            if name not in parts:
                parts[name] = create_part(p, name).uid
            assign_lows(find_part(p, parts[name]), [ob])
            count += 1
        self.report({"INFO"}, "{} low assigned, {} without material".format(
            count, len(free_lows(scene, p))))
        return {"FINISHED"}


class PBK_OT_part_add(Operator):
    bl_idname = "pbk.part_add"
    bl_label = "New material"
    bl_description = "Create a material and assign the selected meshes"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(name="Name", default="Material")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        p = context.scene.pbk
        lows = selected_lows(context, p)
        assign_lows(create_part(p, self.name.strip() or "Material"), lows)
        return {"FINISHED"}


class PartOperator:
    """Operators that act on one part."""
    uid: IntProperty(options={"HIDDEN"})

    def execute(self, context):
        part = find_part(context.scene.pbk, self.uid)
        if part is None:
            self.report({"ERROR"}, "That material no longer exists")
            return {"CANCELLED"}
        return self.run(context, part)

    def select_lows(self, context, part):
        """Select the part, or report why not."""
        lows = part_lows(context.scene, part.uid)
        shown = [ob for ob in lows if ob.visible_get()]
        if not shown:
            self.report({"ERROR"}, "No visible low with this material")
            return []
        select_objects(context, shown)
        if len(shown) < len(lows):
            self.report({"WARNING"}, "{} hidden low left out".format(len(lows) - len(shown)))
        return shown


class PBK_OT_part_assign(PartOperator, Operator):
    bl_idname = "pbk.part_assign"
    bl_label = "Assign to material"
    bl_description = "Give this material to the selected meshes"
    bl_options = {"REGISTER", "UNDO"}

    def run(self, context, part):
        lows = selected_lows(context, context.scene.pbk)
        if not lows:
            self.report({"ERROR"}, "Select a low, or a grouped high")
            return {"CANCELLED"}
        assign_lows(part, lows)
        self.report({"INFO"}, "{} low in {}".format(len(lows), part.name))
        return {"FINISHED"}


class PBK_OT_part_select(PartOperator, Operator):
    bl_idname = "pbk.part_select"
    bl_label = "Select material"
    bl_description = "Select every visible low with this material"
    bl_options = {"REGISTER", "UNDO"}

    def run(self, context, part):
        return {"FINISHED"} if self.select_lows(context, part) else {"CANCELLED"}


class PBK_OT_part_unwrap(PartOperator, Operator):
    bl_idname = "pbk.part_unwrap"
    bl_label = "Edit material UVs"
    bl_description = "Open these lows in Edit Mode, faces selected"
    bl_options = {"REGISTER", "UNDO"}

    def run(self, context, part):
        shown = self.select_lows(context, part)
        if not shown:
            return {"CANCELLED"}
        for ob in shown:
            if not ob.data.uv_layers:
                ob.data.uv_layers.new(name="UVMap")
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        return {"FINISHED"}


class PBK_OT_part_remove(PartOperator, Operator):
    bl_idname = "pbk.part_remove"
    bl_label = "Remove material"
    bl_description = "Delete this material and give back the old ones"
    bl_options = {"REGISTER", "UNDO"}

    def run(self, context, part):
        p = context.scene.pbk
        mat = part.material
        for ob in bpy.data.objects:
            if ob.get(PART_KEY) == part.uid:
                release_low(ob)
        p.parts.remove(next(i for i, item in enumerate(p.parts) if item.uid == self.uid))
        if mat is not None and PART_MAT_KEY in mat and mat.users == 0:
            bpy.data.materials.remove(mat)
        return {"FINISHED"}


class PBK_OT_part_clear(Operator):
    bl_idname = "pbk.part_clear"
    bl_label = "Remove selection"
    bl_description = "Give the selected meshes their old material back"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        for ob in selected_lows(context, context.scene.pbk):
            release_low(ob)
        return {"FINISHED"}


class PBK_OT_parts_free(Operator):
    bl_idname = "pbk.parts_free"
    bl_label = "Select lows without material"
    bl_description = "Select the low polys that still need a material"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        select_objects(context, free_lows(context.scene, context.scene.pbk))
        return {"FINISHED"}


# --- right click menu ------------------------------------------------------

class PBK_MT_parts(Menu):
    bl_idname = "PBK_MT_parts"
    bl_label = "Assign to Material"

    def draw(self, context):
        layout = self.layout
        # Without this, dialogs never open
        layout.operator_context = "INVOKE_DEFAULT"
        for part in context.scene.pbk.parts:
            icon = layout.icon(part.material) if part.material else 0
            layout.operator("pbk.part_assign", text=part.name, icon_value=icon).uid = part.uid
        layout.separator()
        layout.operator("pbk.part_add", text="New material...", icon="ADD")
        layout.operator("pbk.part_clear", icon="REMOVE")


def draw_parts_menu(self, context):
    self.layout.separator()
    self.layout.menu("PBK_MT_parts", icon="MATERIAL")


CLASSES = (
    PBK_OT_parts_fill,
    PBK_OT_part_add,
    PBK_OT_part_assign,
    PBK_OT_part_select,
    PBK_OT_part_unwrap,
    PBK_OT_part_remove,
    PBK_OT_part_clear,
    PBK_OT_parts_free,
    PBK_MT_parts,
)
