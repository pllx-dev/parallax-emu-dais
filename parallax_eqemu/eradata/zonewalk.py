"""Zone pictures per source (SoM-W, TAKP, Quarm, PEQ) and the five-group comparison.

A picture follows every chain from one zone: spawn points -> spawn groups -> NPCs -> loot and merchant items,
faction, spell list, patrol path; doors, zone lines, ground spawns, forage, fishing, traps, objects, zone settings
and the zone's quest file names. Reference sources read their own schema through the field map, so every picture
uses OUR column names.
"""

import math
import re
from dataclasses import dataclass, field

from parallax_eqemu import era
from parallax_eqemu.eradata import Query, as_int, fieldmap

GROUPS = ("must_have", "probably", "differs", "ours_only", "beyond_ldon")
MATCH_RADIUS = 100.0
LABEL = {"takp": "TAKP", "quarm": "Quarm"}
REFERENCES = ("takp", "quarm")
# Our tables with an instance version column: only version 0 is the open-world zone.
VERSIONED = frozenset({"zone", "spawn2", "doors", "zone_points", "ground_spawns", "object", "traps"})
SETTINGS = ("safe_x", "safe_y", "safe_z", "canlevitate", "castoutdoor", "map_file_name")
# EQEmu zone/entity.cpp EntityList::MakeNameUnique: names <name>000 to <name>299, then logs "Unable to find unique
# name" and the spawn fails (seen on .73 2026-10-10: griegsend, 325 spawns of "trap", 25 errors).
UNIQUE_NAMES = 300
# Tables our database may lack: the SoM-W template ships no spawn2_disabled (EQEmu creates it by migration at
# boot), and a missing one means no spawn is disabled. Any other missing table is an error, never zero rows.
OPTIONAL_TABLES = frozenset({"spawn2_disabled"})
# Reference spawn2.enabled as our spawn2_disabled.disabled (the field maps' spawn2 join).
DISABLED_JOIN = "spawn2_disabled.disabled"
# Item names a rolled-up loot or merchant line shows; the finding's detail lists them all.
SHOWN_ITEMS = 5
ITEM_SETS = ("ground", "forage", "fishing")
KEYED_SETS = ("doors", "zone_points")        # (name or number, destination) pairs
NOWHERE = ("NONE", "", "None", None)
SET_WORDS = (("doors", "door"), ("zone_points", "zone line"), ("ground", "ground item"),
             ("forage", "forage item"), ("fishing", "fishing item"), ("objects", "object"))


class Source:
    """One database to walk: ours (no map) or a reference read through its field map. tables, when given, lists
    the tables our database has: a missing OPTIONAL_TABLES table reads as no rows, any other raises."""

    def __init__(self, name: str, query: Query, prefix: str, fmap: dict | None = None,
                 tables: frozenset | None = None):
        self.name, self.query, self.prefix, self.fmap, self.tables = name, query, prefix, fmap, tables

    def rows(self, table: str, columns: list[str], where_in: tuple[str, list] | None = None) -> list[dict]:
        if self.fmap is None and self.tables is not None and table not in self.tables:
            if table not in OPTIONAL_TABLES:
                raise ValueError(f"{self.name} has no {table} table")
            return []
        if where_in is not None and not where_in[1]:
            return []
        if self.fmap is None:
            return self._our_rows(table, columns, where_in)
        entry = self.fmap["tables"].get(table)
        if entry is None:
            return []
        where = ""
        if where_in:
            theirs = entry["fields"][where_in[0]]["theirs"]
            where = f"`{theirs}` IN ({', '.join(_lit(v) for v in where_in[1])})"
        sql, their_columns = fieldmap.select_sql(self.fmap, table, self.prefix, where)
        out = []
        for row in self.query(sql):
            mapped = fieldmap.translate(self.fmap, table, dict(zip(their_columns, row)))
            out.append({column: mapped.get(column) for column in columns})
        return out

    def _our_rows(self, table: str, columns: list[str], where_in) -> list[dict]:
        conditions = ["`version` = 0"] if table in VERSIONED else []
        if where_in:
            conditions.append(f"`{where_in[0]}` IN ({', '.join(_lit(v) for v in where_in[1])})")
        sql = f"SELECT {', '.join(f'`{c}`' for c in columns)} FROM {self.prefix}`{table}`"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        return [dict(zip(columns, row)) for row in self.query(sql)]


def _lit(value) -> str:
    """A filter literal that means exactly the value given: NULL and fractional numbers are refused, not rewritten."""
    if value is None:
        raise ValueError("NULL filter value")
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"fractional filter value {value!r}")
        return str(int(value))
    if isinstance(value, int) or str(value).lstrip("-").isdigit():
        return str(int(value))
    if not re.fullmatch(r"[A-Za-z0-9_]+", str(value)):
        raise ValueError(f"unsafe filter value {value!r}")
    return f"'{value}'"


@dataclass(frozen=True)
class NPC:
    key: str
    id: int
    name: str
    level: int | None
    spawns: tuple
    loot: frozenset
    merchant: frozenset
    faction: int | None
    spells: int | None
    path_points: int
    faction_missing: bool = False     # ours only: a faction id with no npc_faction row
    sole_spawns: int = 0              # spawn points whose spawn group holds only this NPC
    faction_name: str | None = None   # the primary faction's faction_list name, None when it cannot be named
    disabled: bool = False            # every spawn point of it in this zone is shipped disabled


@dataclass(frozen=True)
class ZonePicture:
    zone: str
    source: str
    npcs: dict
    doors: frozenset
    zone_points: frozenset
    ground: frozenset
    forage: frozenset
    fishing: frozenset
    traps: int
    objects: frozenset
    settings: dict
    quests: frozenset


@dataclass(frozen=True)
class ZoneFinding:
    zone: str
    group: str
    subject: str
    text: str
    detail: dict = field(default_factory=dict)


def normal(name: str) -> str:
    return re.sub(r"\s+", " ", str(name).replace("#", " ").replace("_", " ")).strip().lower()


def _pretty(name: str) -> str:
    return re.sub(r"\s+", " ", str(name).replace("#", "").replace("_", " ")).strip()


def _setting(value):
    """Numbers compare by value whatever text form the database returned them in; an empty text is NULL."""
    if value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return int(number) if number.is_integer() else number


def _grouped(rows: list[dict], key: str, value: str) -> dict[int, set]:
    out: dict[int, set] = {}
    for row in rows:
        out.setdefault(as_int(row[key]), set()).add(as_int(row[value]))
    return out


def _disabled_spawns(source: Source, spawns: list[dict]) -> set[int]:
    """Spawn point ids shipped disabled. A reference reads its spawn2.enabled through the map's spawn2_disabled
    join (already on each spawn row); ours reads spawn2_disabled at instance 0, where a missing row means enabled."""
    if source.fmap is not None:
        return {as_int(s["id"]) for s in spawns if as_int(s.get(DISABLED_JOIN))}
    rows = source.rows("spawn2_disabled", ["spawn2_id", "instance_id", "disabled"],
                       ("spawn2_id", sorted({as_int(s["id"]) for s in spawns})))
    return {as_int(r["spawn2_id"]) for r in rows if as_int(r["instance_id"]) == 0 and as_int(r["disabled"])}


def _faction_names(source: Source, npc_rows: dict) -> tuple[dict[int, str | None], set[int]]:
    """npc_faction id -> its primary faction's faction_list name (None when it cannot be named), and the
    npc_faction ids that have a row at all."""
    wanted = sorted({as_int(n["npc_faction_id"]) for n in npc_rows.values()} - {0, None})
    primary = {as_int(r["id"]): as_int(r["primaryfaction"])
               for r in source.rows("npc_faction", ["id", "primaryfaction"], ("id", wanted))}
    names = {as_int(r["id"]): str(r["name"]) for r in source.rows(
        "faction_list", ["id", "name"], ("id", sorted(set(primary.values()) - {0, None})))
        if r["name"] not in (None, "")}
    return {key: names.get(value) for key, value in primary.items()}, set(primary)


def _npcs(source: Source, zone: str, zone_id: int | None) -> dict[str, NPC]:
    columns = ["id", "spawngroupID", "zone", "x", "y", "z", "pathgrid"]
    if source.fmap is not None and DISABLED_JOIN in source.fmap["tables"].get("spawn2", {}).get("joins", {}):
        columns.append(DISABLED_JOIN)
    spawns = source.rows("spawn2", columns, ("zone", [zone]))
    disabled = _disabled_spawns(source, spawns)
    entries = source.rows("spawnentry", ["spawngroupID", "npcID"],
                          ("spawngroupID", sorted({as_int(s["spawngroupID"]) for s in spawns})))
    npc_rows = {as_int(n["id"]): n for n in source.rows(
        "npc_types", ["id", "name", "level", "loottable_id", "merchant_id", "npc_faction_id", "npc_spells_id"],
        ("id", sorted({as_int(e["npcID"]) for e in entries})))}
    lte = source.rows("loottable_entries", ["loottable_id", "lootdrop_id"],
                      ("loottable_id", sorted({as_int(n["loottable_id"]) for n in npc_rows.values()} - {0, None})))
    drops = _grouped(source.rows("lootdrop_entries", ["lootdrop_id", "item_id"],
                                 ("lootdrop_id", sorted({as_int(r["lootdrop_id"]) for r in lte}))),
                     "lootdrop_id", "item_id")
    loot_by_table: dict[int, set] = {}
    for row in lte:
        loot_by_table.setdefault(as_int(row["loottable_id"]), set()).update(drops.get(as_int(row["lootdrop_id"]), ()))
    stock = _grouped(source.rows("merchantlist", ["merchantid", "item"],
                                 ("merchantid", sorted({as_int(n["merchant_id"]) for n in npc_rows.values()} - {0, None}))),
                     "merchantid", "item")
    points_by_grid: dict[int, int] = {}
    for row in source.rows("grid_entries", ["gridid", "zoneid", "number"], ("zoneid", [zone_id])):
        points_by_grid[as_int(row["gridid"])] = points_by_grid.get(as_int(row["gridid"]), 0) + 1
    group_npcs = _grouped(entries, "spawngroupID", "npcID")
    faction_names, known_factions = _faction_names(source, npc_rows)

    spawn_points: dict[int, list] = {}
    grids_of: dict[int, set] = {}
    sole: dict[int, int] = {}
    enabled_points: dict[int, int] = {}
    for spawn in spawns:
        choices = group_npcs.get(as_int(spawn["spawngroupID"]), ())
        if len(choices) == 1:
            only = next(iter(choices))
            sole[only] = sole.get(only, 0) + 1
        for npc_id in choices:
            spawn_points.setdefault(npc_id, []).append(
                tuple(float(spawn[axis] or 0) for axis in ("x", "y", "z")))
            grids_of.setdefault(npc_id, set()).add(as_int(spawn["pathgrid"]) or 0)
            if as_int(spawn["id"]) not in disabled:
                enabled_points[npc_id] = enabled_points.get(npc_id, 0) + 1
    npcs = {}
    for npc_id, row in npc_rows.items():
        path_points = max((points_by_grid.get(grid, 0) for grid in grids_of.get(npc_id, ()) if grid), default=0)
        npcs[str(npc_id)] = NPC(str(npc_id), npc_id, str(row["name"]), as_int(row["level"]),
                                tuple(sorted(spawn_points.get(npc_id, []))),
                                frozenset(loot_by_table.get(as_int(row["loottable_id"]), ())),
                                frozenset(stock.get(as_int(row["merchant_id"]), ())),
                                as_int(row["npc_faction_id"]), as_int(row["npc_spells_id"]), path_points,
                                source.fmap is None and as_int(row["npc_faction_id"]) not in (0, None)
                                and as_int(row["npc_faction_id"]) not in known_factions,
                                sole.get(npc_id, 0), faction_names.get(as_int(row["npc_faction_id"])),
                                bool(spawn_points.get(npc_id)) and not enabled_points.get(npc_id))
    return npcs


def read_zone_names(source: Source) -> dict[int, str]:
    """Zone id -> short name for one source: read once, shared by every zone a walk visits."""
    return {as_int(r["zoneidnumber"]): str(r["short_name"])
            for r in source.rows("zone", ["short_name", "zoneidnumber"])}


def walk(source: Source, zone: str, quest_files=frozenset(), zone_names: dict[int, str] | None = None
         ) -> ZonePicture | None:
    zone_rows = source.rows("zone", ["short_name", "zoneidnumber", *SETTINGS], ("short_name", [zone]))
    if not zone_rows:
        return None
    zone_row = zone_rows[0]
    zone_id = as_int(zone_row["zoneidnumber"])

    def items(table, column):
        return frozenset(as_int(r[column]) for r in source.rows(table, ["zoneid", column], ("zoneid", [zone_id])))

    if zone_names is None:
        zone_names = read_zone_names(source)
    doors = source.rows("doors", ["zone", "name", "dest_zone"], ("zone", [zone]))
    lines = source.rows("zone_points", ["zone", "number", "target_zone_id"], ("zone", [zone]))
    objects = source.rows("object", ["zoneid", "objectname"], ("zoneid", [zone_id]))
    return ZonePicture(
        zone=zone, source=source.name, npcs=_npcs(source, zone, zone_id),
        doors=frozenset((str(r["name"]), str(r["dest_zone"])) for r in doors),
        zone_points=frozenset((as_int(r["number"]), zone_names.get(as_int(r["target_zone_id"]), str(r["target_zone_id"])))
                              for r in lines),
        ground=items("ground_spawns", "item"), forage=items("forage", "Itemid"), fishing=items("fishing", "Itemid"),
        traps=len(source.rows("traps", ["id", "zone"], ("zone", [zone]))),
        objects=frozenset(str(r["objectname"]) for r in objects),
        settings={setting: _setting(zone_row.get(setting)) for setting in SETTINGS},
        quests=frozenset(quest_files))


def _distance(a: tuple, b: tuple) -> float:
    return min((math.dist(p, q) for p in a for q in b), default=math.inf)


def match(ours: ZonePicture, theirs: ZonePicture) -> dict[str, str | None]:
    """Our NPC key -> their NPC key. Same id and same normalised name first; then same normalised name, nearest
    spawn first (pairs within MATCH_RADIUS always come before farther ones); an NPC is matched at most once.
    A name left unmatched on one side therefore has no unmatched namesake on the other side, so one NPC is never
    reported both as missing from ours and as ours only. Reference spawn points with none of ours within
    MATCH_RADIUS are reported by compare as "differs", so a far match never hides a moved NPC."""
    result: dict[str, str | None] = {}
    for key, npc in ours.npcs.items():
        other = theirs.npcs.get(key)
        if other and normal(other.name) == normal(npc.name):
            result[key] = key
    taken = set(result.values())
    pairs = sorted((_distance(npc.spawns, other.spawns), key, their_key)
                   for key, npc in ours.npcs.items() if key not in result
                   for their_key, other in theirs.npcs.items()
                   if their_key not in taken and normal(other.name) == normal(npc.name))
    for _, key, their_key in pairs:
        if key not in result and their_key not in taken:
            result[key] = their_key
            taken.add(their_key)
    return {key: result.get(key) for key in ours.npcs}


def _who(sources: list[str]) -> str:
    return "TAKP and Quarm have it" if len(sources) == 2 else f"only {LABEL[sources[0]]} has it"


def _ordered(sources) -> list[str]:
    return sorted(sources, key=REFERENCES.index)


class _Words:
    def __init__(self, zone: str, item_names: dict[int, str]):
        self.zone, self.item_names = zone, item_names

    def item(self, item_id) -> str:
        return f"{self.item_names.get(item_id, 'item')} (id {item_id})"

    def shown(self, attr: str, value) -> str:
        if attr in ITEM_SETS:
            return self.item(value)
        if attr == "doors":
            name, dest = value
            return name if dest in NOWHERE else f"{name} (to {dest})"
        if attr == "zone_points":
            return f"{value[0]} to {value[1]}"
        return str(value)


def _npc_missing(zone: str, refs: dict, matches: dict) -> list[ZoneFinding]:
    matched = {name: {v for v in m.values() if v} for name, m in matches.items()}
    missing: dict[str, dict] = {}
    for name, picture in refs.items():
        for key, npc in picture.npcs.items():
            if key not in matched[name]:
                info = missing.setdefault(normal(npc.name), {"npc": npc, "sources": set(), "keys": {}, "all": []})
                info["sources"].add(name)
                info["keys"].setdefault(name, []).append(key)
                info["all"].append((name, npc))
    out = []
    for info in missing.values():
        sources = _ordered(info["sources"])
        subject = _pretty(info["npc"].name)
        group = "must_have" if len(sources) == 2 else "probably"
        text = f"{subject} ({zone}): not in our zone; {_who(sources)}."
        detail = {"sources": sources, "ids": info["keys"]}
        if all(npc.disabled for _, npc in info["all"]):
            # Every reference spawn point of it here is shipped disabled: an event or quest spawn.
            where = " and ".join(LABEL[name] for name in sources)
            group, detail["disabled"] = "probably", True
            text = (f"{subject} ({zone}): not in our zone; {_who(sources)}, but disabled by default in {where} "
                    f"(an event or quest spawn).")
        out.append(ZoneFinding(zone, group, subject, text, detail))
    return out


def _agreement(quarm_has: bool | None, ref_name: str, verb_have: str, verb_has: str) -> str:
    if ref_name == "takp" and quarm_has is True:
        return f"TAKP and Quarm both {verb_have}"
    if ref_name == "takp" and quarm_has is False:
        return f"TAKP {verb_has}; Quarm does not"
    return f"{LABEL[ref_name]} {verb_has}"


def _plural(count: int) -> str:
    return f"{count} item" if count == 1 else f"{count} items"


def _item_list(entries: list[dict]) -> str:
    shown = [entry["name"] for entry in entries[:SHOWN_ITEMS]]
    more = len(entries) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more else "")


def _roll_entries(words: "_Words", item_ids, quarm: frozenset | None) -> list[dict]:
    entries = []
    for item_id in item_ids:
        entry = {"id": item_id, "name": words.item_names.get(item_id) or f"item {item_id}"}
        if quarm is not None:
            entry["quarm"] = item_id in quarm
        entries.append(entry)
    return sorted(entries, key=lambda entry: (entry["name"], entry["id"]))


def _rolled_up(label: str, words: "_Words", ours: frozenset, ref: frozenset, quarm: frozenset | None,
               ref_name: str, what: str) -> tuple[str, dict] | None:
    """One line for an NPC's loot (or merchant stock): how many items it lacks and has against the references,
    with at most SHOWN_ITEMS names each; the full lists go in the detail."""
    missing = _roll_entries(words, ref - ours, quarm)
    extra = _roll_entries(words, ours - ref, quarm)
    if not missing and not extra:
        return None
    ref_label = LABEL[ref_name]
    parts = []
    if missing:
        also = sum(1 for entry in missing if entry.get("quarm"))
        if quarm is None:
            who = f"{ref_label} has"
        elif also == len(missing):
            who = "TAKP and Quarm have"
        elif also == 0:
            who = "only TAKP has"
        else:
            who = f"TAKP has, {also} of them also in Quarm"
        parts.append(f"lacks {_plural(len(missing))} {who} ({_item_list(missing)})")
    if extra:
        also = sum(1 for entry in extra if entry.get("quarm"))
        if quarm is None:
            who = f"{ref_label} lacks"
        elif also == 0:
            who = "neither TAKP nor Quarm has"
        elif also == len(extra):
            who = "TAKP lacks but Quarm has"
        else:
            who = f"TAKP lacks, {also} of them in Quarm"
        parts.append(f"has {_plural(len(extra))} {who} ({_item_list(extra)})")
    noun = "loot" if what == "loot" else "merchant stock"
    return f"{label}: {noun} {' and '.join(parts)}.", {"list": what, "missing": missing, "extra": extra}


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.1f}"


def _moved_lines(label: str, npc: NPC, ref: NPC, ref_name: str, quarm: NPC | None) -> list[str]:
    """One line per reference spawn point with no spawn of ours within MATCH_RADIUS."""
    lines = []
    for point in ref.spawns:
        nearest = _distance((point,), npc.spawns)
        if nearest <= MATCH_RADIUS:
            continue
        where = f"({', '.join(_number(axis) for axis in point)})"
        if quarm is None:
            spawned = f"{LABEL[ref_name]} spawns it at {where}"
        elif _distance((point,), quarm.spawns) <= MATCH_RADIUS:
            spawned = f"TAKP and Quarm spawn it at {where}"
        else:
            spawned = f"TAKP spawns it at {where}, Quarm does not"
        distance = "we have no spawn of it" if math.isinf(nearest) else f"our nearest is {_number(round(nearest))} units away"
        lines.append(f"{label}: {spawned}; {distance}.")
    return lines


def _faction_text(npc: NPC) -> str | None:
    """How a primary faction reads in a line: its name, "no faction", or None when it cannot be named."""
    if npc.faction in (0, None):
        return "no faction"
    return npc.faction_name


def _unnamed(who: str, npc: NPC) -> str:
    return f"{who}'s primary faction cannot be named (npc_faction {npc.faction})"


def _faction_line(label: str, npc: NPC, ref: NPC, ref_name: str, quarm: NPC | None) -> str | None:
    """Factions compare by the primary faction's name: npc_faction ids are numbered per database. When TAKP's
    cannot be named, Quarm's named faction is the reference; when no reference names one, the line says so. No
    line only when ours and every reference read alike, or ours and the references all cannot be named."""
    mine, theirs = _faction_text(npc), _faction_text(ref)
    quarm_text = _faction_text(quarm) if quarm is not None else None
    ours = mine if mine is not None else f"a faction that cannot be named (npc_faction {npc.faction})"
    if theirs is None and quarm_text is not None:
        if mine is not None and normal(mine) == normal(quarm_text):
            return None
        return (f"{label}: primary faction differs: ours has {ours}; Quarm has {quarm_text} "
                f"(TAKP's cannot be named: npc_faction {ref.faction}).")
    if theirs is None:
        return None if mine is None else f"{label}: {_unnamed(LABEL[ref_name], ref)}; ours has {mine}."
    if mine is not None and normal(mine) == normal(theirs):
        return None
    if quarm_text is not None and normal(quarm_text) == normal(theirs):
        have = f"TAKP and Quarm have {theirs}"
    elif quarm is not None:
        tail = f"Quarm has {quarm_text}" if quarm_text else f"Quarm's cannot be named: npc_faction {quarm.faction}"
        have = f"TAKP has {theirs} ({tail})"
    else:
        have = f"{LABEL[ref_name]} has {theirs}"
    return f"{label}: primary faction differs: ours has {ours}; {have}."


def _npc_differs(label: str, words: _Words, npc: NPC, partners: dict) -> list[str | tuple[str, dict]]:
    """Plain lines, and (line, extra detail) pairs for the rolled-up loot and merchant lines."""
    ref_name = "takp" if "takp" in partners else "quarm"
    ref = partners[ref_name]
    quarm = partners.get("quarm") if ref_name == "takp" else None
    lines: list = [rolled for rolled in (
        _rolled_up(label, words, npc.loot, ref.loot, quarm.loot if quarm else None, ref_name, "loot"),
        _rolled_up(label, words, npc.merchant, ref.merchant, quarm.merchant if quarm else None, ref_name,
                   "merchant")) if rolled]
    if ref.path_points != npc.path_points:
        path = f"{ref.path_points}-point path"
        if quarm is not None and quarm.path_points == ref.path_points:
            walked = f"TAKP and Quarm walk it on a {path}"
        elif quarm is not None:
            walked = f"TAKP walks it on a {path} (Quarm {quarm.path_points} points)"
        else:
            walked = f"{LABEL[ref_name]} walks it on a {path}"
        lines.append(f"{label}: {walked}; ours has {npc.path_points} points.")
    faction = _faction_line(label, npc, ref, ref_name, quarm)
    if faction:
        lines.append(faction)
    if ref.spells != npc.spells:
        tail = "" if quarm is None else f" (Quarm {quarm.spells})"
        lines.append(f"{label}: spell list id {npc.spells}; {LABEL[ref_name]} has {ref.spells}{tail}.")
    lines += _moved_lines(label, npc, ref, ref_name, quarm)
    if len(ref.spawns) != len(npc.spawns):
        tail = "" if quarm is None else f" (Quarm {len(quarm.spawns)})"
        lines.append(f"{label}: {len(npc.spawns)} spawn points; {LABEL[ref_name]} has {len(ref.spawns)}{tail}.")
    return lines


def _boot_lines(zone: str, subject: str, label: str, npc: NPC) -> list[ZoneFinding]:
    """Data of ours the zone boot log complains about, so every such boot problem has a report line."""
    out = []
    if npc.faction_missing:
        out.append(ZoneFinding(zone, "differs", subject, f"{label}: faction id {npc.faction} has no npc_faction row "
                                                         f"in ours; the zone logs \"No NPC faction entry\".",
                               {"id": npc.id, "faction": npc.faction}))
    if npc.sole_spawns > UNIQUE_NAMES:
        failed = npc.sole_spawns - UNIQUE_NAMES
        out.append(ZoneFinding(zone, "differs", subject,
                               f"{label}: {npc.sole_spawns} spawn points of one name; the engine names at most "
                               f"{UNIQUE_NAMES} copies in a zone, so {failed} fail to spawn "
                               f"(\"Unable to find unique name\").", {"id": npc.id}))
    return out


def _npc_findings(zone: str, ours: ZonePicture, refs: dict, words: _Words, item_eras: dict) -> list[ZoneFinding]:
    matches = {name: match(ours, picture) for name, picture in refs.items()}
    out = _npc_missing(zone, refs, matches)
    for key, npc in ours.npcs.items():
        partners = {name: refs[name].npcs[m[key]] for name, m in matches.items() if m.get(key)}
        subject = _pretty(npc.name)
        label = f"{subject} ({zone})"
        out += _boot_lines(zone, subject, label, npc)
        if not partners:
            out.append(ZoneFinding(zone, "ours_only", subject,
                                   f"{label}: in our zone only; neither TAKP nor Quarm has it.", {"id": npc.id}))
        else:
            detail = {"id": npc.id, "matched": {name: p.id for name, p in partners.items()}}
            for line in _npc_differs(label, words, npc, partners):
                text, extra = line if isinstance(line, tuple) else (line, {})
                out.append(ZoneFinding(zone, "differs", subject, text, {**detail, **extra}))
        for item_id in sorted(npc.loot | npc.merchant):
            if item_eras.get(item_id, 0) > era.LAST_ERA:
                out.append(ZoneFinding(zone, "beyond_ldon", subject,
                                       f"{label}: {words.item(item_id)} is from after LDoN.", {"item": item_id}))
    return out


def _presence(zone: str, subject: str, what: str, theirs: dict, mine: frozenset, shown) -> list[ZoneFinding]:
    out = []
    everything = set().union(*theirs.values()) if theirs else set()
    for value in sorted(everything - mine, key=str):
        sources = _ordered(name for name, values in theirs.items() if value in values)
        out.append(ZoneFinding(zone, "must_have" if len(sources) == 2 else "probably", subject,
                               f"{zone}: {what} {shown(value)} missing; {_who(sources)}.", {"sources": sources}))
    for value in sorted(mine - everything, key=str):
        out.append(ZoneFinding(zone, "ours_only", subject, f"{zone}: {what} {shown(value)} is ours only.", {}))
    return out


def _sends(destinations: set) -> str:
    places = sorted(str(d) for d in destinations if d not in NOWHERE)
    if not places:
        return "nowhere"
    return "to " + " or ".join(places) + (" or nowhere" if len(places) < len(destinations) else "")


def _keyed(zone: str, what: str, theirs: dict, mine: frozenset, shown) -> list[ZoneFinding]:
    """Doors and zone lines are (name or number, destination) pairs. One present on both sides under the same name
    whose destination differs is one "differs" line, never a missing one plus an ours-only one."""
    def by_key(pairs):
        out: dict = {}
        for key, destination in pairs:
            out.setdefault(key, set()).add(destination)
        return out

    ours_by = by_key(mine)
    theirs_by = {name: by_key(pairs) for name, pairs in theirs.items()}
    shared = {key for key in ours_by if any(key in found for found in theirs_by.values())}
    out = _presence(zone, what, what, {name: frozenset(p for p in pairs if p[0] not in shared)
                                       for name, pairs in theirs.items()},
                    frozenset(p for p in mine if p[0] not in shared), shown)
    for key in sorted(shared, key=str):
        having = {name: found[key] for name, found in theirs_by.items() if key in found}
        if all(destinations == ours_by[key] for destinations in having.values()):
            continue
        sources = _ordered(having)
        if len(sources) == 2 and having["takp"] == having["quarm"]:
            refs_text = f"TAKP and Quarm send it {_sends(having['takp'])}"
        else:
            refs_text = ", ".join(f"{LABEL[name]} sends it {_sends(having[name])}" for name in sources)
        out.append(ZoneFinding(zone, "differs", what,
                               f"{zone}: {what} {key}: {refs_text}; ours sends it {_sends(ours_by[key])}.",
                               {"sources": sources, "ours": sorted(map(str, ours_by[key])),
                                "theirs": {name: sorted(map(str, having[name])) for name in sources}}))
    return out


def _set_findings(zone: str, ours: ZonePicture, refs: dict, words: _Words, item_eras: dict) -> list[ZoneFinding]:
    out = []
    for attr, what in SET_WORDS:
        theirs = {name: getattr(p, attr) for name, p in refs.items()}
        shown = lambda value, attr=attr: words.shown(attr, value)    # noqa: E731
        if attr in KEYED_SETS:
            out += _keyed(zone, what, theirs, getattr(ours, attr), shown)
        else:
            out += _presence(zone, what, what, theirs, getattr(ours, attr), shown)
        if attr in ITEM_SETS:
            out += [ZoneFinding(zone, "beyond_ldon", what,
                                f"{zone}: {what} {words.item(item_id)} is from after LDoN.", {"item": item_id})
                    for item_id in sorted(getattr(ours, attr)) if item_eras.get(item_id, 0) > era.LAST_ERA]
    return out


def _quest_findings(zone: str, ours: ZonePicture, refs: dict) -> list[ZoneFinding]:
    theirs = {name: p.quests for name, p in refs.items()}
    return [f for f in _presence(zone, "quest", "quest script", theirs, ours.quests, str) if f.group != "ours_only"]


def _setting_findings(zone: str, ours: ZonePicture, refs: dict) -> list[ZoneFinding]:
    if "takp" not in refs:
        return []
    return [ZoneFinding(zone, "differs", "zone settings",
                        f"{zone}: {setting} is {ours.settings.get(setting)}; TAKP has {value}.", {"setting": setting})
            for setting, value in refs["takp"].settings.items() if ours.settings.get(setting) != value]


def compare(zone: str, pictures: dict, item_names: dict[int, str], item_eras: dict[int, int]) -> list[ZoneFinding]:
    ours = pictures.get("somw")
    refs = {name: pictures[name] for name in REFERENCES if pictures.get(name) is not None}
    if ours is None:
        sources = _ordered(refs)
        if not sources:
            return []
        return [ZoneFinding(zone, "must_have" if len(sources) == 2 else "probably", zone,
                            f"{zone}: the zone itself is missing from SoM-W; {_who(sources)}.", {"sources": sources})]
    words = _Words(zone, item_names)
    return (_npc_findings(zone, ours, refs, words, item_eras) + _set_findings(zone, ours, refs, words, item_eras)
            + _quest_findings(zone, ours, refs) + _setting_findings(zone, ours, refs))
