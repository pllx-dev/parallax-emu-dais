"""The spells only .71/.73 have (parity drift A; coordinator GO 2026-11-25, option 1; tests/test_spellprune.py):
ids 45999-49999 (spellprune_data/spells.json, 646, read from .71 = .73), in neither .81 nor vanilla .72, used by nothing.
An every-run step of remote/era.sh:

- restore_sql() before the pack: the saved rows back into spells_new (parallax_spellprune_saved, LIKE spells_new);
- apply_sql() after it, unless undone (steps_off 'spellprune'): each listed spell whose id AND name match, and that no
  AA rank, item effect or NPC spell list uses, is saved whole, then removed;
- check_sql(): listed spells still there that nothing uses (verify_era.sh);
- undo_sql(): restore, and the step off (`bin/parallax-eqemu spellprune --host H undo`; allow turns it on again).
A server without them (.81) is untouched. spells_new is in shared memory: the change shows at the next start.
"""

import json
import os
import sys

from parallax_eqemu import sqlsafe

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spellprune_data", "spells.json")
STEP = "spellprune"
_UNUSED = ("NOT EXISTS (SELECT 1 FROM aa_ranks r WHERE r.spell = s.id) AND NOT EXISTS (SELECT 1 FROM "
           "npc_spells_entries e WHERE e.spellid = s.id) AND NOT EXISTS (SELECT 1 FROM items i WHERE "
           "i.clickeffect = s.id OR i.proceffect = s.id OR i.worneffect = s.id OR i.focuseffect = s.id OR "
           "i.scrolleffect = s.id OR i.bardeffect = s.id)")


def load(path: str = DATA) -> list[dict]:
    with open(path) as handle:
        return json.load(handle)["spells"]


def _listed(spells: list[dict]) -> str:
    return "(s.id, s.name) IN (" + ", ".join(f"({int(s['id'])}, {sqlsafe.literal(s['name'])})" for s in spells) + ")"


def restore_sql() -> str:
    return ("INSERT IGNORE INTO spells_new SELECT * FROM parallax_spellprune_saved;\n"
            "DELETE FROM parallax_spellprune_saved;\n")


def apply_sql(spells: list | None = None) -> str:
    listed = _listed(spells if spells is not None else load())
    return (f"INSERT IGNORE INTO parallax_spellprune_saved SELECT s.* FROM spells_new s WHERE {listed} AND {_UNUSED};\n"
            "DELETE s FROM spells_new s JOIN parallax_spellprune_saved v ON v.id = s.id AND v.name = s.name;\n")


def check_sql(spells: list | None = None) -> str:
    return (f"SELECT /* spellprune-check */ COUNT(*) FROM spells_new s WHERE "
            f"{_listed(spells if spells is not None else load())} AND {_UNUSED};\n")


def undo_sql() -> str:
    return restore_sql() + f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"restore-sql": restore_sql, "apply-sql": apply_sql, "check-sql": check_sql, "undo-sql": undo_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.spellprune restore-sql | apply-sql | check-sql | undo-sql",
              file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
