"""Mercenary_Liaison_Tessa (3362000, PoK; mercs_a_data/liaisons.json) hires, dismisses and renames a player's mercs.

The script calls only the engine's narrow liaison API (zone/lua_mercs.cpp): mercs.quote(client, npc) and
mercs.confirm(client, npc, nonce). The engine derives owner, kit, catalogue, name and group seat and rechecks them on
confirm; it returns {ok, reason, text, ...}. The script keeps each player's latest offer nonce keyed by character ID,
so a repeated "confirm hire" sends the same nonce and the engine returns the same hire. Only a merc's name and a new
name (letters only; the engine checks them again) reach the engine from what a player types. Refusal text comes from the engine (Mercs::RefusalText) and is said as given.

Ships with the Mercs A step while it is on (wired with the switches, Task 1.9); a file this step did not write is left
alone. tests/test_mercs_a_quest.py.
"""

import argparse
import os
import sys

MARK = "-- parallax mercs a: written by parallax_eqemu/eradata/mercs_a_quest.py"
QUEST_FILE = "poknowledge/Mercenary_Liaison_Tessa.lua"

CLASSES = ("warrior", "cleric", "enchanter", "shaman", "rogue")   # the first is always offered, the others while their rule MercsA:<Class> is on
# the engine's say namespace (zone/mercs/service.cpp); every one works as a social button with no target
MOVES = ("camp", "follow", "assist", "stop", "pull", "suspend", "bring", "spawn", "summon", "dismiss", "revive", "rez")
HEALS = ("heal me", "heal tank", "heal main", "heal backup", "target me", "target tank")

SCRIPT = r"""@MARK@
-- Mercenary_Liaison_Tessa: hires, dismisses and renames a player's mercenaries (engine API: zone/lua_mercs.cpp)
local classes = { @CLASSES@ }
local offers = {}    -- character ID -> latest offer nonce from mercs.quote
local releases = {}  -- character ID -> latest dismissal nonce from mercs.dismiss
local renames = {}   -- character ID -> { who, name } waiting for a confirm

local function link(text) return "[" .. eq.say_link(text) .. "]" end

local function hire_command(class)
  return (class == "enchanter" and "hire an " or "hire a ") .. class
end

local function offered()
  local links = {}
  for i, class in ipairs(classes) do
    local rule = "MercsA:" .. class:sub(1, 1):upper() .. class:sub(2)
    if i == 1 or eq.get_rule(rule) == "true" then links[#links + 1] = link(hire_command(class)) end
  end
  return table.concat(links, " or ")
end

local function roster(e, verb)   -- one link per merc: class, level and name
  local links = {}
  for _, merc in ipairs(mercs.list(e.other)) do
    links[#links + 1] = merc.class .. " " .. merc.level .. ": " .. link(verb .. " " .. merc.name)
  end
  return table.concat(links, ", ")
end

local function orders(title, list)
  local parts = {}
  for _, verb in ipairs(list) do
    parts[#parts + 1] = "[" .. eq.say_link("mercs " .. verb, false, "mercs " .. verb) .. "] (/say mercs " .. verb .. ")"
  end
  return title .. table.concat(parts, ", ")
end

function event_say(e)
  local id = e.other:CharacterID()
  if e.message:findi("confirm dismiss") then
    local nonce = releases[id]
    if not nonce then
      e.self:Say("I have no dismissal open for you. Ask me to " .. link("dismiss") .. " first.")
      return
    end
    local done = mercs.confirm_dismiss(e.other, e.self, nonce)
    e.self:Say(done.ok and "The contract is ended and your mercenary released. Come back whenever you need a sword." or done.text)
  elseif e.message:findi("confirm rename") then
    local wanted = renames[id]
    renames[id] = nil
    if not wanted then
      e.self:Say("I have no new name waiting for you. Ask me to " .. link("rename") .. " one first.")
      return
    end
    local done = mercs.rename(e.other, e.self, wanted.who, wanted.name)
    e.self:Say(done.ok and ("Done. " .. wanted.name .. " it is.") or done.text)
  elseif e.message:findi("confirm hire") then
    local nonce = offers[id]
    if not nonce then
      e.self:Say("I have no offer open for you. Ask me to " .. link("hire a " .. classes[1]) .. " first.")
      return
    end
    local hire = mercs.confirm(e.other, e.self, nonce)
    e.self:Say(hire.ok and (hire.name .. " is under contract and at your side. Ask me about " .. link("orders") .. " any time.") or hire.text)
  elseif e.message:findi("dismiss") then
    local who = e.message:match("[Dd]ismiss%s+(%a+)") or ""
    releases[id] = nil
    local release = mercs.dismiss(e.other, e.self, who)
    if release.reason == "which_merc" then
      e.self:Say(release.text .. " " .. roster(e, "dismiss"))
    elseif not release.ok then
      e.self:Say(release.text)
    else
      releases[id] = release.nonce
      e.self:Say("End the contract of " .. release.name .. "? The issued kit stays with the company and nothing is refunded. If you only want to send them away for a while, say mercs suspend instead. The offer stands for two minutes. " .. link("confirm dismiss"))
    end
  elseif e.message:findi("rename") then
    local who, name = e.message:match("[Rr]ename%s+(%a+)%s+to%s+(%a+)")
    renames[id] = who and { who = who, name = name:sub(1, 1):upper() .. name:sub(2):lower() } or nil
    if who then
      e.self:Say("Shall " .. who .. " be called " .. renames[id].name .. " from now on? " .. link("confirm rename"))
    else
      local merc = mercs.list(e.other)[1]
      e.self:Say(merc and ("Tell me the old name and the new one, like this: rename " .. merc.name .. " to Aldric.") or "You have no mercenary under contract.")
    end
  elseif e.message:findi("hire ") then
    for _, class in ipairs(classes) do
      if e.message:findi(hire_command(class)) then
        offers[id] = nil
        local quote = mercs.quote(e.other, e.self, class)
        if not quote.ok then
          e.self:Say(quote.text)
          return
        end
        offers[id] = quote.nonce
        e.self:Say("I can send " .. quote.name .. ", a level 65 " .. class .. ", to fight at your side. No charge for now. The offer stands for two minutes. " .. link("confirm hire"))
        return
      end
    end
  elseif e.message:findi("orders") then
    e.self:Say("Give your mercenaries orders by saying them, or make each one a social button with the text shown; none needs a target. Camp holds a spot, follow and assist stay with you, stop halts everything, pull only works from a camp. Suspend sends them away with their contract kept, bring calls them back.")
    e.self:Say(orders("Orders: ", { @MOVES@ }))
    e.self:Say(orders("For healing: ", { @HEALS@ }))
  elseif e.message:findi("hail") then
    e.self:Say("Well met, " .. e.other:GetCleanName() .. ". I place trained fighters with adventurers who need them. Shall I " .. offered() .. " for you? I can also explain their " .. link("orders") .. ", " .. link("rename") .. " or " .. link("dismiss") .. " one.")
  end
end
"""


# builds that hold one merc per player: their engine lacks the calls SCRIPT makes, so they keep the first script
ONE_MERC_BUILDS = ("b8f69abe3acf5533280a46ebf64782dca96682fb97d1dae623ddef9456538c9e", "c651524be123ddd798fe560c9f4649af5ad9ea1759af43876046572b152140eb",    # 58188e2b8
                   "70936635753b47b6dc2ed18b5ef72f035669938ba1de45840335e5740dad3800")    # bc3a435a8
ONE_MERC_SCRIPT = os.path.join(os.path.dirname(__file__), "mercs_a_data", "tessa_one_merc.lua")


def script_for(quests: str) -> str:
    """The script the installed engine can run; PARALLAX_BUILD is next to the quests directory."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(quests)), "PARALLAX_BUILD")) as handle:
            build = handle.read().strip()
    except FileNotFoundError:
        build = ""
    if build not in ONE_MERC_BUILDS:
        return npc_script()
    with open(ONE_MERC_SCRIPT) as handle:
        return handle.read()


def npc_script() -> str:
    text = SCRIPT.replace("@MARK@", MARK)
    for name, words in (("@CLASSES@", CLASSES), ("@MOVES@", MOVES), ("@HEALS@", HEALS)):
        text = text.replace(name, ", ".join(f'"{word}"' for word in words))
    return text


def sync_quest(quests: str, on: bool) -> str:
    """Tessa's script while the Mercs A step is on, none otherwise; a file this step did not write stays."""
    path = os.path.join(quests, QUEST_FILE)
    current = None
    if os.path.exists(path):
        with open(path) as handle:
            current = handle.read()
        if not current.startswith(MARK):
            return "left alone (not ours)"
    if not on:
        if current is None:
            return "absent"
        os.remove(path)
        return "removed"
    text = script_for(quests)
    if current == text:
        return "in place"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    os.chmod(path, 0o644)
    if os.geteuid() == 0:                          # era.sh runs as root; the server reads as the quests' owner
        folder = os.stat(os.path.dirname(path))
        os.chown(path, folder.st_uid, folder.st_gid)
    return "installed"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] != ["quest"]:
        print("usage: python3 -m parallax_eqemu.eradata.mercs_a_quest quest --quests DIR --state on|off",
              file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.mercs_a_quest quest")
    parser.add_argument("--quests", required=True)
    parser.add_argument("--state", required=True)
    try:
        options = parser.parse_args(args[1:])
    except SystemExit as stop:
        return int(stop.code or 0)
    if options.state not in ("on", "off"):
        print("--state must be on or off", file=sys.stderr)
        return 2
    print(f"mercs a quest: {sync_quest(options.quests, options.state == 'on')} {QUEST_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
