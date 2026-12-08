"""Translocators (owner 2026-11-22 via the coordinator: "in game but do nothing; fix their scripts, switch-gated").

Our 18 translocator spawns (the same on .71/.73/.81) are SoM's paired ferry network: the "Portal to ..." spells
2279-2290 land beside them. The quest files are vanilla PEQ's '#Translocator_<name>' scripts, which the engine matches
by exact NPC name (zone/quest_parser_collection.cpp: <npc id>, then <name>), and vanilla's translocators are other NPCs
named with a leading '#'. So only butcher's #Translocator_Gethia (vanilla's own NPC) ever answered.

This step writes one script per translocator NPC id, <zone>/<npc id>.lua (looked up before any name), calling one
shared module in the server's lua_modules folder. Each NPC offers the crossings of its pair (ROUTES), lands the player
beside the partner translocator (SPOTS, from their spawn rows) and keeps the era rules: a crossing into a Kunark zone
needs Kunark, into Velious Velious (as vanilla's Gethia script does). The module also reads the translocator switch
when asked, so switch off stops the ports even before the spawns go.

The translocator category switch (DECISIONS: category translocator, default on; a spawn is switched when every NPC in
its group carries the category) listed only the 12 NPCs the audit found; EXTRA_CATEGORY_NPCS adds the other six
every era run, after the pack's categories.sql and before the switches apply, so switch off takes all 18 down.

Every era run: apply (files; one the step wrote is brought up to date, any other file there is left alone and
reported). Undo is not needed: the switch is the way to turn translocators off.
"""

import os
import sys
from typing import NamedTuple

from parallax_eqemu.eradata.specb_quests import _read

STEP = "translocators"
MODULE_REL = "lua_modules/translocators_parallax.lua"    # beside quests/, the engine's module path (as frostfell)
MARK = "-- Translocator (Parallax translocators step"


class Spot(NamedTuple):
    zone: str
    x: float
    y: float
    z: float
    heading: float


ZONE_IDS = {"butcher": 68, "erudnext": 24, "erudsxing": 98, "firiona": 84, "freporte": 10, "iceclad": 110, "nro": 34,
            "oasis": 37, "oot": 69, "overthere": 93, "qeynos": 1, "timorous": 96}
# zone.expansion (0 classic, 1 Kunark, 2 Velious): the era a crossing into that zone needs
ZONE_EXPANSION = {"butcher": 0, "erudnext": 0, "erudsxing": 0, "firiona": 1, "freporte": 0, "iceclad": 2, "nro": 0,
                  "oasis": 0, "oot": 0, "overthere": 1, "qeynos": 0, "timorous": 1}
# each translocator's spawn (spawn2 x, y, z, heading; .71/.73/.81 alike, 2026-11-22): where a player lands
SPOTS = {
    68344: Spot("butcher", 3247, 1355, 12, 382),        # Translocator_Stumpeh, the Ocean of Tears dock
    68134: Spot("butcher", 3180.6, 851.9, 11.7, 380),   # #Translocator_Gethia, the Timorous dock
    24122: Spot("erudnext", -338, 78, 25, 378),         # ' Translocator_Uvren' (leading space in the name)
    24123: Spot("erudnext", -342, 97, 25, 390),         # Translocator_Varnus
    98114: Spot("erudsxing", 683, -1772, 5, 382),       # Translocator_Uvren, the island
    84413: Spot("firiona", 1400, -4396, -104.8, 2),     # Translocator_Drabilt
    10200: Spot("freporte", -1034.5, -15.2, -51, 120),  # Translocator_Setikan
    110229: Spot("iceclad", 374.6, 5327.6, -15.3, 0),   # Translocator_Kurione
    34152: Spot("nro", -856.2, 768.1, 0.7, 148),        # Translocator_Ionie
    37172: Spot("oasis", -845, 884, -1.7, 134),         # Translocator_Tradil
    69154: Spot("oot", -9197, 277, 5, 256),             # Translocator_Angle, west (Butcherblock side)
    69155: Spot("oot", 7551, -2087, 5, 382),            # Translocator_Harvey, east (Freeport side)
    93313: Spot("overthere", 2747, 3451, -159.8, 284),  # Translocator_Steve
    1316: Spot("qeynos", 234, 13, 2, 128),              # Translocator_Karlos
    1317: Spot("qeynos", 232, 19, 5, 496),              # Translocator_Garash
    96382: Spot("timorous", -3254, -4535, 17.5, 255),   # Translocator_Deela, south (Butcherblock crossing)
    96383: Spot("timorous", 3555, 6072, -0.9, 502),     # Translocator_Feela, north
    96384: Spot("timorous", 3540, 6064, -0.9, 488),     # Translocator_Beela, north
}


def _to(label: str, target: int) -> tuple[str, int, int]:
    return label, target, ZONE_EXPANSION[SPOTS[target].zone]


_ERUD_CROSSING = [_to("Erud's Crossing", 98114)]
_TIMOROUS_NORTH = [_to("Timorous Deep", 96383)]
_FROM_TIMOROUS = [_to("Butcherblock", 68134), _to("Firiona Vie", 84413), _to("The Overthere", 93313),
                  _to("Oasis of Marr", 37172)]
# npc id -> (label the player says, partner translocator, era the crossing needs), in the order offered
ROUTES = {
    68344: [_to("Ocean of Tears", 69154)],
    68134: [_to("Timorous Deep", 96382)],
    69154: [_to("Butcherblock", 68344), _to("Freeport", 10200)],
    69155: [_to("Freeport", 10200), _to("Butcherblock", 68344)],
    10200: [_to("Ocean of Tears", 69155)],
    24122: _ERUD_CROSSING, 24123: _ERUD_CROSSING, 1316: _ERUD_CROSSING, 1317: _ERUD_CROSSING,
    98114: [_to("Erudin", 24123), _to("Qeynos", 1316)],
    34152: [_to("Iceclad Ocean", 110229)],
    110229: [_to("North Ro", 34152)],
    37172: _TIMOROUS_NORTH, 84413: _TIMOROUS_NORTH, 93313: _TIMOROUS_NORTH,
    96382: _FROM_TIMOROUS, 96383: _FROM_TIMOROUS, 96384: _FROM_TIMOROUS,
}
# in the translocator category by the audit (npc-categories.csv): 1316 1317 24122 24123 68344 69154 69155 84413 93313
# 96383 96384 98114; these six were never findings, so the step adds them
EXTRA_CATEGORY_NPCS = (68134, 10200, 110229, 34152, 37172, 96382)

MODULE = """-- Translocators (Parallax translocators step; parallax_eqemu/eradata/translocators.py writes this file)
local M = {}

-- where a player lands: beside the partner translocator (zone id for MovePC)
local SPOTS = {
%(spots)s
}
-- npc id -> {label, partner translocator, era the crossing needs (0 classic, 1 Kunark, 2 Velious)}
local ROUTES = {
%(routes)s
}

-- the translocator switch (parallax_switches), read each time; on when the table or row is missing
local function switched_on()
  local ok, state = pcall(function()
    local db = Database()
    local stmt = db:prepare("SELECT state FROM parallax_switches WHERE category = ?")
    stmt:execute({"translocator"})
    local row = stmt:fetch_array()
    db:close()
    return row and row[1]
  end)
  return not (ok and state == "off")
end

local function open(era)
  if era >= 2 then return eq.is_the_scars_of_velious_enabled() end
  if era >= 1 then return eq.is_the_ruins_of_kunark_enabled() end
  return true
end

function M.say(e)
  local routes = ROUTES[e.self:GetNPCTypeID()]
  if routes == nil or not switched_on() then
    return
  end
  local offered = {}
  for _, route in ipairs(routes) do
    if open(route[3]) then table.insert(offered, route) end
  end
  if #offered == 0 then
    return
  end
  local said = string.lower(e.message)
  for _, route in ipairs(offered) do
    if string.find(said, string.lower(route[1]), 1, true) then
      local spot = SPOTS[route[2]]
      e.self:Say("Off you go!")
      e.other:MovePC(spot.zone, spot.x, spot.y, spot.z, spot.h)
      return
    end
  end
  if string.find(said, "hail", 1, true) then
    local links = {}
    for _, route in ipairs(offered) do
      table.insert(links, "[" .. eq.say_link(route[1], false, route[1]) .. "]")
    end
    e.self:Say("Hello there, " .. e.other:GetCleanName() .. ". The Academy of Arcane Sciences has sent me to carry " ..
      "travelers across the water while the ships are unreliable. I can send you to " ..
      table.concat(links, " or ") .. ".")
  end
end

return M
"""
NPC_FILE = MARK + """; parallax_eqemu/eradata/translocators.py writes this file)
local translocators = require("translocators_parallax")
function event_say(e) translocators.say(e) end
"""


def _num(value: float) -> str:
    return f"{value:g}"


def module_text() -> str:
    spots = "\n".join(f"  [{npc}] = {{zone = {ZONE_IDS[s.zone]}, x = {_num(s.x)}, y = {_num(s.y)}, "
                      f"z = {_num(s.z + 2)}, h = {_num(s.heading)}}},"
                      for npc, s in sorted(SPOTS.items()))
    routes = "\n".join(f"  [{npc}] = {{" + ", ".join(f'{{"{label}", {target}, {era}}}' for label, target, era in r)
                       + "},"
                       for npc, r in sorted(ROUTES.items()))
    return MODULE % {"spots": spots, "routes": routes}


def files() -> dict[str, str]:
    result = {MODULE_REL: module_text()}
    for npc, spot in sorted(SPOTS.items()):
        result[f"{spot.zone}/{npc}.lua"] = NPC_FILE
    return result


def _where(quests: str, rel: str) -> str:
    if rel == MODULE_REL:
        return os.path.join(os.path.dirname(os.path.abspath(quests)), rel)
    return os.path.join(quests, rel)


def _ours(text: str) -> bool:
    return text.startswith(MARK) or text.startswith("-- Translocators (Parallax translocators step")


def apply(quests: str, backup: str) -> list[str]:
    report = []
    for rel, text in files().items():
        path = _where(quests, rel)
        directory = os.path.dirname(path)
        if os.path.exists(path):
            current = _read(path)
            if current == text:
                report.append(f"already there {rel}")
                continue
            if not (_ours(current) or os.path.exists(os.path.join(backup, rel + ".added"))):
                report.append(f"left alone (another file there): {rel}")
                continue
            verb = "updated"
        elif not os.path.isdir(directory):
            report.append(f"missing folder: {os.path.dirname(rel)}")
            continue
        else:
            verb = "added"
        with open(path, "w") as handle:
            handle.write(text)
        stat = os.stat(directory)
        os.chmod(path, 0o644)
        if os.geteuid() == 0:
            os.chown(path, stat.st_uid, stat.st_gid)
        marker = os.path.join(backup, rel + ".added")
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w") as handle:
            handle.write("written by the translocators step\n")
        report.append(f"{verb} {rel}")
    return report


def missing(quests: str) -> list[str]:
    """The step's files that are not there with the step's text."""
    return [rel for rel, text in files().items()
            if not os.path.exists(_where(quests, rel)) or _read(_where(quests, rel)) != text]


def category_sql() -> str:
    values = ", ".join(f"('npc', {npc}, 'translocator', 'translocators-step', 1)" for npc in EXTRA_CATEGORY_NPCS)
    return ("INSERT IGNORE INTO parallax_item_categories (kind, id, category, set_by, applies) "
            f"VALUES {values};\n")


def check_sql() -> str:
    """One count (must be 0): a translocator not in the category, or a spot whose spawn moved (more than 5 units) or
    went."""
    ids = ", ".join(str(npc) for npc in sorted(SPOTS))
    spots = " + ".join(
        f"(SELECT COUNT(*) = 0 FROM spawn2 s JOIN spawnentry se ON se.spawngroupID = s.spawngroupID "
        f"WHERE se.npcID = {npc} AND LOWER(s.zone) = '{spot.zone}' AND ABS(s.x - {_num(spot.x)}) < 5 "
        f"AND ABS(s.y - {_num(spot.y)}) < 5)"
        for npc, spot in sorted(SPOTS.items()))
    return ("SELECT /* translocators-check */ "
            f"({len(SPOTS)} - (SELECT COUNT(DISTINCT c.id) FROM parallax_item_categories c WHERE c.kind = 'npc' "
            f"AND c.category = 'translocator' AND c.id IN ({ids}))) + {spots};\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] == ["category-sql"]:
        sys.stdout.write(category_sql())
        return 0
    if args[:1] == ["check-sql"]:
        sys.stdout.write(check_sql())
        return 0
    try:
        command = args[0]
        quests = args[args.index("--quests") + 1]
        if command == "apply":
            backup = args[args.index("--backup") + 1]
        elif command != "missing":
            raise ValueError(command)
    except (IndexError, ValueError):
        print("usage: python3 -m parallax_eqemu.eradata.translocators category-sql | check-sql | "
              "apply --quests DIR --backup DIR | missing --quests DIR", file=sys.stderr)
        return 2
    if command == "missing":
        gone = missing(quests)
        print(len(gone), *gone)
        return 0
    for line in apply(quests, backup):
        print(f"translocators: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
