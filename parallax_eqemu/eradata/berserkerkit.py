"""Berserker items at every era in PoK and the starting cities (owner 2026-11-29, "berserker yes"; tests/
test_berserkerkit.py). Berserkers get everything they need to level 65 from vendors in PoK and their starting cities
(Halas, Kaladim, Grobb, Oggok, Shar Vahl), even out of era. The list is data, berserkerkit_data/kit.json: every
Berserker discipline tome, axe component and throwing item sold by vanilla vendors for levels 1-65 (vendor inventory
check). The Throwing Knife is also added to Kurlond Axebringer.

Every era run, after the pack's categories.sql and before the category switches apply, each item goes in the
era-neutral category as kind 'berserkerkit' (items._switch_sources: that kind reaches only the merchant rows whose
merchant spawns in ZONES). The switch pass (era-neutral is on) sets those rows to -1, every era, records them in
parallax_switch_tags, puts each back when it no longer applies, and lets a hand edit win.

- category_sql() / apply_sql(): the category rows and the added row (era.sh, unless undone: steps_off);
- check_sql(): listed items' rows in the zones not open at every era, items missing from the category, and the import
  engine's own check (verify_era.sh);
- undo_sql(): the category rows and the added row out, the switches recomputed, the step off
  (`bin/parallax-eqemu berserkerkit --host H undo`; allow turns it on again).
"""

import json
import os
import sys

from parallax_eqemu.eradata import imports, items

STEP = "berserkerkit"
SET_BY = "berserkerkit-step"
KIND = "berserkerkit"
CATEGORY = "era-neutral"
OPEN = -1
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "berserkerkit_data")
ZONES = ("poknowledge", "halas", "kaladima", "kaladimb", "grobb", "oggok", "sharvahl")
IMPORT = imports.ImportStep(step=STEP, prefix="parallax_berserkerkit", data_dir=DATA_DIR, data_file="import.json",
                            item_eras="item_eras.csv", zones={}, version="berserkerkit-1", zone_versions=None,
                            row_keys={"merchantlist": ("merchantid", "slot")}, named={},
                            tagged={"merchantlist": ("merchantid", "slot")})
_HAND = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'merchantlist' AND "
         "h.k1 = m.merchantid AND h.k2 = m.slot AND h.column_name = 'min_expansion')")


def load_data() -> dict:
    with open(os.path.join(DATA_DIR, "kit.json")) as handle:
        return json.load(handle)


def load() -> list[int]:
    return sorted(int(i["item_id"]) for i in load_data()["items"])


def _ids(ids) -> str:
    return ", ".join(str(int(i)) for i in ids)


def merchants() -> list[int]:
    """The merchant lists in PoK and the starting cities that sell a listed item (kit.json, fixed ids)."""
    return sorted(int(m["merchant_id"]) for m in load_data()["merchants"])


def zone_merchants(p: str = "") -> str:
    """The merchant lists the kind reaches (for items._switch_sources): fixed ids, not a spawn lookup, so the rows it
    decides are the same at the switch pass and at verify (proof pea-vendors 2026-11-29: spec B re-spawns PoK
    merchants during an era run, which left 20 orphan tags with a spawn lookup)."""
    return ", ".join(str(m) for m in merchants())


def category_sql(ids: list | None = None) -> str:
    ids = ids if ids is not None else load()
    lines = [f"DELETE FROM parallax_item_categories WHERE set_by = '{SET_BY}';"]
    if ids:
        values = ", ".join(f"('{KIND}', {int(i)}, '{CATEGORY}', '{SET_BY}', 1)" for i in ids)
        lines.append(f"INSERT IGNORE INTO parallax_item_categories (kind, id, category, set_by, applies) VALUES {values};")
    return "\n".join(lines) + "\n"


def apply_sql() -> str:
    """The Throwing Knife row (once, recorded), then the category rows (every run)."""
    return imports.apply_sql(IMPORT, imports.load(IMPORT)) + category_sql()


def check_sql(ids: list | None = None) -> str:
    ids = ids if ids is not None else load()
    parts = [f"(SELECT COUNT(*) FROM merchantlist m WHERE m.item IN ({_ids(ids)}) AND m.min_expansion <> {OPEN} AND "
             f"m.merchantid IN ({zone_merchants()}) AND {_HAND})",
             f"({len(ids)} - (SELECT COUNT(DISTINCT c.id) FROM parallax_item_categories c WHERE c.kind = '{KIND}' AND "
             f"c.category = '{CATEGORY}' AND c.applies = 1 AND c.id IN ({_ids(ids)})))"]
    parts += imports.check_parts(IMPORT, imports.load(IMPORT))
    return f"SELECT /* {STEP}-check */ " + " + ".join(parts) + ";\n"


def undo_sql() -> str:
    added = imports.undo_sql(IMPORT).strip()
    off = f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"
    added = added[:-len(off)].rstrip() if added.endswith(off) else added
    return (f"DELETE FROM parallax_item_categories WHERE set_by = '{SET_BY}';\n" + added + "\n" +
            items.switch_sql({}) + off + "\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"category-sql": category_sql, "apply-sql": apply_sql, "check-sql": check_sql, "undo-sql": undo_sql,
                "status-sql": lambda: imports.status_sql(IMPORT)}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.berserkerkit apply-sql | category-sql | check-sql | undo-sql "
              "| status-sql", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
