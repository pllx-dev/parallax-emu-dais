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
                "combateffects damageshield dsmitigation spelldmg healamt augtype augrestrict loregroup lore").split()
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


def lore_key(item):
    """0 for a plain item; else a key shared by items that cannot be held together (the engine's rule: the lore group,
    or the item itself when it is lore without a group)."""
    group = int(item.get("loregroup") or 0)
    if group > 0:
        return group
    if group != 0 or (item.get("lore") or "").startswith("*"):
        return 1000000000 + int(item["id"])
    return 0


def choose_augments(slot_types, host_itemtype, rows_for_type, items_by_id, lore_used):
    """What the engine does for one granted item (common/gearup_logic.cpp ChooseAugments): per open slot the first row,
    best first, whose restrict code fits the host item and whose lore key is not used yet in this set."""
    chosen = []
    for aug_type in slot_types:
        pick = None
        if aug_type:
            for r in rows_for_type(aug_type):
                cand = items_by_id[r[4]]
                key = lore_key(cand)
                if not sc.aug_restrict_fits(r[3], host_itemtype) or (key and key in lore_used):
                    continue
                pick = cand
                if key:
                    lore_used.add(key)
                break
        chosen.append(pick)
    return chosen


def aug_types(db):
    """Aug slot types worn items carry (era-agnostic: the engine filters by era)."""
    union = " UNION ".join(f"SELECT augslot{n}type t FROM items WHERE itemclass = 0 AND augslot{n}type > 0" for n in range(1, 7))
    return sorted(int(r[0]) for r in mysql(db, union))


def aug_rows(cls, items, levels, caps, types):
    """(class, level, aug_type, restrict, item_id, score, era) rows: best + runners-up per slot type and restrict code."""
    augs = [it for it in items if int(it["itemtype"]) == sc.T_AUGMENT and int(it["classes"]) & sc.CLASS_BIT[cls]
            and sc.aug_restrict_resolved(int(it["augrestrict"] or 0))]
    rows = []
    for level in levels:
        profile = sc.Profile(cls=cls, level=level)
        usable = [(sc.score(it, profile), int(it["id"]), it) for it in augs if sc.eligible(it, profile, augment=True)]
        usable.sort(key=lambda t: (-t[0], t[1]))
        for aug_type in types:
            by_restrict = {}
            for score, item_id, it in usable:
                if sc.aug_fits_type(it, aug_type):
                    by_restrict.setdefault(int(it["augrestrict"] or 0), []).append((score, item_id, it))
            for restrict, entries in by_restrict.items():
                # A lore augment goes in once per set, so a list of three cannot fill a whole set when its best are
                # lore: keep the best plain ones and the best lore ones apart.
                seen = {(c, lore): 0 for c in caps for lore in (False, True)}
                for score, item_id, it in entries:
                    era, lore = int(it["era"]), lore_key(it) != 0
                    wanted = [c for c in caps if c >= era and seen[(c, lore)] < PICKS_PER_CAP]
                    for c in wanted:
                        seen[(c, lore)] += 1
                    if wanted:
                        rows.append((sc.CLASS_IDS[cls], level, aug_type, restrict, item_id, int(score * SCORE_SCALE), era))
                    if all(v >= PICKS_PER_CAP for v in seen.values()):
                        break
    return rows


def skipped_restrict_codes(items):
    return sorted({int(it["augrestrict"] or 0) for it in items if int(it["itemtype"]) == sc.T_AUGMENT
                   and not sc.aug_restrict_resolved(int(it["augrestrict"] or 0))})


def table_comment(db, table):
    got = mysql(db, "SELECT table_comment FROM information_schema.tables WHERE table_schema = DATABASE() "
                    f"AND table_name = '{table}'")
    return got[0][0] if got else None


AUG_TABLE = """CREATE TABLE IF NOT EXISTS tool_gearup_augments (
  class tinyint NOT NULL, level smallint NOT NULL, aug_type tinyint NOT NULL, augrestrict tinyint NOT NULL,
  item_id int NOT NULL, score mediumint NOT NULL, expansion tinyint NOT NULL,
  KEY class_level (class, level, aug_type)) ENGINE=InnoDB"""


def write_table(db, table, columns, rows, width, signature):
    sql = [f"DROP TABLE IF EXISTS {table}_new", f"CREATE TABLE {table}_new LIKE {table}"]
    template = "(" + ",".join(["%d"] * width) + ")"
    for i in range(0, len(rows), 2000):
        values = ",".join(template % r for r in rows[i:i + 2000])
        sql.append(f"INSERT INTO {table}_new ({columns}) VALUES {values}")
    sql += [f"DROP TABLE IF EXISTS {table}_prev", f"ALTER TABLE {table}_new COMMENT = '{signature}'",
            f"RENAME TABLE {table} TO {table}_prev, {table}_new TO {table}"]
    subprocess.run(["mysql", db], input=";\n".join(sql) + ";\n", check=True, text=True)


def sample_augs(db, items, cls, level, era):
    """The chosen host item per slot with its aug slots filled the way the engine will fill them (read-only preview)."""
    era, level = int(era), int(level)
    by_id = {int(it["id"]): it for it in items}
    rows = class_rows(cls, items, [level], era_caps(items))
    best = {}
    for r in sorted(rows, key=lambda r: (-r[4], -r[5])):
        if r[5] <= era and r[2] not in best:
            best[r[2]] = r[3]
    slot_cols = ", ".join(f"augslot{n}type" for n in range(1, 7))
    types = {int(r[0]): [int(x) for x in r[1:]] for r in mysql(
        db, f"SELECT id, {slot_cols} FROM items WHERE id IN ({','.join(str(i) for i in best.values())})")}
    aug_by_type = {}
    for r in aug_rows(cls, items, [level], era_caps(items), sorted({t for ts in types.values() for t in ts if t})):
        if r[6] <= era:
            aug_by_type.setdefault(r[2], []).append(r)
    lore_used = set()        # a lore augment goes in once per whole set, not once per item
    for slot in sorted(best):
        host = by_id[best[slot]]
        slot_types = types.get(best[slot], [])
        picks = choose_augments(
            slot_types, int(host["itemtype"]),
            lambda t: sorted(aug_by_type.get(t, []), key=lambda r: (-r[5], -r[6])), by_id, lore_used)
        placed = ["type %d: %s" % (t, p["name"] if p else "-") for t, p in zip(slot_types, picks) if t]
        if placed:
            print("%-11s %-34s %s" % (sc.SLOT_NAMES[slot], host["name"], "; ".join(placed)))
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
    ap.add_argument("--sample-augs", metavar="CLASS:LEVEL:ERA", help="preview the augments in the chosen items' aug slots")
    ap.add_argument("--sample", metavar="CLASS:LEVEL:ERA", help="print the chosen set instead of writing the table")
    args = ap.parse_args(argv)
    items = read_items(args.db)
    if len(items) < 1000:
        print(f"gearup_bis: only {len(items)} usable items; keeping the current table")
        return 1
    if args.sample_augs:
        return sample_augs(args.db, items, *args.sample_augs.split(":"))
    if args.sample:
        return sample(items, *args.sample.split(":"))
    signature = "bis:%s" % hashlib.md5(repr((sorted(tuple(sorted(it.items())) for it in items), SCORE_SCALE, PICKS_PER_CAP,
                                              args.classes, args.levels, sc.WEIGHTS)).encode()).hexdigest()[:16]
    caps, classes, levels = era_caps(items), args.classes.split(","), parse_levels(args.levels)
    if args.dry_run:
        print(f"gearup_bis: dry run, {sum(len(class_rows(c, items, levels, caps)) for c in classes)} armor rows")
        return 0
    if table_comment(args.db, "tool_gearup_armor_sets") == signature:
        print("gearup_bis: the armor table already matches this server's items; nothing to do")
    else:
        rows = [r for cls in classes for r in class_rows(cls, items, levels, caps)]
        print(f"gearup_bis: {len(rows)} rows from {len(items)} items, era caps {caps[0]}..{caps[-1]}")
        write_table(args.db, "tool_gearup_armor_sets", "class, level, slot, item_id, score, expansion", rows, 6, signature)
    # Augments (phase 2). The table is inert until the engine reads it.
    subprocess.run(["mysql", args.db, "-e", AUG_TABLE], check=True)
    if table_comment(args.db, "tool_gearup_augments") == signature:
        print("gearup_bis: the augment table already matches; nothing to do")
        return 0
    types = aug_types(args.db)
    rows = [r for cls in classes for r in aug_rows(cls, items, levels, caps, types)]
    skipped = skipped_restrict_codes(items)
    print(f"gearup_bis: {len(rows)} augment rows, slot types {types}"
          + (f", skipped unresolved augrestrict codes {skipped}" if skipped else ""))
    write_table(args.db, "tool_gearup_augments", "class, level, aug_type, augrestrict, item_id, score, expansion", rows, 7, signature)
    return 0


if __name__ == "__main__":
    sys.exit(main())
