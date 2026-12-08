"""The East Commons discipline-tome camp at era 6 (coordinator task 2026-11-17-writer-commons-tome-camp.md; plan
docs/superpowers/plans/2026-11-18-commons-tome-plan.md). A step on the shared import engine (eradata/imports.py),
opt-in like ldon: nothing until `commons --host H allow`.

- Dated by Allakhazam story 2837, the 2003-12-18 patch ("All existing disciplines can be purchased as tomes in either
  East Commons or the Plane of Knowledge"): after LDoN, before GoD, so era 6. Vanilla's tags (3/4/8) are wrong.
- The rows come from vanilla .72 (commons_data/commons.json, made by deploy/commons_extract.py and settled against ours
  by deploy/import_extract): the camp's props (doors 404-427), the eight tome merchants with their spawns and lists,
  and the tome items ours lacks (dated; past-6 items are not imported). Gated at max(vanilla's, 6); no zone row is
  touched.
- Left out (owner 2026-11-18): the West Commons tents (doors 250-256, 269-300). Jahsohn_Aksot keeps TAKP's spawn
  point. The Berserker pair (Badoo_Zumlar, Grishna_Vriensa) is spec B's: it follows the Berserker switch.
"""

import os
import sys

from parallax_eqemu.eradata import handedits, imports, revamps

DATA_DIR = os.path.join(os.path.dirname(__file__), "commons_data")
DATA_FILE = "commons.json"
ITEM_ERAS = "item_eras.csv"
STEP = "commons"
ERA = 6
VERSION = "commons-1"
DOORS = tuple(range(404, 428))
MERCHANTS = ((22081, "Celni_Pawfoot"), (22082, "Xernic_Gutner"), (22083, "Almon_Juliao"), (22084, "Wilno_Lilin"),
             (22085, "Olin_Helni"), (22086, "Cedric_Bramblethorn"), (22087, "Elin_Lightblade"),
             (22088, "Voris_Flatblade"))
CHECKS = ("prop_missing", "merchant_missing", "merchant_list_empty", "live_below_6")

ROW_KEYS = dict(revamps.ROW_KEYS)
ROW_KEYS.update({"merchantlist": ("merchantid", "slot")})
NAMED = dict(revamps.NAMED, items="Name")
TAGGED = dict(revamps.TAGGED, merchantlist=("merchantid", "slot"))
STEP_CONFIG = imports.ImportStep(step=STEP, prefix="parallax_commons", data_dir=DATA_DIR, data_file=DATA_FILE,
                                 item_eras=ITEM_ERAS, zones={}, version=VERSION, zone_versions=None,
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


def checks_sql(data: dict) -> str:
    """(check, count) per CHECKS name, each count must be 0."""
    added = f"{STEP_CONFIG.prefix}_added"
    names = ", ".join(f"'{name}'" for _, name in MERCHANTS)
    merchants = ("SELECT n.name FROM spawn2 s JOIN spawnentry se ON se.spawngroupID = s.spawngroupID JOIN npc_types n "
                 f"ON n.id = se.npcID WHERE s.zone = 'ecommons' AND s.version = 0 AND n.name IN ({names})")
    below = []
    for table, alias_key in (("spawn2", "a.k1 = t.id"), ("doors", "a.k1 = t.id")):
        edited = handedits.edited(table, ("id",), "min_expansion", "t")
        below.append(f"(SELECT COUNT(*) FROM {table} t JOIN {added} a ON a.table_name = '{table}' AND {alias_key} "
                     f"WHERE t.min_expansion < {ERA} AND NOT {edited})")
    below.append(f"(SELECT COUNT(*) FROM merchantlist t JOIN {added} a ON a.table_name = 'merchantlist' AND a.k1 = "
                 f"t.merchantid AND a.k2 = t.slot WHERE t.min_expansion < {ERA})")
    rows = {
        # the data's props (keys reloaded every run) that are not in doors (their ids may have moved off a taken one)
        "prop_missing": f"SELECT COUNT(*) FROM {STEP_CONFIG.prefix}_keys k WHERE k.table_name = 'doors' AND NOT "
                        "EXISTS (SELECT 1 FROM doors d WHERE d.id = k.k1 AND d.zone = 'ecommons')",
        "merchant_missing": f"SELECT {len(MERCHANTS)} - COUNT(DISTINCT m.name) FROM ({merchants}) m",
        "merchant_list_empty": f"SELECT COUNT(*) FROM npc_types n JOIN {added} a ON a.table_name = 'npc_types' AND "
                               "a.k1 = n.id WHERE n.merchant_id > 0 AND NOT EXISTS (SELECT 1 FROM merchantlist m "
                               "WHERE m.merchantid = n.merchant_id)",
        "live_below_6": "SELECT " + " + ".join(below),
    }
    return "SELECT /* commons-checks */ * FROM (" + " UNION ALL ".join(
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
            print("usage: python3 -m parallax_eqemu.eradata.commons restore-sql | apply-sql | check-sql | checks-sql | "
                  "undo-sql | status-sql | held-sql [--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"commons {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
