"""Fellowships switch (coordinator 2026-11-19/20; plan docs/superpowers/plans/2026-11-20-fellowships-plan.md). Two
opt-in steps on the shared import engine (eradata/imports.py), commons the model:

- `fellowships`: Fellow_Wyllie (202397) back in PoK as vanilla has her, her list selling the Fellowship Registration
  Insignia (34023, click 7618: back to the campfire) at a token price (items.price 0 -> 1000, one platinum; nothing
  else hands it out), and rule Character:EnableFellowships on. The engine is in our build (straps #5134) and serves
  ToB clients only (Client::IsFellowshipEnabled); RoF2 players see nothing and lose nothing. The rule's and the
  price's values before the step are kept in parallax_fellowships_values and put back by undo.
- Fellow_Byllie (202400) comes with it too, with vanilla's lumber bundles (the pre-2019 campfire reagents, TSS
  items dated 12); her list is held back (REAGENTS_LISTED) until the engine consumes a bundle per fire.
- `fellowship_kits` (child, on with fellowships: owner 2026-11-20; off only after its own undo): vanilla's 71 aura
  Fellowship Kits on her list (slots 2-72),
  The Serpent's Spine items dated 12; the leak check leaves out exactly these list rows (an owner switch opens them on
  purpose), as it does spec B's Berserker rows. Applied only while `fellowships` is on too.
- Owner content: no era gate (the switch decides).

Owner fix 2026-11-26 (coordinator 2026-11-28): on live only Fellow_Byllie is the fellowship vendor, Fellow_Wyllie does
not exist in game, and Randall_of_the_Fellows (202396, "Fellowship Registrar", vanilla .72's row and spawn 148634 at
52, 448, -152.125; vanilla has no script for him) stands on the platform near Byllie. So: the insignia is on Byllie's
list (slot INSIGNIA_SLOT; her bundles stay held back), Randall comes with the step's rows, and Wyllie's spawn (148635)
is retired at min_expansion 99, its value kept in parallax_fellowships_values and put back by undo (a Dais hand edit
wins). Her rows stay in the data so undo still removes them. The kits (held back) still name her list: listing them
means moving them to Byllie's first.
"""

import os
import sys

from parallax_eqemu.eradata import imports, revamps

DATA_DIR = os.path.join(os.path.dirname(__file__), "fellowships_data")
DATA_FILE = "fellowships.json"
KITS_FILE = "fellowship_kits.json"
ITEM_ERAS = "item_eras.csv"
KITS_ITEM_ERAS = "kits_item_eras.csv"
STEP, KITS_STEP = "fellowships", "fellowship_kits"
VERSION, KITS_VERSION = "fellowships-1", "fellowship-kits-1"
WYLLIE, INSIGNIA, PRICE = 202397, 34023, 1000
BYLLIE = 202400            # Fellow_Byllie: npc and merchant list, the lumber bundles (campfire reagents)
MERCHANT = BYLLIE          # the insignia's list (owner 2026-11-26: Byllie is live's only fellowship vendor)
INSIGNIA_SLOT = 100        # clear of vanilla's bundle slots 0-77
RANDALL, RANDALL_SPAWN = 202396, 148634
WYLLIE_SPAWN, RETIRED = 148635, 99
RULE = "Character:EnableFellowships"
CHECKS = ("byllie_missing", "randall_missing", "wyllie_up", "insignia_not_sold", "rule_off", "insignia_hidden")
KITS_CHECKS = ("kits_missing",)
KITS = 71
# Coordinator 2026-11-20: the kits do nothing until the enhanced-fire engine work (ToB) lands, so their list rows are
# held back (nobody buys an inert item); the items still come. Set True when the fires use them.
KITS_LISTED = False
# Same for Byllie's lumber bundles: the engine consumes no reagent yet (ToB's fire-type work), so she stands in PoK
# with her list held back; the bundle items still come.
REAGENTS_LISTED = False

ROW_KEYS = dict(revamps.ROW_KEYS)
ROW_KEYS.update({"merchantlist": ("merchantid", "slot")})
NAMED = dict(revamps.NAMED, items="Name")
TAGGED = dict(revamps.TAGGED, merchantlist=("merchantid", "slot"))
STEP_CONFIG = imports.ImportStep(step=STEP, prefix="parallax_fellowships", data_dir=DATA_DIR, data_file=DATA_FILE,
                                 item_eras=ITEM_ERAS, zones={}, version=VERSION, zone_versions=None,
                                 row_keys=ROW_KEYS, named=NAMED, tagged=TAGGED)
KITS_CONFIG = imports.ImportStep(step=KITS_STEP, prefix="parallax_fellowship_kits", data_dir=DATA_DIR,
                                 data_file=KITS_FILE, item_eras=KITS_ITEM_ERAS, zones={}, version=KITS_VERSION,
                                 zone_versions=None, row_keys={"items": ("id",), "merchantlist": ("merchantid", "slot")},
                                 named={"items": "Name"}, tagged={"merchantlist": ("merchantid", "slot")})
ORIGINALS = "parallax_fellowships_values"


def load(directory: str = DATA_DIR) -> dict:
    data = imports.load(STEP_CONFIG, directory)
    if not REAGENTS_LISTED:
        listed = data["tables"]["merchantlist"]
        column = listed["columns"].index("merchantid")
        item = listed["columns"].index("item")
        listed["rows"] = [r for r in listed["rows"] if r[column] != BYLLIE or r[item] == INSIGNIA]
    return data


def load_kits(directory: str = DATA_DIR) -> dict:
    data = imports.load(KITS_CONFIG, directory)
    if not KITS_LISTED:
        data["tables"].pop("merchantlist", None)
    return data


def _not_edited(table: str, alias: str, column: str) -> str:
    return (f"NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = '{table}' AND h.k1 = {alias}.id "
            f"AND h.column_name = '{column}')")


def _put_back() -> list[str]:
    return [f"UPDATE rule_values r JOIN {ORIGINALS} o ON o.name = 'rule' SET r.rule_value = o.value "
            f"WHERE r.ruleset_id = 1 AND r.rule_name = '{RULE}';",
            f"UPDATE items i JOIN {ORIGINALS} o ON o.name = 'price' SET i.price = o.value WHERE i.id = {INSIGNIA};",
            f"UPDATE spawn2 s JOIN {ORIGINALS} o ON o.name = 'wyllie_spawn' SET s.min_expansion = o.value "
            f"WHERE s.id = {WYLLIE_SPAWN} AND {_not_edited('spawn2', 's', 'min_expansion')};",
            f"DELETE FROM {ORIGINALS};"]


def apply_sql(data: dict) -> str:
    """The rows (added once), then the rule and the price: last run's values put back, kept again, set."""
    lines = [imports.apply_sql(STEP_CONFIG, data).rstrip("\n")] + _put_back()
    lines += [f"INSERT IGNORE INTO {ORIGINALS} (name, value) SELECT 'rule', r.rule_value FROM rule_values r "
              f"WHERE r.ruleset_id = 1 AND r.rule_name = '{RULE}';",
              f"INSERT IGNORE INTO {ORIGINALS} (name, value) SELECT 'price', i.price FROM items i WHERE i.id = {INSIGNIA};",
              f"UPDATE rule_values SET rule_value = 'true' WHERE ruleset_id = 1 AND rule_name = '{RULE}';",
              f"UPDATE items i SET i.price = {PRICE} WHERE i.id = {INSIGNIA};",
              # Wyllie is not in the live game (owner 2026-11-26): her spawn retired, its value kept for undo
              f"INSERT IGNORE INTO {ORIGINALS} (name, value) SELECT 'wyllie_spawn', s.min_expansion FROM spawn2 s "
              f"WHERE s.id = {WYLLIE_SPAWN};",
              f"UPDATE spawn2 s SET s.min_expansion = {RETIRED} WHERE s.id = {WYLLIE_SPAWN} AND "
              f"{_not_edited('spawn2', 's', 'min_expansion')};",
              # Byllie's row came with merchant_id 0 while her list was held back; it is ours (undo removes it)
              f"UPDATE npc_types n JOIN {STEP_CONFIG.prefix}_added a ON a.table_name = 'npc_types' AND a.k1 = n.id "
              f"SET n.merchant_id = {BYLLIE} WHERE n.id = {BYLLIE} AND {_not_edited('npc_types', 'n', 'merchant_id')};",
              # the insignia is in category "unobtainable" (off: hidden everywhere; proof pea-fellowships-6): while on,
              # the switch owns its items, so no category decides them (the pack reloads the table every run)
              f"UPDATE parallax_item_categories SET applies = 0 WHERE kind = 'item' AND id IN ({_item_ids()});"]
    return "\n".join(lines) + "\n"


def _item_ids() -> str:
    ids = [INSIGNIA]
    for data in (load(), load_kits()):
        if "items" in data["tables"]:
            ids += [int(r[0]) for r in data["tables"]["items"]["rows"]]
    return ", ".join(map(str, dict.fromkeys(ids)))


def open_sql() -> str:
    """The switch's own list rows (the insignia; the kits and bundles once listed) opened at any era. The era pass and
    the category switches hide TSS items on lists, so era.sh runs this late, after them and spec B ("fellowships
    open"; .81 2026-11-20: Wyllie sold nothing). The leak check leaves these rows out (items.leak_sql)."""
    return _open_sql(STEP_CONFIG.prefix) + "\n" + _open_sql(KITS_CONFIG.prefix) + "\n"


def _open_sql(prefix: str) -> str:
    return (f"UPDATE merchantlist m JOIN {prefix}_added a ON a.table_name = 'merchantlist' AND a.k1 = m.merchantid "
            "AND a.k2 = m.slot SET m.min_expansion = -1, m.max_expansion = -1 WHERE NOT EXISTS (SELECT 1 FROM "
            "parallax_hand_edit_active h WHERE h.table_name = 'merchantlist' AND h.k1 = m.merchantid AND h.k2 = m.slot "
            "AND h.column_name IN ('min_expansion', 'max_expansion'));")


def restore_sql() -> str:
    """The rule and the price as they were before the step (also the first half of every apply)."""
    return imports.restore_sql(STEP_CONFIG) + "\n".join(_put_back()) + "\n"


def undo_sql() -> str:
    """The kits' rows first (they hang on Wyllie's list; proof pea-fellowships-1), without marking the kits step off:
    they come back with the next fellowships allow, as the owner wants. Then fellowships' own rows, the rule, the price."""
    kits = "\n".join(line for line in imports.undo_sql(KITS_CONFIG).splitlines()
                     if not line.startswith("INSERT IGNORE INTO parallax_steps_off"))
    return kits + "\n" + imports.undo_sql(STEP_CONFIG) + "\n".join(_put_back()) + "\n"


def check_sql(data: dict) -> str:
    return imports.check_sql(STEP_CONFIG, data)


def status_sql() -> str:
    return imports.status_sql(STEP_CONFIG)


def held_sql() -> str:
    return imports.held_sql(STEP_CONFIG)


def checks_sql(data: dict) -> str:
    rows = {
        "byllie_missing": "SELECT 1 - COUNT(*) FROM spawn2 s JOIN spawnentry se ON se.spawngroupID = s.spawngroupID "
                          f"JOIN npc_types n ON n.id = se.npcID AND n.merchant_id = {BYLLIE} "
                          f"WHERE se.npcID = {BYLLIE} AND s.zone = 'poknowledge' AND s.min_expansion <> {RETIRED}",
        "randall_missing": "SELECT 1 - COUNT(*) FROM spawn2 s JOIN spawnentry se ON se.spawngroupID = s.spawngroupID "
                           f"JOIN npc_types n ON n.id = se.npcID WHERE se.npcID = {RANDALL} AND s.id = {RANDALL_SPAWN} "
                           f"AND s.zone = 'poknowledge' AND s.min_expansion <> {RETIRED}",
        # a hand edit is the owner's
        "wyllie_up": f"SELECT COUNT(*) FROM spawn2 s WHERE s.id = {WYLLIE_SPAWN} AND s.min_expansion <> {RETIRED} "
                     f"AND {_not_edited('spawn2', 's', 'min_expansion')}",
        "insignia_not_sold": f"SELECT 1 - COUNT(*) FROM merchantlist WHERE merchantid = {MERCHANT} AND item = {INSIGNIA}",
        "rule_off": f"SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = '{RULE}' "
                    "AND rule_value <> 'true'",
        # sold, not just listed (.81 2026-11-20: the row was there at min_expansion 99); a hand edit is the owner's
        "insignia_hidden": f"SELECT COUNT(*) FROM merchantlist m WHERE m.merchantid = {MERCHANT} AND m.item = {INSIGNIA} "
                           "AND (m.min_expansion <> -1 OR m.max_expansion <> -1) AND NOT EXISTS (SELECT 1 FROM "
                           "parallax_hand_edit_active h WHERE h.table_name = 'merchantlist' AND h.k1 = m.merchantid "
                           "AND h.k2 = m.slot AND h.column_name IN ('min_expansion', 'max_expansion'))",
    }
    return "SELECT /* fellowships-checks */ * FROM (" + " UNION ALL ".join(
        f"SELECT '{name}', ({rows[name]})" for name in CHECKS) + ") checks;\n"


def kits_checks_sql(data: dict) -> str:
    if KITS_LISTED:
        return (f"SELECT /* fellowship-kits-checks */ 'kits_missing', {KITS} - COUNT(*) FROM merchantlist m JOIN "
                f"{KITS_CONFIG.prefix}_added a ON a.table_name = 'merchantlist' AND a.k1 = m.merchantid "
                "AND a.k2 = m.slot;\n")
    return (f"SELECT /* fellowship-kits-checks */ 'kits_missing', {KITS} - COUNT(*) FROM items i JOIN "
            f"{KITS_CONFIG.prefix}_added a ON a.table_name = 'items' AND a.k1 = i.id;\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql, "status-sql": status_sql, "held-sql": held_sql,
                    "apply-sql": lambda: apply_sql(load(directory)), "check-sql": lambda: check_sql(load(directory)),
                    "checks-sql": lambda: checks_sql(load(directory)),
                    "kits-apply-sql": lambda: imports.apply_sql(KITS_CONFIG, load_kits(directory)),
                    "open-sql": open_sql,
                    "kits-check-sql": lambda: imports.check_sql(KITS_CONFIG, load_kits(directory)),
                    "kits-checks-sql": lambda: kits_checks_sql(load_kits(directory)),
                    "kits-undo-sql": lambda: imports.undo_sql(KITS_CONFIG),
                    "kits-status-sql": lambda: imports.status_sql(KITS_CONFIG),
                    "kits-held-sql": lambda: imports.held_sql(KITS_CONFIG)}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.fellowships " + " | ".join(commands) + " [--dir D]",
                  file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"fellowships {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
