"""Copie l'extension dans le dossier de Blender.

Usage :
    python scripts/deploy.py
    python scripts/deploy.py --list
    python scripts/deploy.py --dest DOSSIER

Redemarre Blender ensuite.
"""

import argparse
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from build import EXCLUDE_DIRS, EXCLUDE_EXT, PKG, check_versions

ADDON = os.path.basename(PKG)
# Extensions need Blender 4.2
OLDEST = (4, 2)


def config_root():
    """Dossier de config de Blender."""
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or os.path.join(
            home, "AppData", "Roaming")
        return os.path.join(appdata, "Blender Foundation", "Blender")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "Blender")
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return os.path.join(config, "blender")


def parse_version(name):
    try:
        return tuple(int(part) for part in name.split("."))
    except ValueError:
        return ()


def find_targets(root):
    """Dossiers d'extensions, version recente en dernier."""
    if not os.path.isdir(root):
        return []
    names = [n for n in os.listdir(root)
             if parse_version(n) >= OLDEST and os.path.isdir(os.path.join(root, n))]
    return [os.path.join(root, n, "extensions", "user_default")
            for n in sorted(names, key=parse_version)]


def skip_files(_folder, names):
    return [n for n in names
            if n in EXCLUDE_DIRS or os.path.splitext(n)[1] in EXCLUDE_EXT]


def deploy(dest):
    """Remplace la copie installee."""
    target = os.path.join(dest, ADDON)
    if os.path.realpath(target) == os.path.realpath(PKG):
        raise SystemExit("la destination est le dossier source")
    if os.path.isdir(target):
        shutil.rmtree(target)
    shutil.copytree(PKG, target, ignore=skip_files)
    return target


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", help="dossier d'extensions a utiliser")
    parser.add_argument("--list", action="store_true",
                        help="affiche les dossiers trouves")
    args = parser.parse_args()

    targets = find_targets(config_root())
    if args.list:
        print("\n".join(targets) or "aucun dossier Blender trouve")
        return
    if not args.dest and not targets:
        raise SystemExit("aucun dossier Blender trouve, utilise --dest")

    check_versions()
    print("copie dans {}".format(deploy(args.dest or targets[-1])))
    print("redemarre Blender")


if __name__ == "__main__":
    main()
