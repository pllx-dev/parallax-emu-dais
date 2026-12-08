"""Where our server gives an item, for the review list (owner 2026-10-11): zones, the NPCs that sell or drop
it, and the quest files that name it."""

import os
from dataclasses import dataclass, field

from parallax_eqemu.eradata import as_int, quests
from parallax_eqemu.eradata.zonewalk import Source, _pretty

SHOWN = 5          # entries a column shows before "+N more"
BLANK = {"zones": "", "npcs": "", "quests": ""}


@dataclass
class Where:
    zones: set = field(default_factory=set)
    sold_by: set = field(default_factory=set)       # (NPC name, zone)
    dropped_by: set = field(default_factory=set)    # (NPC name, zone)


def find(source: Source, wanted: set[int] | None) -> dict[int, Where]:
    """item -> Where, for the wanted items (None: every item) that a spawned NPC sells or drops, or a ground
    spawn, forage or fishing spot gives."""
    if wanted is not None and not wanted:
        return {}
    only = (lambda column: None) if wanted is None else (lambda column: (column, sorted(wanted)))
    zone_by_id = {as_int(row["zoneidnumber"]): row["short_name"]
                  for row in source.rows("zone", ["short_name", "zoneidnumber"])}
    group_zones: dict[int, set] = {}
    for row in source.rows("spawn2", ["spawngroupID", "zone"]):
        group_zones.setdefault(as_int(row["spawngroupID"]), set()).add(row["zone"])
    npc_zones: dict[int, set] = {}
    for row in source.rows("spawnentry", ["spawngroupID", "npcID"]):
        npc = as_int(row["npcID"])
        if npc is not None:
            npc_zones.setdefault(npc, set()).update(group_zones.get(as_int(row["spawngroupID"]), ()))
    by_table: dict[int, list] = {}
    by_merchant: dict[int, list] = {}
    for row in source.rows("npc_types", ["id", "name", "loottable_id", "merchant_id"]):
        places = npc_zones.get(as_int(row["id"]))
        if not places:
            continue
        name = _pretty(row["name"])
        for column, target in (("loottable_id", by_table), ("merchant_id", by_merchant)):
            key = as_int(row[column])
            if key:
                target.setdefault(key, []).extend((name, zone) for zone in places)
    by_drop: dict[int, list] = {}
    for row in source.rows("loottable_entries", ["loottable_id", "lootdrop_id"]):
        npcs = by_table.get(as_int(row["loottable_id"]))
        if npcs:
            by_drop.setdefault(as_int(row["lootdrop_id"]), []).extend(npcs)
    found: dict[int, Where] = {}

    def add(item, npcs, attr):
        if item is None or not npcs:
            return
        where = found.setdefault(item, Where())
        getattr(where, attr).update(npcs)
        where.zones.update(zone for _, zone in npcs)

    for row in source.rows("lootdrop_entries", ["lootdrop_id", "item_id"], only("item_id")):
        add(as_int(row["item_id"]), by_drop.get(as_int(row["lootdrop_id"])), "dropped_by")
    for row in source.rows("merchantlist", ["merchantid", "item"], only("item")):
        add(as_int(row["item"]), by_merchant.get(as_int(row["merchantid"])), "sold_by")
    for table, column in (("ground_spawns", "item"), ("forage", "Itemid"), ("fishing", "Itemid")):
        for row in source.rows(table, ["zoneid", column], only(column)):
            zone, item = zone_by_id.get(as_int(row["zoneid"])), as_int(row[column])
            if zone and item is not None:
                found.setdefault(item, Where()).zones.add(zone)
    return found


def quest_files(root: str, wanted: set[int]) -> dict[int, set[str]]:
    """item -> quest files (relative to root) whose item calls name it."""
    found: dict[int, set[str]] = {}
    for directory, _, files in os.walk(root):
        for name in files:
            if not name.endswith(quests.SUFFIXES):
                continue
            path = os.path.join(directory, name)
            with open(path, encoding="latin1") as handle:
                calls = quests.item_calls(handle.read(), os.path.splitext(name)[1])
            for item in calls:
                if item in wanted:
                    found.setdefault(item, set()).add(os.path.relpath(path, root).replace(os.sep, "/"))
    return found


def _capped(entries: list[str]) -> list[str]:
    shown = entries[:SHOWN]
    if len(entries) > SHOWN:
        shown.append(f"+{len(entries) - SHOWN} more")
    return shown


def _npcs(label: str, npcs: set) -> list[str]:
    entries = [f"{name} ({zone})" for name, zone in sorted(npcs)]
    return [f"{label} " + ", ".join(_capped(entries))] if entries else []


def columns(where: Where | None, files: set[str] | None) -> dict[str, str]:
    """The review list's zones, npcs and quests cells; blank for an item our server gives nowhere."""
    if where is None and not files:
        return dict(BLANK)
    where = where or Where()
    return {"zones": ", ".join(sorted(where.zones)),
            "npcs": "; ".join(_npcs("sold by", where.sold_by) + _npcs("dropped by", where.dropped_by)),
            "quests": ", ".join(_capped(sorted(files or ())))}
