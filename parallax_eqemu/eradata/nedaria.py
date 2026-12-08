"""Nedaria's Landing at era 6 (owner GO 2026-11-06, DECISIONS:1354-1355; coordinator GO (a) 2026-11-18; plan
docs/superpowers/plans/2026-11-18-nedaria-plan.md). A step on the shared import engine (eradata/imports.py), opt-in:
nothing until `nedaria --host H allow`.

- Dated by a free patch in Nov 2003 (Allakhazam story 2600, 2003-11-05): after LDoN, before GoD, so era 6.
- The zone row (version 0) is gated at 6; ours had it open at every era, and empty.
- The rows come from vanilla .72 (nedaria_data/nedaria.json, made by deploy/nedaria_extract.py, settled by
  deploy/import_extract): every spawn, group and NPC with their loot, spells and grids; the doors ours lacks; Magus
  Wenla's missing list rows. Spawns stay at vanilla's -1 (the zone row gates them) except LATER: the GoD lead-in quest
  NPCs at 7, and Lirprin at 8 (their script is only the rogue epic 1.5, an OoW quest). Wenla's Natimbi spells
  (NATIMBI) are at 7.
"""

import os
import sys

from parallax_eqemu.eradata import imports, revamps

DATA_DIR = os.path.join(os.path.dirname(__file__), "nedaria_data")
DATA_FILE = "nedaria.json"
ITEM_ERAS = "item_eras.csv"
STEP = "nedaria"
ERA = 6
VERSION = "nedaria-1"
WENLA = (182117, "Magus_Wenla")
LATER = {"Tavon_Vastsea": 7, "Targen_Stonefall": 7, "Historian_Finrazel": 7, "#Priestess_Rakhu": 7,
         "#Duram_Firechaser": 7, "Smith_Dandi": 7, "Lirprin,_Head_of_Affairs": 8}
NATIMBI = tuple(range(59878, 59883))
WENLA_ROWS = 21                    # vanilla's list 182117
CHECKS = ("wenla_missing", "wenla_list_short", "later_live_at_6", "natimbi_live_at_6")

ROW_KEYS = dict(revamps.ROW_KEYS)
ROW_KEYS.update({"merchantlist": ("merchantid", "slot")})
NAMED = dict(revamps.NAMED, items="Name")
TAGGED = dict(revamps.TAGGED, merchantlist=("merchantid", "slot"))
STEP_CONFIG = imports.ImportStep(step=STEP, prefix="parallax_nedaria", data_dir=DATA_DIR, data_file=DATA_FILE,
                                 item_eras=ITEM_ERAS, zones={"nedaria": ERA}, version=VERSION, zone_versions=None,
                                 row_keys=ROW_KEYS, named=NAMED, tagged=TAGGED)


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


def _live(alias: str, era: int) -> str:
    return (f"({alias}.min_expansion <= -1 OR {era} >= {alias}.min_expansion) AND ({alias}.max_expansion <= -1 OR "
            f"{era} <= {alias}.max_expansion)")


def checks_sql(data: dict) -> str:
    """(check, count) per CHECKS name, each count must be 0."""
    spawned = ("SELECT n.name, s.min_expansion, s.max_expansion FROM spawn2 s JOIN spawnentry se ON se.spawngroupID = "
               "s.spawngroupID JOIN npc_types n ON n.id = se.npcID WHERE s.zone = 'nedaria' AND s.version = 0")
    later = ", ".join(f"'{name}'" for name in LATER)
    natimbi = ", ".join(map(str, NATIMBI))
    rows = {
        "wenla_missing": f"SELECT COUNT(*) = 0 FROM ({spawned}) w WHERE w.name = '{WENLA[1]}' AND {_live('w', ERA)}",
        "wenla_list_short": f"SELECT {WENLA_ROWS} > (SELECT COUNT(*) FROM merchantlist m JOIN npc_types n ON "
                            f"n.merchant_id = m.merchantid WHERE n.name = '{WENLA[1]}')",
        "later_live_at_6": f"SELECT COUNT(*) FROM ({spawned}) w WHERE w.name IN ({later}) AND {_live('w', ERA)}",
        "natimbi_live_at_6": f"SELECT COUNT(*) FROM merchantlist m JOIN npc_types n ON n.merchant_id = m.merchantid "
                             f"WHERE n.name = '{WENLA[1]}' AND m.item IN ({natimbi}) AND {_live('m', ERA)}",
    }
    return "SELECT /* nedaria-checks */ * FROM (" + " UNION ALL ".join(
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
            print("usage: python3 -m parallax_eqemu.eradata.nedaria restore-sql | apply-sql | check-sql | checks-sql | "
                  "undo-sql | status-sql | held-sql [--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"nedaria {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
