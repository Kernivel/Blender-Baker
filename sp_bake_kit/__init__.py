"""SP Bake Kit -- bake Substance Painter mesh maps with a raytraced bevel.

Registration lives here; every bit of logic lives in the submodules.
"""

import bpy

from .bake import PBK_OT_bake
from .bevel import (
    PBK_BevelGroup,
    PBK_OT_bevel_group_add,
    PBK_OT_bevel_group_assign,
    PBK_OT_bevel_group_clear,
    PBK_OT_bevel_group_remove,
    PBK_OT_bevel_group_select,
    PBK_OT_bevel_preview,
    PBK_UL_bevel_groups,
)
from .groups import CLASSES as GROUP_CLASSES, PBK_BakeGroup
from .icons import free_icons, load_icons
from .parts import CLASSES as PART_CLASSES, PBK_Part, draw_parts_menu
from .plasticity import PBK_OT_plasticity_convert
from .preview import PBK_OT_preview, PBK_OT_preview_off
from .ui import PBK_Props, PBK_PT_panel
from .viewport import PBK_OT_studio

# Property groups come before PBK_Props
classes = (
    PBK_BevelGroup,
    PBK_BakeGroup,
    PBK_Part,
    PBK_UL_bevel_groups,
    PBK_Props,
    PBK_OT_bake,
    PBK_OT_bevel_group_add,
    PBK_OT_bevel_group_remove,
    PBK_OT_bevel_group_assign,
    PBK_OT_bevel_group_clear,
    PBK_OT_bevel_group_select,
    PBK_OT_bevel_preview,
    PBK_OT_plasticity_convert,
    PBK_OT_preview,
    PBK_OT_preview_off,
    PBK_OT_studio,
    *GROUP_CLASSES,
    *PART_CLASSES,
    PBK_PT_panel,
)


def register():
    load_icons()
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.pbk = bpy.props.PointerProperty(type=PBK_Props)
    bpy.types.VIEW3D_MT_object_context_menu.append(draw_parts_menu)


def unregister():
    bpy.types.VIEW3D_MT_object_context_menu.remove(draw_parts_menu)
    del bpy.types.Scene.pbk
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    free_icons()
