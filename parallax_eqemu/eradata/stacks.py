"""Stacks to 1,000 (owner go 2026-11-14; rules from the ToB session's scoping note, parallax-eqemu-tob
docs/plans/2026-11-13-stacks-bags-scoping.md, "Owner pick (2026-11-14)").

An every-run era step on the server's own items (no data file; the rules are SQL). An item counts when it is
stackable, its stack is 2-999, and it is in one of the owner's categories:
- C1 a tradeskill component (any item type);
- C2 ammo (19 small throwing, 27 arrows);
- C3 food 14, drink 15, alcohol 38;
- C4 potions 21;
- C6 fishing bait 37, dyes 53.
Not C5 (combinables outside recipes) and not misc as a category.

Skipped until the ToB merchant-buy overflow fix (tob-next 27a8e0fe2) is live: an item whose full 1,000-stack would
cost more than 2,000,000,000 cp from a merchant (price x sellrate x 1.092 x 1000; 1.092 = SellCostMod 1.05 x the worst
charisma/faction penalty 1.04). The fixed code's limit is below the uint32 wrap.

Halves, like npcflags/racefactions:
- restore_sql() before the pack files: every raised item gets its original stack size back and the record is
  forgotten; an item with an active Dais hand edit of stacksize keeps both.
- apply_sql() last (after spec B, whose items join the components): the rule picks again from the original sizes,
  records each original and sets 1,000.
undo_sql() puts everything back and marks the step off. held_sql() lists stacks a player holds above an item's
original size; undo refuses while any exists, so no stack is left larger than its item allows.
"""

import sys

from parallax_eqemu.eradata import handedits

STEP = "stacks"
TARGET = 1000
LIMIT_CP = 2000000000
PRICE_FACTOR = 1.092
CATEGORIES = {"C2": (19, 27), "C3": (14, 15, 38), "C4": (21,), "C6": (37, 53)}
_GUARD = handedits.guard("items", ("id",), "stacksize", "i")
_WHERE = handedits.where("items", ("id",), "stacksize", "i")
# where a player's stack of an item lives: (table, item column, charges column, owner column)
_HOLDERS = (("inventory", "item_id", "charges", "character_id"),
            ("sharedbank", "item_id", "charges", "account_id"),
            ("character_corpse_items", "item_id", "charges", "corpse_id"))


def candidate_where(alias: str = "i") -> str:
    a = alias
    kinds = " OR ".join(f"{a}.itemtype IN ({', '.join(map(str, types))})" for types in CATEGORIES.values())
    return (f"{a}.stackable = 1 AND {a}.stacksize > 1 AND {a}.stacksize < {TARGET} "
            f"AND ({a}.id IN (SELECT item_id FROM tradeskill_recipe_entries WHERE componentcount > 0) OR {kinds}) "
            f"AND {a}.price * {a}.sellrate * {PRICE_FACTOR} * {TARGET} <= {LIMIT_CP}")


def restore_sql() -> str:
    edited = handedits.edited("items", ("id",), "stacksize", "i")
    return (f"UPDATE items i JOIN parallax_stack_originals o ON o.item_id = i.id SET i.stacksize = o.stacksize{_WHERE};\n"
            "DELETE o FROM parallax_stack_originals o WHERE NOT EXISTS (SELECT 1 FROM items i WHERE i.id = o.item_id "
            f"AND {edited});\n")


def apply_sql() -> str:
    return ("INSERT IGNORE INTO parallax_stack_originals (item_id, stacksize) SELECT i.id, i.stacksize FROM items i "
            f"WHERE {candidate_where('i')}{_GUARD};\n"
            f"UPDATE items i JOIN parallax_stack_originals o ON o.item_id = i.id SET i.stacksize = {TARGET} "
            f"WHERE i.stacksize = o.stacksize{_GUARD};\n")


def check_sql() -> str:
    """One count of problems (must be 0): a candidate still below 1,000, or a recorded item not at 1,000 (no hand
    edit in either)."""
    return (f"SELECT /* stacks-check */ (SELECT COUNT(*) FROM items i WHERE {candidate_where('i')}{_GUARD}) + "
            f"(SELECT COUNT(*) FROM items i JOIN parallax_stack_originals o ON o.item_id = i.id "
            f"WHERE i.stacksize <> {TARGET}{_GUARD});\n")


def counts_sql() -> str:
    return "SELECT COUNT(*) FROM parallax_stack_originals;\n"


def skipped_sql() -> str:
    """Read-only: items the categories pick that the merchant-price skip leaves out (id, name, full-stack cp)."""
    unskipped = candidate_where("i").replace(f" AND i.price * i.sellrate * {PRICE_FACTOR} * {TARGET} <= {LIMIT_CP}",
                                             "")
    return (f"SELECT i.id, i.Name, ROUND(i.price * i.sellrate * {PRICE_FACTOR} * {TARGET}) FROM items i "
            f"WHERE {unskipped} AND i.price * i.sellrate * {PRICE_FACTOR} * {TARGET} > {LIMIT_CP} ORDER BY i.id;\n")


def held_sql() -> str:
    parts = [f"SELECT o.item_id, '{table}', h.{owner}, h.{charges} FROM parallax_stack_originals o "
             f"JOIN {table} h ON h.{item} = o.item_id WHERE h.{charges} > o.stacksize"
             for table, item, charges, owner in _HOLDERS]
    return "SELECT /* held-items */ * FROM (" + " UNION ALL ".join(parts) + ") held;\n"


def undo_sql() -> str:
    return restore_sql() + "DELETE FROM parallax_stack_originals;\n" + \
        f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"restore-sql": restore_sql, "apply-sql": apply_sql, "check-sql": check_sql, "undo-sql": undo_sql,
                "held-sql": held_sql, "counts-sql": counts_sql, "skipped-sql": skipped_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.stacks " + " | ".join(commands), file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
