"""Bevel groups and chamfer preview on the high poly.

The chamfer exists nowhere in the geometry: Cycles' Bevel node rounds the
shading normal at render time. So it can be looked at before baking, by giving
the high poly a material that uses that node.

Careful: the Bevel node is **only evaluated by Cycles**. In EEVEE it returns
the raw normal and the preview would show nothing, so enabling it switches the
view to Rendered + Cycles.
"""

import json

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import Operator, PropertyGroup, UIList

from .constants import (
    BEVEL_GROUP_KEY,
    BEVEL_MAT_PREFIX,
    BEVEL_ORIG_MATS_KEY,
    SHARP_ATTR,
    TOOK_STUDIO_KEY,
    UNIT_ITEMS,
    to_metres,
)
from .objects import resolve_targets, restore_object_materials
from .shading import mat_bevel_preview
from .viewport import apply_studio, area_key, capture_shading, read_backups, write_backups


def sharp_mask(ob, p):
    """Mask attribute to use for this object, or None.

    A mesh that never went through the Plasticity conversion has no such
    attribute, and the Attribute node would return 0 there -- no chamfer at
    all. Fall back to a uniform radius rather than produce nothing.
    """
    if not p.bevel_sharp_only:
        return None
    if ob.type != "MESH" or SHARP_ATTR not in ob.data.attributes:
        return None
    return SHARP_ATTR


def resolve_bevel(ob, p):
    """(radius in metres, samples, mask) for this object: its group, else the default."""
    mask = sharp_mask(ob, p)
    name = ob.get(BEVEL_GROUP_KEY, "")
    if name:
        for group in p.bevel_groups:
            if group.name == name:
                return to_metres(group.size, group.unit), group.samples, mask
    return to_metres(p.bevel_size, p.bevel_unit), p.bevel_samples, mask


def bevel_buckets(objs, p):
    """Group objects by bevel setting, so only one material per value is built."""
    buckets = {}
    for ob in objs:
        buckets.setdefault(resolve_bevel(ob, p), []).append(ob)
    return buckets


def group_members(context, group_name):
    return [ob for ob in context.scene.objects
            if ob.get(BEVEL_GROUP_KEY, "") == group_name]


# --- groups ----------------------------------------------------------------

class PBK_BevelGroup(PropertyGroup):
    name: StringProperty(name="Name", default="Group")
    size: FloatProperty(
        name="Size", default=1.0, min=0.0, soft_max=50.0, step=10, precision=2,
        description="Chamfer radius for the objects in this group, in the unit below",
        update=lambda self, context: refresh_bevel_preview(context))
    unit: EnumProperty(
        name="Unit", items=UNIT_ITEMS, default="MM",
        update=lambda self, context: refresh_bevel_preview(context))
    samples: IntProperty(
        name="Samples", default=8, min=2, max=32,
        update=lambda self, context: refresh_bevel_preview(context))


class PBK_UL_bevel_groups(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_prop):
        count = len(group_members(context, item.name))
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon="MOD_BEVEL")
        unit = next((u[1] for u in UNIT_ITEMS if u[0] == item.unit), "")
        row.label(text="{:g} {}".format(item.size, unit))
        row.label(text=str(count), icon="OBJECT_DATA")


class PBK_OT_bevel_group_add(Operator):
    bl_idname = "pbk.bevel_group_add"
    bl_label = "Add group"
    bl_description = "Create a bevel group with its own radius"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.pbk
        group = p.bevel_groups.add()
        existing = {g.name for g in p.bevel_groups}
        index = len(p.bevel_groups)
        while "Group {}".format(index) in existing:
            index += 1
        group.name = "Group {}".format(index)
        group.size = p.bevel_size
        group.unit = p.bevel_unit
        group.samples = p.bevel_samples
        p.bevel_group_index = len(p.bevel_groups) - 1
        return {"FINISHED"}


class PBK_OT_bevel_group_remove(Operator):
    bl_idname = "pbk.bevel_group_remove"
    bl_label = "Remove group"
    bl_description = "Delete the active group; its objects fall back to the default bevel"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        p = context.scene.pbk
        return 0 <= p.bevel_group_index < len(p.bevel_groups)

    def execute(self, context):
        p = context.scene.pbk
        name = p.bevel_groups[p.bevel_group_index].name
        for ob in group_members(context, name):
            del ob[BEVEL_GROUP_KEY]
        p.bevel_groups.remove(p.bevel_group_index)
        p.bevel_group_index = max(0, p.bevel_group_index - 1)
        refresh_bevel_preview(context)
        return {"FINISHED"}


class PBK_OT_bevel_group_assign(Operator):
    bl_idname = "pbk.bevel_group_assign"
    bl_label = "Assign selection"
    bl_description = "Put the selected objects into the active group"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        p = context.scene.pbk
        return 0 <= p.bevel_group_index < len(p.bevel_groups)

    def execute(self, context):
        p = context.scene.pbk
        name = p.bevel_groups[p.bevel_group_index].name
        objs = [ob for ob in context.selected_objects if ob.type == "MESH"]
        if not objs:
            self.report({"ERROR"}, "No mesh object selected")
            return {"CANCELLED"}
        for ob in objs:
            ob[BEVEL_GROUP_KEY] = name
        refresh_bevel_preview(context)
        self.report({"INFO"}, "{} object(s) in {}".format(len(objs), name))
        return {"FINISHED"}


class PBK_OT_bevel_group_clear(Operator):
    bl_idname = "pbk.bevel_group_clear"
    bl_label = "Remove selection"
    bl_description = "Put the selected objects back on the default bevel"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        count = 0
        for ob in context.selected_objects:
            if BEVEL_GROUP_KEY in ob:
                del ob[BEVEL_GROUP_KEY]
                count += 1
        refresh_bevel_preview(context)
        self.report({"INFO"}, "{} object(s) back to default".format(count))
        return {"FINISHED"}


class PBK_OT_bevel_group_select(Operator):
    bl_idname = "pbk.bevel_group_select"
    bl_label = "Select group"
    bl_description = "Select the objects of the active group in the viewport"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        p = context.scene.pbk
        return 0 <= p.bevel_group_index < len(p.bevel_groups)

    def execute(self, context):
        p = context.scene.pbk
        name = p.bevel_groups[p.bevel_group_index].name
        bpy.ops.object.select_all(action="DESELECT")
        members = group_members(context, name)
        for ob in members:
            ob.select_set(True)
        if members:
            context.view_layer.objects.active = members[0]
        self.report({"INFO"}, "{} object(s) selected".format(len(members)))
        return {"FINISHED"}


# --- chamfer preview on the high poly --------------------------------------

def bevel_preview_objects(context):
    """High poly objects currently showing the chamfer preview."""
    return [ob for ob in context.scene.objects if BEVEL_ORIG_MATS_KEY in ob and ob.type == "MESH"]


def is_bevel_preview_active(context, p):
    _, highs, _ = resolve_targets(context, p)
    return bool(highs) and all(BEVEL_ORIG_MATS_KEY in ob for ob in highs)


def apply_bevel_materials(context, highs, p):
    for (radius, samples, mask), objs in bevel_buckets(highs, p).items():
        mat = mat_bevel_preview(radius, samples, p.bevel_preview_roughness, mask)
        mat.name = "{}{:.6f}{}".format(BEVEL_MAT_PREFIX, radius,
                                       "_sharp" if mask else "")
        for ob in objs:
            if BEVEL_ORIG_MATS_KEY not in ob:
                ob[BEVEL_ORIG_MATS_KEY] = json.dumps(
                    [s.material.name if s.material else "" for s in ob.material_slots])
            if not ob.material_slots:
                ob.data.materials.append(mat)
            else:
                for slot in ob.material_slots:
                    slot.material = mat


def clear_bevel_materials(objs):
    for ob in objs:
        if BEVEL_ORIG_MATS_KEY in ob:
            restore_object_materials(ob, json.loads(ob[BEVEL_ORIG_MATS_KEY]))
            del ob[BEVEL_ORIG_MATS_KEY]
    for mat in list(bpy.data.materials):
        if mat.name.startswith(BEVEL_MAT_PREFIX) and mat.users == 0:
            bpy.data.materials.remove(mat)


def refresh_bevel_preview(context):
    """Rebuild the materials when the preview is running (called by sliders)."""
    p = context.scene.pbk
    active = bevel_preview_objects(context)
    if not active:
        return
    clear_bevel_materials(active)
    _, highs, _ = resolve_targets(context, p)
    if highs:
        apply_bevel_materials(context, highs, p)


class PBK_OT_bevel_preview(Operator):
    bl_idname = "pbk.bevel_preview"
    bl_label = "Show chamfers"
    bl_description = ("Show the raytraced chamfer on the high poly. Switches the view "
                      "to Rendered/Cycles: the Bevel node does not exist in EEVEE")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        p = scene.pbk
        active = bevel_preview_objects(context)

        if active:
            clear_bevel_materials(active)
            self._release_studio(context)
            self.report({"INFO"}, "Chamfer preview stopped")
            return {"FINISHED"}

        _, highs, err = resolve_targets(context, p)
        if err or not highs:
            self.report({"ERROR"}, err or "No high poly (collection or selection)")
            return {"CANCELLED"}

        apply_bevel_materials(context, highs, p)
        self._take_studio(context)
        self.report({"INFO"}, "{} object(s) in chamfer preview".format(len(highs)))
        return {"FINISHED"}

    # The Bevel node is only evaluated by Cycles: without switching the view to
    # Rendered the preview would show crisp edges and suggest the setting does
    # nothing at all.
    def _take_studio(self, context):
        scene = context.scene
        space = context.space_data
        if space is None or space.type != "VIEW_3D" or context.screen is None:
            return
        key = area_key(context.screen, context.area)
        data = read_backups(scene)
        if key not in data:
            data[key] = capture_shading(space, scene)
            write_backups(scene, data)
            scene[TOOK_STUDIO_KEY] = True
        scene.pbk.studio_mode = "RENDERED"
        apply_studio(space, scene, scene.pbk)

    def _release_studio(self, context):
        scene = context.scene
        if not scene.get(TOOK_STUDIO_KEY):
            return
        del scene[TOOK_STUDIO_KEY]
        if context.screen is None or context.area is None:
            return
        from .viewport import restore_shading
        key = area_key(context.screen, context.area)
        data = read_backups(scene)
        if key in data and context.space_data is not None:
            restore_shading(context.space_data, scene, data.pop(key))
            write_backups(scene, data)
