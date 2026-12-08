"""Ornament switches (owner 2026-11-14 Q1-Q3; plan docs/superpowers/plans/2026-11-14-events-and-ornament-switches-plan.md
sections 2-3). An every-run era step; every switch is off by default, and nothing changes on a server while all are off.

`epic_ornaments` (this slice): Lady_Carolline in PoK gives a player the epic weapon ornament of each epic they hold
(vanilla .72's 51 ornaments, 127913-127963: 1.0, 1.5 and 2.0 for every class; ornaments_data/epic-ornaments.csv).
- Her rows (npc_types, spawngroup, spawnentry, spawn2) are added while the switch is on and taken out by the restore
  half every run, so switching off removes her at the next run.
- The ornament items are added once while the switch is on and kept (players may hold them); only undo removes them,
  and undo refuses while anyone holds one.
- Her script, quests/poknowledge/Lady_Carolline.lua, is written while the switch is on and removed when it is off
  (only while it is still the text this step wrote).
`crafted_ornaments` and `ornament_vendor` come in the next slices; they are stored but change nothing yet.
"""

import csv
import json
import os
import sys
from dataclasses import dataclass

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import handedits

DATA_DIR = os.path.join(os.path.dirname(__file__), "ornaments_data")
STEP = "ornaments"
SWITCHES = ("epic_ornaments", "crafted_ornaments", "ornament_vendor")
KEYS = ("k1", "k2", "k3")
NPC_ID, GROUP_ID, SPAWN_ID = 202997, 3299990, 3299990   # 202990 is ToB's Frostfell_Gift_Guide on .81 (2026-11-15)
NPC_NAME = "Lady_Carolline"
SPOT = (531.0, -254.0, -92.0, 270.0)            # PoK, beside the bank (x, y, z, heading)
QUEST_FILE = f"poknowledge/{NPC_NAME}.lua"
MARK = "-- parallax ornaments: written by parallax_eqemu/eradata/ornaments.py"
ROW_KEYS = {"npc_types": ("id",), "spawngroup": ("id",), "spawnentry": ("spawngroupID", "npcID"), "spawn2": ("id",)}


@dataclass(frozen=True)
class Epic:
    ornament_id: int
    name: str
    classes: int        # class bitmask (1 warrior ... 32768 berserker)
    tier: str           # 1.0, 1.5, 2.0
    epic_ids: tuple


@dataclass(frozen=True)
class Data:
    epics: tuple
    item_columns: tuple
    items: dict         # item id -> row
    npc: dict           # table -> {"columns", "rows"}


def load(directory: str = DATA_DIR) -> Data:
    epics = []
    with open(os.path.join(directory, "epic-ornaments.csv"), newline="") as handle:
        for row in csv.DictReader(handle):
            epics.append(Epic(int(row["ornament_id"]), row["ornament_name"], int(row["classes"]), row["tier"],
                              tuple(int(i) for i in row["epic_item_ids"].split())))
    with open(os.path.join(directory, "epic-items.json")) as handle:
        block = json.load(handle)
    items = {row[0]: row for row in block["rows"]}
    if set(items) != {e.ornament_id for e in epics}:
        raise ValueError("epic-items.json and epic-ornaments.csv differ")
    with open(os.path.join(directory, "epic-npc.json")) as handle:
        npc = json.load(handle)
    if npc.get("switch") != "epic_ornaments" or set(npc["tables"]) != set(ROW_KEYS):
        raise ValueError("epic-npc.json: bad switch or tables")
    return Data(tuple(epics), tuple(block["columns"]), items, npc["tables"])


def switch_on(name: str) -> str:
    return f"(COALESCE((SELECT state FROM parallax_ornament_switches WHERE name = '{name}'), 0) = 1)"


def switches_sql(spec: str) -> str:
    values = []
    for word in spec.split():
        name, _, state = word.partition("=")
        if name not in SWITCHES or state not in ("on", "off"):
            raise ValueError(f"bad switch {word!r} ({', '.join(SWITCHES)} = on|off)")
        values.append(f"('{name}', {1 if state == 'on' else 0})")
    if not values:
        return ""
    return ("INSERT INTO parallax_ornament_switches (name, state) VALUES " + ", ".join(values)
            + " ON DUPLICATE KEY UPDATE state = VALUES(state);\n")


def _padded(key: list) -> str:
    return ", ".join(str(int(v)) for v in key + [0] * (len(KEYS) - len(key)))


def _row_sql(table: str, keys: tuple, columns: list, row: list, where: str) -> list[str]:
    key = [row[columns.index(column)] for column in keys]
    free = " AND ".join(f"x.`{column}` = {int(v)}" for column, v in zip(keys, key))
    recorded = " AND ".join(f"a.{k} = {v}" for k, v in zip(KEYS, _padded(key).split(", ")))
    names = ", ".join(f"`{column}`" for column in columns)
    return [f"INSERT IGNORE INTO parallax_ornament_added (table_name, {', '.join(KEYS)}) SELECT '{table}', "
            f"{_padded(key)} FROM DUAL WHERE {where} AND NOT EXISTS (SELECT 1 FROM {table} x WHERE {free});",
            f"INSERT IGNORE INTO {table} ({names}) SELECT {', '.join(sqlsafe.value(v) for v in row)} FROM DUAL "
            f"WHERE EXISTS (SELECT 1 FROM parallax_ornament_added a WHERE a.table_name = '{table}' AND {recorded});"]


def apply_sql(data: Data) -> str:
    on = switch_on("epic_ornaments")
    lines = []
    for item_id in sorted(data.items):
        lines += _row_sql("items", ("id",), list(data.item_columns), data.items[item_id], on)
    for table, keys in ROW_KEYS.items():
        block = data.npc[table]
        for row in block["rows"]:
            lines += _row_sql(table, keys, block["columns"], row, on)
    return "\n".join(lines) + "\n"


def _delete(table: str) -> str:
    keys = ROW_KEYS.get(table, ("id",))
    on = " AND ".join(f"a.{k} = t.`{column}`" for k, column in zip(KEYS, keys))
    edit = " AND ".join(f"h.{k} = t.`{column}`" for k, column in zip(KEYS, keys))
    return (f"DELETE t FROM {table} t JOIN parallax_ornament_added a ON a.table_name = '{table}' AND {on} "
            f"WHERE NOT EXISTS (SELECT 1 FROM {handedits.ACTIVE} h WHERE h.table_name = '{table}' AND {edit});")


def _forget(table: str) -> str:
    keys = ROW_KEYS[table]
    on = " AND ".join(f"t.`{column}` = a.{k}" for k, column in zip(KEYS, keys))
    return (f"DELETE a FROM parallax_ornament_added a WHERE a.table_name = '{table}' AND NOT EXISTS "
            f"(SELECT 1 FROM {table} t WHERE {on});")


def restore_sql() -> str:
    """Before the pack: the NPC's rows out (children first; a hand-edited row stays); items stay."""
    tables = list(reversed(list(ROW_KEYS)))
    return "\n".join([_delete(t) for t in tables] + [_forget(t) for t in tables]) + "\n"


def check_sql() -> str:
    """One count of problems (must be 0): with epic_ornaments on, an ornament item or one of her rows missing; with it
    off, one of her rows present."""
    on = switch_on("epic_ornaments")
    parts = [f"IF({on}, {len(ROW_KEYS)} - (SELECT (SELECT COUNT(*) FROM npc_types WHERE id = {NPC_ID}) + "
             f"(SELECT COUNT(*) FROM spawngroup WHERE id = {GROUP_ID}) + (SELECT COUNT(*) FROM spawnentry WHERE "
             f"spawngroupID = {GROUP_ID} AND npcID = {NPC_ID}) + (SELECT COUNT(*) FROM spawn2 WHERE id = {SPAWN_ID})), "
             # off: none of the step's own NPC rows left (another session's row at any id is not ours to count)
             "(SELECT COUNT(*) FROM parallax_ornament_added a WHERE a.table_name IN ('npc_types', 'spawn2') AND "
             f"(EXISTS (SELECT 1 FROM npc_types n WHERE a.table_name = 'npc_types' AND n.id = a.k1) OR EXISTS "
             f"(SELECT 1 FROM spawn2 s WHERE a.table_name = 'spawn2' AND s.id = a.k1))))",
             f"IF({on}, (SELECT COUNT(*) FROM parallax_ornament_added a WHERE a.table_name = 'items' AND NOT EXISTS "
             f"(SELECT 1 FROM items i WHERE i.id = a.k1)), 0)"]
    return "SELECT /* ornaments-check */ " + " + ".join(parts) + ";\n"


def status_sql() -> str:
    return ("SELECT /* ornaments-status */ CONCAT_WS(' ', " + ", ".join(
        f"CONCAT('{name}=', IF({switch_on(name)}, 'on', 'off'))" for name in SWITCHES)
        + f", CONCAT('items=', (SELECT COUNT(*) FROM parallax_ornament_added WHERE table_name = 'items')), "
          f"CONCAT('npc=', (SELECT COUNT(*) FROM npc_types WHERE id = {NPC_ID})));\n")


def held_sql() -> str:
    """(item, where, owner id, count) for every ornament this step added that someone holds; undo refuses while any."""
    from parallax_eqemu.eradata import tradeskills
    parts = []
    for table, alias, owner, augments in tradeskills._HOLDERS:
        slots = ", ".join([f"{alias}.item_id"] + [f"{alias}.{column}" for column in augments])
        parts.append(f"SELECT r.k1, '{table}', {alias}.{owner}, COUNT(*) FROM parallax_ornament_added r "
                     f"JOIN {table} {alias} ON r.k1 IN ({slots}) WHERE r.table_name = 'items' "
                     f"GROUP BY r.k1, {alias}.{owner}")
    return "SELECT /* held-items */ * FROM (" + " UNION ALL ".join(parts) + ") held;\n"


def undo_sql() -> str:
    return restore_sql() + "\n".join([
        _delete("items"),
        "DELETE FROM parallax_ornament_added;",
        "DELETE FROM parallax_ornament_switches;",
        f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"]) + "\n"


def npc_script(data: Data) -> str:
    by_class: dict = {}
    for epic in data.epics:
        by_class.setdefault(epic.classes, []).append(epic)
    rows = []
    for bit in sorted(by_class):
        entries = ", ".join(f"{{{e.ornament_id}, {{{', '.join(map(str, e.epic_ids))}}}}}" for e in by_class[bit])
        rows.append(f"  [{bit}] = {{{entries}}},")
    table = "\n".join(rows)
    return f"""{MARK}
-- Lady_Carolline gives the epic weapon ornament of each epic the player holds (owner 2026-11-14 Q3, option b).
-- [class bit] = {{{{ornament, {{epic item ids}}}}, ...}}
local ornaments = {{
{table}
}}

local function give(e)
  local bit = 2 ^ (e.other:GetClass() - 1)
  local list = ornaments[bit] or {{}}
  local given = 0
  for _, entry in ipairs(list) do
    local ornament, epics = entry[1], entry[2]
    local holds = false
    for _, epic in ipairs(epics) do
      if e.other:CountItem(epic) > 0 then holds = true end
    end
    if holds and e.other:CountItem(ornament) == 0 then
      e.other:SummonItem(ornament)
      given = given + 1
    end
  end
  if given > 0 then
    e.self:Say("There you are. Wear it with pride, and come back if you ever misplace it.")
  else
    e.self:Say("Carry your epic weapon with you and I will make you its ornament. If you already have it, "
      .. "you need no other.")
  end
end

function event_say(e)
  if e.message:findi("hail") then
    e.self:Say("Greetings, " .. e.other:GetCleanName() .. ". I craft ornaments in the likeness of the great "
      .. "epic weapons. Show me yours and say [" .. eq.say_link("ornament") .. "].")
  elseif e.message:findi("ornament") then
    give(e)
  end
end
"""


def sync_quest(quests: str, data: Data, on: bool) -> str:
    """Write her script while the switch is on, remove it while off; a file this step did not write is left alone."""
    path = os.path.join(quests, QUEST_FILE)
    text = npc_script(data)
    exists = os.path.exists(path)
    current = None
    if exists:
        with open(path) as handle:
            current = handle.read()
    if exists and not current.startswith(MARK):
        return "left alone (not ours)"
    if on:
        if current == text:
            return "in place"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        folder = os.stat(os.path.dirname(path))
        os.chmod(path, 0o644)
        if os.geteuid() == 0:                      # era.sh runs as root; the server reads as the quests' owner
            os.chown(path, folder.st_uid, folder.st_gid)
        return "installed"
    if exists:
        os.remove(path)
        return "removed"
    return "absent"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        if command == "quest":
            quests = rest[rest.index("--quests") + 1]
            state = rest[rest.index("--state") + 1]
            print(f"ornaments quest: {sync_quest(quests, load(directory), state == 'on')} {QUEST_FILE}")
            return 0
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql, "status-sql": status_sql,
                    "held-sql": held_sql, "check-sql": check_sql,
                    "apply-sql": lambda: apply_sql(load(directory)),
                    "switches-sql": lambda: switches_sql(" ".join(w for w in rest if w not in ("--dir", directory)))}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.ornaments restore-sql | apply-sql | check-sql | undo-sql | "
                  "status-sql | held-sql | switches-sql <name=on|off ...> | quest --quests DIR --state on|off "
                  "[--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"ornaments {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
