"""Pets repair (coordinator 2026-11-20, RAISED: the owner's Mage bot summoning over and over; plan
docs/superpowers/plans/2026-11-20-pets-repair-plan.md). A step on the shared import engine (eradata/imports.py),
opt-in like commons: nothing until `pets --host H allow`.

- On .71/.73/.81 the same 223 `pets` rows point at NPC ids ours lacks (vanilla .72 has all of them): mostly the
  pet-power variants (SumFireR15p25 ...) a summon picks when the caster wears a pet-power focus, so the summon finds no
  NPC, fails and an AI caster retries. Base pets (petpower 0) were never affected.
- The rows come from vanilla .72 (pets_data/pets.json, made by deploy/pets_extract.py), under vanilla's own npc ids
  (free on ours by definition). Spell sets ours holds under the same name are reused; the missing ones come with their
  entries; vanilla's 3174 (ours' 3174 is another set) moves to 3003174. Loot ours does not hold as the same table is
  dropped (0): a pet never carries another NPC's loot.
- A repair, not content: no era gate (a variant only spawns with a pet-power focus; the foci are items, era-gated).
"""

import os
import sys

from parallax_eqemu.eradata import imports

DATA_DIR = os.path.join(os.path.dirname(__file__), "pets_data")
DATA_FILE = "pets.json"
ITEM_ERAS = "item_eras.csv"
STEP = "pets"
VERSION = "pets-1"
CHECKS = ("pets_npc_missing", "spellset_missing")

ROW_KEYS = {"npc_spells": ("id",), "npc_spells_entries": ("id",), "npc_types": ("id",)}
NAMED = {"npc_types": "name", "npc_spells": "name"}
STEP_CONFIG = imports.ImportStep(step=STEP, prefix="parallax_pets", data_dir=DATA_DIR, data_file=DATA_FILE,
                                 item_eras=ITEM_ERAS, zones={}, version=VERSION, zone_versions=None,
                                 row_keys=ROW_KEYS, named=NAMED, tagged={})


def load(directory: str = DATA_DIR) -> dict:
    return imports.load(STEP_CONFIG, directory)


def apply_sql(data: dict) -> str:
    return imports.apply_sql(STEP_CONFIG, data)


def restore_sql() -> str:
    return imports.restore_sql(STEP_CONFIG)


def check_sql(data: dict) -> str:
    return imports.check_sql(STEP_CONFIG, data)


def status_sql() -> str:
    return imports.status_sql(STEP_CONFIG)


def undo_sql() -> str:
    return imports.undo_sql(STEP_CONFIG)


def held_sql() -> str:
    return imports.held_sql(STEP_CONFIG)


def checks_sql(data: dict) -> str:
    """(check, count) per CHECKS name, each count must be 0."""
    added = f"{STEP_CONFIG.prefix}_added"
    rows = {
        "pets_npc_missing": "SELECT COUNT(*) FROM pets p LEFT JOIN npc_types n ON n.id = p.npcID WHERE n.id IS NULL",
        "spellset_missing": f"SELECT COUNT(*) FROM npc_types n JOIN {added} a ON a.table_name = 'npc_types' "
                            "AND a.k1 = n.id WHERE n.npc_spells_id > 0 AND NOT EXISTS (SELECT 1 FROM npc_spells s "
                            "WHERE s.id = n.npc_spells_id)",
    }
    return "SELECT /* pets-checks */ * FROM (" + " UNION ALL ".join(
        f"SELECT '{name}', ({rows[name]})" for name in CHECKS) + ") checks;\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql, "status-sql": status_sql, "held-sql": held_sql,
                    "apply-sql": lambda: apply_sql(load(directory)), "check-sql": lambda: check_sql(load(directory)),
                    "checks-sql": lambda: checks_sql(load(directory))}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.pets restore-sql | apply-sql | check-sql | checks-sql | "
                  "undo-sql | status-sql | held-sql [--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"pets {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
