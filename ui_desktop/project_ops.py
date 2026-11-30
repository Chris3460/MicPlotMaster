"""
Shared data operations for the Show and Cast pages.

Everything here works directly on a ProjectData object and has no UI code,
so both pages stay in sync and the rules live in exactly one place.
"""
from __future__ import annotations

import math
from contextlib import contextmanager

from core.project import ProjectData, Scene
from core.timeline import derive_actor_timelines

SORT_AZ = "Alphabetical (A-Z)"
SORT_ZA = "Alphabetical (Z-A)"
SORT_ADDED = "Added order"
SORT_ADDED_REV = "Added order reversed"
SORT_CUSTOM = "Custom"

ACTOR_SORT_MODES = [SORT_AZ, SORT_ZA, SORT_ADDED, SORT_ADDED_REV]
CHARACTER_SORT_MODES = ACTOR_SORT_MODES + [SORT_CUSTOM]


# ---------------------------------------------------------------------
# Sorting
# ---------------------------------------------------------------------
def sort_by_mode(names: list[str], mode: str, added_order: list[str] | None = None) -> list[str]:
    """Sort `names` by one of the standard modes. `added_order` is the master list order."""
    names = list(names)
    if mode == SORT_AZ:
        return sorted(names, key=str.casefold)
    if mode == SORT_ZA:
        return sorted(names, key=str.casefold, reverse=True)
    if mode in (SORT_ADDED, SORT_ADDED_REV):
        order = {n: i for i, n in enumerate(added_order or names)}
        out = sorted(names, key=lambda n: order.get(n, 10**9))
        return out if mode == SORT_ADDED else list(reversed(out))
    return names


def sync_custom_order(project: ProjectData) -> list[str]:
    """Keep the global custom character order aligned with project.characters."""
    existing = set(project.characters)
    order = [c for c in (project.all_character_custom_order or []) if c in existing]
    for c in project.characters:
        if c not in order:
            order.append(c)
    project.all_character_custom_order = order
    return order


def ordered_characters(project: ProjectData) -> list[str]:
    mode = project.character_sort_mode or SORT_AZ
    if mode == SORT_CUSTOM:
        return list(sync_custom_order(project))
    return sort_by_mode(project.characters, mode, project.characters)


def ordered_actors(project: ProjectData) -> list[str]:
    mode = getattr(project, "actor_sort_mode", SORT_AZ) or SORT_AZ
    return sort_by_mode(project.actors, mode, project.actors)


# ---------------------------------------------------------------------
# Scene helpers
# ---------------------------------------------------------------------
def is_intermission(scene: Scene) -> bool:
    return "intermission" in (scene.name or "").lower() or not scene.characters


def scene_pages(scene: Scene) -> str:
    s, e = scene.start_page or 0, scene.end_page or 0
    if s and e and s != e:
        return f"p{s}-{e}"
    if s or e:
        return f"p{s or e}"
    return ""


def actors_in_scene(project: ProjectData, scene: Scene) -> list[str]:
    """Cast actors (not characters) in a scene, A-Z. Uncast characters are skipped."""
    found = set()
    for ch in scene.characters:
        actor = project.character_to_actor.get(ch)
        if actor:
            found.add(actor)
    return sorted(found, key=str.lower)


def uncast_in_scene(project: ProjectData, scene: Scene) -> list[str]:
    return [c for c in scene.characters if not project.character_to_actor.get(c)]


def next_scene_id(project: ProjectData) -> int:
    """Always unique, even after scenes have been deleted (len() could repeat an id)."""
    return max((s.id for s in project.scenes), default=-1) + 1


def sort_scenes_by_pages(project: ProjectData) -> None:
    project.scenes.sort(key=lambda s: (s.start_page or 0, s.end_page or 0))


def delete_scene(project: ProjectData, scene: Scene) -> None:
    project.scenes.remove(scene)
    project.dca_names.pop(scene.id, None)
    project.dca_assignments.pop(scene.id, None)


# ---------------------------------------------------------------------
# Characters
# ---------------------------------------------------------------------
def find_character(project: ProjectData, name: str, exclude: str | None = None) -> str | None:
    target = name.strip().casefold()
    skip = exclude.strip().casefold() if exclude else None
    for c in project.characters:
        key = c.strip().casefold()
        if key == target and key != skip:
            return c
    return None


def add_character(project: ProjectData, name: str) -> str:
    """Create the character if needed and return its canonical name."""
    name = name.strip()
    existing = find_character(project, name)
    if existing:
        return existing
    project.characters.append(name)
    project.character_to_actor.setdefault(name, None)
    sync_custom_order(project)
    return name


def rename_character(project: ProjectData, old: str, new: str) -> bool:
    new = new.strip()
    if not new or new == old or find_character(project, new, exclude=old):
        return False
    project.characters = [new if c == old else c for c in project.characters]
    if old in project.character_to_actor:
        project.character_to_actor[new] = project.character_to_actor.pop(old)
    else:
        project.character_to_actor.setdefault(new, None)
    if old in project.character_groups:
        project.character_groups[new] = project.character_groups.pop(old)
    for sc in project.scenes:
        sc.characters = [new if c == old else c for c in sc.characters]
    project.all_character_custom_order = [
        new if c == old else c for c in (project.all_character_custom_order or [])
    ]
    sync_custom_order(project)
    return True


def delete_character(project: ProjectData, name: str) -> None:
    old_actor = project.character_to_actor.get(name)
    project.characters = [c for c in project.characters if c != name]
    project.character_to_actor.pop(name, None)
    project.character_groups.pop(name, None)
    for sc in project.scenes:
        sc.characters = [c for c in sc.characters if c != name]
    sync_custom_order(project)
    if old_actor:
        prune_dca(project, old_actor)


# ---------------------------------------------------------------------
# Actors / casting
# ---------------------------------------------------------------------
def prune_dca(project: ProjectData, actor: str) -> None:
    """Drop DCA entries for an actor in scenes where they no longer appear."""
    for sc in project.scenes:
        assign = project.dca_assignments.get(sc.id)
        if assign and actor in assign and actor not in actors_in_scene(project, sc):
            del assign[actor]


def cast_actor(project: ProjectData, character: str, actor: str | None) -> bool:
    """
    Cast `actor` (or None to clear) as `character`.
    Returns True if this created a brand-new actor.
    """
    actor = (actor or "").strip() or None
    previous = project.character_to_actor.get(character)
    if actor == previous:
        return False

    created = False
    if actor and actor not in project.actors:
        project.actors.append(actor)
        created = True

    project.character_to_actor[character] = actor
    if previous:
        prune_dca(project, previous)
    return created


def rename_actor(project: ProjectData, old: str, new: str) -> bool:
    new = new.strip()
    if not new or new == old or new in project.actors:
        return False

    project.actors = [new if a == old else a for a in project.actors]

    for ch, a in list(project.character_to_actor.items()):
        if a == old:
            project.character_to_actor[ch] = new

    if old in project.actor_groups:
        project.actor_groups[new] = project.actor_groups.pop(old)

    for assign in project.dca_assignments.values():
        if old in assign:
            assign[new] = assign.pop(old)

    for a in project.assignments:
        a.actors = [new if x == old else x for x in a.actors]

    renamed = {
        ((new if actor == old else actor), idx): mic
        for (actor, idx), mic in project.mic_scene_overrides.items()
    }
    project.mic_scene_overrides.clear()      # in place: other views hold this dict
    project.mic_scene_overrides.update(renamed)
    if old in project.plan_snapshot:
        project.plan_snapshot[new] = project.plan_snapshot.pop(old)
    return True


def characters_for_actor(project: ProjectData, actor: str) -> list[str]:
    return [c for c, a in project.character_to_actor.items() if a == actor]


def delete_actor(project: ProjectData, actor: str) -> None:
    project.actors = [a for a in project.actors if a != actor]
    for ch, a in list(project.character_to_actor.items()):
        if a == actor:
            project.character_to_actor[ch] = None
    project.actor_groups.pop(actor, None)
    for assign in project.dca_assignments.values():
        assign.pop(actor, None)


# ---------------------------------------------------------------------
# Mic overrides follow their scene
# ---------------------------------------------------------------------
# project.mic_scene_overrides is keyed by (actor, scene POSITION) and the timeline,
# final output and Excel export all read it that way. Positions change whenever a scene
# is added, deleted or moved (page numbers re-sort the list), so after any such edit we
# translate every override to the scene's NEW position. Overrides for deleted scenes go.
def remap_scene_overrides(project: ProjectData, ids_before: list[int]) -> None:
    new_index = {s.id: i for i, s in enumerate(project.scenes)}
    remapped = {}
    for (actor, idx), mic in project.mic_scene_overrides.items():
        if 0 <= idx < len(ids_before):
            sid = ids_before[idx]
            if sid in new_index:
                remapped[(actor, new_index[sid])] = mic
    project.mic_scene_overrides.clear()
    project.mic_scene_overrides.update(remapped)


@contextmanager
def preserve_scene_overrides(project: ProjectData):
    """Wrap any code that adds / deletes / re-sorts scenes."""
    ids_before = [s.id for s in project.scenes]
    try:
        yield
    finally:
        remap_scene_overrides(project, ids_before)


# ---------------------------------------------------------------------
# Is the mic plan still valid for the current show?
# ---------------------------------------------------------------------
def mic_demand_snapshot(project: ProjectData) -> dict[str, list[int]]:
    """Everyone who needs a mic (incl. UNCAST placeholders) -> the scene IDs they are in."""
    ids = [s.id for s in project.scenes]
    return {
        actor: sorted(ids[i] for i in t.indices)
        for actor, t in derive_actor_timelines(project, include_uncast=True).items()
    }


def _names(items: list[str], limit: int = 4) -> str:
    shown = ", ".join(items[:limit])
    return shown + (f" (+{len(items) - limit} more)" if len(items) > limit else "")


def describe_plan_changes(old: dict, new: dict) -> list[str]:
    """
    Human-readable differences between the show when the plan was made (`old`) and now.
    An `old` value of None means 'scenes unknown' (file saved before change tracking):
    only who needs a mic is compared.
    """
    key = str.casefold
    added = sorted(set(new) - set(old), key=key)
    removed = sorted(set(old) - set(new), key=key)
    changed = sorted(
        (a for a in set(new) & set(old)
         if old[a] is not None and sorted(old[a]) != sorted(new[a])),
        key=key,
    )
    out = []
    if added:
        out.append(f"{len(added)} new mic user(s) not on any mic: {_names(added)}")
    if removed:
        out.append(f"{len(removed)} no longer need a mic: {_names(removed)}")
    if changed:
        out.append(f"{len(changed)} now appear in different scenes: {_names(changed)}")
    return out


# ---------------------------------------------------------------------
# Mic demand (drives the demand chart)
# ---------------------------------------------------------------------
def scene_demand(project: ProjectData) -> list[list[str]]:
    """
    For every scene (in order) the people on stage who need a mic.
    Uses the same timelines as the optimizer, so UNCAST placeholders count too.
    """
    per_scene: list[list[str]] = [[] for _ in project.scenes]
    for actor, tl in derive_actor_timelines(project, include_uncast=True).items():
        for i in tl.indices:
            if 0 <= i < len(per_scene):
                per_scene[i].append(actor)
    for names in per_scene:
        names.sort(key=str.casefold)
    return per_scene


def demand_summary(per_scene: list[list[str]], available: int, max_sharers: int) -> dict:
    """
    Facts about mic demand.

    peak         : most people on stage at once. Two people in the same scene can never
                   share a mic, so you need AT LEAST this many mics.
    people       : everyone who needs a mic over the whole show (= mics needed if nobody shared).
    lower_bound  : fewest mics that could possibly work = max(peak, ceil(people / max_sharers)).
                   It is a floor, not a promise: real overlaps may need more.
    """
    counts = [len(n) for n in per_scene]
    peak = max(counts, default=0)
    people = len({a for names in per_scene for a in names})
    k = max(1, int(max_sharers))
    return {
        "counts": counts,
        "peak": peak,
        "peak_scenes": [i for i, c in enumerate(counts) if peak and c == peak],
        "people": people,
        "lower_bound": max(peak, math.ceil(people / k)) if people else 0,
        "over_scenes": [i for i, c in enumerate(counts) if available and c > available],
        "must_share": max(0, people - available),
    }


# ---------------------------------------------------------------------
# Copy a scene's DCA setup to other scenes (reprises, repeated numbers)
# ---------------------------------------------------------------------
def copy_dca_setup(
    project: ProjectData,
    source: Scene,
    targets: list[Scene],
    copy_assignments: bool = True,
    skip_existing: bool = True,
) -> list[dict]:
    """
    Copy `source`'s DCA names (and, optionally, each actor's DCA) to every target scene.

    Assignments only go to actors who are actually in the target scene, because a reprise
    often has a different cast. Returns one result per target:
      {"scene", "skipped"}                          - target already had DCAs and skip_existing
      {"scene", "skipped": False, "assigned", "unassigned": [actors in the scene with no DCA]}
    """
    names = list(project.dca_names.get(source.id, []))
    source_assign = project.dca_assignments.get(source.id, {})
    results: list[dict] = []

    for target in targets:
        if target.id == source.id:
            continue
        if skip_existing and project.dca_names.get(target.id):
            results.append({"scene": target, "skipped": True})
            continue

        in_scene = actors_in_scene(project, target)
        copied = (
            {a: d for a, d in source_assign.items() if a in in_scene and d in names}
            if copy_assignments else {}
        )
        project.dca_names[target.id] = list(names)
        project.dca_assignments[target.id] = copied
        results.append({
            "scene": target,
            "skipped": False,
            "assigned": len(copied),
            "unassigned": [a for a in in_scene if a not in copied],
        })
    return results


def describe_order_changes(old_order: list[int], scenes: list[Scene]) -> list[str]:
    """
    Did scenes that weren't neighbours when the plan was built become neighbours?

    Adjacent-scene risk (an actor handing a mic over between back-to-back scenes) depends on
    which scenes sit next to each other, so a plan can become risky when scenes are moved, or
    when a scene is removed from between two others. Adding a scene never creates a new
    neighbouring pair of existing scenes (it can only separate them), so it is not reported.
    """
    if not old_order:
        return []
    known = set(old_order)
    old_pairs = set(zip(old_order, old_order[1:]))
    new_pairs = [
        (a, b)
        for a, b in zip(scenes, scenes[1:])
        if a.id in known and b.id in known and (a.id, b.id) not in old_pairs
    ]
    if not new_pairs:
        return []
    shown = "; ".join(f"'{b.name}' now follows '{a.name}'" for a, b in new_pairs[:3])
    if len(new_pairs) > 3:
        shown += f" (+{len(new_pairs) - 3} more)"
    n = len(new_pairs)
    return [
        f"{n} pair{'s' if n != 1 else ''} of scenes are now back-to-back that weren't when the plan "
        f"was made (scenes were moved or removed): {shown}"
    ]
