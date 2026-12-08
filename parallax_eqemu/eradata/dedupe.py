"""Spawn dedupe (coordinator 2026-11-20; per-pair rules owner GO 2026-11-24, eradata/dedupe_rules.py). Ours was built
from SoM-W's zone data, and in some zones the template also kept vanilla rows that SoM-W lacks, so two spawn points sit
on one spot (the Temple of Veeshan report). dedupe_data/pairs.json (deploy/spawn_dupes_page.py, read-only) lists each
pair with its action. For the zones in dedupe_data/approved.json:

- hide: the leftover is hidden (min_expansion 99);
- merge: the template's spot moves to a copy of its spawngroup (COPY_LOW+, one per spot: other spots share the
  group) that also holds the leftover's named/helper NPCs at the leftover's chance; the leftover is hidden only once
  the template sits on the copy;
- keep / flag: untouched (flag waits on the owner);
- the template takes a roam grid only the leftover had ("grid"), and the TAKP timer listed in dedupe_data/timers.json
  (one switchable list: "on", and spots that can be widened later).

Always on, every run, like eralock; a Dais hand edit of a column wins:
- restore_sql() before the pack: every recorded value goes back (parallax_dedupe_originals for the leftovers,
  parallax_dedupe_templates for the templates) and the copies are dropped;
- apply_sql() after it: values recorded again, then the changes;
- check_sql(): one count of what is not in place (verify_era.sh).
Taking a zone out of approved.json and an era run puts it back as it was.
"""

import json
import os
import re
import sys

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import shraloks

DATA_DIR = os.path.join(os.path.dirname(__file__), "dedupe_data")
HIDDEN = 99
COPY_LOW, COPY_HIGH = 3500001, 3509999      # our spawngroup copies (movement's are 6000000+)
FILL_NPC_LOW, FILL_NPC_HIGH = 3510000, 3519999   # NPC rows fills.json brings (petfix's are 3400000+)
SPAWNENTRY = ("npcID", "chance", "condition_value_filter", "min_time", "max_time", "min_expansion", "max_expansion",
              "content_flags", "content_flags_disabled")
GROUP = ("spawn_limit", "dist", "max_x", "min_x", "max_y", "min_y", "delay", "mindelay", "despawn", "despawn_timer",
         "wp_spawns")


def _hand_edit(column: str, key: str = "t.id") -> str:
    return (f"NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'spawn2' AND h.k1 = {key} "
            f"AND h.column_name = '{column}')")


_HAND_EDIT = _hand_edit("min_expansion")
# event spawns (content-flagged, or the events step's own rows) are never hidden or changed (owner 2026-11-24)
_NOT_EVENT = ("IFNULL(t.content_flags, '') = '' AND IFNULL(t.content_flags_disabled, '') = '' AND NOT EXISTS (SELECT 1 "
              "FROM parallax_events_added a WHERE a.table_name = 'spawn2' AND a.k1 = t.id)")
_COND_EDIT = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'spawn2' AND h.k1 = t.id "
              "AND h.column_name IN ('_condition', 'cond_value'))")


def _load(directory: str, name: str) -> dict:
    with open(os.path.join(directory, name)) as handle:
        return json.load(handle)


def _zones(directory: str) -> set:
    """approved.json's zones, less DEDUPE_ZONES_OFF (comma list; the proof's per-zone undo, as an operator taking the
    zone out of approved.json)."""
    off = {z.strip() for z in os.environ.get("DEDUPE_ZONES_OFF", "").split(",") if z.strip()}
    return set(_load(directory, "approved.json")["zones"]) - off


ACTIONS = ("hide", "merge", "keep", "flag", "condition")


def pairs(directory: str = DATA_DIR) -> list[dict]:
    """pairs.json with the owner's picks of overrides.json applied (by leftover id; they win over the rules' action).
    "condition" keeps the leftover and puts it on a spawn condition (kithicor's night undead, owner 2026-11-24)."""
    rows = _load(directory, "pairs.json")["pairs"]
    path = os.path.join(directory, "overrides.json")
    picks = {}
    if os.path.exists(path):
        for o in _load(directory, "overrides.json")["pairs"]:
            if o.get("action") not in ACTIONS or (o["action"] == "condition" and not
                                                  (int(o.get("condition", 0)) > 0 and "cond_value" in o)):
                raise ValueError(f"dedupe overrides: bad pick {o}")
            picks[int(o["leftover_id"])] = o
    out = []
    for p in rows:
        o = picks.get(int(p["leftover_id"]))
        if o:
            p = dict(p, action=o["action"], case="owner", reason=f"owner's pick: {o.get('why', o['action'])}")
            if o["action"] == "condition":
                p.update(condition=int(o["condition"]), cond_value=int(o["cond_value"]))
            if o["action"] in ("hide", "keep", "condition"):
                p["merge"] = []
        out.append(p)
    return out


def hidden_templates(directory: str = DATA_DIR) -> list[int]:
    """Template rows an owner pick hides ("hide_template": rathemtn's all-year Frostfell NPCs on the event rows'
    spot, 2026-11-24), approved zones only."""
    path = os.path.join(directory, "overrides.json")
    if not os.path.exists(path):
        return []
    picked = {int(o["leftover_id"]) for o in _load(directory, "overrides.json")["pairs"] if o.get("hide_template")}
    return sorted({p["template_id"] for p in _approved(directory) if p["leftover_id"] in picked})


ID_TABLES = ("npc_types", "spawngroup", "spawn2")    # fills rows keyed by id, added only at a free id


def fills(directory: str = DATA_DIR) -> dict:
    """fills.json (overthere's empty tiger groups) and daynight.json (the day/night controller, daynight.py), both
    2026-11-24: rows for free ids (npc_types, spawngroup, spawn2) and entries for empty groups."""
    out = {table: [] for table in ID_TABLES + ("spawnentry",)}
    for name in ("fills.json", "daynight.json"):
        if os.path.exists(os.path.join(directory, name)):
            data = _load(directory, name)
            for table in out:
                out[table] += data.get(table, [])
    return out


_NUMBER = re.compile(r"-?\d+(\.\d+)?(e-?\d+)?")


def _value(item) -> str:
    return item if isinstance(item, str) and _NUMBER.fullmatch(item) else sqlsafe.value(item)


def _fill_sql(directory: str) -> list[str]:
    data, lines, late = fills(directory), [], []
    for table in ID_TABLES:
        for row in data[table]:
            key = int(row["id"])
            columns = sorted(row)
            out = late if table == "spawn2" else lines        # spawn points after their groups' entries
            out.append(f"INSERT IGNORE INTO parallax_dedupe_added (table_name, k1, k2) SELECT '{table}', {key}, 0 FROM "
                       f"DUAL WHERE NOT EXISTS (SELECT 1 FROM {table} WHERE id = {key});")
            out.append(f"INSERT INTO {table} ({', '.join(f'`{c}`' for c in columns)}) SELECT "
                       f"{', '.join(_value(row[c]) for c in columns)} FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM {table} "
                       f"WHERE id = {key});")
    added = ("NOT EXISTS (SELECT 1 FROM parallax_dedupe_added a WHERE a.table_name = 'spawnentry' AND a.k1 = "
             "se.spawngroupID AND a.k2 = se.npcID)")
    for e in data["spawnentry"]:
        group, npc = int(e["spawngroupID"]), int(e["npcID"])
        empty = f"NOT EXISTS (SELECT 1 FROM spawnentry se WHERE se.spawngroupID = {group} AND {added})"
        named = f"FROM npc_types n WHERE n.id = {npc} AND n.name = {sqlsafe.literal(e['name'])} AND {empty}"
        lines.append(f"INSERT IGNORE INTO parallax_dedupe_added (table_name, k1, k2) SELECT 'spawnentry', {group}, {npc} "
                     f"{named};")
        lines.append(f"INSERT IGNORE INTO spawnentry (spawngroupID, npcID, chance) SELECT {group}, {npc}, "
                     f"{int(e['chance'])} {named};")
    return lines + late


REGROUP_LOW = 3500101      # regroups.json's copies (the merges count up from COPY_LOW: 41 so far)


def regroups(directory: str = DATA_DIR) -> list[dict]:
    """regroups.json (Kithicor's Shralok camps, owner GO 2026-11-24): a spot takes TAKP's group as its own copy, every
    zone but those DEDUPE_ZONES_OFF names."""
    path = os.path.join(directory, "regroups.json")
    if not os.path.exists(path):
        return []
    off = _off()
    return [s for s in _load(directory, "regroups.json")["spots"] if s["zone"] not in off]


def hides(directory: str = DATA_DIR) -> list[int]:
    """hides.json (Kithicor's vanilla named Shralok rows, owner GO 2026-11-24): spawn points hidden like leftovers."""
    path = os.path.join(directory, "hides.json")
    if not os.path.exists(path):
        return []
    off = _off()
    return sorted(int(s["spawn2_id"]) for s in _load(directory, "hides.json")["spots"] if s["zone"] not in off)


def _regroup_sql(directory: str) -> list[str]:
    lines = []
    for spot in regroups(directory):
        sid, copy = int(spot["spawn2_id"]), int(spot["copy"])
        name = sqlsafe.value(f"_pdr{copy}")
        source = f"(SELECT spawngroupID FROM spawn2 WHERE id = {sid})"
        lines.append(f"INSERT IGNORE INTO spawngroup (id, name, {', '.join(GROUP)}) SELECT {copy}, "
                     f"CONCAT(LEFT(g.name, 180), {name}), {', '.join('g.' + c for c in GROUP)} FROM spawngroup g WHERE "
                     f"g.id = {source} AND g.id NOT BETWEEN {COPY_LOW} AND {COPY_HIGH} AND "
                     f"{_hand_edit('spawngroupID', str(sid))};")
        for e in spot["entries"]:
            npc = int(e["npcID"])
            lines.append(f"INSERT IGNORE INTO spawnentry (spawngroupID, npcID, chance) SELECT {copy}, {npc}, "
                         f"{int(e['chance'])} FROM npc_types n WHERE n.id = {npc} AND n.name = "
                         f"{sqlsafe.literal(e['name'])} AND EXISTS (SELECT 1 FROM spawngroup WHERE id = {copy});")
        lines.append(f"UPDATE spawn2 t SET t.spawngroupID = {copy} WHERE t.id = {sid} AND {_hand_edit('spawngroupID')} "
                     f"AND EXISTS (SELECT 1 FROM spawngroup WHERE id = {copy});")
    return lines


def conditions(directory: str = DATA_DIR) -> dict:
    """spawn2 id -> (condition, cond_value): the owner's pair picks (approved zones) and conditions.json."""
    found = condition_spots(directory)
    found.update({p["leftover_id"]: (p["condition"], p["cond_value"]) for p in _approved(directory)
                  if p.get("action") == "condition"})
    return found


def _approved(directory: str) -> list[dict]:
    zones = _zones(directory)
    return [p for p in pairs(directory) if p["zone"] in zones]


def leftovers(directory: str = DATA_DIR) -> list[dict]:
    """The pairs whose leftover hides (hide and merge) in the approved zones."""
    return [p for p in _approved(directory) if p.get("action", "hide") in ("hide", "merge")]


def merges(directory: str = DATA_DIR) -> list[dict]:
    """One per template spot, in template id order, with its copy's spawngroup id and the npc ids to add."""
    by_template = {}
    for p in _load(directory, "pairs.json")["pairs"]:   # raw rules: copy ids never move with a pick
        if p.get("action") == "merge":
            m = by_template.setdefault(p["template_id"], {"template_id": p["template_id"], "leftovers": [],
                                                          "npcs": []})
            m["leftovers"].append(p["leftover_id"])
            m["npcs"].extend(n["npc"] for n in p["merge"] if n["npc"] not in m["npcs"])
    every = sorted(by_template.values(), key=lambda m: m["template_id"])
    for index, m in enumerate(every):        # numbered over every merge pair, so a zone going out moves no copy id
        m["copy"] = COPY_LOW + index
    if every and every[-1]["copy"] > COPY_HIGH:
        raise ValueError("dedupe: more merges than copy ids")
    zones = _zones(directory)
    zone_of = {p["template_id"]: p["zone"] for p in _load(directory, "pairs.json")["pairs"]}
    merging = {p["template_id"] for p in _approved(directory) if p.get("action") == "merge"}
    return [m for m in every if zone_of[m["template_id"]] in zones and m["template_id"] in merging]


def grids(directory: str = DATA_DIR) -> dict:
    return {p["template_id"]: int(p["grid"]) for p in leftovers(directory) if p.get("grid")}


def _off() -> set:
    return {z.strip() for z in os.environ.get("DEDUPE_ZONES_OFF", "").split(",") if z.strip()}


def timers(directory: str = DATA_DIR) -> dict:
    """spawn2 id -> (TAKP's respawntime, variance), from timers.json when it is on: zone-wide (owner 2026-11-24,
    deploy/takp_timers.py), every zone but those DEDUPE_ZONES_OFF names."""
    path = os.path.join(directory, "timers.json")
    if not os.path.exists(path):
        return {}
    data = _load(directory, "timers.json")
    off = _off()
    return {int(s["spawn2_id"]): (int(s["respawntime"]), int(s.get("variance", 0))) for s in data["spots"]
            if data.get("on") and s["zone"] not in off}


def condition_spots(directory: str = DATA_DIR) -> dict:
    """conditions.json (kithicor's vanilla undead on KithicorNight, owner GO 2026-11-24): spawn2 id -> (condition,
    cond_value), every zone but those DEDUPE_ZONES_OFF names."""
    path = os.path.join(directory, "conditions.json")
    if not os.path.exists(path):
        return {}
    off = _off()
    return {int(s["spawn2_id"]): (int(s["condition"]), int(s["cond_value"]))
            for s in _load(directory, "conditions.json")["spots"] if s["zone"] not in off}


def windows(directory: str = DATA_DIR) -> dict:
    """windows.json (quarm's day/night spawn entry windows, owner route B 2026-11-24, deploy/quarm_windows.py): its
    entries and adds, every zone but those DEDUPE_ZONES_OFF names."""
    path = os.path.join(directory, "windows.json")
    if not os.path.exists(path):
        return {"entries": [], "adds": []}
    data, off = _load(directory, "windows.json"), _off()
    return {key: [e for e in data.get(key, []) if e["zone"] not in off] for key in ("entries", "adds")}


# a hand edit wins; event entries (content-flagged) are never windowed
_WINDOW_EDIT = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'spawnentry' AND h.k1 = "
                "se.spawngroupID AND h.k2 = se.npcID AND h.column_name IN ('min_time', 'max_time')) AND "
                "IFNULL(se.content_flags, '') = '' AND IFNULL(se.content_flags_disabled, '') = ''")
_WANTED = ("parallax_dedupe_window_wanted w ON w.spawngroupID = se.spawngroupID AND w.npcID = se.npcID JOIN npc_types n "
           "ON n.id = se.npcID AND n.name = w.name")


def _window_sql(directory: str) -> list[str]:
    """After the merges (a copy group's entries are its source's, then windowed like any listed group)."""
    data = windows(directory)
    lines = ["DELETE FROM parallax_dedupe_window_wanted;"]
    for e in sorted(data["entries"], key=lambda e: (int(e["spawngroupID"]), int(e["npcID"]))):
        if not e.get("spawn2"):
            continue
        # name and race (Maid_Issis and Butler_Syncall are a race 6 day NPC and a race 98 night one, same name)
        # a split group's id differs between servers: found by its spawn point, only with the entries counted
        lines.append("INSERT IGNORE INTO parallax_dedupe_window_wanted (spawngroupID, npcID, name, min_time, max_time) "
                     f"SELECT DISTINCT se.spawngroupID, se.npcID, n.name, {int(e['min_time'])}, {int(e['max_time'])} "
                     "FROM spawn2 s JOIN spawnentry se ON se.spawngroupID = s.spawngroupID JOIN npc_types n ON n.id = "
                     f"se.npcID WHERE s.id = {int(e['spawn2'])} AND s.zone = {sqlsafe.literal(e['zone'])} AND n.name = "
                     f"{sqlsafe.literal(e['name'])} AND n.race = {int(e['race'])} AND (SELECT COUNT(*) FROM spawnentry x WHERE x.spawngroupID = "
                     f"s.spawngroupID) = {int(e['size'])};")
    wanted = sorted((int(e["spawngroupID"]), int(e["npcID"]), e["name"], int(e["min_time"]), int(e["max_time"]))
                    for e in data["entries"] if not e.get("spawn2"))
    for start in range(0, len(wanted), CHUNK):
        values = ", ".join(f"({g}, {n}, {sqlsafe.literal(name)}, {lo}, {hi})" for g, n, name, lo, hi in
                           wanted[start:start + CHUNK])
        lines.append("INSERT INTO parallax_dedupe_window_wanted (spawngroupID, npcID, name, min_time, max_time) VALUES "
                     f"{values};")
    for a in data["adds"]:
        group, npc = int(a["spawngroupID"]), int(a["npcID"])
        lines.append(f"INSERT IGNORE INTO parallax_dedupe_added (table_name, k1, k2) SELECT 'spawnentry', {group}, {npc} "
                     f"FROM npc_types n WHERE n.id = {npc} AND n.name = {sqlsafe.literal(a['name'])} AND NOT EXISTS "
                     f"(SELECT 1 FROM spawnentry WHERE spawngroupID = {group} AND npcID = {npc}) AND EXISTS (SELECT 1 "
                     f"FROM spawn2 s WHERE s.spawngroupID = {group} AND s.zone = {sqlsafe.literal(a['zone'])});")
        lines.append(f"INSERT IGNORE INTO spawnentry (spawngroupID, npcID, chance, min_time, max_time) SELECT {group}, "
                     f"{npc}, {int(a['chance'])}, {int(a['min_time'])}, {int(a['max_time'])} FROM parallax_dedupe_added "
                     f"a WHERE a.table_name = 'spawnentry' AND a.k1 = {group} AND a.k2 = {npc};")
    lines.append("INSERT IGNORE INTO parallax_dedupe_windows (spawngroupID, npcID, min_time, max_time) SELECT "
                 f"se.spawngroupID, se.npcID, se.min_time, se.max_time FROM spawnentry se JOIN {_WANTED} WHERE "
                 f"{_WINDOW_EDIT};")
    lines.append(f"UPDATE spawnentry se JOIN {_WANTED} SET se.min_time = w.min_time, se.max_time = w.max_time WHERE "
                 f"{_WINDOW_EDIT};")
    return lines


def _window_check(directory: str) -> list[str]:
    if not any(windows(directory).values()):
        return []
    parts = [f"(SELECT COUNT(*) FROM spawnentry se JOIN {_WANTED} WHERE (se.min_time <> w.min_time OR se.max_time <> "
             f"w.max_time) AND {_WINDOW_EDIT})"]
    for a in windows(directory)["adds"]:
        group, npc = int(a["spawngroupID"]), int(a["npcID"])
        parts.append(f"(SELECT COUNT(*) FROM npc_types n WHERE n.id = {npc} AND n.name = {sqlsafe.literal(a['name'])} "
                     f"AND EXISTS (SELECT 1 FROM spawn2 s WHERE s.spawngroupID = {group} AND s.zone = "
                     f"{sqlsafe.literal(a['zone'])}) AND NOT EXISTS (SELECT 1 FROM spawnentry se WHERE "
                     f"se.spawngroupID = {group} AND se.npcID = {npc} AND se.min_time = {int(a['min_time'])} AND "
                     f"se.max_time = {int(a['max_time'])}))")
    return parts


_TIMER_EDIT = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'spawn2' AND h.k1 = t.id "
               "AND h.column_name IN ('respawntime', 'variance'))")
CHUNK = 1000


def _list(values) -> str:
    found = sorted(set(values))
    return ", ".join(map(str, found)) if found else "0"


def _templates(directory: str) -> list[int]:
    return sorted({m["template_id"] for m in merges(directory)} | set(grids(directory))
                  | {int(r["spawn2_id"]) for r in regroups(directory)})


def restore_sql() -> str:
    lines = [
        "UPDATE spawn2 t JOIN parallax_dedupe_originals o ON o.spawn2_id = t.id SET t.min_expansion = o.min_expansion "
        f"WHERE {_HAND_EDIT};",
        "DELETE FROM parallax_dedupe_originals;",
        "UPDATE spawn2 t JOIN parallax_dedupe_templates o ON o.spawn2_id = t.id SET t.spawngroupID = o.spawngroupID "
        f"WHERE t.spawngroupID BETWEEN {COPY_LOW} AND {COPY_HIGH} AND {_hand_edit('spawngroupID')};",
        "UPDATE spawn2 t JOIN parallax_dedupe_templates o ON o.spawn2_id = t.id SET t.respawntime = o.respawntime "
        f"WHERE {_hand_edit('respawntime')};",
        "UPDATE spawn2 t JOIN parallax_dedupe_templates o ON o.spawn2_id = t.id SET t.pathgrid = o.pathgrid "
        f"WHERE {_hand_edit('pathgrid')};",
        "DELETE FROM parallax_dedupe_templates;",
        "UPDATE spawn2 t JOIN parallax_dedupe_timers o ON o.spawn2_id = t.id SET t.respawntime = o.respawntime, "
        f"t.variance = o.variance WHERE {_TIMER_EDIT};",
        "DELETE FROM parallax_dedupe_timers;",
        "UPDATE spawn2 t JOIN parallax_dedupe_conditions o ON o.spawn2_id = t.id SET t._condition = o._condition, "
        f"t.cond_value = o.cond_value WHERE {_COND_EDIT};",
        "DELETE FROM parallax_dedupe_conditions;",
        "UPDATE spawnentry se JOIN parallax_dedupe_windows o ON o.spawngroupID = se.spawngroupID AND o.npcID = "
        f"se.npcID SET se.min_time = o.min_time, se.max_time = o.max_time WHERE {_WINDOW_EDIT};",
        "DELETE FROM parallax_dedupe_windows;",
        "DELETE se FROM spawnentry se JOIN parallax_dedupe_added a ON a.table_name = 'spawnentry' AND a.k1 = "
        "se.spawngroupID AND a.k2 = se.npcID;",
        "DELETE s FROM spawn2 s JOIN parallax_dedupe_added a ON a.table_name = 'spawn2' AND a.k1 = s.id;",
        "DELETE g FROM spawngroup g JOIN parallax_dedupe_added a ON a.table_name = 'spawngroup' AND a.k1 = g.id;",
        "DELETE n FROM npc_types n JOIN parallax_dedupe_added a ON a.table_name = 'npc_types' AND a.k1 = n.id;",
        "DELETE FROM parallax_dedupe_added;",
        f"DELETE FROM spawnentry WHERE spawngroupID BETWEEN {COPY_LOW} AND {COPY_HIGH} AND NOT EXISTS (SELECT 1 FROM "
        "spawn2 s WHERE s.spawngroupID = spawnentry.spawngroupID);",
        f"DELETE FROM spawngroup WHERE id BETWEEN {COPY_LOW} AND {COPY_HIGH} AND NOT EXISTS (SELECT 1 FROM spawn2 s "
        "WHERE s.spawngroupID = spawngroup.id);",
    ]
    return "\n".join(lines) + "\n" + shraloks.restore_sql()


def apply_sql(directory: str = DATA_DIR) -> str:
    hide = [p["leftover_id"] for p in leftovers(directory) if p.get("action", "hide") == "hide"]
    hide += hidden_templates(directory) + hides(directory)
    every = [p["leftover_id"] for p in leftovers(directory)] + hidden_templates(directory) + hides(directory)
    lines = [
        "INSERT IGNORE INTO parallax_dedupe_originals (spawn2_id, min_expansion) SELECT t.id, t.min_expansion "
        f"FROM spawn2 t WHERE t.id IN ({_list(every)}) AND {_HAND_EDIT};",
        "INSERT IGNORE INTO parallax_dedupe_templates (spawn2_id, spawngroupID, respawntime, pathgrid) SELECT t.id, "
        f"t.spawngroupID, t.respawntime, t.pathgrid FROM spawn2 t WHERE t.id IN ({_list(_templates(directory))});",
        f"UPDATE spawn2 t SET t.min_expansion = {HIDDEN} WHERE t.id IN ({_list(hide)}) AND {_HAND_EDIT};",
    ]
    pairs = {p["leftover_id"]: p for p in leftovers(directory)}
    for m in merges(directory):
        copy, template = m["copy"], m["template_id"]
        name = sqlsafe.value(f"_pdd{copy}")
        source = f"(SELECT spawngroupID FROM spawn2 WHERE id = {template})"
        lines.append(f"INSERT IGNORE INTO spawngroup (id, name, {', '.join(GROUP)}) SELECT {copy}, "
                     f"CONCAT(LEFT(g.name, 180), {name}), {', '.join('g.' + c for c in GROUP)} FROM spawngroup g WHERE "
                     f"g.id = {source} AND g.id NOT BETWEEN {COPY_LOW} AND {COPY_HIGH} AND "
                     f"{_hand_edit('spawngroupID', str(template))};")
        lines.append(f"INSERT IGNORE INTO spawnentry (spawngroupID, {', '.join(SPAWNENTRY)}) SELECT {copy}, "
                     f"{', '.join('se.' + c for c in SPAWNENTRY)} FROM spawnentry se WHERE se.spawngroupID = {source} "
                     f"AND EXISTS (SELECT 1 FROM spawngroup WHERE id = {copy});")
        leftover_groups = ", ".join(f"(SELECT spawngroupID FROM spawn2 WHERE id = {left})" for left in m["leftovers"])
        lines.append(f"INSERT IGNORE INTO spawnentry (spawngroupID, {', '.join(SPAWNENTRY)}) SELECT {copy}, "
                     f"{', '.join('se.' + c for c in SPAWNENTRY)} FROM spawnentry se WHERE se.spawngroupID IN "
                     f"({leftover_groups}) AND se.npcID IN ({_list(m['npcs'])}) AND EXISTS (SELECT 1 FROM spawngroup "
                     f"WHERE id = {copy});")
        lines.append(f"UPDATE spawn2 t SET t.spawngroupID = {copy} WHERE t.id = {template} AND "
                     f"{_hand_edit('spawngroupID')} AND EXISTS (SELECT 1 FROM spawngroup WHERE id = {copy});")
        for left in m["leftovers"]:
            assert pairs[left]["template_id"] == template
            lines.append(f"UPDATE spawn2 t JOIN spawn2 x ON x.id = {template} AND x.spawngroupID = {copy} SET "
                         f"t.min_expansion = {HIDDEN} WHERE t.id = {left} AND {_HAND_EDIT};")
    lines += _regroup_sql(directory)
    for template, grid in sorted(grids(directory).items()):
        lines.append(f"UPDATE spawn2 t SET t.pathgrid = {grid} WHERE t.id = {template} AND t.pathgrid = 0 AND "
                     f"{_hand_edit('pathgrid')};")
    # timers: the wanted list goes into a table, so the update and the check join it (verify passes the check as one
    # mysql -e argument, at most 128 KiB)
    wanted = sorted(timers(directory).items())
    lines.append("DELETE FROM parallax_dedupe_timer_wanted;")
    for start in range(0, len(wanted), CHUNK):
        values = ", ".join(f"({sid}, {r}, {v})" for sid, (r, v) in wanted[start:start + CHUNK])
        lines.append(f"INSERT INTO parallax_dedupe_timer_wanted (spawn2_id, respawntime, variance) VALUES {values};")
    lines.append("INSERT IGNORE INTO parallax_dedupe_timers (spawn2_id, respawntime, variance) SELECT t.id, "
                 "t.respawntime, t.variance FROM spawn2 t JOIN parallax_dedupe_timer_wanted w ON w.spawn2_id = t.id "
                 f"WHERE {_TIMER_EDIT} AND {_NOT_EVENT};")
    lines.append("UPDATE spawn2 t JOIN parallax_dedupe_timer_wanted w ON w.spawn2_id = t.id SET t.respawntime = "
                 f"w.respawntime, t.variance = w.variance WHERE {_TIMER_EDIT};")
    by_condition = {}
    for left, cond in conditions(directory).items():
        by_condition.setdefault(cond, []).append(left)
    if by_condition:
        lines.append("INSERT IGNORE INTO parallax_dedupe_conditions (spawn2_id, _condition, cond_value) SELECT t.id, "
                     f"t._condition, t.cond_value FROM spawn2 t WHERE t.id IN ({_list(conditions(directory))}) AND "
                     f"{_COND_EDIT};")
    for (cond, value), ids in sorted(by_condition.items()):
        lines.append(f"UPDATE spawn2 t SET t._condition = {cond}, t.cond_value = {value} WHERE t.id IN ({_list(ids)}) "
                     f"AND {_COND_EDIT};")
    lines = [f"{line[:-1]} AND {_NOT_EVENT};" if line.startswith("UPDATE spawn2 t") else line for line in lines]
    lines += _window_sql(directory)
    # fills first: movement (after this step) copies a group's entries into its forks
    return shraloks.apply_sql(directory) + "\n".join(_fill_sql(directory) + lines) + "\n"


def check_sql(directory: str = DATA_DIR) -> str:
    hide = [p["leftover_id"] for p in leftovers(directory) if p.get("action", "hide") == "hide"]
    hide += hidden_templates(directory) + hides(directory)
    parts = [f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id IN ({_list(hide)}) AND t.min_expansion <> {HIDDEN} AND "
             f"{_HAND_EDIT})"]
    for m in merges(directory):
        copy, template = m["copy"], m["template_id"]
        parts.append(f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id = {template} AND t.spawngroupID <> {copy} AND "
                     f"{_hand_edit('spawngroupID')})")
        parts.extend(f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id = {template} AND t.spawngroupID = {copy} AND NOT "
                     f"EXISTS (SELECT 1 FROM spawnentry se WHERE se.spawngroupID = {copy} AND se.npcID = {npc}))"
                     for npc in m["npcs"])
        parts.append(f"(SELECT COUNT(*) FROM spawn2 t JOIN spawn2 x ON x.id = {template} AND x.spawngroupID = {copy} "
                     f"WHERE t.id IN ({_list(m['leftovers'])}) AND t.min_expansion <> {HIDDEN} AND {_HAND_EDIT})")
    for spot in regroups(directory):
        sid, copy = int(spot["spawn2_id"]), int(spot["copy"])
        parts.append(f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id = {sid} AND t.spawngroupID <> {copy} AND "
                     f"{_hand_edit('spawngroupID')})")
        parts.append(f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id = {sid} AND t.spawngroupID = {copy} AND (SELECT "
                     f"COUNT(*) FROM spawnentry WHERE spawngroupID = {copy}) <> {len(spot['entries'])})")
        for e in spot["entries"]:
            parts.append(f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id = {sid} AND t.spawngroupID = {copy} AND NOT "
                         f"EXISTS (SELECT 1 FROM spawnentry se JOIN npc_types n ON n.id = se.npcID WHERE "
                         f"se.spawngroupID = {copy} AND se.npcID = {int(e['npcID'])} AND se.chance = {int(e['chance'])} "
                         f"AND n.name = {sqlsafe.literal(e['name'])}))")
    for template, grid in sorted(grids(directory).items()):
        parts.append(f"(SELECT COUNT(*) FROM spawn2 t JOIN parallax_dedupe_templates o ON o.spawn2_id = t.id WHERE "
                     f"t.id = {template} AND o.pathgrid = 0 AND t.pathgrid <> {grid} AND {_hand_edit('pathgrid')})")
    parts.append("(SELECT COUNT(*) FROM spawn2 t JOIN parallax_dedupe_timer_wanted w ON w.spawn2_id = t.id WHERE "
                 f"(t.respawntime <> w.respawntime OR t.variance <> w.variance) AND {_TIMER_EDIT})")
    by_condition = {}
    for left, cond in conditions(directory).items():
        by_condition.setdefault(cond, []).append(left)
    for (cond, value), ids in sorted(by_condition.items()):
        parts.append(f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id IN ({_list(ids)}) AND (t._condition <> {cond} OR "
                     f"t.cond_value <> {value}) AND {_COND_EDIT})")
    parts = [f"{part[:-1]} AND {_NOT_EVENT})" for part in parts]
    parts += _window_check(directory)
    spawns = sorted({int(r["id"]) for r in fills(directory)["spawn2"]})
    if spawns:
        parts.append(f"(SELECT {len(spawns)} - COUNT(*) FROM spawn2 WHERE id IN ({_list(spawns)}) AND EXISTS (SELECT 1 "
                     "FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = "
                     "'parallax_dedupe_added'))")
    groups = sorted({int(e["spawngroupID"]) for e in fills(directory)["spawnentry"]})
    if groups:
        listed = " UNION ALL ".join(f"SELECT {g} AS g" for g in groups)
        parts.append(f"(SELECT COUNT(*) FROM ({listed}) f WHERE NOT EXISTS (SELECT 1 FROM spawnentry se WHERE "
                     "se.spawngroupID = f.g) AND EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = "
                     "DATABASE() AND table_name = 'parallax_dedupe_added'))")
    parts += shraloks.check_parts(directory)
    return "SELECT /* dedupe-check */ " + " + ".join(parts) + ";\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"restore-sql": restore_sql, "apply-sql": apply_sql, "check-sql": check_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.dedupe restore-sql | apply-sql | check-sql", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
