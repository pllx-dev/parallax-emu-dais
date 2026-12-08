"""check_turn_in hand-ins (owner-found; coordinator GO 2026-11-24; tests/test_questfix.py).

Our lua_modules/items.lua defines items.check_turn_in(trade, trade_check), but these scripts call the older form
check_turn_in(e.self, e.trade, {...}[, 0]): pairs() then runs on the NPC (userdata) and the hand-in errors (the same
bug the PoM expedition had). Every era run rewrites each call to check_turn_in(e.trade, {...}), keeping the file's
first text as <backup>/<rel>.orig; a file already right is left alone. content/quests/pom (the PoM source of the base
build) carries the same fix. paw/v0/Brother_Hayle.lua has the old form only in a comment and is not listed.

    python3 -m parallax_eqemu.eradata.questfix apply --quests DIR --backup DIR
"""

import argparse
import os
import re
import sys

from parallax_eqemu.eradata.specb_quests import _read, _write

BAD = re.compile(r"check_turn_in\(\s*e\.self\s*,\s*e\.trade\s*,\s*(\{[^{}]*\})\s*(?:,\s*0\s*)?\)")
FILES = ("mischiefplane/a_white_stallion.lua", "mischiefplane/Peachy_D-Vicci.lua", "mischiefplane/Debbis_the_Fish.lua",
         "mischiefplane/Ferjeneror.lua", "mischiefplane/Posie_the_Librarian.lua", "mischiefplane/Bob_the_painter.lua",
         "mischiefplane/Vinny_V._D-vicci.lua", "mischiefplane/encounters/knight.lua", "potranquility/Relm_M-Loch.lua",
         "mischiefplane_py/a_white_stallion.lua", "mischiefplane_py/Bob_the_painter.lua",
         "mischiefplane_py/Ferjeneror.lua")


def patch(text: str) -> str | None:
    """The text with every old-form call in 2-argument form, or None when there is none."""
    new, count = BAD.subn(lambda m: f"check_turn_in(e.trade, {m.group(1)})", text)
    return new if count else None


def apply(quests: str, backup: str, files=FILES) -> list[str]:
    report = []
    for rel in files:
        path = os.path.join(quests, rel)
        if not os.path.exists(path):
            report.append(f"missing: {rel}")
            continue
        text = _read(path)
        new = patch(text)
        if new is None:
            report.append(f"already right {rel}")
            continue
        kept = os.path.join(backup, rel + ".orig")
        if not os.path.exists(kept):
            os.makedirs(os.path.dirname(kept), exist_ok=True)
            with open(kept, "w") as handle:
                handle.write(text)
        _write(path, new, path)
        report.append(f"patched {rel}")
    return report


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.questfix")
    parser.add_argument("command", choices=("apply",))
    parser.add_argument("--quests", required=True)
    parser.add_argument("--backup", required=True)
    args = parser.parse_args(argv)
    for line in apply(args.quests, args.backup):
        print(f"questfix: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
