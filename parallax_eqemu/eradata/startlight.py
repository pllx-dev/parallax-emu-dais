"""The starting light (owner 2026-11-15, option A): every new character gets 'A Worn Candle' in the RANGE slot, and the
Gloomingdeep Lantern row (vanilla's starting_items 2: every character, slot 14 = secondary, a tutorial-era item past
our eras) is hidden. A Berserker's two-hander in primary no longer meets an item in secondary.

An every-run era step behind one switch, light = candle (the default) | lantern (vanilla's row as it is):
- 'A Worn Candle' is our own item, modelled on the classic newbie candle (NO DROP, weight 0.5, RANGE + SECONDARY,
  light 1, all classes and races; startlight_data/candle-item.json, from .72's Wax Candle row). It is added once while
  candle is on and kept; only undo removes it, refused while anyone holds one.
- The restore half (before the pack) puts the lantern row's min_expansion back and takes the candle row out; the apply
  half (after it) keeps the original once, hides the lantern row and adds the candle row, while candle is on. A Dais
  hand edit of the lantern row's min_expansion wins.
"""

import json
import os
import sys

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import handedits

DATA_DIR = os.path.join(os.path.dirname(__file__), "startlight_data")
STEP = "startlight"
CANDLE_ID = 150950
ROW_ID = 950
LANTERN_ROW = 2
RANGE_SLOT = 11
HIDDEN = 99
MODES = ("candle", "lantern")
CANDLE = {"id": CANDLE_ID, "Name": "A Worn Candle", "lore": "A Worn Candle", "slots": 2048 | 16384, "light": 1,
          "weight": 5, "nodrop": 0, "norent": 1, "price": 0, "classes": 65535, "races": 65535}
_GUARD = handedits.guard("starting_items", ("id",), "min_expansion")


def load(directory: str = DATA_DIR) -> dict:
    """The candle's item row as {column: value}."""
    with open(os.path.join(directory, "candle-item.json")) as handle:
        block = json.load(handle)
    item = dict(zip(block["columns"], block["row"]))
    if any(item[column] != value for column, value in CANDLE.items()):
        raise ValueError("candle-item.json does not match startlight.CANDLE")
    return item


def candle_on() -> str:
    return "(COALESCE((SELECT light FROM parallax_startlight WHERE id = 1), 'candle') = 'candle')"


def switch_sql(spec: str) -> str:
    if not spec.strip():
        return ""
    name, _, value = spec.strip().partition("=")
    if name != "light" or value not in MODES or " " in spec.strip():
        raise ValueError(f"bad switch {spec!r} (light=candle|lantern)")
    return ("INSERT INTO parallax_startlight (id, light) VALUES (1, " + f"'{value}'"
            + ") ON DUPLICATE KEY UPDATE light = VALUES(light);\n")


_FORGET_TAG = (f"DELETE FROM parallax_tag_originals WHERE table_name = 'starting_items' AND k1 = {LANTERN_ROW} AND "
               f"min_expansion = {HIDDEN};")


def restore_sql() -> str:
    return "\n".join([
        _FORGET_TAG,
        "UPDATE starting_items t JOIN parallax_startlight_originals o ON o.row_id = t.id "
        f"SET t.min_expansion = o.min_expansion WHERE 1{_GUARD};",
        f"DELETE t FROM starting_items t WHERE t.id = {ROW_ID} AND EXISTS (SELECT 1 FROM parallax_startlight_added a "
        f"WHERE a.table_name = 'starting_items' AND a.k1 = {ROW_ID}) AND NOT EXISTS (SELECT 1 FROM "
        f"{handedits.ACTIVE} h WHERE h.table_name = 'starting_items' AND h.k1 = t.id);",
    ]) + "\n"


def apply_sql(item: dict) -> str:
    on = candle_on()
    columns = list(item)
    names = ", ".join(f"`{column}`" for column in columns)
    return "\n".join([
        # the candle: recorded and added once while candle is on (kept afterwards; undo only)
        f"INSERT IGNORE INTO parallax_startlight_added (table_name, k1) SELECT 'items', {CANDLE_ID} FROM DUAL WHERE "
        f"{on} AND NOT EXISTS (SELECT 1 FROM items x WHERE x.id = {CANDLE_ID});",
        f"INSERT IGNORE INTO items ({names}) SELECT {', '.join(sqlsafe.value(item[c]) for c in columns)} FROM DUAL "
        f"WHERE EXISTS (SELECT 1 FROM parallax_startlight_added a WHERE a.table_name = 'items' AND a.k1 = {CANDLE_ID});",
        # the lantern row hidden (its value before the step kept once)
        "INSERT IGNORE INTO parallax_startlight_originals (row_id, min_expansion) SELECT t.id, t.min_expansion "
        f"FROM starting_items t WHERE t.id = {LANTERN_ROW} AND {on};",
        f"UPDATE starting_items t SET t.min_expansion = {HIDDEN} WHERE t.id = {LANTERN_ROW} AND {on}{_GUARD};",
        # the value set is the row's own "template original", so the pack's stale-tag check accepts it (as spec B)
        "INSERT IGNORE INTO parallax_tag_originals (table_name, k1, k2, k3, k4, k5, min_expansion) SELECT "
        f"'starting_items', {LANTERN_ROW}, 0, 0, 0, 0, {HIDDEN} FROM starting_items t WHERE t.id = {LANTERN_ROW} AND "
        f"t.min_expansion = {HIDDEN} AND {on};",
        # the candle row: every race, class, deity and start zone, in RANGE
        f"INSERT IGNORE INTO parallax_startlight_added (table_name, k1) SELECT 'starting_items', {ROW_ID} FROM DUAL "
        f"WHERE {on} AND NOT EXISTS (SELECT 1 FROM starting_items x WHERE x.id = {ROW_ID});",
        "INSERT IGNORE INTO starting_items (id, race_list, class_list, deity_list, zone_id_list, item_id, item_charges, "
        f"inventory_slot) SELECT {ROW_ID}, '0', '0', '0', '0', {CANDLE_ID}, 1, {RANGE_SLOT} FROM DUAL WHERE {on} AND "
        f"EXISTS (SELECT 1 FROM parallax_startlight_added a WHERE a.table_name = 'starting_items' AND a.k1 = {ROW_ID});",
    ]) + "\n"


def check_sql() -> str:
    """One count of problems (must be 0): candle on: the candle item and row in place, the lantern row hidden (or
    hand-edited); lantern: the candle row absent and the lantern row as vanilla left it."""
    on = candle_on()
    edited = handedits.edited("starting_items", ("id",), "min_expansion", "t")
    return ("SELECT /* startlight-check */ IF(" + on
            + f", (SELECT COUNT(*) = 0 FROM items WHERE id = {CANDLE_ID}) + (SELECT COUNT(*) = 0 FROM starting_items "
              f"WHERE id = {ROW_ID} AND item_id = {CANDLE_ID} AND inventory_slot = {RANGE_SLOT}) + (SELECT COUNT(*) "
              f"FROM starting_items t WHERE t.id = {LANTERN_ROW} AND t.min_expansion <> {HIDDEN} AND NOT {edited}), "
              f"(SELECT COUNT(*) FROM starting_items WHERE id = {ROW_ID}) + (SELECT COUNT(*) FROM starting_items t "
              f"WHERE t.id = {LANTERN_ROW} AND t.min_expansion = {HIDDEN} AND NOT {edited}));\n")


def status_sql() -> str:
    return ("SELECT /* startlight-status */ CONCAT('light=', COALESCE((SELECT light FROM parallax_startlight WHERE "
            f"id = 1), 'candle (default)'), ' candle item=', (SELECT COUNT(*) FROM items WHERE id = {CANDLE_ID}), "
            f"' candle row=', (SELECT COUNT(*) FROM starting_items WHERE id = {ROW_ID}), ' lantern row min_expansion=', "
            f"COALESCE((SELECT min_expansion FROM starting_items WHERE id = {LANTERN_ROW}), 'none'));\n")


def held_sql() -> str:
    """(item, where, owner id, count) while anyone holds the candle; undo refuses while any row comes back."""
    from parallax_eqemu.eradata import tradeskills
    parts = []
    for table, alias, owner, augments in tradeskills._HOLDERS:
        slots = ", ".join([f"{alias}.item_id"] + [f"{alias}.{column}" for column in augments])
        parts.append(f"SELECT {CANDLE_ID}, '{table}', {alias}.{owner}, COUNT(*) FROM {table} {alias} WHERE "
                     f"{CANDLE_ID} IN ({slots}) AND EXISTS (SELECT 1 FROM parallax_startlight_added a WHERE "
                     f"a.table_name = 'items') GROUP BY {alias}.{owner}")
    return "SELECT /* held-items */ * FROM (" + " UNION ALL ".join(parts) + ") held;\n"


def undo_sql() -> str:
    return restore_sql() + "\n".join([
        f"DELETE t FROM items t WHERE t.id = {CANDLE_ID} AND EXISTS (SELECT 1 FROM parallax_startlight_added a WHERE "
        "a.table_name = 'items');",
        "DELETE FROM parallax_startlight_originals;",
        "DELETE FROM parallax_startlight_added;",
        f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"]) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql, "status-sql": status_sql, "held-sql": held_sql,
                    "check-sql": check_sql, "apply-sql": lambda: apply_sql(load(directory)),
                    "switch-sql": lambda: switch_sql(" ".join(w for w in rest if w not in ("--dir", directory)))}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.startlight restore-sql | apply-sql | check-sql | undo-sql "
                  "| status-sql | held-sql | switch-sql light=candle|lantern [--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"startlight {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
