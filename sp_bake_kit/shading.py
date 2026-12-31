"""Temporary materials assigned to the high poly while baking.

Cycles' Bevel node perturbs the shading normal by raytracing, so a NORMAL bake
picks the rounding up and the map gets a chamfer no geometry ever carried.
That is the whole point of the workflow (cf. Zen BBQ).
"""

import colorsys

import bpy

from .constants import OFFSET_KEY, TMP_PREFIX


# --- colour helpers --------------------------------------------------------

def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def palette(n):
    """n well separated sRGB colours (golden ratio around the hue circle)."""
    out = []
    for i in range(max(n, 1)):
        h = (i * 0.6180339887) % 1.0
        s = 0.65 + 0.30 * ((i % 3) / 2.0)
        v = 0.75 + 0.25 * (i % 2)
        out.append(colorsys.hsv_to_rgb(h, s, min(v, 1.0)))
    return out


# --- node helpers ----------------------------------------------------------

def _new_mat(name):
    mat = bpy.data.materials.new(TMP_PREFIX + name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)
    return mat, nt, out


def _emission_mat(name):
    mat, nt, out = _new_mat(name)
    emi = nt.nodes.new("ShaderNodeEmission")
    emi.location = (200, 0)
    nt.links.new(emi.outputs["Emission"], out.inputs["Surface"])
    return mat, nt, emi


def _bevel_node(nt, radius, samples, sharp_attr):
    """Bevel node, optionally with its radius driven by a 0/1 mask.

    Without a mask every geometrically sharp edge is rounded. With the
    `pbk_sharp` attribute written by the Plasticity conversion, only the edges
    classified as sharp are: a tangent fillet-to-plane junction is left alone.
    """
    bev = nt.nodes.new("ShaderNodeBevel")
    bev.location = (0, -100)
    bev.samples = samples
    if sharp_attr:
        attr = nt.nodes.new("ShaderNodeAttribute")
        attr.attribute_name = sharp_attr
        attr.location = (-450, -220)
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.location = (-250, -220)
        mul.inputs[1].default_value = radius
        nt.links.new(attr.outputs["Fac"], mul.inputs[0])
        nt.links.new(mul.outputs["Value"], bev.inputs["Radius"])
    else:
        bev.inputs["Radius"].default_value = radius
    return bev


def _tame_specular(bsdf, roughness):
    """Neutral grey, low specular: a mirror hides the very edge we are judging."""
    bsdf.inputs["Base Color"].default_value = (0.55, 0.55, 0.57, 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    for name, value in (("Metallic", 0.0), ("Specular IOR Level", 0.2), ("IOR", 1.3)):
        if name in bsdf.inputs:
            bsdf.inputs[name].default_value = value


# --- bake materials --------------------------------------------------------

def mat_bevel_normal(radius, samples, sharp_attr=None):
    """Diffuse whose normal comes from the Bevel node, used for the NORMAL bake."""
    mat, nt, out = _new_mat("bevel_normal")
    bsdf = nt.nodes.new("ShaderNodeBsdfDiffuse")
    bsdf.location = (200, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    if radius > 0.0:
        bev = _bevel_node(nt, radius, samples, sharp_attr)
        nt.links.new(bev.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def mat_world_normal(radius, samples, sharp_attr=None):
    """Emission = world normal encoded as n * 0.5 + 0.5, bevel included."""
    mat, nt, emi = _emission_mat("wsnormal")
    if radius > 0.0:
        src = _bevel_node(nt, radius, samples, sharp_attr)
    else:
        src = nt.nodes.new("ShaderNodeNewGeometry")
        src.location = (-300, 0)

    enc = nt.nodes.new("ShaderNodeVectorMath")
    enc.operation = "MULTIPLY_ADD"
    enc.location = (0, 0)
    enc.inputs[1].default_value = (0.5, 0.5, 0.5)
    enc.inputs[2].default_value = (0.5, 0.5, 0.5)
    nt.links.new(src.outputs["Normal"], enc.inputs[0])
    nt.links.new(enc.outputs["Vector"], emi.inputs["Color"])
    return mat


def mat_position(bmin, bsize):
    """Emission = world position normalised over the low poly bounding box."""
    mat, nt, emi = _emission_mat("position")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (-400, 0)
    sub = nt.nodes.new("ShaderNodeVectorMath")
    sub.operation = "SUBTRACT"
    sub.location = (-200, 0)
    sub.inputs[1].default_value = bmin
    div = nt.nodes.new("ShaderNodeVectorMath")
    div.operation = "DIVIDE"
    div.location = (0, 0)
    div.inputs[1].default_value = bsize
    # Undo the move made by the stage
    offset = nt.nodes.new("ShaderNodeAttribute")
    offset.attribute_type = "OBJECT"
    offset.attribute_name = OFFSET_KEY
    offset.location = (-600, -200)
    back = nt.nodes.new("ShaderNodeVectorMath")
    back.operation = "SUBTRACT"
    back.location = (-300, 0)
    nt.links.new(geo.outputs["Position"], back.inputs[0])
    nt.links.new(offset.outputs["Vector"], back.inputs[1])
    nt.links.new(back.outputs["Vector"], sub.inputs[0])
    nt.links.new(sub.outputs["Vector"], div.inputs[0])
    nt.links.new(div.outputs["Vector"], emi.inputs["Color"])
    return mat


def mat_occlusion(distance, samples, inside, invert):
    mat, nt, emi = _emission_mat("thickness" if inside else "ao")
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.location = (-200, 0)
    ao.samples = samples
    ao.inside = inside
    ao.only_local = True
    ao.inputs["Distance"].default_value = distance
    src = ao.outputs["AO"]
    if invert:
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "SUBTRACT"
        inv.location = (0, 0)
        inv.inputs[0].default_value = 1.0
        nt.links.new(src, inv.inputs[1])
        src = inv.outputs["Value"]
    nt.links.new(src, emi.inputs["Color"])
    return mat


def mat_flat(name, srgb):
    mat, nt, emi = _emission_mat(name)
    lin = [srgb_to_linear(c) for c in srgb]
    emi.inputs["Color"].default_value = (lin[0], lin[1], lin[2], 1.0)
    return mat


def mat_color_attribute(layer_name):
    mat, nt, emi = _emission_mat("id_attr")
    ca = nt.nodes.new("ShaderNodeVertexColor")
    ca.location = (-200, 0)
    ca.layer_name = layer_name
    nt.links.new(ca.outputs["Color"], emi.inputs["Color"])
    return mat


# --- preview materials -----------------------------------------------------

def mat_bevel_preview(radius, samples, roughness, sharp_attr=None):
    """Neutral grey surface whose normal comes from the Bevel node.

    Used to look at the chamfer on the high poly before baking anything.
    """
    mat, nt, out = _new_mat("bevel_preview")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (200, 0)
    _tame_specular(bsdf, roughness)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    if radius > 0.0:
        bev = _bevel_node(nt, radius, samples, sharp_attr)
        nt.links.new(bev.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def build_preview_nodes(mat, img, key, normal_format, roughness=0.5):
    """Map preview material: the normal map is lit, every other map is flat."""
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.location = (-700, 0)
    # an ID map has to read as flat colours, never interpolated
    tex.interpolation = "Closest" if key == "id" else "Linear"

    if key != "normal":
        emi = nt.nodes.new("ShaderNodeEmission")
        emi.location = (100, 0)
        nt.links.new(tex.outputs["Color"], emi.inputs["Color"])
        nt.links.new(emi.outputs["Emission"], out.inputs["Surface"])
        return

    src = tex.outputs["Color"]
    if normal_format == "DIRECTX":
        # the Normal Map node expects OpenGL, so flip green back
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        sep.location = (-500, 0)
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "SUBTRACT"
        inv.location = (-350, -150)
        inv.inputs[0].default_value = 1.0
        com = nt.nodes.new("ShaderNodeCombineColor")
        com.location = (-200, 0)
        nt.links.new(src, sep.inputs["Color"])
        nt.links.new(sep.outputs["Green"], inv.inputs[1])
        nt.links.new(sep.outputs["Red"], com.inputs["Red"])
        nt.links.new(inv.outputs["Value"], com.inputs["Green"])
        nt.links.new(sep.outputs["Blue"], com.inputs["Blue"])
        src = com.outputs["Color"]

    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nmap.location = (-50, -150)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (150, 0)
    _tame_specular(bsdf, roughness)
    nt.links.new(src, nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
