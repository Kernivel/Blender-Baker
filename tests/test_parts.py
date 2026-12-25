"""blender --background --factory-startup --python tests/test_parts.py"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bpy

import sp_bake_kit as kit
from sp_bake_kit import parts

FAILURES = []


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        FAILURES.append(name)


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene.pbk


def plane(name, coll=None, mesh=None):
    if mesh is None:
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
    ob = bpy.data.objects.new(name, mesh)
    (coll or bpy.context.scene.collection).objects.link(ob)
    return ob


def collection(name, parent=None):
    coll = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(coll)
    return coll


def select(*objs):
    bpy.ops.object.select_all(action="DESELECT")
    for ob in objs:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def names(p, name):
    part = next(part for part in p.parts if part.name == name)
    return sorted(ob.name for ob in parts.part_lows(bpy.context.scene, part.uid))


def material(ob):
    return ob.material_slots[0].material.name if ob.material_slots[0].material else None


kit.register()

# Several meshes, one material, objects stay apart
p = reset()
a, b, c = plane("Guard"), plane("Rail"), plane("Barrel")
old = bpy.data.materials.new("Old")
a.data.materials.append(old)
b.modifiers.new("Mirror", "MIRROR")
select(a, b)
bpy.ops.pbk.part_add(name="Upper")
uid = p.parts[0].uid
check("new part takes selection", names(p, "Upper") == ["Guard", "Rail"])
check("one shared material", material(a) == material(b) == "Upper")
check("modifiers stay", len(b.modifiers) == 1)
select(c)
bpy.ops.pbk.part_assign(uid=uid)
check("assign", names(p, "Upper") == ["Barrel", "Guard", "Rail"])

# Retopo Tool rewrites the mesh's first material
a.data.materials[0] = bpy.data.materials.new("RetopResultMaterial")
check("survives Retopo Tool", material(a) == "Upper")
a.data.materials[0] = old

p.parts[0].name = "Top"
check("rename", material(a) == "Top" and len(names(p, "Top")) == 3)
p.parts[0].color = (1, 0, 0)
check("color", tuple(p.parts[0].material.diffuse_color) == (1, 0, 0, 1))

# Whole part unwraps together
c.hide_set(True)
bpy.ops.pbk.part_unwrap(uid=uid)
editing = {ob.name for ob in bpy.context.objects_in_mode}
check("edit together", editing == {"Guard", "Rail"} and a.data.uv_layers and b.data.uv_layers)
bpy.ops.uv.smart_project()
bpy.ops.object.mode_set(mode="OBJECT")
boxes = []
for ob in (a, b):
    us = [tuple(item.uv) for item in ob.data.uv_layers[0].data]
    boxes.append((min(u for u, _ in us), min(v for _, v in us),
                  max(u for u, _ in us), max(v for _, v in us)))
(ax, ay, aX, aY), (bx, by, bX, bY) = boxes
check("islands do not overlap", max(bx - aX, ax - bX, by - aY, ay - bY) > -1e-5, boxes)
c.hide_set(False)

# The map preview keeps the part
p.low_object = a
p.output_dir = tempfile.mkdtemp()
a["pbk_orig_mats"] = '["Top"]'
select(a)
bpy.ops.pbk.part_add(name="Other")
bpy.ops.pbk.preview_off()
check("preview restores the part", material(a) == "Other")

select(b)
bpy.ops.pbk.part_clear()
check("remove selection", names(p, "Top") == ["Barrel"] and material(b) is None)
bpy.ops.pbk.part_remove(uid=p.parts[1].uid)
check("remove part", material(a) == "Old" and "Other" not in bpy.data.materials)

# An existing material is reused and kept
own = bpy.data.materials.new("Own")
own.diffuse_color = (0, 1, 0, 1)
select(a)
bpy.ops.pbk.part_add(name="Own")
part = p.parts[len(p.parts) - 1]
check("reuse material", part.material == own and tuple(part.color) == (0, 1, 0))
bpy.ops.pbk.part_remove(uid=part.uid)
check("keep the user's material", "Own" in bpy.data.materials)

# One mesh, two parts
twin = plane("Twin", mesh=a.data)
select(a)
bpy.ops.pbk.part_add(name="P1")
select(twin)
bpy.ops.pbk.part_add(name="P2")
check("shared mesh", material(a) == "P1" and material(twin) == "P2")

# A high gives its group's lows
p = reset()
root = collection("High")
upper, lower = collection("Upper", root), collection("Lower", root)
screws = collection("Screws", upper)
for name, coll in (("Body", upper), ("Bolt", screws), ("Mag", lower), ("Grip", root)):
    plane(name + "_high", coll)
    plane(name + "_low")
bpy.ops.pbk.bake_groups_fill()
bpy.ops.pbk.parts_fill()
check("fill", {part.name for part in p.parts} == {"Upper", "Lower"})
check("nested collection", names(p, "Upper") == ["Body_low", "Bolt_low"])
check("root object waits", [ob.name for ob in parts.free_lows(bpy.context.scene, p)]
      == ["Grip_low"])
select(bpy.data.objects["Grip_high"], bpy.data.objects["Mag_low"])
bpy.ops.pbk.part_assign(uid=next(part.uid for part in p.parts if part.name == "Upper"))
check("high picks its low", names(p, "Upper") ==
      ["Body_low", "Bolt_low", "Grip_low", "Mag_low"])
bpy.ops.pbk.parts_fill()
check("fill keeps choices", len(p.parts) == 2 and not names(p, "Lower"))

# Low collections, without any high
p = reset()
root = collection("Retop")
plane("A_low", collection("Upper.001", root))
plane("B_low", collection("Lower.001", root))
bpy.ops.pbk.parts_fill()
check("fill from lows", {part.name for part in p.parts} == {"Upper", "Lower"})

# Parts survive a save
path = os.path.join(tempfile.mkdtemp(), "t.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
check("save", names(bpy.context.scene.pbk, "Upper") == ["A_low"]
      and material(bpy.data.objects["A_low"]) == "Upper")

kit.unregister()
print("=== {} ===".format("FAILED: " + ", ".join(FAILURES) if FAILURES
                          else "ALL CHECKS PASSED"))
sys.exit(1 if FAILURES else 0)
