"""Day and night right from zone boot (coordinator GO 2026-11-24; tests/test_daynight.py).

A booting zone catches up on the spawn_events it missed one event after another, in load order (zone/spawn2.cpp:1053
"for (auto& e : spawn_events)", its while loop at :1076 runs every missed firing of one event before the next event),
after resetting each condition to its spawn_conditions value (:1061). A condition with an enable and a disable event
therefore ends on the higher id, the disable, whatever the time: after a boot (a dynamic zone boots when the first
player comes in) the day and the night spawns are both off until the next enable fires, up to 14 EQ hours. Ours'
event dates are decades behind world's clock (EQ year 4009), so every boot replays them. (Watched on .81, inbox
writer-kithicor-watch-20261124.md.)

The fix keeps the events (they flip a running zone in time order) and adds, in every zone with such a condition, one
invisible controller NPC (NPC, spawngroup GROUP, one spawn2 per zone at the zone's safe point; rows through the dedupe
step's fills, dedupe_data/daynight.json). Its script (global/NPC_REL) calls the module MODULE_REL, which holds each
zone's schedule from its own spawn_events: at spawn and once a minute, every listed condition is set to the value of
the zone's latest event before the zone clock, only where it differs. Strict events (boats and storms: catch-up never
runs them) and conditions with one event (catch-up already leaves them right) are not listed.

Spawn entry windows (owner route B, 2026-11-24; dedupe_data/windows.json from deploy/quarm_windows.py): an entry
with min_time/max_time is only rolled in its hours (zone/spawngroup.cpp:89), but EQEmu never re-rolls a spawn point
whose NPC is up when the hour changes. Once a minute the controller also depops and repops (1-10 s spread) every NPC
of a windowed type that is out of its window, unless it is in combat (it swaps after the fight), charmed or has no
spawn point; the spot then rolls an NPC of the hour. A corpse is not an NPC: it stays. Each pass that swapped or left
an NPC in combat is recorded in the data bucket parallax_daynight_swap_<zone> ("<hour>|<swapped>|<in combat>"), and the
last 10 such passes, newest first, in parallax_daynight_swaps_<zone> ("<unix time>|<hour>|<swapped>|<in combat>;...").

    python3 -m parallax_eqemu.eradata.daynight apply-files --quests DIR
"""

import argparse
import json
import os
import sys

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dedupe_data", "daynight.json")
WINDOWS = os.path.join(os.path.dirname(DATA), "windows.json")
NPC = 3510100                    # our NPC id (fills range 3510000+)
GROUP = 3510100                  # its spawngroup
SPAWN_LOW = 3510101              # one spawn2 per zone, in zone order
NAME = "#parallax_daynight"
NPC_REL = f"{NAME}.lua"          # in quests/global/: a global NPC script (any zone)
MODULE_REL = "lua_modules/daynight_parallax.lua"
MARK = "-- Parallax day/night"

NPC_FILE = f"""{MARK} controller (parallax_eqemu/eradata/daynight.py writes this file)
local daynight = require("daynight_parallax")
function event_spawn(e)
  daynight.fix()
  eq.set_timer("parallax_daynight", 60000)
end
function event_timer(e)
  daynight.fix()
end
"""


def schedule(events) -> dict:
    """zone -> condition -> [[minute of the day, value], ...] (minute = (EQ hour - 1) * 60 + minute, the zone clock's
    zone_hour * 60 + zone_minute) for enabled, non-strict, set-action, daily events, conditions with 2+ events."""
    found = {}
    for eid, zone, cond, period, minute, hour, enabled, action, argument, strict in events:
        if not int(enabled) or int(strict) or int(period) != 1440 or int(action) != 0:
            continue
        found.setdefault(zone, {}).setdefault(int(cond), []).append([(int(hour) - 1) * 60 + int(minute), int(argument)])
    out = {}
    for zone, conds in found.items():
        kept = {c: sorted(t) for c, t in conds.items() if len(t) >= 2}
        if kept:
            out[zone] = kept
    return out


def value_at(table: list, now: int) -> int:
    """The value of the latest event before now (an event fires the minute after its time, zone/spawn2.cpp:761),
    yesterday's last when none is earlier today."""
    earlier = [v for t, v in table if t < now]
    return earlier[-1] if earlier else table[-1][1]


def in_window(low: int, high: int, hour: int) -> bool:
    """The engine's EQTime::IsInbetweenTime (common/eqtime.cpp:226-246): hour is 1-24 (the clock shows hour - 1);
    0 or past 24 at either end means any time; high < low wraps past midnight."""
    if low == 0 or high == 0 or low > 24 or high > 24:
        return True
    if high < low:
        return (hour >= low and hour > high) or (hour < low and hour <= high)
    return low <= hour <= high


def _windows_lua(windows: dict) -> str:
    def group(types):
        return "{" + ", ".join(f"[{npc}] = {{{w[0]}, {w[1]}}}" for npc, w in sorted(types.items())) + "}"
    return ",\n".join(f'  ["{zone}"] = {{' + ", ".join(f"[{g}] = {group(types)}" for g, types in sorted(groups.items()))
                      + "}" for zone, groups in sorted(windows.items()))


def module_text(sched: dict, windows: dict | None = None) -> str:
    windows = windows or {}
    zones = ",\n".join(
        f'  ["{zone}"] = {{' + ", ".join(f"[{c}] = {{" + ", ".join(f"{{{t}, {v}}}" for t, v in table) + "}"
                                         for c, table in sorted(conds.items())) + "}"
        for zone, conds in sorted(sched.items()))
    return f"""{MARK} module (parallax_eqemu/eradata/daynight.py writes this file)
local M = {{}}
M.SCHEDULE = {{
{zones}
}}
-- spawn entry windows: zone -> spawn group -> npc type -> {{min_time, max_time}} (1-24 hours, as the engine), read
-- from this server's spawnentry rows after the era SQL (a group not windowed here is never swapped)
M.WINDOWS = {{
{_windows_lua(windows)}
}}

local function in_window(low, high, hour)
  if low == 0 or high == 0 or low > 24 or high > 24 then return true end
  if high < low then return (hour >= low and hour > high) or (hour < low and hour <= high) end
  return hour >= low and hour <= high
end
M.in_window = in_window

-- an NPC up outside its spawn group's window for it: depop it and repop its spawn point (the spot rolls an NPC of
-- the hour, as the group's entries allow)
function M.swap(zone, hour)
  local groups = M.WINDOWS[zone]
  if groups == nil then return end
  local swapped, fighting = 0, 0
  for npc in eq.get_entity_list():GetNPCList().entries do
    local spawn = npc:GetSpawn()
    local types = spawn.valid and spawn:GetID() ~= 0 and groups[spawn:SpawnGroupID()] or nil
    local w = types and types[npc:GetNPCTypeID()]
    if w ~= nil and not in_window(w[1], w[2], hour) then
      if npc:IsEngaged() then
        fighting = fighting + 1
      elseif not npc:IsCharmed() then
        npc:Depop(false)
        spawn:Repop(math.random(1000, 10000))
        swapped = swapped + 1
      end
    end
  end
  if swapped > 0 or fighting > 0 then
    local pass = hour .. "|" .. swapped .. "|" .. fighting
    eq.set_data("parallax_daynight_swap_" .. zone, pass)
    -- the last 10 passes, newest first, each with its real time (unix seconds): read after a test without watching
    local kept = {{os.time() .. "|" .. pass}}
    for old in string.gmatch(eq.get_data("parallax_daynight_swaps_" .. zone) or "", "[^;]+") do
      if #kept < 10 then kept[#kept + 1] = old end
    end
    eq.set_data("parallax_daynight_swaps_" .. zone, table.concat(kept, ";"))
  end
end

local function value_at(events, now)
  local want = events[#events][2]
  for _, ev in ipairs(events) do
    if ev[1] < now then want = ev[2] end
  end
  return want
end

function M.fix()
  local zone = eq.get_zone_short_name()
  local clock = eq.get_zone_time()
  M.swap(zone, clock.zone_hour + 1)
  local conds = M.SCHEDULE[zone]
  if conds == nil then return end
  local instance = eq.get_zone_instance_id()
  local now = clock.zone_hour * 60 + clock.zone_minute
  local seen, changed = {{}}, false
  for cond, events in pairs(conds) do
    local want = value_at(events, now)
    if eq.get_spawn_condition(zone, instance, cond) ~= want then
      eq.spawn_condition(zone, instance, cond, want)
      changed = true
    end
    seen[#seen + 1] = cond .. "=" .. want
  end
  table.sort(seen)
  if changed or M.recorded ~= zone then
    -- what it saw and set (read by the proof): "<zone minute>|<cond>=<value>,..."
    eq.set_data("parallax_daynight_" .. zone, now .. "|" .. table.concat(seen, ","))
    M.recorded = zone
  end
end

return M
"""


def parse_record(text: str) -> tuple[int, dict]:
    """The controller's data bucket value: (zone minute, {condition: value})."""
    now, _, pairs = text.partition("|")
    return int(now), {int(c): int(v) for c, v in (p.split("=") for p in pairs.split(",") if p)}


def rows(sched: dict, safe: dict) -> dict:
    """The fills rows: the NPC (its columns come from daynight.json's npc_types row), the group, one spawn2 per zone."""
    spawns = []
    for index, zone in enumerate(sorted(sched)):
        x, y, z = safe[zone]
        spawns.append({"id": str(SPAWN_LOW + index), "spawngroupID": str(GROUP), "zone": zone, "version": "0",
                       "x": str(x), "y": str(y), "z": str(z), "heading": "0", "respawntime": "30", "variance": "0",
                       "pathgrid": "0", "_condition": "0", "cond_value": "1", "min_expansion": "-1",
                       "max_expansion": "-1"})
    return {"spawngroup": [{"id": str(GROUP), "name": "parallax_daynight", "spawn_limit": "0"}],
            "spawnentry": [{"spawngroupID": GROUP, "npcID": NPC, "chance": 100, "name": NAME}],
            "spawn2": spawns}


def load(path: str = DATA) -> dict:
    with open(path) as handle:
        return json.load(handle)


def _write(path: str, text: str) -> str:
    rel = path
    if os.path.exists(path):
        with open(path) as handle:
            current = handle.read()
        if current == text:
            return f"already there {rel}"
        if not current.startswith(MARK):
            return f"left alone (another file there): {rel}"
    directory = os.path.dirname(path)
    if not os.path.isdir(directory):
        return f"missing folder: {directory}"
    with open(path, "w") as handle:
        handle.write(text)
    os.chmod(path, 0o644)
    if os.geteuid() == 0:
        stat = os.stat(directory)
        os.chown(path, stat.st_uid, stat.st_gid)
    return f"wrote {rel}"


def window_zones(path: str = WINDOWS) -> list[str]:
    """windows.json's zones (entries and adds), less DEDUPE_ZONES_OFF's (the zone's rows go back with them)."""
    if not os.path.exists(path):
        return []
    off = {z.strip() for z in os.environ.get("DEDUPE_ZONES_OFF", "").split(",") if z.strip()}
    with open(path) as handle:
        data = json.load(handle)
    return sorted({e["zone"] for e in data.get("entries", []) + data.get("adds", [])} - off)


def windows_sql(path: str = WINDOWS) -> str:
    """The windowed entries of those zones as this server has them (zone, group, npc, min_time, max_time)."""
    zones = [z for z in window_zones(path) if z.replace("_", "").isalnum()]
    if not zones:
        return "SELECT 1 FROM DUAL WHERE 0;"
    listed = ", ".join(f"'{z}'" for z in zones)
    return ("SELECT DISTINCT s.zone, se.spawngroupID, se.npcID, se.min_time, se.max_time FROM spawnentry se JOIN spawn2 s "
            f"ON s.spawngroupID = se.spawngroupID WHERE s.zone IN ({listed}) AND (se.min_time <> 0 OR se.max_time <> 0);")


def windows_from_rows(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) != 5 or not all(p.isdigit() for p in parts[1:]):
            continue
        zone, group, npc, low, high = parts[0], *map(int, parts[1:])
        out.setdefault(zone, {}).setdefault(group, {})[npc] = (low, high)
    return out


def apply_files(quests: str, sched: dict | None = None, wins: dict | None = None) -> list[str]:
    """The module (beside quests/, in lua_modules/) and the controller's global script; a file not ours stays."""
    sched = load()["schedule"] if sched is None else sched
    wins = {} if wins is None else wins
    module = os.path.join(os.path.dirname(os.path.abspath(quests)), MODULE_REL)
    return [_write(module, module_text(sched, wins)), _write(os.path.join(quests, "global", NPC_REL), NPC_FILE)]


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.daynight")
    parser.add_argument("command", choices=("apply-files", "windows-sql"))
    parser.add_argument("--quests")
    parser.add_argument("--windows-tsv", help="windows-sql's rows from this server (the module's windows)")
    args = parser.parse_args(argv)
    if args.command == "windows-sql":
        print(windows_sql())
        return 0
    if not args.quests:
        parser.error("apply-files needs --quests")
    wins = {}
    if args.windows_tsv:
        with open(args.windows_tsv) as handle:
            wins = windows_from_rows(handle.read())
    sched = {z: {int(c): t for c, t in conds.items()} for z, conds in load()["schedule"].items()}
    for line in apply_files(args.quests, sched, wins):
        print(f"daynight: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
