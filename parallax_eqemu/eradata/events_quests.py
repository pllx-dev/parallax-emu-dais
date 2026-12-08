"""Events step quest-file changes (plan 2026-11-14 section 1): vanilla's Halloween NPC ##Jack_Lanturn is 20260, which
is rotting_officer on ours, so the step adds him as 3020260 (deploy/events_extract.py). The six Kithicor Halloween
bosses signal him by id when they die; their `quest::signalwith(20260,` becomes `quest::signalwith(3020260,`.

apply() runs every era run (a file already patched is left as it is); restore() runs only at undo, and puts a file back
only while it still is exactly the patched text of its kept original. A file whose text is not what the patch expects
is left alone and reported. File owner and mode are kept (specb_quests' helpers).
"""

import json
import os
import sys

from parallax_eqemu.eradata.specb_quests import _read, _write

# Frostfell scripts (owner GO 2026-11-20, items 1-3; inbox writer-frostfell-scripts-proposal-20261120.md). Vanilla
# ships the Frostfell spawns with no scripts at all. The step adds a tiny file per Santug_Claugg / a_Frostfell_Goblin
# zone that calls one shared module in the server's lua_modules folder (the engine's module path). The NPCs only
# spawn while the frostfell flag is on, so the scripts only run then. Items: the classic GM gift boxes (era 2).
EVENTS_DATA = os.path.join(os.path.dirname(__file__), "events_data", "frostfell.json")
MODULE_REL = "lua_modules/frostfell_parallax.lua"        # beside quests/, not inside it
GIFT_BOXES = (9505, 9506, 9507, 9508, 9509, 9511, 9512, 9513)
SANTUG, GOBLIN = "Santug_Claugg", "a_Frostfell_Goblin"
MODULE = """-- Frostfell (Parallax events step; parallax_eqemu/eradata/events_quests.py writes this file, its undo removes it)
local M = {}
M.GIFT_BOXES = {%(boxes)s}

-- the event's knobs (parallax_event_settings, set by `events-set`), read each time: a change needs no restart;
-- the default when the table or row is missing
local function setting(name, default)
  local ok, value = pcall(function()
    local db = Database()
    local stmt = db:prepare("SELECT value FROM parallax_event_settings WHERE event = ? AND name = ?")
    stmt:execute({"frostfell", name})
    local row = stmt:fetch_array()
    db:close()
    return row and row[1]
  end)
  if ok and value ~= nil then
    return value
  end
  return default
end

local function said(e, word)
  return string.find(string.lower(e.message), word, 1, true) ~= nil
end

local function seconds_to_utc_midnight()
  return 86400 - (os.time() %% 86400)
end

-- the Frostfell tasks (frostfell_tasks.py): the list, one of three delivery variants by character id, the tour
local LIST, DELIVERIES, TOUR = %(list)d, {%(deliveries)s}, %(tour)d
local DELIVERY_BOXES = {%(delivery_boxes)s}

local function delivery(client)
  return DELIVERIES[(client:CharacterID() %% 3) + 1]
end

function M.santug_say(e)
  if said(e, "hail") then
    e.self:Say("Ho ho ho! A joyous Frostfell to you, " .. e.other:GetCleanName() .. "! Those rascally goblins " ..
      "have been snatching my presents again, but there is still a [gift] for every good soul in Norrath, " ..
      "one each day. And if you would lend a hand, I have some [tasks] for you.")
  elseif said(e, "tasks") then
    if eq.get_zone_short_name() == "poknowledge" then
      eq.task_selector({LIST, delivery(e.other), TOUR})
    else
      eq.task_selector({LIST})
    end
  elseif said(e, "boxes") then
    local task = delivery(e.other)
    if not e.other:IsTaskActive(task) or eq.get_zone_short_name() ~= "poknowledge" then
      e.self:Say("Boxes? Take on my deliveries here in the Plane of Knowledge first, friend.")
      return
    end
    local given = 0
    for _, item in ipairs(DELIVERY_BOXES) do
      if e.other:CountItem(item) == 0 then
        e.other:SummonItem(item)
        given = given + 1
      end
    end
    e.self:Say(given > 0 and "Here they are. Mind you don't open them!" or "You carry them all already. Off you go!")
  elseif said(e, "gift") then
    if setting("daily_gift", "on") ~= "on" then
      e.self:Say("My sack is empty for now, friend. Check back with me later!")
      return
    end
    local key = "frostfell-gift-" .. e.other:CharacterID()
    if eq.get_data(key) ~= "" then
      e.self:Say("You have had your gift for today, friend. Come and see me again tomorrow!")
      return
    end
    local free = {}
    for _, item in ipairs(M.GIFT_BOXES) do
      if e.other:CountItem(item) == 0 then table.insert(free, item) end
    end
    if #free == 0 then
      e.self:Say("Your pack is full of my boxes already! Open one, then come back.")
      return
    end
    e.other:SummonItem(free[math.random(#free)])
    eq.set_data(key, "1", tostring(seconds_to_utc_midnight()))
    e.self:Say("Here you are, wrapped with care. Happy Frostfell!")
  end
end

function M.santug_trade(e)
  local item_lib = require("items")
  item_lib.return_items(e.self, e.other, e.trade)
end

function M.goblin_say(e)
  if not said(e, "hail") then return end
  if eq.get_zone_short_name() == "poknowledge" then
    -- PoK has no combat (owner 2026-11-29): like live's Gigglegibbers, this goblin only points the way
    e.self:Say("Psst! Not me, I'm a good goblin! My cousins are running off with Santug's gift boxes in the cities " ..
      "and the lands outside them. Catch one before it gets away! And Santug Claugg, by the bank, has a gift " ..
      "for every good soul, one each day.")
  else
    e.self:Say("Hee hee! Shiny boxes, pretty boxes! Santug's presents are OURS now!")
  end
end

function M.goblin_spawn(e)
  if eq.get_zone_short_name() == "poknowledge" then return end
  local chance = tonumber(setting("goblin_drop_pct", 25)) or 25
  if math.random(100) <= chance then
    e.self:AddItem(M.GIFT_BOXES[math.random(#M.GIFT_BOXES)], 1)
  end
end

return M
"""
SANTUG_FILE = """-- Frostfell (Parallax events step)
local frostfell = require("frostfell_parallax")
function event_say(e) frostfell.santug_say(e) end
function event_trade(e) frostfell.santug_trade(e) end
"""
GOBLIN_FILE = """-- Frostfell (Parallax events step)
local frostfell = require("frostfell_parallax")
function event_say(e) frostfell.goblin_say(e) end
function event_spawn(e) frostfell.goblin_spawn(e) end
"""


def frostfell_zones(path: str = EVENTS_DATA) -> list[str]:
    with open(path) as handle:
        tables = json.load(handle)["tables"]
    extra = os.path.join(os.path.dirname(path), "frostfell_extra.json")     # frostfell_spawns.py (2026-11-20)
    if os.path.exists(extra):
        with open(extra) as handle:
            more = json.load(handle)["tables"]
        tables = {t: {"columns": tables[t]["columns"], "rows": tables[t]["rows"] + more.get(t, {"rows": []})["rows"]}
                  for t in tables}
    def col(table, name):
        return tables[table]["columns"].index(name)
    names = {r[col("npc_types", "id")]: r[col("npc_types", "name")] for r in tables["npc_types"]["rows"]}
    groups = {r[col("spawnentry", "spawngroupID")] for r in tables["spawnentry"]["rows"]
              if names.get(r[col("spawnentry", "npcID")]) in (SANTUG, GOBLIN)}
    return sorted({r[col("spawn2", "zone")] for r in tables["spawn2"]["rows"]
                   if r[col("spawn2", "spawngroupID")] in groups})


def frostfell_files(path: str = EVENTS_DATA) -> dict:
    from parallax_eqemu.eradata import frostfell_tasks as ft
    files = {MODULE_REL: MODULE % {"boxes": ", ".join(map(str, GIFT_BOXES)), "list": ft.LIST, "tour": ft.TOUR,
                                   "deliveries": ", ".join(map(str, ft.DELIVERIES)),
                                   "delivery_boxes": ", ".join(map(str, ft.DELIVERY_BOXES))}}
    for zone in frostfell_zones(path):
        files[f"{zone}/{SANTUG}.lua"] = SANTUG_FILE
        files[f"{zone}/{GOBLIN}.lua"] = GOBLIN_FILE
    return files


def _where(quests: str, rel: str) -> str:
    if rel == MODULE_REL:
        return os.path.join(os.path.dirname(os.path.abspath(quests)), rel)
    return os.path.join(quests, rel)


def _files_apply(quests: str, backup: str) -> list[str]:
    report = []
    for rel, text in frostfell_files().items():
        path = _where(quests, rel)
        if os.path.exists(path):
            report.append(f"already there {rel}" if _read(path) == text else f"left alone (another file there): {rel}")
            continue
        directory = os.path.dirname(path)
        if not os.path.isdir(directory):
            report.append(f"missing folder: {os.path.dirname(rel)}")
            continue
        with open(path, "w") as handle:
            handle.write(text)
        stat = os.stat(directory)
        os.chmod(path, 0o644)
        if os.geteuid() == 0:
            os.chown(path, stat.st_uid, stat.st_gid)
        marker = os.path.join(backup, rel + ".added")
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w") as handle:
            handle.write("written by the events step\n")
        report.append(f"added {rel}")
    return report


def _files_restore(quests: str, backup: str) -> list[str]:
    report = []
    for rel, text in frostfell_files().items():
        marker = os.path.join(backup, rel + ".added")
        if not os.path.exists(marker):
            continue
        path = _where(quests, rel)
        if os.path.exists(path) and _read(path) == text:
            os.remove(path)
            report.append(f"removed {rel}")
        elif os.path.exists(path):
            report.append(f"left alone (changed since the events step wrote it): {rel}")
        os.remove(marker)
    return report

OLD, NEW = "quest::signalwith(20260,", "quest::signalwith(3020260,"
BOSSES = ("Casper", "Booberella", "Captain_Scareyface", "Count_Alucard", "The_Great_Pumpkin", "Solomon_Grundy")


def _patch(text: str) -> str | None:
    return text.replace(OLD, NEW) if text.count(OLD) == 1 else None


PATCHES = {f"kithicor/##{boss}.pl": (_patch, lambda text: NEW in text and OLD not in text) for boss in BOSSES}


def apply(quests: str, backup: str) -> list[str]:
    report = []
    for rel, (patch, patched) in PATCHES.items():
        path = os.path.join(quests, rel)
        if not os.path.exists(path):
            report.append(f"missing: {rel}")
            continue
        text = _read(path)
        if patched(text):
            report.append(f"already patched {rel}")
            continue
        new = patch(text)
        if new is None:
            report.append(f"not patched (unexpected content): {rel}")
            continue
        kept = os.path.join(backup, rel + ".orig")
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        with open(kept, "w") as handle:
            handle.write(text)
        _write(path, new, path)
        report.append(f"patched {rel}")
    return report + _files_apply(quests, backup)


def restore(quests: str, backup: str) -> list[str]:
    report = []
    for rel, (patch, _) in PATCHES.items():
        kept = os.path.join(backup, rel + ".orig")
        path = os.path.join(quests, rel)
        if not os.path.exists(kept):
            continue
        original = _read(kept)
        if os.path.exists(path) and _read(path) == patch(original):
            _write(path, original, path)
            os.remove(kept)
            report.append(f"restored {rel}")
        else:
            report.append(f"left alone (changed since the events step wrote it): {rel}")
    return report + _files_restore(quests, backup)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    try:
        command = args[0]
        quests = args[args.index("--quests") + 1]
        backup = args[args.index("--backup") + 1]
        if command not in ("apply", "restore"):
            raise ValueError(command)
    except (IndexError, ValueError):
        print("usage: python3 -m parallax_eqemu.eradata.events_quests apply|restore --quests DIR --backup DIR",
              file=sys.stderr)
        return 2
    for line in (apply if command == "apply" else restore)(quests, backup):
        print(f"events quests: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
