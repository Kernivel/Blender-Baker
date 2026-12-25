"""High -> low bake operator."""

import os

import bpy
import numpy as np
from bpy.types import Operator
from mathutils import Vector

from .bevel import bevel_buckets
from .constants import MAP_DEFS, TMP_PREFIX
from .groups import bake_targets, check_highs
from .images import (
    curvature_from_normal,
    get_pixels,
    map_path,
    result_image,
    set_pixels,
    yup_swizzle,
)
from .objects import (
    plasticity_face_ids,
    restore_object_materials,
    write_corner_colors,
)
from .shading import (
    mat_bevel_normal,
    mat_color_attribute,
    mat_flat,
    mat_occlusion,
    mat_position,
    mat_world_normal,
    palette,
)


class PBK_OT_bake(Operator):
    bl_idname = "pbk.bake"
    bl_label = "Bake mesh maps"
    bl_description = "Bake the enabled maps from the high poly onto the low poly"
    bl_options = {"REGISTER"}

    def execute(self, context):
        p = context.scene.pbk
        scene = context.scene

        low, highs, err = bake_targets(context, p)
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        if not low.data.uv_layers:
            self.report({"ERROR"}, "The low poly has no UV map")
            return {"CANCELLED"}
        if not highs:
            self.report({"ERROR"}, "No high poly (collection or selection)")
            return {"CANCELLED"}

        left = check_highs(context, p)
        if left:
            p.ui_tab = "GROUPS"
            p.show_groups_pending = True
            self.report({"ERROR"}, "{} high without low, see Groups tab".format(len(left)))
            return {"CANCELLED"}

        enabled = [m for m in MAP_DEFS if getattr(p, "map_" + m[0])]
        if not enabled:
            self.report({"ERROR"}, "No map enabled")
            return {"CANCELLED"}

        out_dir = bpy.path.abspath(p.output_dir)
        if not out_dir:
            self.report({"ERROR"}, "No output folder set")
            return {"CANCELLED"}
        os.makedirs(out_dir, exist_ok=True)

        prefix = p.name_prefix.strip() or low.name

        state = self._save_state(context, highs, low)
        tmp_data = []   # materials / images / attributes to delete at the end
        try:
            self._setup_scene(scene, p)
            self._run(context, p, scene, low, highs, enabled, out_dir, prefix, tmp_data)
        except Exception as exc:  # the scene must be restored no matter what
            self._restore_state(context, state)
            self._cleanup(tmp_data)
            self.report({"ERROR"}, "Bake aborted: {}".format(exc))
            return {"CANCELLED"}

        self._restore_state(context, state)
        self._cleanup(tmp_data)
        self.report({"INFO"}, "{} map(s) baked in {}".format(len(enabled), out_dir))
        return {"FINISHED"}

    # -- scene state --

    def _save_state(self, context, highs, low):
        scene = context.scene
        vs = scene.view_settings
        ims = scene.render.image_settings
        bake = scene.render.bake
        has_cycles = hasattr(scene, "cycles")
        return {
            "engine": scene.render.engine,
            "samples": scene.cycles.samples if has_cycles else 128,
            "denoise": scene.cycles.use_denoising if has_cycles else False,
            "device": scene.cycles.device if has_cycles else "CPU",
            "view_transform": vs.view_transform,
            "look": vs.look,
            "exposure": vs.exposure,
            "gamma": vs.gamma,
            "img_format": ims.file_format,
            "img_depth": ims.color_depth,
            "img_mode": ims.color_mode,
            "s2a": bake.use_selected_to_active,
            "extrusion": bake.cage_extrusion,
            "ray_dist": bake.max_ray_distance,
            "use_cage": bake.use_cage,
            "cage_object": bake.cage_object,
            "margin": bake.margin,
            "margin_type": bake.margin_type,
            "filter_size": scene.render.filter_size,
            "normal_space": bake.normal_space,
            "normal_r": bake.normal_r,
            "normal_g": bake.normal_g,
            "normal_b": bake.normal_b,
            "active": context.view_layer.objects.active,
            "selected": list(context.selected_objects),
            "hide_render": {o: o.hide_render for o in list(highs) + [low]},
            "materials": {o: [s.material for s in o.material_slots] for o in list(highs) + [low]},
        }

    def _restore_state(self, context, st):
        scene = context.scene
        vs = scene.view_settings
        ims = scene.render.image_settings
        bake = scene.render.bake

        for ob, mats in st["materials"].items():
            restore_object_materials(ob, mats)
        for ob, hidden in st["hide_render"].items():
            ob.hide_render = hidden

        scene.render.engine = st["engine"]
        if hasattr(scene, "cycles"):
            scene.cycles.samples = st["samples"]
            scene.cycles.use_denoising = st["denoise"]
            scene.cycles.device = st["device"]
        vs.view_transform = st["view_transform"]
        vs.look = st["look"]
        vs.exposure = st["exposure"]
        vs.gamma = st["gamma"]
        ims.file_format = st["img_format"]
        ims.color_depth = st["img_depth"]
        ims.color_mode = st["img_mode"]
        bake.use_selected_to_active = st["s2a"]
        bake.cage_extrusion = st["extrusion"]
        bake.max_ray_distance = st["ray_dist"]
        bake.use_cage = st["use_cage"]
        bake.cage_object = st["cage_object"]
        bake.margin = st["margin"]
        bake.margin_type = st["margin_type"]
        scene.render.filter_size = st["filter_size"]
        bake.normal_space = st["normal_space"]
        bake.normal_r = st["normal_r"]
        bake.normal_g = st["normal_g"]
        bake.normal_b = st["normal_b"]

        bpy.ops.object.select_all(action="DESELECT")
        for ob in st["selected"]:
            try:
                ob.select_set(True)
            except RuntimeError:
                pass
        context.view_layer.objects.active = st["active"]

    def _cleanup(self, tmp_data):
        for kind, item in tmp_data:
            try:
                if kind == "material":
                    bpy.data.materials.remove(item)
                elif kind == "image":
                    bpy.data.images.remove(item)
                elif kind == "attribute":
                    mesh, name = item
                    if name in mesh.color_attributes:
                        mesh.color_attributes.remove(mesh.color_attributes[name])
            except (ReferenceError, RuntimeError):
                pass

    def _setup_scene(self, scene, p):
        self._filter_size = scene.render.filter_size
        scene.render.engine = "CYCLES"
        scene.cycles.device = p.device
        scene.cycles.use_denoising = False
        scene.view_settings.look = "None"
        scene.view_settings.exposure = 0.0
        scene.view_settings.gamma = 1.0

        bake = scene.render.bake
        bake.target = "IMAGE_TEXTURES"
        bake.use_selected_to_active = True
        bake.cage_extrusion = p.cage_extrusion
        bake.max_ray_distance = p.max_ray_distance
        bake.use_cage = bool(p.cage_object)
        bake.cage_object = p.cage_object
        bake.margin = p.margin
        bake.margin_type = "ADJACENT_FACES"
        bake.normal_space = "TANGENT"
        # always bake OpenGL: the DirectX flip happens in post, after the
        # curvature pass which assumes OpenGL orientation
        bake.normal_r = "POS_X"
        bake.normal_g = "POS_Y"
        bake.normal_b = "POS_Z"

    # -- materials --

    def _assign(self, objs, mat):
        for ob in objs:
            if not ob.material_slots:
                ob.data.materials.append(mat)
            else:
                for slot in ob.material_slots:
                    slot.material = mat

    def _setup_target(self, low, image, tmp_data):
        """Give every low poly material an active Image Texture pointing at `image`."""
        if not low.material_slots:
            low.data.materials.append(self._track(self._target_mat(), tmp_data))
        created = []
        for slot in low.material_slots:
            mat = slot.material
            if mat is None:
                mat = self._track(self._target_mat(), tmp_data)
                slot.material = mat
            if not mat.use_nodes:
                mat.use_nodes = True
            nt = mat.node_tree
            node = nt.nodes.new("ShaderNodeTexImage")
            node.image = image
            node.select = True
            nt.nodes.active = node
            created.append((nt, node))
        return created

    def _target_mat(self):
        mat = bpy.data.materials.new(TMP_PREFIX + "target")
        mat.use_nodes = True
        return mat

    def _clear_target(self, created):
        for nt, node in created:
            try:
                nt.nodes.remove(node)
            except (ReferenceError, RuntimeError):
                pass

    # -- main loop --

    def _run(self, context, p, scene, low, highs, enabled, out_dir, prefix, tmp_data):
        keys = {m[0] for m in enabled}
        # curvature is derived from the normal map: bake it even when it was
        # not requested, just do not save it
        need_normal = "normal" in keys or "curvature" in keys

        for ob in highs:
            ob.hide_render = False
        low.hide_render = False

        jobs = []
        if need_normal:
            jobs.append("normal")
        for m in enabled:
            if m[0] not in ("normal", "curvature"):
                jobs.append(m[0])

        for key in jobs:
            arr = self._bake_one(context, p, scene, low, highs, key, tmp_data)
            if key == "normal":
                if "curvature" in keys:
                    curv = curvature_from_normal(arr, p.curvature_intensity)
                    self._save_array(scene, curv, "curvature", out_dir, prefix)
                if "normal" not in keys:
                    continue
                if p.normal_format == "DIRECTX":
                    arr = arr.copy()
                    arr[..., 1] = 1.0 - arr[..., 1]
            elif key in ("wsnormal", "position") and p.yup:
                arr = yup_swizzle(arr)
            self._save_array(scene, arr, key, out_dir, prefix)

    def _bake_one(self, context, p, scene, low, highs, key, tmp_data):
        res = int(p.resolution)
        is_id = key == "id"
        # normal, position, wsnormal and id are deterministic at 1 sample:
        # denoising them would smooth exact data
        scene.cycles.use_denoising = False

        img = bpy.data.images.new(
            TMP_PREFIX + key, res, res, alpha=False, float_buffer=True, is_data=not is_id
        )
        img.colorspace_settings.name = "sRGB" if is_id else "Non-Color"
        tmp_data.append(("image", img))

        # high poly materials, per map
        if key == "normal":
            self._assign_bevel(highs, p, mat_bevel_normal, tmp_data)
            bake_type = "NORMAL"
            scene.cycles.samples = 1
        elif key == "wsnormal":
            self._assign_bevel(highs, p, mat_world_normal, tmp_data)
            bake_type = "EMIT"
            scene.cycles.samples = 1
        elif key == "position":
            bmin, bsize = self._bbox(low)
            self._assign(highs, self._track(mat_position(bmin, bsize), tmp_data))
            bake_type = "EMIT"
            scene.cycles.samples = 1
        elif key == "ao":
            self._assign(highs, self._track(
                mat_occlusion(p.ao_distance, p.ao_samples, False, False), tmp_data))
            bake_type = "EMIT"
            scene.cycles.samples = p.occlusion_scene_samples
            scene.cycles.use_denoising = p.bake_denoise
        elif key == "thickness":
            self._assign(highs, self._track(
                mat_occlusion(p.thickness_distance, p.ao_samples, True, p.thickness_invert),
                tmp_data))
            bake_type = "EMIT"
            scene.cycles.samples = p.occlusion_scene_samples
            scene.cycles.use_denoising = p.bake_denoise
        elif key == "id":
            self._assign_id(p, highs, tmp_data)
            bake_type = "EMIT"
            scene.cycles.samples = 1
        else:
            raise ValueError("unknown map: " + key)

        # an ID map needs crisp borders: Painter selects by exact colour, and
        # a wide pixel filter would blend the hues
        scene.render.filter_size = 0.01 if is_id else self._filter_size

        created = self._setup_target(low, img, tmp_data)
        try:
            bpy.ops.object.select_all(action="DESELECT")
            for ob in highs:
                ob.select_set(True)
            low.select_set(True)
            context.view_layer.objects.active = low
            bpy.ops.object.bake(type=bake_type, use_clear=True)
        finally:
            self._clear_target(created)

        return get_pixels(img)

    def _assign_bevel(self, highs, p, factory, tmp_data):
        """One material per bevel setting: the default, plus each group in use."""
        for (radius, samples, mask), objs in bevel_buckets(highs, p).items():
            self._assign(objs, self._track(factory(radius, samples, mask), tmp_data))

    def _track(self, mat, tmp_data):
        tmp_data.append(("material", mat))
        return mat

    def _bbox(self, ob):
        corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
        xs = [c.x for c in corners]
        ys = [c.y for c in corners]
        zs = [c.z for c in corners]
        bmin = (min(xs), min(ys), min(zs))
        size = (max(max(xs) - bmin[0], 1e-6),
                max(max(ys) - bmin[1], 1e-6),
                max(max(zs) - bmin[2], 1e-6))
        return bmin, size

    def _assign_id(self, p, highs, tmp_data):
        mode = p.id_source

        if mode == "PLASTICITY":
            all_ids = set()
            per_obj = {}
            for ob in highs:
                ids = plasticity_face_ids(ob.data)
                if ids is None:
                    raise ValueError(
                        "{} has no Plasticity groups (mesh['groups'])".format(ob.name))
                per_obj[ob] = ids
                all_ids.update(ids)
            lut = {fid: col for fid, col in zip(sorted(all_ids), palette(len(all_ids)))}
            mat = self._track(mat_color_attribute(TMP_PREFIX + "id"), tmp_data)
            for ob, ids in per_obj.items():
                cols = np.array([lut[i] for i in ids], dtype=np.float32)
                name = write_corner_colors(ob.data, cols)
                tmp_data.append(("attribute", (ob.data, name)))
            self._assign(highs, mat)

        elif mode == "COLOR_ATTR":
            missing = [ob.name for ob in highs if p.id_attribute not in ob.data.color_attributes]
            if missing:
                raise ValueError("Colour attribute '{}' missing on: {}".format(
                    p.id_attribute, ", ".join(missing[:5])))
            self._assign(highs, self._track(mat_color_attribute(p.id_attribute), tmp_data))

        elif mode == "MATERIAL":
            names = sorted({s.material.name for ob in highs for s in ob.material_slots
                            if s.material})
            if not names:
                raise ValueError("No material on the high poly")
            lut = {}
            for name, col in zip(names, palette(len(names))):
                lut[name] = self._track(mat_flat("id_" + name, col), tmp_data)
            for ob in highs:
                for slot in ob.material_slots:
                    if slot.material:
                        slot.material = lut[slot.material.name]

        else:  # OBJECT
            for ob, col in zip(highs, palette(len(highs))):
                self._assign([ob], self._track(mat_flat("id_" + ob.name, col), tmp_data))

    def _save_array(self, scene, arr, key, out_dir, prefix):
        depth, view = next((m[3], m[4]) for m in MAP_DEFS if m[0] == key)
        h, w = arr.shape[0], arr.shape[1]
        img = bpy.data.images.new(TMP_PREFIX + "save_" + key, w, h,
                                  alpha=False, float_buffer=True, is_data=(view == "Raw"))
        img.colorspace_settings.name = "Non-Color" if view == "Raw" else "sRGB"
        set_pixels(img, arr)

        ims = scene.render.image_settings
        ims.file_format = "PNG"
        ims.color_mode = "RGB"
        ims.color_depth = depth
        ims.compression = 15
        try:
            scene.view_settings.view_transform = view
        except TypeError:
            scene.view_settings.view_transform = "Standard"

        path = map_path(out_dir, prefix, key)
        img.save_render(filepath=path, scene=scene)
        bpy.data.images.remove(img)
        # reload from disk: the map becomes available in the Image Editor and
        # to the viewport preview, without re-baking
        result_image(out_dir, prefix, key)

