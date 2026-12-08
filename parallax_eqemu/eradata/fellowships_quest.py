"""Randall_of_the_Fellows (202396, "Fellowship Registrar", PoK) explains fellowships (owner fix 2026-11-29; vanilla has no
script for him). Hail text with saylinks, true to what our ToB engine does (zone/fellowship.cpp, common/fellowship.h:
up to 12 members, created and run from the client's Fellowship window; one campfire type, no kit; rules
Character:FellowshipCampsiteMinimumMembers 3, FellowshipCampsiteMinutes 360, FellowshipRejoinCooldownMinutes 5) and to
our data (fellowships.py: Fellow_Byllie sells the Fellowship Registration Insignia, one platinum, recast 900 s; her
campfire bundles and the aura kits are held back, so he does not mention them). Fellowships serve ToB clients only.

The fellowships step ships the file while it is on (era.sh `fellowships_quest quest --state on|off`); a file this step
did not write is left alone. tests/test_fellowships_quest.py.
"""

import argparse
import os
import sys

MARK = "-- parallax fellowships: written by parallax_eqemu/eradata/fellowships_quest.py"
QUEST_FILE = "poknowledge/Randall_of_the_Fellows.lua"

TOPICS = (
    ("what is a fellowship",
     "A fellowship is a standing band of up to twelve friends, beyond any one group. Members share a fellowship "
     "chat and a campfire they can return to from anywhere."),
    ("form one",
     "Open your Fellowship window and create one; you become its leader. Then invite your friends from the same "
     "window, and each of them accepts. If you see no Fellowship window, your client cannot use fellowships."),
    ("join or leave",
     "Accept a leader's invitation to join. You can leave from your Fellowship window at any time; a leader can "
     "remove a member, pass on the lead, or disband the fellowship. After you join one, wait a few minutes before "
     "you can create or join another."),
    ("the insignia",
     "The Fellowship Registration Insignia carries you back to your fellowship's campfire while it burns. "
     "It needs fifteen minutes to recast after each use."),
    ("the campfire",
     "Any member can light the fellowship's campfire from the Fellowship window when at least "
     "three members, you included, stand close together. It burns for six hours, one per fellowship, and any "
     "member may put it out."),
    ("where to buy",
     "Fellow Byllie, right here beside me, sells the Fellowship Registration Insignia for one platinum. "
     "Nothing else is needed to form a fellowship or light its campfire."),
)


def npc_script() -> str:
    links = ", ".join(f'[" .. eq.say_link("{topic}") .. "]' for topic, _ in TOPICS)
    lines = [MARK,
             "-- Randall_of_the_Fellows, Fellowship Registrar: what a fellowship is and how ours work (owner 2026-11-29)",
             "function event_say(e)",
             '  if e.message:findi("hail") then',
             '    e.self:Say("Well met, " .. e.other:GetCleanName() .. "! I keep the fellowship rolls. Ask me ' + links
             + '.")']
    for topic, answer in TOPICS:
        lines.append(f'  elseif e.message:findi("{topic}") then')
        lines.append(f'    e.self:Say("{answer}")')
    lines += ["  end", "end", ""]
    return "\n".join(lines)


def sync_quest(quests: str, on: bool) -> str:
    """Randall's script while the fellowships step is on, none otherwise; a file this step did not write stays."""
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
        print("usage: python3 -m parallax_eqemu.eradata.fellowships_quest quest --quests DIR --state on|off",
              file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.fellowships_quest quest")
    parser.add_argument("--quests", required=True)
    parser.add_argument("--state", required=True)
    try:
        options = parser.parse_args(args[1:])
    except SystemExit as stop:
        return int(stop.code or 0)
    if options.state not in ("on", "off"):
        print("--state must be on or off", file=sys.stderr)
        return 2
    print(f"fellowships quest: {sync_quest(options.quests, options.state == 'on')} {QUEST_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
