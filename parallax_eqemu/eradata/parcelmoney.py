"""The parcel coin item.

The engine sends coin by parcel as item 99990 "Money" (PARCEL_MONEY_ITEM_ID, common/eq_constants.h; zone/parcels.cpp,
the #parcels command and both client encoders look it up). Some source databases lack it;
the installer creates it for those databases.

- apply (every edition, every era, on unless undone): vanilla .72's exact row (parcelmoney_data/money.json), added
  once (INSERT IGNORE) and recorded only when this step added it;
- check: it exists; nothing sells, drops or gives it; no player holds it as an item (a parcel of money is fine);
- undo: our row out (only if we added it), the step off; refused while a parcel or a player holds it.
The row reaches the game from the shared-memory item file: rebuilt with bin/shared_memory, read at start.
"""

import json
import os
import sys

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import tradeskills

STEP = "parcelmoney"
ITEM = 99990
ADDED = "parallax_parcelmoney_added"
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "parcelmoney_data", "money.json")

# where an item can come from: (table, item column, extra condition)
SOURCES = (("merchantlist", "item", ""), ("merchantlist_temp", "itemid", ""), ("lootdrop_entries", "item_id", ""),
           ("starting_items", "item_id", ""), ("tradeskill_recipe_entries", "item_id", " AND successcount > 0"),
           ("fishing", "Itemid", ""), ("forage", "Itemid", ""), ("ground_spawns", "item", ""), ("object", "itemid", ""),
           ("alternate_currency", "item_id", ""))
# where a player keeps an item, beyond tradeskills' holders (inventory, shared bank, corpses, with augments)
OTHER_HOLDERS = (("guild_bank", "item_id", "guild_id"), ("object_contents", "itemid", "parentid"),
                 ("trader", "item_id", "char_id"))


def load(path: str = DATA) -> dict:
    with open(path) as handle:
        data = json.load(handle)
    if data.get("item") != ITEM or len(data["columns"]) != len(data["row"]):
        raise ValueError(f"{path}: not the money item's row")
    return data


def apply_sql(data: dict | None = None) -> str:
    data = data or load()
    columns = ", ".join(f"`{c}`" for c in data["columns"])
    values = ", ".join(sqlsafe.value(v) for v in data["row"])
    return (f"INSERT IGNORE INTO {ADDED} (item_id) SELECT {ITEM} FROM DUAL WHERE NOT EXISTS "
            f"(SELECT 1 FROM items WHERE id = {ITEM});\n"
            f"INSERT IGNORE INTO items ({columns}) VALUES ({values});\n")


def _holder_parts() -> list[str]:
    """(item, where, owner id, count) for every place a player holds the money item as an item."""
    parts = []
    for table, alias, owner, augments in tradeskills._HOLDERS:
        slots = ", ".join([f"{alias}.item_id"] + [f"{alias}.{column}" for column in augments])
        parts.append(f"SELECT {ITEM}, '{table}', {alias}.{owner}, COUNT(*) FROM {table} {alias} "
                     f"WHERE {ITEM} IN ({slots}) GROUP BY {alias}.{owner}")
    for table, column, owner in OTHER_HOLDERS:
        parts.append(f"SELECT {ITEM}, '{table}', h.{owner}, COUNT(*) FROM {table} h WHERE h.{column} = {ITEM} "
                     f"GROUP BY h.{owner}")
    return parts


def check_parts() -> list[str]:
    parts = [f"(1 - (SELECT COUNT(*) FROM items WHERE id = {ITEM} AND Name = 'Money'))"]
    parts += [f"(SELECT COUNT(*) FROM {table} WHERE {column} = {ITEM}{extra})" for table, column, extra in SOURCES]
    parts += [f"(SELECT COUNT(*) FROM ({part}) held)" for part in _holder_parts()]
    return parts


def check_sql() -> str:
    return f"SELECT /* {STEP}-check */ " + " + ".join(check_parts()) + ";\n"


def held_sql() -> str:
    """Undo refuses while any row comes back: a parcel of money waiting, or the item held anywhere."""
    parcels = (f"SELECT {ITEM}, 'character_parcels', p.char_id, COUNT(*) FROM character_parcels p "
               f"WHERE p.item_id = {ITEM} GROUP BY p.char_id")
    return " UNION ALL ".join([parcels] + _holder_parts()) + ";\n"


def status_sql() -> str:
    return (f"SELECT /* {STEP}-status */ 'money item {ITEM}', (SELECT COUNT(*) FROM items WHERE id = {ITEM}), "
            f"'added by this step', (SELECT COUNT(*) FROM {ADDED});\n")


def undo_sql() -> str:
    return (f"DELETE i FROM items i JOIN {ADDED} a ON a.item_id = i.id;\n"
            f"DELETE FROM {ADDED};\n"
            f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"apply-sql": apply_sql, "check-sql": check_sql, "undo-sql": undo_sql, "status-sql": status_sql,
                "held-sql": held_sql}
    if len(args) != 1 or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.parcelmoney apply-sql | check-sql | undo-sql | status-sql | "
              "held-sql", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
