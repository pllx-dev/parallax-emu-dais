"""Tomes and scrolls for era-locked spells off the merchants (owner 2026-11-26; tests/test_lockedtomes.py). Our merchants
sold 12 tomes and scrolls whose spells the era pack locks (era.spell_lock_sql), so the buyer could not scribe them. The
spells stay locked. The list is data, lockedtomes_data/tomes.json, one entry per item with its spell and evidence.

The era pack's own merchant gate does the hiding: every era run, after the pack's categories.sql (which replaces the
category table) and before the category switches apply, each listed item goes in the unobtainable category (switch
default off). The switch pass then hides every row that gives the item (the merchant rows here) at 99, records them in
parallax_switch_tags, puts each back to its pack tag or template original when it no longer applies, lets a hand edit
win, and switch-check verifies. An owner entry in categories.csv for the item wins (INSERT IGNORE).

- category_sql(): the category rows (era.sh, unless undone: steps_off 'lockedtomes');
- check_sql(): listed items still sold, or missing from the category (verify_era.sh);
- undo_sql(): the rows out of the category, the switches recomputed from their stored states, the step off
  (`bin/parallax-eqemu lockedtomes --host H undo`; allow turns it on again).
"""

import json
import os
import sys

from parallax_eqemu.eradata import items

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lockedtomes_data", "tomes.json")
STEP = "lockedtomes"
SET_BY = "lockedtomes-step"
CATEGORY = "unobtainable"
HIDDEN = 99
_HAND = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'merchantlist' AND "
         "h.k1 = m.merchantid AND h.k2 = m.slot AND h.column_name = 'min_expansion')")


def load_data(path: str = DATA) -> dict:
    with open(path) as handle:
        return json.load(handle)


def load(path: str = DATA) -> list[int]:
    return [int(t["item_id"]) for t in load_data(path)["tomes"]]


def _ids(ids) -> str:
    return ", ".join(str(int(i)) for i in ids)


# the spellunlock step (owner 2026-11-27) opens some of these spells; while it is on, their tomes are sold again
UNLOCK_OFF = "((SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'spellunlock') > 0)"


def unlocked(path: str = DATA) -> list[int]:
    """The listed tomes whose spell the spellunlock step opens."""
    from parallax_eqemu.eradata import spellunlock
    opened = set(spellunlock.spell_ids())
    return [int(t["item_id"]) for t in load_data(path)["tomes"] if int(t["spell_id"]) in opened]


def _split(ids: list | None) -> tuple[list[int], list[int]]:
    """(always hidden, hidden only while spellunlock is off)"""
    ids = ids if ids is not None else load()
    opened = set(unlocked()) if ids else set()
    return [i for i in ids if int(i) not in opened], [i for i in ids if int(i) in opened]


def category_sql(ids: list | None = None) -> str:
    always, unless = _split(ids)
    # every run from its own rows cleared: on a rerun the pack's categories.sql (which replaces the table) does not run,
    # so last run's rows would stay (pea-su-group step 2, 2026-11-27: the unlocked tomes stayed hidden)
    lines = [f"DELETE FROM parallax_item_categories WHERE set_by = '{SET_BY}';"]
    if always:
        values = ", ".join(f"('item', {int(i)}, '{CATEGORY}', '{SET_BY}', 1)" for i in always)
        lines.append(f"INSERT IGNORE INTO parallax_item_categories (kind, id, category, set_by, applies) VALUES {values};")
    for i in unless:
        lines.append(f"INSERT IGNORE INTO parallax_item_categories (kind, id, category, set_by, applies) SELECT 'item', "
                     f"{int(i)}, '{CATEGORY}', '{SET_BY}', 1 FROM DUAL WHERE {UNLOCK_OFF};")
    return "\n".join(lines) + "\n"


def _hidden_count(ids: list[int]) -> str:
    return (f"(SELECT COUNT(*) FROM merchantlist m WHERE m.item IN ({_ids(ids)}) AND m.min_expansion <> {HIDDEN} AND "
            f"{_HAND}) + ({len(ids)} - (SELECT COUNT(DISTINCT c.id) FROM parallax_item_categories c WHERE c.kind = "
            f"'item' AND c.category = '{CATEGORY}' AND c.applies = 1 AND c.id IN ({_ids(ids)})))")


def check_sql(ids: list | None = None) -> str:
    """One count (must be 0): merchant rows of a hidden item still visible, plus hidden items not in the category.
    The tomes of spells spellunlock opens count only while that step is off."""
    always, unless = _split(ids)
    parts = [_hidden_count(always)] if always else []
    if unless:
        parts.append(f"IF({UNLOCK_OFF}, {_hidden_count(unless)}, 0)")
    return f"SELECT /* lockedtomes-check */ {' + '.join(parts) or '0'};\n"


def undo_sql() -> str:
    return (f"DELETE FROM parallax_item_categories WHERE set_by = '{SET_BY}';\n" + items.switch_sql({}) +
            f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"category-sql": category_sql, "check-sql": check_sql, "undo-sql": undo_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.lockedtomes category-sql | check-sql | undo-sql",
              file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
