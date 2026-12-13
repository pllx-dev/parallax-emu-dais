"""Mercenary_Liaison_Tessa (3362000, PoK; mercs_a_data/liaisons.json) hires, dismisses and renames a player's mercs.

One source: the script is mercs_a_data/Mercenary_Liaison_Tessa.lua, byte for byte the copy live on .81/.71/.73 since
Mercs build 4 (2026-12-12, sha256 d75608dc...). It lists nine classes; warrior is always offered and every other
class only while its MercsA:<Class> rule is true, so a class whose switch is off stays hidden.

The script calls only the engine's narrow liaison API (zone/lua_mercs.cpp): mercs.quote(client, npc, class),
mercs.confirm(client, npc, nonce), mercs.dismiss(client, npc, who), mercs.confirm_dismiss(client, npc, nonce),
mercs.rename(client, npc, who, name) and mercs.list(client). The engine derives owner, kit, catalogue, name and
group seat and rechecks them on confirm; it returns {ok, reason, text, ...}. The script keeps each player's latest
offer nonce keyed by character ID, so a repeated "confirm hire" sends the same nonce and the engine returns the same
hire. Refusal text comes from the engine (Mercs::RefusalText) and is said as given.

Ships with the Mercs A step while it is on (wired with the switches, Task 1.9); a file this step did not write is left
alone. tests/test_mercs_a_quest.py.
"""

import argparse
import os
import sys
from pathlib import Path

MARK = "-- parallax mercs a: written by parallax_eqemu/eradata/mercs_a_quest.py"
QUEST_FILE = "poknowledge/Mercenary_Liaison_Tessa.lua"
DATA_FILE = Path(__file__).resolve().parent / "mercs_a_data" / "Mercenary_Liaison_Tessa.lua"


def npc_script() -> str:
    return DATA_FILE.read_text()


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
