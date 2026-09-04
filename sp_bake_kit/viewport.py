"""Switch the viewport to a studio HDRI, to judge chamfers.

Blender ships the studio HDRIs used by Material Preview. Setting
`use_scene_world` to False reuses them in Rendered mode too: raytraced lighting
without adding a single lamp or world to the scene, and with nothing changed
but the display.
"""

import json

import bpy
from bpy.types import Operator

from .constants import SHADING_BACKUP_KEY

# display values saved before switching to studio lighting
SHADING_FIELDS = (
    "type",
    "studio_light",
    "use_scene_lights",
    "use_scene_world",
    "use_scene_lights_render",
    "use_scene_world_render",
    "studiolight_rotate_z",
    "studiolight_intensity",
    "studiolight_background_alpha",
)

# preferred first: strong side keys are what makes a sub-millimetre chamfer show
PREFERRED_HDRI = ("studio.exr", "courtyard.exr", "forest.exr", "city.exr")

# A dynamic enum must hand Blender the *same* string objects every call.
# Rebuilding the tuples on each redraw frees the strings Blender still points
# at, and the stored value decays into garbage -- which looked like "the HDRI
# vanishes as soon as you drag the rotation slider".
_HDRI_CACHE = {"key": None, "items": []}


def hdri_items(self, context):
    names = tuple(sl.name for sl in context.preferences.studio_lights
                  if sl.type == "WORLD")
    if _HDRI_CACHE["key"] == names:
        return _HDRI_CACHE["items"]

    ordered = [n for n in PREFERRED_HDRI if n in names]
    ordered += sorted(n for n in names if n not in ordered)
    items = []
    for name in ordered:
        label = name.rsplit(".", 1)[0].replace("_", " ").capitalize()
        items.append((name, label, "Built-in HDRI: " + name))
    if not items:
        items = [("NONE", "None", "")]

    _HDRI_CACHE["key"] = names
    _HDRI_CACHE["items"] = items
    return items


def gpu_available(context):
    """True when Cycles has a configured, active GPU device.

    Without one, setting the device to GPU silently falls back to CPU. Better
    to say so in the panel than to let the user believe in acceleration.
    """
    addon = context.preferences.addons.get("cycles")
    if addon is None:
        return False
    prefs = addon.preferences
    if getattr(prefs, "compute_device_type", "NONE") == "NONE":
        return False
    try:
        return bool(prefs.has_active_device())
    except AttributeError:
        return True


# --- saved display state ---------------------------------------------------

def area_key(screen, area):
    return "{}:{}".format(screen.name, list(screen.areas).index(area))


def read_backups(scene):
    raw = scene.get(SHADING_BACKUP_KEY)
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return {}


def write_backups(scene, data):
    if data:
        scene[SHADING_BACKUP_KEY] = json.dumps(data)
    elif SHADING_BACKUP_KEY in scene:
        del scene[SHADING_BACKUP_KEY]


def capture_shading(space, scene):
    data = {}
    for field in SHADING_FIELDS:
        try:
            data[field] = getattr(space.shading, field)
        except AttributeError:
            pass
    data["engine"] = scene.render.engine
    if hasattr(scene, "cycles"):
        data["device"] = scene.cycles.device
        if hasattr(scene.cycles, "use_preview_denoising"):
            data["preview_denoise"] = scene.cycles.use_preview_denoising
    return data


def restore_shading(space, scene, data):
    shading = space.shading
    # type first: studio_light does not accept the same values per mode
    # (matcaps in solid, world HDRIs in material and rendered)
    if "type" in data:
        shading.type = data["type"]
    for field in SHADING_FIELDS:
        if field == "type" or field not in data:
            continue
        try:
            setattr(shading, field, data[field])
        except (TypeError, ValueError):
            pass
    engine = data.get("engine")
    if engine:
        try:
            scene.render.engine = engine
        except TypeError:
            pass
    if hasattr(scene, "cycles"):
        if "device" in data:
            scene.cycles.device = data["device"]
        if "preview_denoise" in data and hasattr(scene.cycles, "use_preview_denoising"):
            scene.cycles.use_preview_denoising = data["preview_denoise"]


def apply_studio(space, scene, p):
    shading = space.shading
    shading.type = "RENDERED" if p.studio_mode == "RENDERED" else "MATERIAL"
    if p.studio_mode == "RENDERED":
        scene.render.engine = "CYCLES"
        # a raytraced preview on CPU without a denoiser is unusable while
        # orbiting: GPU plus viewport denoising is the default
        scene.cycles.device = p.device
        if hasattr(scene.cycles, "use_preview_denoising"):
            scene.cycles.use_preview_denoising = p.studio_denoise

    # ignore the scene's own world and lamps: the built-in HDRI is enough
    for field in ("use_scene_lights", "use_scene_world",
                  "use_scene_lights_render", "use_scene_world_render"):
        if hasattr(shading, field):
            setattr(shading, field, False)

    # only assign when it actually differs: reassigning on every slider tick
    # is the kind of churn that used to drop the HDRI
    if p.studio_hdri and p.studio_hdri != "NONE" and shading.studio_light != p.studio_hdri:
        try:
            shading.studio_light = p.studio_hdri
        except (TypeError, ValueError):
            pass
    shading.studiolight_rotate_z = p.studio_rotation
    shading.studiolight_intensity = p.studio_intensity
    # neutral backdrop by default: the low poly silhouette reads better than
    # it does against a photograph
    shading.studiolight_background_alpha = 1.0 if p.studio_background else 0.0


def studio_spaces(context):
    """The 3D views currently switched to studio lighting, with their backup."""
    if context.screen is None:
        return []
    data = read_backups(context.scene)
    found = []
    for area in context.screen.areas:
        if area.type != "VIEW_3D":
            continue
        key = area_key(context.screen, area)
        if key not in data:
            continue
        for space in area.spaces:
            if space.type == "VIEW_3D":
                found.append((key, space))
                break
    return found


def is_studio_active(context):
    return bool(studio_spaces(context))


def refresh_studio(context, p):
    """Re-apply settings to views already in studio mode (called by sliders)."""
    for _, space in studio_spaces(context):
        apply_studio(space, context.scene, p)


class PBK_OT_studio(Operator):
    bl_idname = "pbk.studio"
    bl_label = "Studio lighting"
    bl_description = ("Toggle this view between its current shading and a built-in "
                      "HDRI, to judge chamfers")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.space_data is not None and context.space_data.type == "VIEW_3D"

    def execute(self, context):
        scene = context.scene
        p = scene.pbk
        space = context.space_data
        key = area_key(context.screen, context.area)
        data = read_backups(scene)

        if key in data:
            restore_shading(space, scene, data.pop(key))
            write_backups(scene, data)
            self.report({"INFO"}, "Previous shading restored")
            return {"FINISHED"}

        data[key] = capture_shading(space, scene)
        write_backups(scene, data)
        apply_studio(space, scene, p)
        self.report({"INFO"}, "Studio lighting: {}".format(p.studio_hdri))
        return {"FINISHED"}
