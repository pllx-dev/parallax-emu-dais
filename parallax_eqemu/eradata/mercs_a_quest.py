"""Mercenary_Liaison_Tessa (3362000, PoK; mercs_a_data/liaisons.json) hires the Mercs A slice-1 merc (plan Task 1.5).

The script calls only the engine's narrow liaison API (zone/lua_mercs.cpp): mercs.quote(client, npc) and
mercs.confirm(client, npc, nonce). The engine derives owner, kit, catalogue, name and group seat and rechecks them on
confirm; it returns {ok, reason, text, ...}. The script keeps each player's latest offer nonce keyed by character ID,
so a repeated "confirm hire" sends the same nonce and the engine returns the same hire. Free text never reaches the
engine. Refusal text comes from the engine (Mercs::RefusalText) and is said as given.

Ships with the Mercs A step while it is on (wired with the switches, Task 1.9); a file this step did not write is left
alone. tests/test_mercs_a_quest.py.
"""

import argparse
import os
import sys

MARK = "-- parallax mercs a: written by parallax_eqemu/eradata/mercs_a_quest.py"
QUEST_FILE = "poknowledge/Mercenary_Liaison_Tessa.lua"

HIRE = "hire a warrior"
CONFIRM = "confirm hire"
ORDERS = "orders"
DISMISS = "dismiss"
CONFIRM_DISMISS = "confirm dismiss"
VERBS = ("camp", "follow", "assist", "stop", "pull")   # the engine's say namespace (zone/mercs/service.cpp)


def npc_script() -> str:
    return "\n".join([
        MARK,
        "-- Mercenary_Liaison_Tessa: Mercs A slice 1, one free level 65 Human Warrior (engine API: zone/lua_mercs.cpp)",
        "local offers = {}   -- character ID -> latest offer nonce from mercs.quote",
        "local releases = {} -- character ID -> latest dismissal nonce from mercs.dismiss",
        "",
        "function event_say(e)",
        "  local id = e.other:CharacterID()",
        f'  if e.message:findi("{CONFIRM_DISMISS}") then',
        "    local nonce = releases[id]",
        "    if not nonce then",
        f'      e.self:Say("I have no dismissal open for you. Ask me to [" .. eq.say_link("{DISMISS}") .. "] first.")',
        "      return",
        "    end",
        "    local done = mercs.confirm_dismiss(e.other, e.self, nonce)",
        "    if done.ok then",
        '      e.self:Say("The contract is ended and your mercenary released. Come back whenever you need a sword.")',
        "    else",
        "      e.self:Say(done.text)",
        "    end",
        f'  elseif e.message:findi("{DISMISS}") then',
        "    releases[id] = nil",
        "    local release = mercs.dismiss(e.other, e.self)",
        "    if not release.ok then",
        "      e.self:Say(release.text)",
        "      return",
        "    end",
        "    releases[id] = release.nonce",
        '    e.self:Say("End the contract of " .. release.name .. "? The issued kit stays with the company and nothing is '
        'refunded. The offer stands for two minutes. [" .. eq.say_link("' + CONFIRM_DISMISS + '") .. "]")',
        f'  elseif e.message:findi("{CONFIRM}") then',
        "    local nonce = offers[id]",
        "    if not nonce then",
        f'      e.self:Say("I have no offer open for you. Ask me to [" .. eq.say_link("{HIRE}") .. "] first.")',
        "      return",
        "    end",
        "    local hire = mercs.confirm(e.other, e.self, nonce)",
        "    if hire.ok then",
        '      e.self:Say(hire.name .. " is under contract and at your side. Ask me about [" .. eq.say_link("'
        + ORDERS + '") .. "] any time.")',
        "    else",
        "      e.self:Say(hire.text)",
        "    end",
        f'  elseif e.message:findi("{HIRE}") then',
        "    offers[id] = nil",
        "    local quote = mercs.quote(e.other, e.self)",
        "    if not quote.ok then",
        "      e.self:Say(quote.text)",
        "      return",
        "    end",
        "    offers[id] = quote.nonce",
        '    e.self:Say("I can send " .. quote.name .. ", a level 65 human warrior in plate, to fight at your side. '
        'No charge for now. The offer stands for two minutes. [" .. eq.say_link("' + CONFIRM + '") .. "]")',
        f'  elseif e.message:findi("{ORDERS}") then',
        '    e.self:Say("Give your mercenary orders by saying them, or make each one a social button with the text '
        'shown. Camp holds a spot, follow and assist stay with you, stop halts everything, pull only works from a camp.")',
        '    e.self:Say("Orders: '
        + ", ".join(f'[" .. eq.say_link("mercs {v}", false, "mercs {v}") .. "] (/say mercs {v})' for v in VERBS)
        + '")',
        '  elseif e.message:findi("hail") then',
        '    e.self:Say("Well met, " .. e.other:GetCleanName() .. ". I place trained swords with adventurers who need '
        'them. Shall I [" .. eq.say_link("' + HIRE + '") .. "] for you? I can also explain their [" .. eq.say_link("' + ORDERS + '") .. "] or [" .. eq.say_link("' + DISMISS + '") .. "] one.")',
        "  end",
        "end",
        "",
    ])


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
    text = npc_script()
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
