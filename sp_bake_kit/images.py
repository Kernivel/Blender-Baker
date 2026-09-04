"""Pixel access, numpy post-processing and output files."""

import os

import bpy
import numpy as np

from .constants import MAP_DEFS


def get_pixels(img):
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, 4)


def set_pixels(img, arr):
    img.pixels.foreach_set(arr.ravel().astype(np.float32))
    img.update()


def yup_swizzle(arr):
    """Blender Z-up (x, y, z) -> Painter Y-up (x, z, -y), on 0..1 encoded data."""
    out = arr.copy()
    # the area outside the UV islands is black: leave it black instead of
    # repainting it blue through the 1 - G
    inside = (arr[..., :3] > 0.0).any(axis=-1)
    out[..., 1] = np.where(inside, arr[..., 2], 0.0)
    out[..., 2] = np.where(inside, 1.0 - arr[..., 1], 0.0)
    return out


def curvature_from_normal(arr, intensity):
    """Derivative of the tangent normal map (OpenGL) -> grey centred on 0.5."""
    nx = arr[..., 0] * 2.0 - 1.0
    ny = arr[..., 1] * 2.0 - 1.0
    gx = np.roll(nx, -1, axis=1) - np.roll(nx, 1, axis=1)
    gy = np.roll(ny, -1, axis=0) - np.roll(ny, 1, axis=0)
    # normalised on 1024 px so the look does not change with resolution
    scale = intensity * (arr.shape[1] / 1024.0)
    c = np.clip(0.5 + 0.5 * scale * (gx + gy), 0.0, 1.0)
    out = np.ones_like(arr)
    out[..., 0] = c
    out[..., 1] = c
    out[..., 2] = c
    return out


def map_path(out_dir, prefix, key):
    suffix = next(m[2] for m in MAP_DEFS if m[0] == key)
    return os.path.join(out_dir, "{}_{}.png".format(prefix, suffix))


def result_image(out_dir, prefix, key):
    """Image datablock pointing at the baked map on disk, or (None, path)."""
    path = map_path(out_dir, prefix, key)
    if not out_dir or not os.path.exists(path):
        return None, path

    name = os.path.splitext(os.path.basename(path))[0]
    img = bpy.data.images.get(name)
    if img is None:
        img = bpy.data.images.load(path, check_existing=True)
        img.name = name
    else:
        img.filepath = path
        img.source = "FILE"
        img.reload()
    img.colorspace_settings.name = "sRGB" if key == "id" else "Non-Color"
    return img, path
