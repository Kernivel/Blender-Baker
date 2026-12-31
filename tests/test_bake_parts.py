"""blender --background --factory-startup --python tests/test_bake_parts.py"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bpy
import numpy as np

import sp_bake_kit as kit
from sp_bake_kit.constants import MAP_DEFS

FAILURES = []


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        FAILURES.append(name)


def reset(*maps):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    p = bpy.context.scene.pbk
    p.output_dir = tempfile.mkdtemp()
    p.device, p.id_source, p.bevel_size, p.margin = "CPU", "COLOR_ATTR", 0.0, 4
    for entry in MAP_DEFS:
        setattr(p, "map_" + entry[0], entry[0] in maps)
    return p


def plane(name, location, color=None, uv=None, scale=(1, 1, 1), rotation=(0, 0, 0)):
    """Square whose UVs fill the uv box."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    if uv:
        u, v, U, V = uv
        layer = mesh.uv_layers.new()
        for item, value in zip(layer.uv, [(u, v), (U, v), (U, V), (u, V)]):
            item.vector = value
    if color:
        attr = mesh.color_attributes.new("Col", "FLOAT_COLOR", "CORNER")
        for item in attr.data:
            item.color = (*color, 1)
    ob = bpy.data.objects.new(name, mesh)
    ob.location, ob.scale, ob.rotation_euler = location, scale, rotation
    bpy.context.scene.collection.objects.link(ob)
    return ob


def add_part(name, *objs):
    bpy.ops.object.select_all(action="DESELECT")
    for ob in objs:
        ob.select_set(True)
    bpy.ops.pbk.part_add(name=name)
    return next(part for part in bpy.context.scene.pbk.parts if part.name == name)


def bake():
    try:
        return bpy.ops.pbk.bake(), ""
    except RuntimeError as exc:
        return {"CANCELLED"}, str(exc)


def read(p, filename):
    """(height, width, 4) pixels, bottom row first."""
    img = bpy.data.images.load(os.path.join(p.output_dir, filename))
    img.colorspace_settings.name = "Non-Color"
    w, h = img.size
    out = np.array(img.pixels[:]).reshape(h, w, 4)
    bpy.data.images.remove(img)
    return out


def at(pixels, u, v):
    h, w = pixels.shape[:2]
    return pixels[int(v * h), int(u * w), :3].round(2).tolist()


RED, GREEN, BLUE = (1, 0, 0), (0, 1, 0), (0, 0, 1)
LEFT, RIGHT = (0.05, 0.05, 0.45, 0.95), (0.55, 0.05, 0.95, 0.95)
FULL = (0.05, 0.05, 0.95, 0.95)

kit.register()

# Two groups in the same place, one image
p = reset("id", "position", "wsnormal", "normal")
p.yup = False
plane("A_low", (0, 0, 0), uv=LEFT)
plane("A_high", (0, 0, 0.005), RED)
plane("B_low", (0, 0, 0.008), uv=RIGHT)
plane("B_high", (0, 0, 0.012), GREEN)
plane("C_low", (4, 0, 2), uv=FULL, rotation=(0, 1.5708, 0))
plane("C_high", (4.005, 0, 2), BLUE, rotation=(0, 1.5708, 0))
bpy.ops.pbk.bake_groups_fill()
lows = [bpy.data.objects[name] for name in ("A_low", "B_low", "C_low")]
lows[1].modifiers.new("Bevel", "BEVEL").show_render = False
add_part("Upper", *lows[:2]).resolution = "512"
add_part("Lower", lows[2]).resolution = "1024"
before = (len(bpy.data.objects), len(bpy.data.meshes), len(bpy.data.materials))
result, message = bake()
check("bake", result == {"FINISHED"}, message)
check("one set per material", sorted(os.listdir(p.output_dir)) == sorted(
    "{}_{}.png".format(a, b) for a in ("Upper", "Lower")
    for b in ("id", "position", "wsnormal", "normal")), os.listdir(p.output_dir))
ids = read(p, "Upper_id.png")
check("own resolution", ids.shape[0] == 512 and read(p, "Lower_id.png").shape[0] == 1024)
check("groups stay apart", at(ids, 0.25, 0.5) == [1, 0, 0] and at(ids, 0.75, 0.5) == [0, 1, 0],
      (at(ids, 0.25, 0.5), at(ids, 0.75, 0.5)))
check("margin", at(ids, 0.047, 0.5) == [1, 0, 0] and at(ids, 0.02, 0.5) == [0, 0, 0])
# Bounds: x -1..4, y -1..1, z 0..3
upper, lower = read(p, "Upper_position.png"), read(p, "Lower_position.png")
check("position", np.allclose(at(upper, 0.25, 0.5), [0.2, 0.5, 0], atol=0.02)
      and np.allclose(at(upper, 0.75, 0.5), [0.2, 0.5, 0], atol=0.02), at(upper, 0.75, 0.5))
check("position is shared", np.allclose(at(lower, 0.5, 0.5), [1, 0.5, 0.67], atol=0.02),
      at(lower, 0.5, 0.5))
check("world normal", np.allclose(at(read(p, "Lower_wsnormal.png"), 0.5, 0.5),
                                  [1, 0.5, 0.5], atol=0.02))
check("tangent normal", np.allclose(at(read(p, "Upper_normal.png"), 0.75, 0.5),
                                    [0.5, 0.5, 1], atol=0.02))
check("nothing left behind", before == (len(bpy.data.objects), len(bpy.data.meshes),
                                        len(bpy.data.materials)), before)
check("objects untouched", not any(ob.hide_render for ob in bpy.data.objects)
      and lows[0].material_slots[0].material.name == "Upper"
      and not bpy.data.objects["A_high"].material_slots
      and lows[1].modifiers[0].show_viewport)

# Only the checked materials
p.output_dir = tempfile.mkdtemp()
p.parts[1].bake = False
p.name_prefix = "Gun"
bake()
check("unchecked material skipped", all(name.startswith("Gun_Upper")
                                        for name in os.listdir(p.output_dir)))

# Preview shows each set on its lows
bpy.ops.pbk.preview()
shown = lows[0].material_slots[0].material.name
bpy.ops.pbk.preview_off()
check("preview", "Upper" in shown and lows[0].material_slots[0].material.name == "Upper"
      and lows[0].material_slots[0].link == "OBJECT", shown)

# Mirrored lows and modifiers
p = reset("id", "wsnormal")
p.yup = False
low = plane("M_low", (0, 0, 0), uv=FULL, scale=(-1, 1, 1))
low.modifiers.new("Array", "ARRAY").relative_offset_displace = (0, 0, 0)
high = plane("M_high", (0, 0, 0.005), RED)
move = high.modifiers.new("Move", "DISPLACE")
move.strength, move.mid_level = 0.001, 0.0
bpy.ops.pbk.bake_groups_fill()
add_part("M", low)
result, message = bake()
check("mirrored low", result == {"FINISHED"} and at(read(p, "M_id.png"), 0.5, 0.5) == [1, 0, 0]
      and np.allclose(at(read(p, "M_wsnormal.png"), 0.5, 0.5), [0.5, 0.5, 1], atol=0.02), message)

# ID by material, after another map
p = reset("wsnormal", "id")
p.id_source = "MATERIAL"
low, high = plane("A_low", (0, 0, 0), uv=FULL), plane("A_high", (0, 0, 0.005))
high.data.materials.append(bpy.data.materials.new("Steel"))
bpy.ops.pbk.bake_groups_fill()
add_part("A", low)
result, message = bake()
check("id by material", result == {"FINISHED"} and max(at(read(p, "A_id.png"), 0.5, 0.5)) > 0.5
      and high.data.materials[0].name == "Steel", message)

# Clear errors, nothing written
p = reset("id")
lone = plane("Lone_low", (0, 0, 0), uv=FULL)
bpy.ops.pbk.bake_groups_fill()
add_part("Lone", lone)
check("low without high", "without high" in bake()[1] and not os.listdir(p.output_dir))
plane("Lone_high", (0, 0, 0.005), RED)
bpy.ops.pbk.bake_groups_fill()
bpy.context.view_layer.objects.active = lone
bpy.ops.pbk.bake_group_find()
bpy.ops.object.select_all(action="DESELECT")
bpy.data.objects["Lone_high"].select_set(True)
bpy.ops.pbk.bake_group_assign(role="HIGH")
lone.data.uv_layers.remove(lone.data.uv_layers[0])
count = len(bpy.data.objects)
check("no UV map", "Lone_low has no UV map" in bake()[1] and len(bpy.data.objects) == count)

# Without materials: one low, as before
p = reset("id")
plane("Rock_high", (0, 0, 0.005), GREEN)
p.low_object = plane("Rock_low", (0, 0, 0), uv=FULL)
bpy.ops.pbk.bake_groups_fill()
p.resolution = "512"
result, message = bake()
check("single low", result == {"FINISHED"}
      and at(read(p, "Rock_low_id.png"), 0.5, 0.5) == [0, 1, 0], message)

p.cage_object = plane("Cage", (0, 0, 0.02))
p.output_dir = tempfile.mkdtemp()
result, message = bake()
check("cage", result == {"FINISHED"}
      and at(read(p, "Rock_low_id.png"), 0.5, 0.5) == [0, 1, 0], message)

kit.unregister()
print("=== {} ===".format("FAILED: " + ", ".join(FAILURES) if FAILURES
                          else "ALL CHECKS PASSED"))
sys.exit(1 if FAILURES else 0)
