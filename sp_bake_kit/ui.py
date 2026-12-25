"""Scene properties and sidebar panel.

Layout follows plasticity-retop: one panel, a row of icon tabs, and
collapsible sections inside each tab.
"""

import os

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import Panel, PropertyGroup

from .bevel import (
    PBK_BevelGroup,
    bevel_buckets,
    is_bevel_preview_active,
    refresh_bevel_preview,
)
from .constants import (
    BAKE_GROUP_KEY,
    BAKE_ROLE_KEY,
    CONVERTED_KEY,
    MAP_DEFS,
    ORIG_MATS_KEY,
    SHARP_ATTR,
    SUGGEST_KEY,
    SUGGEST_SHARE_KEY,
    UNIT_ITEMS,
    VERSION,
)
from .groups import (
    MISSING,
    PBK_BakeGroup,
    active_group,
    bake_targets,
    find_group,
    group_objects,
    pending_highs,
)
from .images import map_path
from .objects import resolve_targets
from .parts import PBK_Part, free_lows, part_lows
from .preview import preview_prefix, refresh_preview
from .viewport import gpu_available, hdri_items, is_studio_active, refresh_studio


MAX_PENDING_ROWS = 20


def _section(layout, p, prop_name, label, icon="NONE"):
    """Collapsible section header. Returns the body when open, else None."""
    box = layout.box()
    header = box.row(align=True)
    header.prop(p, prop_name, text="", emboss=False,
                icon="TRIA_DOWN" if getattr(p, prop_name) else "TRIA_RIGHT")
    header.label(text=label, icon=icon)
    return box if getattr(p, prop_name) else None


def _draw_size(layout, owner, size_prop="bevel_size", unit_prop="bevel_unit"):
    """Size slider plus its unit, side by side.

    A chamfer on a centimetre-scale part is a fraction of a millimetre. As a
    raw Blender length the slider is impossible to aim; picking the unit keeps
    the number in a range a hand can drag.
    """
    row = layout.row(align=True)
    row.prop(owner, size_prop, text="Radius")
    row.prop(owner, unit_prop, text="")


def _draw_hdri(layout, p):
    """HDRI controls, shown wherever a chamfer is being judged."""
    col = layout.column(align=True)
    col.prop(p, "studio_hdri", text="")
    row = col.row(align=True)
    row.prop(p, "studio_rotation", text="Rot")
    row.prop(p, "studio_intensity", text="Power")


# --- Properties ------------------------------------------------------------

class PBK_Props(PropertyGroup):
    # --- tabs and sections (layout only) ---
    ui_tab: EnumProperty(
        name="Tab",
        items=[
            ("BEVEL", "Bevel", "Raytraced chamfer on the high poly and its groups",
             "MOD_BEVEL", 0),
            ("GROUPS", "Groups", "Which high polys go with which low polys",
             "OUTLINER_OB_GROUP_INSTANCE", 4),
            ("PARTS", "Parts", "Low polys sharing one material and texture set",
             "MATERIAL", 5),
            ("BAKE", "Bake", "Low poly, maps to produce and projection",
             "RENDER_STILL", 1),
            ("VIEW", "Preview", "Look at the baked maps and light the scene",
             "SHADING_RENDERED", 2),
            ("OUTPUT", "Output", "Folder, naming and produced files",
             "OUTLINER_COLLECTION", 3),
        ],
        default="BEVEL")

    show_bevel_source: BoolProperty(name="High poly", default=True)
    show_plasticity: BoolProperty(name="Plasticity source", default=True)
    show_bevel_default: BoolProperty(name="Default bevel", default=True)
    show_bevel_groups: BoolProperty(name="Groups", default=True)
    show_bevel_preview: BoolProperty(name="Preview", default=True)
    show_groups_source: BoolProperty(name="Collections", default=True)
    show_groups_list: BoolProperty(name="Bake groups", default=True)
    show_groups_pending: BoolProperty(name="High without low", default=True)
    show_bake_target: BoolProperty(name="Low poly", default=True)
    show_bake_maps: BoolProperty(name="Maps", default=True)
    show_bake_projection: BoolProperty(name="Projection", default=False)
    show_bake_quality: BoolProperty(name="Quality", default=False)
    show_bake_format: BoolProperty(name="Format", default=False)
    show_view_maps: BoolProperty(name="Map preview", default=True)
    show_view_studio: BoolProperty(name="Studio lighting", default=True)
    show_output_files: BoolProperty(name="Files", default=True)

    # --- objects ---
    low_object: PointerProperty(
        name="Low poly", type=bpy.types.Object,
        poll=lambda self, ob: ob.type == "MESH")
    high_collection: PointerProperty(
        name="High poly", type=bpy.types.Collection,
        description="High poly collection; empty means the selected objects")

    low_collection: PointerProperty(
        name="Low poly", type=bpy.types.Collection,
        description="Collection with the low polys; may stay empty")

    # --- bake groups ---
    bake_groups: CollectionProperty(type=PBK_BakeGroup)
    bake_group_index: IntProperty(name="Active group", default=0)
    bake_group_next: IntProperty(default=0)

    # --- parts ---
    parts: CollectionProperty(type=PBK_Part)
    part_next: IntProperty(default=0)

    # --- raytraced chamfer ---
    bevel_size: FloatProperty(
        name="Radius", default=1.0, min=0.0, soft_max=50.0, step=10, precision=2,
        description="Chamfer radius added by the Bevel node, in the unit beside it "
                    "(0 disables it)",
        update=lambda self, context: refresh_bevel_preview(context))
    bevel_unit: EnumProperty(
        name="Unit", items=UNIT_ITEMS, default="MM",
        description="Unit the radius is expressed in",
        update=lambda self, context: refresh_bevel_preview(context))
    bevel_samples: IntProperty(
        name="Samples", default=8, min=2, max=32,
        update=lambda self, context: refresh_bevel_preview(context))
    bevel_sharp_only: BoolProperty(
        name="Sharp edges only", default=True,
        description="Chamfer only the edges marked sharp by the Plasticity conversion; "
                    "an object without that attribute keeps a uniform radius",
        update=lambda self, context: refresh_bevel_preview(context))
    bevel_groups: CollectionProperty(type=PBK_BevelGroup)
    bevel_group_index: IntProperty(name="Active group", default=0)
    bevel_preview_roughness: FloatProperty(
        name="Roughness", default=0.5, min=0.0, max=1.0,
        description="Look of the preview material only, never baked. Lower is shinier",
        update=lambda self, context: refresh_bevel_preview(context))

    # --- Plasticity conversion ---
    plasticity_sharp_angle: FloatProperty(
        name="Sharp angle", default=0.5236, min=0.0, max=3.14159, subtype="ANGLE",
        description="Past this angle between two welded faces the edge is sharp. "
                    "30 degrees separates a tangent junction from a CAD edge well")
    plasticity_keep_normals: BoolProperty(
        name="Keep Plasticity normals", default=True,
        description="The bridge's normals are analytic, better than anything Blender "
                    "would recompute after welding")

    # --- bake ---
    resolution: EnumProperty(
        name="Resolution",
        items=[("512", "512", ""), ("1024", "1K", ""), ("2048", "2K", ""),
               ("4096", "4K", ""), ("8192", "8K", "")],
        default="2048")
    device: EnumProperty(
        name="Device", items=[("GPU", "GPU", ""), ("CPU", "CPU", "")], default="GPU",
        description="Used both for the bake and for the Rendered preview")
    bake_denoise: BoolProperty(
        name="Denoise AO / Thickness", default=True,
        description="Only those two maps are noisy; the others are baked at 1 sample "
                    "and a denoiser would damage them")
    margin: IntProperty(name="Margin", default=16, min=0, max=64)

    cage_extrusion: FloatProperty(
        name="Extrusion", default=0.02, min=0.0, soft_max=1.0, unit="LENGTH",
        description="How far the low poly is inflated before rays are cast")
    max_ray_distance: FloatProperty(
        name="Max ray dist", default=0.0, min=0.0, soft_max=1.0, unit="LENGTH",
        description="0 means unlimited")
    cage_object: PointerProperty(
        name="Cage", type=bpy.types.Object,
        poll=lambda self, ob: ob.type == "MESH")

    normal_format: EnumProperty(
        name="Format", items=[("OPENGL", "OpenGL (+Y)", ""), ("DIRECTX", "DirectX (-Y)", "")],
        default="OPENGL")
    yup: BoolProperty(
        name="Y-up (Painter)", default=True,
        description="Convert World normal and Position from Blender Z-up to Painter Y-up")

    ao_distance: FloatProperty(name="AO distance", default=0.5, min=0.0, unit="LENGTH")
    ao_samples: IntProperty(name="AO samples", default=16, min=1, max=128)
    occlusion_scene_samples: IntProperty(
        name="Scene samples", default=32, min=1, max=512,
        description="Cycles samples for AO and Thickness, to cut the noise")
    thickness_distance: FloatProperty(name="Thickness distance", default=0.5, min=0.0,
                                      unit="LENGTH")
    thickness_invert: BoolProperty(
        name="Invert thickness", default=False,
        description="By default thick areas are dark and thin areas white")

    curvature_intensity: FloatProperty(name="Intensity", default=1.0, min=0.05, max=10.0)

    id_source: EnumProperty(
        name="ID source",
        items=[
            ("PLASTICITY", "Plasticity groups", "mesh['groups'] / mesh['face_ids']"),
            ("COLOR_ATTR", "Vertex colors", "An existing colour attribute"),
            ("MATERIAL", "Materials", ""),
            ("OBJECT", "Objects", ""),
        ],
        default="PLASTICITY")
    id_attribute: StringProperty(name="Attribute", default="Col")

    # --- map preview ---
    preview_map: EnumProperty(
        name="Preview",
        items=[(m[0], m[1], "") for m in MAP_DEFS],
        default="normal",
        update=lambda self, context: refresh_preview(context, self))
    preview_hide_high: BoolProperty(
        name="Hide high poly", default=True,
        description="Hide the high poly during the preview, to judge the low poly alone")

    # --- studio lighting ---
    studio_mode: EnumProperty(
        name="Mode",
        items=[("MATERIAL", "Material preview", "EEVEE, fast; the Bevel node is ignored"),
               ("RENDERED", "Rendered (Cycles)", "Raytraced: the only mode showing the bevel")],
        default="MATERIAL",
        update=lambda self, context: refresh_studio(context, self))
    studio_hdri: EnumProperty(
        name="HDRI", items=hdri_items,
        description="Built-in HDRI, no world added to the scene",
        update=lambda self, context: refresh_studio(context, self))
    studio_rotation: FloatProperty(
        name="Rotation", default=0.0, subtype="ANGLE",
        description="Turn the HDRI: moving the light is what reveals a chamfer",
        update=lambda self, context: refresh_studio(context, self))
    studio_intensity: FloatProperty(
        name="Power", default=1.0, min=0.0, soft_max=5.0,
        update=lambda self, context: refresh_studio(context, self))
    studio_denoise: BoolProperty(
        name="Denoise viewport", default=True,
        description="Needed to judge a chamfer while orbiting the model",
        update=lambda self, context: refresh_studio(context, self))
    studio_background: BoolProperty(
        name="Show HDRI background", default=False,
        description="Off keeps a neutral backdrop, where the silhouette reads better",
        update=lambda self, context: refresh_studio(context, self))

    # --- output ---
    output_dir: StringProperty(name="Folder", subtype="DIR_PATH")
    name_prefix: StringProperty(
        name="Prefix", default="",
        description="Empty means the low poly name")

    map_normal: BoolProperty(name="Normal", default=True)
    map_wsnormal: BoolProperty(name="World space normal", default=True)
    map_id: BoolProperty(name="ID", default=True)
    map_ao: BoolProperty(name="Ambient occlusion", default=True)
    map_curvature: BoolProperty(name="Curvature", default=True)
    map_position: BoolProperty(name="Position", default=True)
    map_thickness: BoolProperty(name="Thickness", default=True)


# --- Bevel tab -------------------------------------------------------------

def _draw_tab_bevel(layout, context, p):
    _, highs, _ = resolve_targets(context, p)

    body = _section(layout, p, "show_bevel_source", "High poly",
                    icon="OUTLINER_COLLECTION")
    if body:
        col = body.column()
        col.prop(p, "high_collection", text="")
        if p.high_collection is None:
            col.label(text="Empty: the selected objects are used", icon="INFO")
        col.label(text="{} high poly object(s)".format(len(highs)),
                  icon="MESH_DATA" if highs else "ERROR")

    body = _section(layout, p, "show_plasticity", "Plasticity source", icon="MOD_REMESH")
    if body:
        body.label(text="The bridge tessellates each face apart:", icon="INFO")
        body.label(text="patches are unwelded, with no sharp edges", icon="BLANK1")
        col = body.column(align=True)
        col.prop(p, "plasticity_sharp_angle")
        col.prop(p, "plasticity_keep_normals")
        body.operator("pbk.plasticity_convert", icon="MOD_REMESH")
        if p.high_collection is not None and p.high_collection.get(CONVERTED_KEY):
            body.label(text="Converted collection, ready to bake", icon="CHECKMARK")
        else:
            body.label(text="Run once, not on every bake", icon="INFO")

    body = _section(layout, p, "show_bevel_default", "Default bevel", icon="MOD_BEVEL")
    if body:
        _draw_size(body, p)
        body.prop(p, "bevel_samples")
        body.prop(p, "bevel_sharp_only")
        if p.bevel_sharp_only and highs:
            without = [ob for ob in highs
                       if ob.type == "MESH" and SHARP_ATTR not in ob.data.attributes]
            if without:
                body.label(text="{} object(s) with no marked edges".format(len(without)),
                           icon="ERROR")
                body.label(text="they keep a uniform radius", icon="BLANK1")
        body.label(text="Applies to every object without a group", icon="INFO")
        body.label(text="Keep it under the smallest real fillet", icon="INFO")

    body = _section(layout, p, "show_bevel_groups", "Groups", icon="GROUP_VERTEX")
    if body:
        row = body.row()
        row.template_list("PBK_UL_bevel_groups", "", p, "bevel_groups",
                          p, "bevel_group_index", rows=3)
        side = row.column(align=True)
        side.operator("pbk.bevel_group_add", text="", icon="ADD")
        side.operator("pbk.bevel_group_remove", text="", icon="REMOVE")

        if 0 <= p.bevel_group_index < len(p.bevel_groups):
            group = p.bevel_groups[p.bevel_group_index]
            _draw_size(body, group, "size", "unit")
            body.prop(group, "samples")
            row = body.row(align=True)
            row.operator("pbk.bevel_group_assign", text="Assign", icon="ADD")
            row.operator("pbk.bevel_group_clear", text="Remove", icon="REMOVE")
            body.operator("pbk.bevel_group_select", text="Select group",
                          icon="RESTRICT_SELECT_OFF")
        else:
            body.label(text="A different radius for some objects", icon="INFO")

    body = _section(layout, p, "show_bevel_preview", "Preview", icon="SHADING_RENDERED")
    if body:
        active = is_bevel_preview_active(context, p)
        body.operator("pbk.bevel_preview",
                      text="Stop preview" if active else "Show chamfers",
                      icon="HIDE_OFF", depress=active)
        body.prop(p, "bevel_preview_roughness")
        # The HDRI lives here too: turning the light is how a chamfer is judged,
        # and having to leave the tab mid-adjustment would fight the workflow.
        _draw_hdri(body, p)
        body.label(text="Turning the HDRI reveals the edges", icon="INFO")
        body.label(text="Switches the view to Rendered/Cycles", icon="INFO")
        body.label(text="EEVEE ignores the Bevel node", icon="INFO")


# --- Groups tab ------------------------------------------------------------

def _draw_pending(body, p, waiting):
    body.label(text="Bake is blocked until each has a low", icon="INFO")
    for ob in waiting[:MAX_PENDING_ROWS]:
        box = body.box().column(align=True)
        box.operator("pbk.bake_pending_select", text=ob.name,
                     icon="RESTRICT_SELECT_OFF").object_name = ob.name
        missing = ob.get(BAKE_ROLE_KEY) == MISSING
        if missing:
            box.label(text="Model its low, then Fill groups", icon="ERROR")
        else:
            box.label(text="Does another low cover it?", icon="QUESTION")
        index = find_group(p, ob[SUGGEST_KEY])
        if index >= 0:
            box.operator("pbk.bake_pending_accept", icon="CHECKMARK",
                         text="Yes: {} ({:.0%})".format(
                             p.bake_groups[index].name,
                             ob[SUGGEST_SHARE_KEY])).object_name = ob.name
        row = box.row(align=True)
        row.operator("pbk.bake_pending_choose", text="Yes: other...",
                     icon="VIEWZOOM").object_name = ob.name
        row.operator("pbk.bake_pending_missing", text="No: not modelled",
                     icon="X", depress=missing).object_name = ob.name
    if len(waiting) > MAX_PENDING_ROWS:
        body.label(text="{} more".format(len(waiting) - MAX_PENDING_ROWS))


def _draw_tab_groups(layout, context, p):
    body = _section(layout, p, "show_groups_source", "Collections",
                    icon="OUTLINER_COLLECTION")
    if body:
        col = body.column(align=True)
        col.prop(p, "high_collection", text="High")
        col.prop(p, "low_collection", text="Low")
        body.operator("pbk.bake_groups_fill", icon="AUTO")

    body = _section(layout, p, "show_groups_list", "Bake groups", icon="GROUP")
    if body:
        row = body.row()
        row.template_list("PBK_UL_bake_groups", "", p, "bake_groups",
                          p, "bake_group_index", rows=6)
        side = row.column(align=True)
        side.operator("pbk.bake_group_add", text="", icon="ADD")
        side.operator("pbk.bake_group_remove", text="", icon="REMOVE")
        side.operator("pbk.bake_group_find", text="", icon="VIEWZOOM")

        group = active_group(p)
        if group is not None:
            row = body.row(align=True)
            row.operator("pbk.bake_group_assign", text="Add as high").role = "HIGH"
            row.operator("pbk.bake_group_assign", text="Add as low").role = "LOW"
            row = body.row(align=True)
            row.operator("pbk.bake_group_select", icon="RESTRICT_SELECT_OFF")
            row.operator("pbk.bake_group_clear", icon="REMOVE")
            col = body.column(align=True)
            highs, lows = group_objects(context.scene, group.uid)
            for ob in highs:
                col.label(text="High: {}".format(ob.name), icon="MESH_ICOSPHERE")
            for ob in lows:
                col.label(text="Low: {}".format(ob.name), icon="MESH_CUBE")

    waiting = pending_highs(context.scene)
    if waiting:
        body = _section(layout, p, "show_groups_pending",
                        "{} high without low".format(len(waiting)), icon="ERROR")
        if body:
            _draw_pending(body, p, waiting)


# --- Parts tab -------------------------------------------------------------

def _draw_tab_parts(layout, context, p):
    layout.operator("pbk.parts_fill", icon="AUTO")
    for part in p.parts:
        col = layout.box().column(align=True)
        row = col.row(align=True)
        swatch = row.row(align=True)
        swatch.scale_x = 0.3
        swatch.prop(part, "color", text="")
        row.prop(part, "name", text="")
        row.operator("pbk.part_remove", text="", icon="X").uid = part.uid
        row = col.row(align=True)
        row.operator("pbk.part_assign", text="Assign", icon="ADD").uid = part.uid
        row.operator("pbk.part_select", icon="RESTRICT_SELECT_OFF",
                     text="{} low".format(len(part_lows(context.scene, part.uid)))
                     ).uid = part.uid
        row.operator("pbk.part_unwrap", text="UVs", icon="UV").uid = part.uid
    row = layout.row(align=True)
    row.operator("pbk.part_add", text="New part...", icon="ADD")
    row.operator("pbk.part_clear", icon="REMOVE")
    left = len(free_lows(context.scene, p))
    if left:
        layout.operator("pbk.parts_free", icon="ERROR",
                        text="{} low without part".format(left))


# --- Bake tab --------------------------------------------------------------

def _draw_tab_bake(layout, context, p):
    body = _section(layout, p, "show_bake_target", "Low poly", icon="MESH_DATA")
    if body:
        body.prop(p, "low_object", text="")
        low = p.low_object or context.active_object
        if low is not None and low.type == "MESH" and not low.data.uv_layers:
            warn = body.column()
            warn.alert = True
            warn.label(text="The low poly has no UV map", icon="ERROR")

    body = _section(layout, p, "show_bake_maps", "Maps", icon="TEXTURE")
    if body:
        col = body.column(align=True)
        for entry in MAP_DEFS:
            col.prop(p, "map_" + entry[0], text=entry[1])

    body = _section(layout, p, "show_bake_projection", "Projection", icon="MOD_SHRINKWRAP")
    if body:
        col = body.column(align=True)
        col.prop(p, "cage_extrusion")
        col.prop(p, "max_ray_distance")
        body.prop(p, "cage_object")
        body.label(text="Raise extrusion if the high poly is missed", icon="INFO")

    body = _section(layout, p, "show_bake_quality", "Quality", icon="PREFERENCES")
    if body:
        col = body.column(align=True)
        col.prop(p, "resolution")
        col.prop(p, "device")
        col.prop(p, "margin")
        body.prop(p, "bake_denoise")
        if p.device == "GPU" and not gpu_available(context):
            warn = body.column()
            warn.alert = True
            warn.label(text="No Cycles GPU configured", icon="ERROR")
            warn.label(text="Preferences > System > Cycles", icon="BLANK1")
        if p.map_ao or p.map_thickness:
            body.separator()
            sub = body.column(align=True)
            sub.prop(p, "ao_samples")
            sub.prop(p, "occlusion_scene_samples")
            if p.map_ao:
                sub.prop(p, "ao_distance")
            if p.map_thickness:
                sub.prop(p, "thickness_distance")
                sub.prop(p, "thickness_invert")
            body.label(text="Only AO and Thickness are noisy", icon="INFO")

    body = _section(layout, p, "show_bake_format", "Format", icon="IMAGE_DATA")
    if body:
        body.prop(p, "normal_format")
        body.prop(p, "yup")
        if p.map_curvature:
            body.prop(p, "curvature_intensity")
        if p.map_id:
            body.separator()
            body.prop(p, "id_source")
            if p.id_source == "COLOR_ATTR":
                body.prop(p, "id_attribute")


# --- Preview tab -----------------------------------------------------------

def _draw_tab_view(layout, context, p):
    body = _section(layout, p, "show_view_maps", "Map preview", icon="IMAGE_DATA")
    if body:
        low, prefix = preview_prefix(context, p)
        path = map_path(bpy.path.abspath(p.output_dir), prefix, p.preview_map) \
            if p.output_dir else ""
        body.prop(p, "preview_map", text="")
        body.prop(p, "preview_hide_high")
        if path and not os.path.exists(path):
            body.label(text="Not baked yet", icon="ERROR")
        row = body.row(align=True)
        row.operator("pbk.preview", icon="HIDE_OFF")
        if low is not None and ORIG_MATS_KEY in low:
            row.operator("pbk.preview_off", text="", icon="X")
        body.label(text="The normal map is shown lit", icon="INFO")

    body = _section(layout, p, "show_view_studio", "Studio lighting", icon="LIGHT")
    if body:
        active = is_studio_active(context)
        body.prop(p, "studio_mode", text="")
        _draw_hdri(body, p)
        body.prop(p, "studio_denoise")
        body.prop(p, "studio_background")
        body.operator("pbk.studio",
                      text="Back to previous shading" if active else "Studio HDRI lighting",
                      icon="SHADING_RENDERED", depress=active)
        body.label(text="Built-in HDRI, no world added", icon="INFO")


# --- Output tab ------------------------------------------------------------

def _draw_tab_output(layout, context, p):
    body = _section(layout, p, "show_output_files", "Files", icon="FILE_FOLDER")
    if body:
        body.prop(p, "output_dir", text="")
        body.prop(p, "name_prefix")
        _, prefix = preview_prefix(context, p)
        if not p.output_dir:
            body.label(text="Set an output folder", icon="ERROR")
            return
        out_dir = bpy.path.abspath(p.output_dir)
        col = body.column(align=True)
        for entry in MAP_DEFS:
            if not getattr(p, "map_" + entry[0]):
                continue
            path = map_path(out_dir, prefix, entry[0])
            col.label(text=os.path.basename(path),
                      icon="CHECKMARK" if os.path.exists(path) else "BLANK1")


# --- Panel -----------------------------------------------------------------

class PBK_PT_panel(Panel):
    bl_label = "SP Bake"
    bl_idname = "PBK_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SP Bake"

    def draw(self, context):
        layout = self.layout
        p = context.scene.pbk

        layout.label(text="v{}.{}.{}".format(*VERSION), icon="EXPERIMENTAL")

        # Always on: without it there is no telling what the Bake button will
        # work on, and that is the first thing to go wrong.
        low, highs, _ = bake_targets(context, p)
        info = layout.box().column(align=True)
        info.label(text="High: {} object(s)".format(len(highs)),
                   icon="MESH_DATA" if highs else "ERROR")
        info.label(text="Low: {}".format(low.name if low else "none"),
                   icon="MESH_DATA" if low else "ERROR")
        index = find_group(p, low.get(BAKE_GROUP_KEY)) if low else -1
        if index >= 0 and low.get(BAKE_ROLE_KEY) == "LOW":
            info.label(text="Group: {}".format(p.bake_groups[index].name), icon="GROUP")
        buckets = bevel_buckets(highs, p) if highs else {}
        if len(buckets) > 1:
            info.label(text="{} bevel settings".format(len(buckets)), icon="MOD_BEVEL")

        layout.separator()
        row = layout.row(align=True)
        row.scale_x = 1.4
        row.scale_y = 1.4
        row.prop(p, "ui_tab", expand=True, icon_only=True)

        tab = p.ui_tab
        if tab == "BEVEL":
            _draw_tab_bevel(layout, context, p)
        elif tab == "GROUPS":
            _draw_tab_groups(layout, context, p)
        elif tab == "PARTS":
            _draw_tab_parts(layout, context, p)
        elif tab == "BAKE":
            _draw_tab_bake(layout, context, p)
        elif tab == "VIEW":
            _draw_tab_view(layout, context, p)
        elif tab == "OUTPUT":
            _draw_tab_output(layout, context, p)

        # The bake button never moves into a tab: it is the panel's action, and
        # hunting for it would be absurd.
        layout.separator()
        row = layout.row()
        row.scale_y = 1.5
        row.operator("pbk.bake", icon="RENDER_STILL")
