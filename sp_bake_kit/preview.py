"""Preview baked maps straight in the viewport, without going through Painter."""

import json

import bpy
from bpy.types import Operator

from .constants import ORIG_MATS_KEY, PREV_HIDE_KEY, PREVIEW_MAT
from .groups import known_highs
from .images import result_image
from .jobs import preview_sets
from .objects import restore_object_materials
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


def _preview_name(prefix):
    return "{}_{}".format(PREVIEW_MAT, prefix)


def _build_preview(p, prefix, create):
    """Preview material of one file set, or None."""
    name = _preview_name(prefix)
    mat = bpy.data.materials.get(name)
    img, _ = result_image(bpy.path.abspath(p.output_dir), prefix, p.preview_map)
    if img is None or (mat is None and not create):
        return None
    if mat is None:
        mat = bpy.data.materials.new(name)
    build_preview_nodes(mat, img, p.preview_map, p.normal_format,
                        p.bevel_preview_roughness)
    return mat


def refresh_preview(context, p):
    """Follow the map menu while previewing."""
    for prefix, _ in preview_sets(context, p):
        _build_preview(p, prefix, False)


def preview_active(context):
    return any(ORIG_MATS_KEY in ob for ob in context.scene.objects)


def _show_material(ob, mat):
    # Keep the originals from the first click
    if ORIG_MATS_KEY not in ob:
        ob[ORIG_MATS_KEY] = json.dumps(
            [s.material.name if s.material else "" for s in ob.material_slots])
    if not ob.material_slots:
        ob.data.materials.append(mat)
    for slot in ob.material_slots:
        slot.material = mat


class PBK_OT_preview(Operator):
    bl_idname = "pbk.preview"
    bl_label = "Show in viewport"
    bl_description = "Show the chosen map on the low polys"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.pbk
        count = 0
        for prefix, lows in preview_sets(context, p):
            mat = _build_preview(p, prefix, True)
            if mat is None:
                continue
            for ob in lows:
                _show_material(ob, mat)
            count += 1
        if not count:
            self.report({"ERROR"}, "Map missing, bake first")
            return {"CANCELLED"}

        if p.preview_hide_high:
            for ob in known_highs(context, p):
                if ob.name not in context.view_layer.objects:
                    continue
                if PREV_HIDE_KEY not in ob:
                    ob[PREV_HIDE_KEY] = ob.hide_get()
                ob.hide_set(True)

        shade_material_preview(context)
        self.report({"INFO"}, "{} set(s) shown".format(count))
        return {"FINISHED"}


class PBK_OT_preview_off(Operator):
    bl_idname = "pbk.preview_off"
    bl_label = "Stop preview"
    bl_description = "Restore the low poly materials and the high poly visibility"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        for ob in context.scene.objects:
            if ORIG_MATS_KEY in ob:
                restore_object_materials(ob, json.loads(ob[ORIG_MATS_KEY]))
                del ob[ORIG_MATS_KEY]
            if PREV_HIDE_KEY in ob:
                if ob.name in context.view_layer.objects:
                    ob.hide_set(bool(ob[PREV_HIDE_KEY]))
                del ob[PREV_HIDE_KEY]

        for mat in list(bpy.data.materials):
            if mat.name.startswith(PREVIEW_MAT) and mat.users == 0:
                bpy.data.materials.remove(mat)
        return {"FINISHED"}
