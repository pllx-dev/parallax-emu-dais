"""Spawn dedupe rules (owner GO 2026-11-24; tests/test_dedupe_rules.py). The blanket "hide the leftover" of the
2026-11-20 list was unsafe (empty templates, named and helper NPCs only the leftover had), so each pair of
dedupe_data/pairs.json gets one case and one action, read-only, from .81's rows, its quest scripts and TAKP's spawns:

- event (first): either row is an event spawn (a content flag, or owned by the events step) -> keep (owner 2026-11-24).
- keep-condition / keep-quest (overrides): the leftover has a spawn condition, or a quest script names its spawn2 id,
  an NPC id that would vanish, or (by script file name) a mob that would vanish -> keep the leftover.
- 3: the template's group is empty -> keep the leftover (it is the real spawn).
- 4: the leftover has a named, rare, # helper or ambient-emote NPC the template lacks -> merge it into a copy of the
  template's group at the leftover's chance, then hide the leftover.
- 5: a generic mob found nowhere else in the zone -> merge when TAKP has it at that spot, else hide.
- 2: every leftover mob is on another spawn of the zone -> hide.  1: all in the template's group -> hide.
- flag: the template only spawns under a spawn condition the leftover lacks, or a grid we cannot hand over.

A roam grid only the leftover has goes to the template ("grid"). Respawn timers that differ are listed ("respawn"):
TAKP's timer when TAKP has a spawn at the spot, else ours stays. Weights are relative (zone/spawngroup.cpp:108), so a
merged NPC at the leftover's chance keeps roughly its odds.
"""

from dataclasses import dataclass, field

NEAR = (3.0, 3.0, 5.0)              # the pair finder's box (deploy/spawn_dupes_page.py)
TAKP_NEAR = (5.0, 5.0, 10.0)        # TAKP's rows, another lineage: a little wider
MOVEMENT_GRIDS = (1000000, 2999999)  # movement.py GRID_LOW/HIGH: its revert zeroes these, so they cannot move over
GENERIC_PREFIXES = ("a_", "an_")
SPAWN2_CALLS = ("disable_spawn2", "enable_spawn2", "update_spawn_timer", "GetSpawnByID", "get_spawn_by_id",
                "spawn_condition", "toggle_spawn_event")


@dataclass
class ZoneData:
    spawns: dict                      # spawn2 id -> spawn (id, group, x, y, z, respawn, variance, grid, cond, min_exp)
    entries: dict                     # spawngroup id -> [entry (npc, name, chance, rare, emote, race, bodytype)]
    leftovers: set = field(default_factory=set)       # every leftover id of the zone (never "elsewhere")
    quest_numbers: set = field(default_factory=set)   # every number in the zone's and global quest scripts
    quest_scripts: set = field(default_factory=set)   # lower-case script basenames (npc name or id), zone dir
    takp: list = field(default_factory=list)          # TAKP spawns of the zone: x, y, z, names, respawn
    quest_spawns: set = field(default_factory=set)    # spawn2 ids a script passes to a spawn2 call (SPAWN2_CALLS)


def special(e: dict) -> list:
    """Why an NPC is worth keeping on its own: a # helper, a rare spawn, an invisible/untargetable ambient or trap
    NPC (race 127, bodytype 11 or 66), or a named mob (capitalised, not "A_"/"An_")."""
    name = e["name"]
    why = []
    if name.startswith("#"):
        why.append("# helper")
    elif name[:1].isupper() and not name.lower().startswith(GENERIC_PREFIXES):
        why.append("named")
    if int(e.get("rare") or 0):
        why.append("rare")
    if int(e.get("race") or 0) == 127 or int(e.get("bodytype") or 0) in (11, 66):
        why.append("ambient/untargetable")
    return why


def _near(a: dict, b: dict, box=NEAR) -> bool:
    return all(abs(float(a[k]) - float(b[k])) < limit for k, limit in zip("xyz", box))


def _takp_at(spot: dict, data: ZoneData, names: set) -> dict | None:
    """TAKP's row for a spot: the one with the same spawn2 id (SoM-W's rows keep TAKP's ids), else the nearest in the
    box, a row sharing a mob name first."""
    same = [t for t in data.takp if int(t.get("id") or 0) == int(spot["id"])]
    if same:
        return same[0]
    found = [t for t in data.takp if _near(spot, t, TAKP_NEAR)]
    found.sort(key=lambda t: (not (t["names"] & names),
                              sum((float(spot[k]) - float(t[k])) ** 2 for k in "xyz")))
    return found[0] if found else None


def _surviving(data: ZoneData, template_id: int) -> tuple[set, set]:
    """Names and npc ids on the zone's other visible spawns, leftovers left out."""
    names, npcs = set(), set()
    for sid, s in data.spawns.items():
        if sid in data.leftovers or sid == template_id or int(s["min_exp"]) == 99:
            continue
        for e in data.entries.get(s["group"], []):
            names.add(e["name"])
            npcs.add(int(e["npc"]))
    return names, npcs


def _result(case, action, reason, merge=(), grid=None, respawn=None, note=""):
    return {"case": case, "action": action, "reason": reason + note, "merge": list(merge), "grid": grid, "respawn": respawn}


def classify(template_id: int, leftover_id: int, data: ZoneData) -> dict:
    t, left = data.spawns[template_id], data.spawns[leftover_id]
    t_entries, l_entries = data.entries.get(t["group"], []), data.entries.get(left["group"], [])
    t_names = {e["name"] for e in t_entries}
    t_npcs = {int(e["npc"]) for e in t_entries}

    for side, row in (("leftover", left), ("template", t)):
        if row.get("event"):
            return _result("event", "keep", f"the {side} is an event spawn ({row['event']}; the events step owns "
                                            "it): never hidden")
    if int(left["cond"]):
        return _result("keep-condition", "keep", f"the leftover spawns under spawn condition {left['cond']}")
    if leftover_id in data.quest_spawns:
        return _result("keep-quest", "keep", f"a quest script names spawn2 {leftover_id}")
    if not t_entries:
        return _result("3", "keep", "the template's spot is empty (no NPCs in its group): the leftover is the real "
                                    "spawn")

    other_names, other_npcs = _surviving(data, template_id)
    takp_spot = _takp_at(t, data, t_names)
    merge, dropped, via_elsewhere, kinds = [], [], [], set()
    for e in l_entries:
        if e["name"] in t_names:
            continue
        if e["name"] in other_names:
            via_elsewhere.append(e["name"])
            continue
        why = special(e)
        if why:
            merge.append(e)
            kinds.add("4")
        elif any(e["name"] in r["names"] for r in data.takp if _near(t, r, TAKP_NEAR)):
            merge.append(e)
            kinds.add("5")
        else:
            dropped.append(e)
    kept_npcs = t_npcs | other_npcs | {int(e["npc"]) for e in merge}
    for e in l_entries:
        npc = int(e["npc"])
        if npc in data.quest_numbers and npc not in kept_npcs:
            return _result("keep-quest", "keep", f"a quest script names NPC {npc} ({e['name']}), found on no other "
                                                 "spawn")
    for e in dropped:
        if e["name"].lower() in data.quest_scripts or str(e["npc"]) in data.quest_scripts:
            return _result("keep-quest", "keep", f"{e['name']} has a quest script and is on no other spawn")

    grid = None
    if int(left["grid"]) and not int(t["grid"]):
        if MOVEMENT_GRIDS[0] <= int(left["grid"]) <= MOVEMENT_GRIDS[1]:
            return _result("flag", "flag", f"the leftover walks grid {left['grid']} (movement's range; the movement "
                                           "step owns it), the template stands")
        grid = int(left["grid"])
    alternates = ""
    if int(t["cond"]) and int(t["cond"]) != int(left["cond"]):
        conds = {int(t["cond"])} | {int(s["cond"]) for sid, s in data.spawns.items()
                                    if sid not in data.leftovers and sid != template_id and int(s["min_exp"]) != 99
                                    and _near(t, s)}
        if 0 not in conds and len(conds) < 2:
            return _result("flag", "flag", f"the template spawns only under spawn condition {t['cond']}, the leftover "
                                           "always: hiding it could empty the spot")
        alternates = (" (the spot's template rows alternate under spawn conditions "
                      f"{'/'.join(map(str, sorted(conds)))}, like TAKP)")

    respawn = None
    if int(t["respawn"]) != int(left["respawn"]):
        respawn = {"ours": int(t["respawn"]), "leftover": int(left["respawn"]),
                   "takp": int(takp_spot["respawn"]) if takp_spot is not None else None}

    names = lambda rows: ", ".join(sorted({e["name"] for e in rows}))  # noqa: E731
    plan = [{"npc": int(e["npc"]), "name": e["name"], "chance": int(e["chance"])} for e in merge]
    if "4" in kinds:
        extra = f"; TAKP also has {names([e for e in merge if not special(e)])}" if "5" in kinds else ""
        return _result("4", "merge", f"the leftover has {names([e for e in merge if special(e)])} "
                                     f"({'; '.join(sorted({w for e in merge for w in special(e)}))}) the template "
                                     f"lacks: merged at the leftover's chance{extra}", plan, grid, respawn, alternates)
    if merge:
        return _result("5", "merge", f"{names(merge)} is on no other spawn here; TAKP has it at this spot: merged",
                       plan, grid, respawn, alternates)
    if dropped:
        return _result("5", "hide", f"{names(dropped)} is on no other spawn here and TAKP has no such mob at this "
                                    "spot", (), grid, respawn, alternates)
    if via_elsewhere:
        return _result("2", "hide", f"{', '.join(sorted(set(via_elsewhere)))} spawns elsewhere in the zone", (),
                       grid, respawn, alternates)
    return _result("1", "hide", "every leftover mob is in the template's group" if l_entries else
                   "the leftover's group is empty", (), grid, respawn, alternates)
