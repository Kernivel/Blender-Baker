"""Fabrique le zip installable de SP Bake Kit.

Usage :
    python build.py

Produit sp_bake_kit-<version>.zip a cote de ce script, pret pour
Edit > Preferences > Add-ons > Install from Disk.
"""

import os
import re
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "sp_bake_kit")
MANIFEST = os.path.join(PKG, "blender_manifest.toml")

# tout ce qui n'est pas du code source de l'extension
EXCLUDE_DIRS = {"__pycache__", ".git"}
EXCLUDE_EXT = {".pyc", ".pyo"}


def version():
    with open(MANIFEST, encoding="utf-8") as fh:
        match = re.search(r'^version\s*=\s*"([^"]+)"', fh.read(), re.MULTILINE)
    if not match:
        raise SystemExit("version introuvable dans blender_manifest.toml")
    return match.group(1)


def build():
    out = os.path.join(HERE, "sp_bake_kit-{}.zip".format(version()))
    if os.path.exists(out):
        os.remove(out)

    written = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(PKG):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_DIRS)
            for name in sorted(files):
                if os.path.splitext(name)[1] in EXCLUDE_EXT:
                    continue
                path = os.path.join(root, name)
                # le zip doit contenir le dossier du paquet a sa racine
                arc = os.path.relpath(path, HERE).replace(os.sep, "/")
                zf.write(path, arc)
                written.append(arc)

    print("{} ({} fichiers, {:.1f} Ko)".format(
        out, len(written), os.path.getsize(out) / 1024.0))
    for arc in written:
        print("   ", arc)
    return out


if __name__ == "__main__":
    build()
