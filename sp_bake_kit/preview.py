"""Preview baked maps straight in the viewport, without going through Painter."""

import json

import bpy
from bpy.types import Operator

from .constants import ORIG_MATS_KEY, PREV_HIDE_KEY, PREVIEW_MAT
from .images import result_image
from .objects import resolve_targets, restore_object_materials
from .shading import build_preview_nodes


def shade_material_preview(context):
    """Nudge solid/wireframe 3D views into Material Preview."""
    if context.screen is None:  # running in background
        return
    for area in context.screen.areas:
        if area.type != "VIEW_3D":
            continue
        for space in area.spaces:
            if space.type == "VIEW_3D" and space.shading.type in {"SOLID", "WIREFRAME"}:
                space.shading.type = "MATERIAL"


def preview_prefix(context, p):
    low = p.low_object or context.active_object
    prefix = p.name_prefix.strip()
    if not prefix:
        prefix = low.name if low else ""
    return low, prefix


def refresh_preview(context, p):
    """Update the preview material when one already exists (called by the enum)."""
    mat = bpy.data.materials.get(PREVIEW_MAT)
    if mat is None:
        return
    _, prefix = preview_prefix(context, p)
    img, _ = result_image(bpy.path.abspath(p.output_dir), prefix, p.preview_map)
    if img is not None:
        build_preview_nodes(mat, img, p.preview_map, p.normal_format,
                            p.bevel_preview_roughness)


class PBK_OT_preview(Operator):
    bl_idname = "pbk.preview"
    bl_label = "Show in viewport"
    bl_description = ("Show the chosen map on the low poly. The normal map is lit, so "
                      "the chamfer is visible; every other map is shown flat")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.pbk
        low, prefix = preview_prefix(context, p)
        if low is None or low.type != "MESH":
            self.report({"ERROR"}, "No low poly mesh set")
            return {"CANCELLED"}

        out_dir = bpy.path.abspath(p.output_dir)
        img, path = result_image(out_dir, prefix, p.preview_map)
        if img is None:
            self.report({"ERROR"}, "Map missing, bake first: {}".format(path))
            return {"CANCELLED"}

        mat = bpy.data.materials.get(PREVIEW_MAT)
        if mat is None:
            mat = bpy.data.materials.new(PREVIEW_MAT)
        build_preview_nodes(mat, img, p.preview_map, p.normal_format,
                            p.bevel_preview_roughness)

        # Only remember the original materials on the first activation, or a
        # second click would record the preview material itself.
        if ORIG_MATS_KEY not in low:
            low[ORIG_MATS_KEY] = json.dumps(
                [s.material.name if s.material else "" for s in low.material_slots])
        if not low.material_slots:
            low.data.materials.append(mat)
        else:
            for slot in low.material_slots:
                slot.material = mat

        if p.preview_hide_high:
            _, highs, _ = resolve_targets(context, p)
            for ob in highs:
                if PREV_HIDE_KEY not in ob:
                    ob[PREV_HIDE_KEY] = ob.hide_get()
                ob.hide_set(True)

        shade_material_preview(context)
        self.report({"INFO"}, "Preview: {}".format(img.name))
        return {"FINISHED"}


class PBK_OT_preview_off(Operator):
    bl_idname = "pbk.preview_off"
    bl_label = "Stop preview"
    bl_description = "Restore the low poly materials and the high poly visibility"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.pbk
        low, _ = preview_prefix(context, p)

        if low is not None and ORIG_MATS_KEY in low:
            restore_object_materials(low, json.loads(low[ORIG_MATS_KEY]))
            del low[ORIG_MATS_KEY]

        for ob in context.scene.objects:
            if PREV_HIDE_KEY in ob:
                ob.hide_set(bool(ob[PREV_HIDE_KEY]))
                del ob[PREV_HIDE_KEY]

        mat = bpy.data.materials.get(PREVIEW_MAT)
        if mat is not None and mat.users == 0:
            bpy.data.materials.remove(mat)
        return {"FINISHED"}
