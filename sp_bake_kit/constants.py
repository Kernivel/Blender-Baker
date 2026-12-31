"""Shared definitions: map list, reserved names, units, version."""

# key, label, file suffix, PNG bit depth, view transform used when saving
MAP_DEFS = [
    ("normal",    "Normal",             "normal",    "16", "Raw"),
    ("wsnormal",  "World space normal", "wsnormal",  "16", "Raw"),
    ("id",        "ID",                 "id",        "8",  "Standard"),
    ("ao",        "Ambient occlusion",  "ao",        "8",  "Raw"),
    ("curvature", "Curvature",          "curvature", "8",  "Raw"),
    ("position",  "Position",           "position",  "16", "Raw"),
    ("thickness", "Thickness",          "thickness", "8",  "Raw"),
]

# A bevel on a centimetre-scale part is a fraction of a millimetre. Exposing it
# as a raw Blender length makes the slider hopeless to drag: the user picks the
# unit, and the stored number stays in a range a human can aim at.
LENGTH_UNITS = [
    ("UM", "µm", "Micrometres", 1e-6),
    ("MM", "mm", "Millimetres", 1e-3),
    ("CM", "cm", "Centimetres", 1e-2),
    ("M", "m", "Metres", 1.0),
]
UNIT_ITEMS = [(key, label, desc) for key, label, desc, _ in LENGTH_UNITS]
UNIT_SCALE = {key: scale for key, _, _, scale in LENGTH_UNITS}

RESOLUTION_ITEMS = [("512", "512", ""), ("1024", "1K", ""), ("2048", "2K", ""),
                    ("4096", "4K", ""), ("8192", "8K", "")]

TMP_PREFIX = "PBK_TMP_"
PREVIEW_MAT = "PBK_PREVIEW"
BEVEL_MAT_PREFIX = "PBK_BEVEL_"

ORIG_MATS_KEY = "pbk_orig_mats"          # map preview, on the low poly
BEVEL_ORIG_MATS_KEY = "pbk_bevel_mats"   # chamfer preview, on the high polys
PREV_HIDE_KEY = "pbk_prev_hide"
SHADING_BACKUP_KEY = "pbk_shading_backup"
BEVEL_GROUP_KEY = "pbk_bevel_group"
TOOK_STUDIO_KEY = "pbk_took_studio"
SHARP_ATTR = "pbk_sharp"
CONVERTED_KEY = "pbk_converted"

BAKE_GROUP_KEY = "pbk_bake_group"
BAKE_ROLE_KEY = "pbk_bake_role"
SUGGEST_KEY = "pbk_bake_suggest"
SUGGEST_SHARE_KEY = "pbk_bake_suggest_share"
BAKE_KEYS = (BAKE_GROUP_KEY, BAKE_ROLE_KEY, SUGGEST_KEY, SUGGEST_SHARE_KEY)

OFFSET_KEY = "pbk_offset"
PART_KEY = "pbk_part"
PART_MAT_KEY = "pbk_part_material"

# Written by the bridge and Retopo Tool
PLASTICITY_ID_KEY = "plasticity_id"
PLASTICITY_FILE_KEY = "plasticity_filename"
RETOP_SOURCE_KEY = "retop_source_key"

VERSION = (1, 8, 0)


def to_metres(size, unit):
    """Slider value plus its unit -> a length in Blender units (metres)."""
    return size * UNIT_SCALE.get(unit, 1.0)
