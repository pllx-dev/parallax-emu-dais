#!/usr/bin/env python3
"""Fill tool_gearup_armor_sets with the best items this server's own `items` table has, per class and level.

Run by remote/features.sh (so by both installers). Reads items and parallax_item_eras through the mysql client,
ranks with itemscore, builds tool_gearup_armor_sets_new and swaps it in with one RENAME. The old table stays as
tool_gearup_armor_sets_prev. Same row shape as the stock table; each row's `expansion` is the item's era, so the
engine's Expansion:CurrentExpansion cap and era switches keep working with no regeneration.
Usage: gearup_bis.py --db NAME [--classes WAR,BRD] [--levels 1-115] [--dry-run]
"""
import argparse
import hashlib
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import itemscore as sc  # noqa: E402

ITEM_COLUMNS = ("id name itemtype slots classes races deity reqlevel reclevel ac hp mana endur astr asta aagi adex aint awis "
                "acha attack haste regen manaregen heroic_str heroic_sta heroic_agi heroic_dex heroic_int heroic_wis "
                "heroic_cha focuseffect clickeffect procrate damage delay nodrop minstatus book fr mr cr dr pr "
                "svcorruption avoidance accuracy shielding dotshielding spellshield stunresist strikethrough "
                "combateffects damageshield dsmitigation spelldmg healamt").split()
UNRELEASED_ERA = 90      # parallax_item_eras uses 99 for items no era ships
PICKS_PER_CAP = 3        # best plus two runners-up under each era cap
ALL_RACES = 0xFFFF       # the table has no race column, so an item must fit every playable race
SCORE_SCALE = 10


def mysql(db, sql):
    out = subprocess.run(["mysql", "-B", "-N", db, "-e", sql], check=True, capture_output=True, text=True).stdout
    return [line.split("\t") for line in out.splitlines()]


def read_items(db):
    cols = ", ".join(f"i.{c}" for c in ITEM_COLUMNS)
    rows = mysql(db, f"SELECT {cols}, e.era FROM items i JOIN parallax_item_eras e ON e.item_id = i.id "
                     f"WHERE i.itemclass = 0 AND i.slots > 0 AND e.era < {UNRELEASED_ERA}")
    items = [dict(zip(ITEM_COLUMNS + ["era"], [None if v == "NULL" else v for v in r])) for r in rows]
    return [it for it in items if int(it["races"]) & ALL_RACES == ALL_RACES and int(it["deity"] or 0) == 0]


def era_caps(items):
    return sorted({int(it["era"]) for it in items})


# Slots are filled most specific first, so an item that fits several (a belt with arms and wrist bits, a torch that is
# primary and range) goes where it is the best pick and is not offered again in the same class/level set.
SLOT_ORDER = (0, 2, 17, 18, 19, 12, 6, 5, 3, 8, 20, 13, 14, 11, 22, 7, 1, 9, 15, 21)
REAL_RANGE_BONUS = 100000   # keeps a real range item above stat items; stat items remain the fallback


def class_rows(cls, items, levels, caps):
    """(class, level, slot, item_id, score, era) rows for one class."""
    pool = [it for it in items if int(it["classes"]) & sc.CLASS_BIT[cls]]
    by_slot = {slot: [it for it in pool if sc.fits_slot(it, slot, cls)] for slot in sc.SLOT_BITS}
    by_slot["secondary_dual"] = [it for it in pool if sc.fits_slot(it, 14, cls, dual_wield=True)]
    rows = []
    for level in levels:
        profile = sc.Profile(cls=cls, level=level)
        dual = level >= sc.DUAL_WIELD_LEVEL.get(cls, 999)
        lists = dict(by_slot)
        if dual:
            lists[14] = lists["secondary_dual"]
        claimed, ranked_range = set(), []
        offhand = max((sc.score(it, profile) for it in lists[14] if sc.eligible(it, profile)), default=0.0)
        for slot in SLOT_ORDER:
            entries = sorted(((sc.score(it, profile), int(it["id"]), it) for it in lists[slot]
                              if sc.eligible(it, profile) and int(it["id"]) not in claimed),
                             key=lambda t: (-t[0], t[1]))
            if slot == 11:
                entries = sorted(((score + (REAL_RANGE_BONUS if int(it["itemtype"]) in sc.REAL_RANGE_TYPES else 0), i, it)
                                  for score, i, it in entries), key=lambda t: (-t[0], t[1]))
                ranked_range = entries
            if slot == 22:
                entries = [e for e in entries if _matches_range(e[2], ranked_range)]
            claim_n = 2 if slot in sc.PAIRED else 1
            seen, claims, picks = {c: 0 for c in caps}, {c: 0 for c in caps}, []
            for score, item_id, it in entries:
                era = int(it["era"])
                wanted = [c for c in caps if c >= era and seen[c] < PICKS_PER_CAP]
                if wanted:
                    for c in wanted:
                        if seen[c] < claim_n:
                            claimed.add(item_id)
                        seen[c] += 1
                    extra = offhand if slot == 13 and int(it["itemtype"]) not in sc.TWO_HANDED else 0.0
                    picks.append((level, slot, item_id, int((score + extra) * SCORE_SCALE), era))
                if all(seen[c] >= PICKS_PER_CAP for c in caps):
                    break
            rows.extend((sc.CLASS_IDS[cls],) + p for p in picks)
    return rows


def _matches_range(ammo, range_entries):
    """Arrows only for a class whose best range item is a bow; thrown ammo only with a thrown range item."""
    if not range_entries:
        return False
    best = int(range_entries[0][2]["itemtype"])
    return (int(ammo["itemtype"]) == sc.T_ARROW and best == sc.T_BOW) or (
        int(ammo["itemtype"]) == sc.T_THROWN and best == sc.T_THROWN)


def sample(items, cls, level, era):
    """The set the engine would give: best row per slot under the era cap (pairs: two rows)."""
    names = {int(it["id"]): it["name"] for it in items}
    rows = class_rows(cls, items, [int(level)], era_caps(items))
    for slot in sorted({r[2] for r in rows}):
        got = sorted((r for r in rows if r[2] == slot and r[5] <= int(era)), key=lambda r: (-r[4], -r[5]))
        got = got[:2 if slot in sc.PAIRED else 1]
        print("%-11s" % sc.SLOT_NAMES[slot], " | ".join("%s (%d, %.0f, era %d)" % (names[r[3]], r[3], r[4] / SCORE_SCALE, r[5]) for r in got) or "-")
    return 0


def parse_levels(text):
    low, _, high = text.partition("-")
    return range(int(low), int(high or low) + 1)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--classes", default=",".join(sc.CLASS_IDS))
    ap.add_argument("--levels", default="1-115")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sample", metavar="CLASS:LEVEL:ERA", help="print the chosen set instead of writing the table")
    args = ap.parse_args(argv)
    items = read_items(args.db)
    if len(items) < 1000:
        print(f"gearup_bis: only {len(items)} usable items; keeping the current table")
        return 1
    if args.sample:
        return sample(items, *args.sample.split(":"))
    signature = "bis:%s" % hashlib.md5(repr((sorted(tuple(sorted(it.items())) for it in items), SCORE_SCALE, PICKS_PER_CAP,
                                              args.classes, args.levels, sc.WEIGHTS)).encode()).hexdigest()[:16]
    if not args.dry_run and mysql(args.db, "SELECT table_comment FROM information_schema.tables WHERE table_schema = "
                                  "DATABASE() AND table_name = 'tool_gearup_armor_sets'") == [[signature]]:
        print("gearup_bis: the table already matches this server's items; nothing to do")
        return 0
    caps, rows = era_caps(items), []
    for cls in args.classes.split(","):
        rows.extend(class_rows(cls, items, parse_levels(args.levels), caps))
    print(f"gearup_bis: {len(rows)} rows from {len(items)} items, era caps {caps[0]}..{caps[-1]}")
    if args.dry_run:
        return 0
    sql = ["DROP TABLE IF EXISTS tool_gearup_armor_sets_new",
           "CREATE TABLE tool_gearup_armor_sets_new LIKE tool_gearup_armor_sets"]
    for i in range(0, len(rows), 2000):
        values = ",".join("(%d,%d,%d,%d,%d,%d)" % r for r in rows[i:i + 2000])
        sql.append(f"INSERT INTO tool_gearup_armor_sets_new (class, level, slot, item_id, score, expansion) VALUES {values}")
    sql += ["DROP TABLE IF EXISTS tool_gearup_armor_sets_prev",
            f"ALTER TABLE tool_gearup_armor_sets_new COMMENT = '{signature}'",
            "RENAME TABLE tool_gearup_armor_sets TO tool_gearup_armor_sets_prev, tool_gearup_armor_sets_new TO tool_gearup_armor_sets"]
    subprocess.run(["mysql", args.db], input=";\n".join(sql) + ";\n", check=True, text=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
