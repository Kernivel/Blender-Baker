"""blender --background --factory-startup --python tests/test_bake_groups.py"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bpy

import sp_bake_kit as kit
from sp_bake_kit import groups

FAILURES = []


def check(name, cond, extra=""):
    print("[{}] {} {}".format("PASS" if cond else "FAIL", name, extra))
    if not cond:
        FAILURES.append(name)


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene.pbk


def cube(name, x=0.0, size=1.0, coll=None, **props):
    s = size / 2
    co = [(a * s, b * s, c * s) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(co, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
                              (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    ob = bpy.data.objects.new(name, mesh)
    ob.location.x = x
    (coll or bpy.context.scene.collection).objects.link(ob)
    for key, value in props.items():
        ob[key] = value
    bpy.context.view_layer.update()
    return ob


def collection(name):
    coll = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(coll)
    return coll


def members(p, name):
    group = next(g for g in p.bake_groups if g.name == name)
    return tuple(sorted(ob.name for ob in part)
                 for part in groups.group_objects(bpy.context.scene, group.uid))


def select(active, *objs):
    bpy.ops.object.select_all(action="DESELECT")
    for ob in (active,) + objs:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = active


kit.register()

# Painter names, several highs per low
p = reset()
for name in ("Body_high", "Body_high_top", "Body_high.001", "Body_low",
             "Cap_HP", "Cap_LP", "Lone_low"):
    cube(name)
bpy.ops.pbk.bake_groups_fill()
check("names", members(p, "Body") ==
      (["Body_high", "Body_high.001", "Body_high_top"], ["Body_low"]))
check("short names", members(p, "Cap") == (["Cap_HP"], ["Cap_LP"]))
check("low alone keeps a group", members(p, "Lone") == ([], ["Lone_low"]))

# A renamed low follows its link
p = reset()
link = dict(plasticity_id=4, plasticity_filename="a.plasticity")
cube("Pin", **link)
cube("Other", plasticity_id=5, plasticity_filename="a.plasticity")
cube("Other_Retop", retop_source_key="a.plasticity:4")
bpy.ops.pbk.bake_groups_fill()
check("link beats name", members(p, "Other") == (["Pin"], ["Other_Retop"]))

# Collections only, free names, nearest low
p = reset()
p.high_collection, p.low_collection = collection("H"), collection("L")
cube("Rock", 0, coll=p.high_collection)
cube("Moss", 0.1, coll=p.high_collection)
cube("Tree", 10, coll=p.high_collection)
cube("Far", 100, coll=p.high_collection)
cube("LowA", 0, 1.1, coll=p.low_collection)
cube("LowB", 10, 1.1, coll=p.low_collection)
bpy.ops.pbk.bake_groups_fill()
scene = bpy.context.scene
waiting = {ob.name: ob["pbk_bake_suggest"] for ob in groups.pending_highs(scene)}
uid = {g.name: g.uid for g in p.bake_groups}
check("nearest", waiting == {"Rock": uid["LowA"], "Moss": uid["LowA"],
                             "Tree": uid["LowB"], "Far": 0}, waiting)
check("not grouped before a choice", members(p, "LowA") == ([], ["LowA"]))
bpy.ops.pbk.bake_pending_accept(object_name="Rock")
bpy.ops.pbk.bake_pending_choose(object_name="Moss", group=str(uid["LowB"]))
bpy.ops.pbk.bake_pending_accept(object_name="Tree")
check("accept", members(p, "LowA") == (["Rock"], ["LowA"]))
check("choose another low", members(p, "LowB") == (["Moss", "Tree"], ["LowB"]))
bpy.ops.pbk.bake_pending_missing(object_name="Far")
check("missing still waits", [o.name for o in groups.pending_highs(scene)] == ["Far"])
bpy.ops.pbk.bake_groups_fill()
check("second fill keeps choices", len(p.bake_groups) == 2
      and [o.name for o in groups.pending_highs(scene)] == ["Far"])

check("missing is kept", bpy.data.objects["Far"]["pbk_bake_role"] == groups.MISSING)


def try_bake():
    try:
        return bpy.ops.pbk.bake(), ""
    except RuntimeError as exc:
        return {"CANCELLED"}, str(exc)


low = bpy.data.objects["LowA"]
low.data.uv_layers.new()
p.low_object = low
p.output_dir = tempfile.mkdtemp()
p.resolution, p.device, p.id_source = "512", "CPU", "OBJECT"
for key in ("normal", "wsnormal", "ao", "curvature", "position", "thickness"):
    setattr(p, "map_" + key, False)
result, message = try_bake()
check("bake blocked", "without low" in message and not os.listdir(p.output_dir), message)
cube("Far_low", 100, 1.1)
bpy.ops.pbk.bake_groups_fill()
check("modelled low unblocks", members(p, "Far") == (["Far"], ["Far_low"])
      and not groups.pending_highs(scene))
check("bake runs", try_bake()[0] == {"FINISHED"} and os.listdir(p.output_dir))
late = cube("Late", 0, coll=p.high_collection)
check("late high blocks", "without low" in try_bake()[1] and "pbk_bake_suggest" in late)
bpy.data.objects.remove(late)

# Bake uses the group only
select(low)
check("bake targets", [o.name for o in groups.bake_targets(bpy.context, p)[1]] == ["Rock"])
next(g for g in p.bake_groups if g.name == "LowA").name = "Renamed"
check("rename keeps members", members(p, "Renamed") == (["Rock"], ["LowA"]))

# Manual group, active is the low
p = reset()
a, b, c = cube("A"), cube("B"), cube("C")
select(a, b)
bpy.ops.pbk.bake_group_add()
check("manual group", members(p, "A") == (["B"], ["A"]))
select(c)
bpy.ops.pbk.bake_group_assign(role="HIGH")
check("add as high", members(p, "A") == (["B", "C"], ["A"]))
bpy.ops.pbk.bake_group_clear()
check("remove selection", members(p, "A") == (["B"], ["A"]))
select(b)
p.bake_group_index = -1
bpy.ops.pbk.bake_group_find()
check("find", p.bake_group_index == 0)
bpy.ops.pbk.bake_group_remove()
check("remove group", not p.bake_groups and "pbk_bake_group" not in a)

# A mirrored low covers both sides
p = reset()
p.high_collection, p.low_collection = collection("H"), collection("L")
cube("Left", -5, coll=p.high_collection)
cube("Middle", 0, coll=p.low_collection)
low = cube("Side", 5, coll=p.low_collection)
empty = bpy.data.objects.new("Center", None)
scene = bpy.context.scene
scene.collection.objects.link(empty)
low.modifiers.new("Mirror", "MIRROR").mirror_object = empty
bpy.context.view_layer.update()
bpy.ops.pbk.bake_groups_fill()
side = next(g.uid for g in p.bake_groups if g.name == "Side")
check("mirror", bpy.data.objects["Left"]["pbk_bake_suggest"] == side)

# Conversion moves the group to copies
p = reset()
p.high_collection = collection("H")
cube("Pin", coll=p.high_collection, **link)
cube("Pin_Retop", retop_source_key="a.plasticity:4")
bpy.ops.pbk.bake_groups_fill()
bpy.ops.pbk.plasticity_convert()
check("convert", members(p, "Pin") == (["Pin_high"], ["Pin_Retop"]))

# Groups survive a save
path = os.path.join(tempfile.mkdtemp(), "t.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
check("save", members(bpy.context.scene.pbk, "Pin") == (["Pin_high"], ["Pin_Retop"]))

kit.unregister()
print("=== {} ===".format("FAILED: " + ", ".join(FAILURES) if FAILURES
                          else "ALL CHECKS PASSED"))
sys.exit(1 if FAILURES else 0)
