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
    is_bevel_preview_active,
    refresh_bevel_preview,
)
from .constants import (
    BAKE_GROUP_KEY,
    BAKE_ROLE_KEY,
    CONVERTED_KEY,
    MAP_DEFS,
    RESOLUTION_ITEMS,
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
    known_highs,
    pending_highs,
)
from .icons import logo_icon
from .images import map_path
from .jobs import part_prefix, preview_sets
from .parts import PBK_Part, free_lows, part_lows, scene_lows
from .preview import preview_active, refresh_preview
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


_tabs = []


def _tab_items(self, context):
    # Blender needs the list kept alive
    _tabs[:] = [
        ("INPUT", "Input", "Low polys, high polys, groups and materials", "IMPORT", 0),
        ("BEVEL", "Bevel", "Rounded edges added by the bake", "MOD_BEVEL", 1),
        ("MAPS", "Maps", "Maps to produce, their size and folder", logo_icon(), 2),
    ]
    return _tabs


# --- Properties ------------------------------------------------------------

class PBK_Props(PropertyGroup):
    # --- tabs and sections (layout only) ---
    tab: EnumProperty(
        name="Tab",
        items=_tab_items,
        default=0)

    show_input_meshes: BoolProperty(name="Meshes", default=True)
    show_input_plasticity: BoolProperty(name="Plasticity", default=False)
    show_input_groups: BoolProperty(name="Bake groups", default=True)
    show_input_pending: BoolProperty(name="High without low", default=True)
    show_input_materials: BoolProperty(name="Materials", default=True)
    show_bevel_default: BoolProperty(name="Default bevel", default=True)
    show_bevel_groups: BoolProperty(name="Special radius", default=True)
    show_bevel_preview: BoolProperty(name="Preview", default=True)
    show_maps_list: BoolProperty(name="Maps", default=True)
    show_maps_size: BoolProperty(name="Resolution", default=True)
    show_maps_output: BoolProperty(name="Output", default=True)
    show_maps_projection: BoolProperty(name="Projection", default=False)
    show_maps_quality: BoolProperty(name="Quality", default=False)
    show_maps_preview: BoolProperty(name="Preview", default=False)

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
        name="Resolution", items=RESOLUTION_ITEMS, default="2048",
        description="Size of the maps")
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
        description="Added before each file name; may stay empty")

    map_normal: BoolProperty(name="Normal", default=True)
    map_wsnormal: BoolProperty(name="World space normal", default=True)
    map_id: BoolProperty(name="ID", default=True)
    map_ao: BoolProperty(name="Ambient occlusion", default=True)
    map_curvature: BoolProperty(name="Curvature", default=True)
    map_position: BoolProperty(name="Position", default=True)
    map_thickness: BoolProperty(name="Thickness", default=True)


# --- Input tab -------------------------------------------------------------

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


def _draw_groups(body, context, p):
    body.operator("pbk.bake_groups_fill", icon="AUTO")
    row = body.row()
    row.template_list("PBK_UL_bake_groups", "", p, "bake_groups",
                      p, "bake_group_index", rows=5)
    side = row.column(align=True)
    side.operator("pbk.bake_group_add", text="", icon="ADD")
    side.operator("pbk.bake_group_remove", text="", icon="REMOVE")
    side.operator("pbk.bake_group_find", text="", icon="VIEWZOOM")

    group = active_group(p)
    if group is None:
        return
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


def _draw_materials(body, context, p):
    body.operator("pbk.parts_fill", icon="AUTO")
    for part in p.parts:
        col = body.box().column(align=True)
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
    row = body.row(align=True)
    row.operator("pbk.part_add", text="New material...", icon="ADD")
    row.operator("pbk.part_clear", icon="REMOVE")
    left = len(free_lows(context.scene, p))
    if left:
        body.operator("pbk.parts_free", icon="ERROR",
                      text="{} low without material".format(left))


def _draw_tab_input(layout, context, p):
    body = _section(layout, p, "show_input_meshes", "Meshes", icon="MESH_DATA")
    if body:
        col = body.column(align=True)
        col.prop(p, "high_collection", text="High")
        col.prop(p, "low_collection", text="Low")
        if not p.parts:
            body.prop(p, "low_object", text="Single low")

    body = _section(layout, p, "show_input_plasticity", "Plasticity", icon="MOD_REMESH")
    if body:
        if p.high_collection is not None and p.high_collection.get(CONVERTED_KEY):
            body.label(text="High collection already converted", icon="CHECKMARK")
        else:
            body.label(text="Joins the faces of Plasticity meshes", icon="INFO")
            col = body.column(align=True)
            col.prop(p, "plasticity_sharp_angle")
            col.prop(p, "plasticity_keep_normals")
            body.operator("pbk.plasticity_convert", icon="MOD_REMESH")

    body = _section(layout, p, "show_input_groups", "Bake groups", icon="GROUP")
    if body:
        _draw_groups(body, context, p)

    waiting = pending_highs(context.scene)
    if waiting:
        body = _section(layout, p, "show_input_pending",
                        "{} high without low".format(len(waiting)), icon="ERROR")
        if body:
            _draw_pending(body, p, waiting)

    body = _section(layout, p, "show_input_materials", "Materials", icon="MATERIAL")
    if body:
        _draw_materials(body, context, p)


# --- Bevel tab -------------------------------------------------------------

def _draw_tab_bevel(layout, context, p):
    highs = known_highs(context, p)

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

    body = _section(layout, p, "show_bevel_groups", "Special radius", icon="GROUP_VERTEX")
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


# --- Maps tab --------------------------------------------------------------

def _draw_map_list(body, p):
    col = body.column(align=True)
    for entry in MAP_DEFS:
        col.prop(p, "map_" + entry[0], text=entry[1])
    if p.map_normal:
        body.prop(p, "normal_format", text="Normal")
    if p.map_wsnormal or p.map_position:
        body.prop(p, "yup")
    if p.map_curvature:
        body.prop(p, "curvature_intensity", text="Curvature")
    if p.map_id:
        body.prop(p, "id_source", text="ID from")
        if p.id_source == "COLOR_ATTR":
            body.prop(p, "id_attribute")


def _draw_resolutions(body, p):
    if not p.parts:
        body.prop(p, "resolution")
        return
    col = body.column(align=True)
    for part in p.parts:
        row = col.row(align=True)
        row.prop(part, "bake", text=part.name)
        size = row.row(align=True)
        size.enabled = part.bake
        size.prop(part, "resolution", text="")


def _draw_output(body, context, p):
    body.prop(p, "output_dir", text="")
    body.prop(p, "name_prefix")
    if not p.output_dir:
        body.label(text="Set an output folder", icon="ERROR")
        return
    out_dir = bpy.path.abspath(p.output_dir)
    keys = [entry[0] for entry in MAP_DEFS if getattr(p, "map_" + entry[0])]
    baked = {part_prefix(p, part) for part in p.parts if part.bake}
    col = body.column(align=True)
    for prefix, _ in preview_sets(context, p):
        if p.parts and prefix not in baked:
            continue
        done = sum(os.path.exists(map_path(out_dir, prefix, key)) for key in keys)
        col.label(text="{}: {} of {} files".format(prefix, done, len(keys)),
                  icon="CHECKMARK" if keys and done == len(keys) else "BLANK1")


def _draw_projection(body, p):
    col = body.column(align=True)
    col.prop(p, "cage_extrusion")
    col.prop(p, "max_ray_distance")
    if not p.parts:
        body.prop(p, "cage_object")
    body.label(text="Raise extrusion if the high poly is missed", icon="INFO")


def _draw_quality(body, context, p):
    col = body.column(align=True)
    col.prop(p, "device")
    col.prop(p, "margin")
    if p.device == "GPU" and not gpu_available(context):
        warn = body.column()
        warn.alert = True
        warn.label(text="No Cycles GPU configured", icon="ERROR")
        warn.label(text="Preferences > System > Cycles", icon="BLANK1")
    if p.map_ao or p.map_thickness:
        body.prop(p, "bake_denoise")
        sub = body.column(align=True)
        sub.prop(p, "ao_samples")
        sub.prop(p, "occlusion_scene_samples")
        if p.map_ao:
            sub.prop(p, "ao_distance")
        if p.map_thickness:
            sub.prop(p, "thickness_distance")
            sub.prop(p, "thickness_invert")


def _draw_preview(body, context, p):
    body.prop(p, "preview_map", text="")
    body.prop(p, "preview_hide_high")
    row = body.row(align=True)
    row.operator("pbk.preview", icon="HIDE_OFF")
    if preview_active(context):
        row.operator("pbk.preview_off", text="", icon="X")

    body.separator()
    active = is_studio_active(context)
    body.prop(p, "studio_mode", text="")
    _draw_hdri(body, p)
    body.prop(p, "studio_denoise")
    body.prop(p, "studio_background")
    body.operator("pbk.studio",
                  text="Back to previous shading" if active else "Studio HDRI lighting",
                  icon="SHADING_RENDERED", depress=active)


def _draw_tab_maps(layout, context, p):
    body = _section(layout, p, "show_maps_list", "Maps", icon="TEXTURE")
    if body:
        _draw_map_list(body, p)
    body = _section(layout, p, "show_maps_size", "Resolution", icon="IMAGE_DATA")
    if body:
        _draw_resolutions(body, p)
    body = _section(layout, p, "show_maps_output", "Output", icon="FILE_FOLDER")
    if body:
        _draw_output(body, context, p)
    body = _section(layout, p, "show_maps_projection", "Projection", icon="MOD_SHRINKWRAP")
    if body:
        _draw_projection(body, p)
    body = _section(layout, p, "show_maps_quality", "Quality", icon="PREFERENCES")
    if body:
        _draw_quality(body, context, p)
    body = _section(layout, p, "show_maps_preview", "Preview", icon="HIDE_OFF")
    if body:
        _draw_preview(body, context, p)


# --- Panel -----------------------------------------------------------------

class PBK_PT_panel(Panel):
    bl_label = "SP Bake"
    bl_idname = "PBK_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SP Bake"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=logo_icon())

    def draw(self, context):
        layout = self.layout
        p = context.scene.pbk

        layout.label(text="v{}.{}.{}".format(*VERSION), icon="EXPERIMENTAL")

        self._draw_summary(layout, context, p)

        row = layout.row(align=True)
        row.scale_y = 1.3
        row.prop(p, "tab", expand=True)

        if p.tab == "INPUT":
            _draw_tab_input(layout, context, p)
        elif p.tab == "BEVEL":
            _draw_tab_bevel(layout, context, p)
        else:
            _draw_tab_maps(layout, context, p)

        # The bake button never moves into a tab: it is the panel's action, and
        # hunting for it would be absurd.
        layout.separator()
        row = layout.row()
        row.scale_y = 1.5
        row.operator("pbk.bake", icon_value=logo_icon())

    def _draw_summary(self, layout, context, p):
        """What the Bake button will use."""
        info = layout.box().column(align=True)
        if p.parts:
            baked = [part for part in p.parts if part.bake]
            info.label(text="{} of {} material(s) to bake".format(len(baked), len(p.parts)),
                       icon="MATERIAL" if baked else "ERROR")
            info.label(text="{} low, {} high".format(
                len(scene_lows(context.scene, p)), len(known_highs(context, p))),
                icon="MESH_DATA")
            return
        low, highs, _ = bake_targets(context, p)
        info.label(text="High: {} object(s)".format(len(highs)),
                   icon="MESH_DATA" if highs else "ERROR")
        info.label(text="Low: {}".format(low.name if low else "none"),
                   icon="MESH_DATA" if low else "ERROR")
        index = find_group(p, low.get(BAKE_GROUP_KEY)) if low else -1
        if index >= 0 and low.get(BAKE_ROLE_KEY) == "LOW":
            info.label(text="Group: {}".format(p.bake_groups[index].name), icon="GROUP")
