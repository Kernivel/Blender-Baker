"""What to bake: one job per material."""

import bpy

from .constants import BAKE_GROUP_KEY
from .groups import bake_targets, find_group, group_objects
from .parts import part_lows


class Job:
    """One set of maps."""

    def __init__(self, prefix, resolution, pairs):
        self.prefix = prefix
        self.resolution = resolution
        # (lows, highs) per bake group
        self.pairs = pairs

    @property
    def lows(self):
        return [ob for lows, _ in self.pairs for ob in lows]

    @property
    def highs(self):
        return [ob for _, highs in self.pairs for ob in highs]


def part_prefix(p, part):
    """File name start, safe on every system."""
    name = bpy.path.clean_name(part.name)
    prefix = p.name_prefix.strip()
    return "{}_{}".format(prefix, name) if prefix else name


def part_objects(scene, p):
    """Lows of every material."""
    uids = {part.uid for part in p.parts}
    return [ob for uid in uids for ob in part_lows(scene, uid)]


def split_groups(scene, p, lows):
    """((lows, highs) pairs, lows without high)."""
    by_group, alone = {}, []
    for ob in lows:
        uid = ob.get(BAKE_GROUP_KEY)
        if find_group(p, uid) < 0:
            alone.append(ob)
        else:
            by_group.setdefault(uid, []).append(ob)
    pairs = []
    for uid, group_lows in by_group.items():
        highs = group_objects(scene, uid)[0]
        if highs:
            pairs.append((group_lows, highs))
        else:
            alone.extend(group_lows)
    return pairs, alone


def list_jobs(context, p):
    """(jobs, error message or None)."""
    if not p.parts:
        return _single_job(context, p)
    jobs, names = [], set()
    for part in p.parts:
        lows = part_lows(context.scene, part.uid) if part.bake else []
        if not lows:
            continue
        pairs, alone = split_groups(context.scene, p, lows)
        if alone:
            return [], "{} low without high, first: {}".format(len(alone), alone[0].name)
        prefix = part_prefix(p, part)
        if prefix.lower() in names:
            return [], "Two materials share the file name {}".format(prefix)
        names.add(prefix.lower())
        jobs.append(Job(prefix, int(part.resolution), pairs))
    return jobs, None if jobs else "No material to bake"


def _single_job(context, p):
    """Without materials: one low, its highs."""
    low, highs, err = bake_targets(context, p)
    if err:
        return [], err
    if not low.data.uv_layers:
        return [], "The low poly has no UV map"
    if not highs:
        return [], "No high poly, see Input tab"
    prefix = p.name_prefix.strip() or low.name
    return [Job(prefix, int(p.resolution), [([low], highs)])], None


def preview_sets(context, p):
    """(file prefix, lows) for the map preview."""
    if p.parts:
        return [(part_prefix(p, part), part_lows(context.scene, part.uid))
                for part in p.parts]
    low = p.low_object or context.active_object
    if low is None or low.type != "MESH":
        return []
    return [(p.name_prefix.strip() or low.name, [low])]
