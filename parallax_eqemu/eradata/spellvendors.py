"""Drop- and quest-only spells off the merchants (owner 2026-11-29, "spells yes"; tests/test_spellvendors.py). Our
merchants sold 64 spells (65 less Aura of Rage: no Berserker item comes off, owner rule 2026-11-29) that vanilla gives only as drops or quest rewards (the Velious class spells, the Luclin bard
choruses, the LDoN adventure spells, ...). They come off the merchants so they are earned like live; every one still
drops, is researched or is a quest reward on our server. The list is data, spellvendors_data/spells.json, one entry
per spell with its scroll items and both servers' sources; "kept" lists the seven left on sale (no source here yet, or
none in vanilla either). The spellunlock step's unlocks and the lockedtomes items are not in it.

The era pack's merchant gate does the hiding, as for lockedtomes, but only on merchant rows: every era run, after the
pack's categories.sql and before the category switches apply, each scroll goes in the unobtainable category as kind
'merchant' (items._switch_sources: that kind reaches merchantlist only, never loot, research, forage or starting
items). The switch pass (unobtainable is off by default) hides those merchant rows at 99, records them in
parallax_switch_tags, puts each back when it no longer applies, lets a hand edit win, and switch-check verifies.

- category_sql(): the category rows (era.sh, unless undone: steps_off 'spellvendors');
- check_sql(): listed scrolls still sold, or missing from the category (verify_era.sh);
- undo_sql(): the rows out of the category, the switches recomputed from their stored states, the step off
  (`bin/parallax-eqemu spellvendors --host H undo`; allow turns it on again).
"""

import json
import os
import sys

from parallax_eqemu.eradata import items

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spellvendors_data", "spells.json")
STEP = "spellvendors"
SET_BY = "spellvendors-step"
KIND = "merchant"
CATEGORY = "unobtainable"
HIDDEN = 99
_HAND = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'merchantlist' AND "
         "h.k1 = m.merchantid AND h.k2 = m.slot AND h.column_name = 'min_expansion')")


def load_data(path: str = DATA) -> dict:
    with open(path) as handle:
        return json.load(handle)


def load(path: str = DATA) -> list[int]:
    """The scroll items taken off the merchants."""
    return sorted({int(i["item_id"]) for s in load_data(path)["spells"] for i in s["items"]})


def _ids(ids) -> str:
    return ", ".join(str(int(i)) for i in ids)


def category_sql(ids: list | None = None) -> str:
    ids = ids if ids is not None else load()
    # every run from its own rows cleared (a rerun does not replace the category table; see lockedtomes)
    lines = [f"DELETE FROM parallax_item_categories WHERE set_by = '{SET_BY}';"]
    if ids:
        values = ", ".join(f"('{KIND}', {int(i)}, '{CATEGORY}', '{SET_BY}', 1)" for i in ids)
        lines.append(f"INSERT IGNORE INTO parallax_item_categories (kind, id, category, set_by, applies) VALUES {values};")
    return "\n".join(lines) + "\n"


def check_sql(ids: list | None = None) -> str:
    """One count (must be 0): merchant rows of a listed scroll still visible, plus listed scrolls not in the category."""
    ids = ids if ids is not None else load()
    if not ids:
        return "SELECT /* spellvendors-check */ 0;\n"
    return (f"SELECT /* spellvendors-check */ (SELECT COUNT(*) FROM merchantlist m WHERE m.item IN ({_ids(ids)}) AND "
            f"m.min_expansion <> {HIDDEN} AND {_HAND}) + ({len(ids)} - (SELECT COUNT(DISTINCT c.id) FROM "
            f"parallax_item_categories c WHERE c.kind = '{KIND}' AND c.category = '{CATEGORY}' AND c.applies = 1 AND "
            f"c.id IN ({_ids(ids)})));\n")


def undo_sql() -> str:
    return (f"DELETE FROM parallax_item_categories WHERE set_by = '{SET_BY}';\n" + items.switch_sql({}) +
            f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"category-sql": category_sql, "check-sql": check_sql, "undo-sql": undo_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.spellvendors category-sql | check-sql | undo-sql",
              file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
