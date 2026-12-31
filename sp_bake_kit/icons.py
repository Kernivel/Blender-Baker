"""Addon logo, loaded as a Blender icon."""

import os

import bpy.utils.previews

LOGO_PATH = os.path.join(os.path.dirname(__file__), "icons", "logo.png")

_previews = None


def load_icons():
    global _previews
    _previews = bpy.utils.previews.new()
    _previews.load("logo", LOGO_PATH, "IMAGE")


def free_icons():
    global _previews
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None


def logo_icon():
    """Icon id, or 0 when not loaded."""
    return _previews["logo"].icon_id if _previews else 0
