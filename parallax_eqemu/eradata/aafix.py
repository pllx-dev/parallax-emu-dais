"""AA era fixes (owner OK 2026-11-23 on the AA era audit, coordinator inbox writer-aa-era-audit-20261123.md).

An every-run era step, on unless undone (parallax_steps_off), like npcflags. Vanilla PEQ's AA data is fixed in place
and two missing era AAs are added; .81's AA tables were identical to vanilla .72, so the stock values below are PEQ's.

- Fix 1: Hastened Turn Undead (ability 1060, ranks 7940-7942: SPA 264, Turn Undead reuse -15/30/45 s) is the PoP
  cleric AA "Hastened Turning" (TAKP altadv_vars 1039, aa_expansion 4); PEQ tags it 15. Re-tagged to 4, rank 3 to level
  65 (our cap). Sionachie's Crescendo needs no re-tag: its PoP passive (SPA 270, song range) is PEQ's Extended Notes
  ranks 668-670, already expansion 4; PEQ's ability named Sionachie's Crescendo (rank 1018) is a later clicky.
- Fix 2: Channeling Focus (Luclin archetype, TAKP 95-97: SPA 235 5/10/15 %, cost 2/4/6, level 55) and Ayonae's
  Tutelage (PoP bard, TAKP 571-573: SPA 261 +1/+2/+3, cost 2 each, level 63), absent from PEQ (live later removed
  both; the engine still implements the SPAs, common/spdat.h:1299, 1325). Kept in every era (owner). Ids 49000-49005
  are ours; title/desc sids are existing client strings (ToB): Channeling Focus 3389 (stock ToB and RoF2), Ayonae's
  Tutelage 571 (RoF2; ToB's dbstr merge appends it).
- Fix 4: Spell Casting Subtlety (25) also SHD and BRD, Spell Casting Deftness (27) also ENC, as TAKP has them.
- Drakkin heritage breaths (590-595): races 32768 (Drakkin only; stock 65535), drakkin_heritage left at 127
  (ToB tob-aa-strings-special).

apply_sql() changes a value only while it is the stock value or ours (anything else is someone's edit and stays), and
writes our rows with ON DUPLICATE KEY UPDATE, so a rerun is a no-op. undo_sql() puts the stock values back where ours
stand, removes our rows and marks the step off; held_sql() names characters who own one of the new AAs (undo refuses).
The engine reloads AA data without a restart (`api reload 1`, ServerReload AAData: zone/worldserver.cpp:4545).
"""

import sys
from typing import NamedTuple

from parallax_eqemu import sqlsafe

STEP = "aafix"
# (rank id, column, stock PEQ value, ours)
RANKS = ((7940, "expansion", 15, 4), (7941, "expansion", 15, 4), (7942, "expansion", 15, 4),
         (7942, "level_req", 70, 65))
SHD, BRD, ENC, DRAKKIN = 16, 128, 8192, 32768
# (ability id, column, stock PEQ value, ours)
ABILITIES = ((25, "classes", 15360, 15360 | SHD | BRD), (27, "classes", 7184, 7184 | ENC),
             *((breath, "races", 65535, DRAKKIN) for breath in range(590, 596)))


class Rank(NamedTuple):
    id: int
    cost: int
    effect: int
    base1: int


class Ability(NamedTuple):
    id: int
    name: str
    type: int           # 2 archetype, 3 class
    classes: int        # bit 0 = warrior
    expansion: int
    level: int
    sid: int            # the client string id for title and description (every rank), ToB 2026-11-23
    ranks: tuple


NEW = (
    # ids under 50000 (the highest rank id the ToB client has been sent is 49999); 49000-49099 free (ToB 2026-11-23)
    Ability(49000, "Channeling Focus", 2, 64892 >> 1, 3, 55, 3389,
            (Rank(49000, 2, 235, 5), Rank(49001, 4, 235, 10), Rank(49002, 6, 235, 15))),
    Ability(49001, "Ayonae's Tutelage", 3, BRD, 4, 63, 571,
            (Rank(49003, 2, 261, 1), Rank(49004, 2, 261, 2), Rank(49005, 2, 261, 3))),
)
ABILITY_COLUMNS = ("id", "name", "category", "classes", "races", "drakkin_heritage", "deities", "status", "type",
                   "charges", "grant_only", "first_rank_id", "enabled", "reset_on_death", "auto_grant_enabled")
RANK_COLUMNS = ("id", "upper_hotkey_sid", "lower_hotkey_sid", "title_sid", "desc_sid", "cost", "level_req", "spell",
                "spell_type", "recast_time", "expansion", "prev_id", "next_id")


def _rank_ids() -> list:
    return [rank.id for ability in NEW for rank in ability.ranks]


def _ids(values) -> str:
    return ", ".join(str(value) for value in values)


def _ability_rows() -> list:
    return [(a.id, sqlsafe.value(a.name), -1, a.classes, 65535, 127, 131071, 0, a.type, 0, 0, a.ranks[0].id, 1, 0, 0)
            for a in NEW]


def _rank_rows() -> list:
    rows = []
    for ability in NEW:
        sid = ability.sid
        for n, rank in enumerate(ability.ranks):
            prev_id = ability.ranks[n - 1].id if n else -1
            next_id = ability.ranks[n + 1].id if n + 1 < len(ability.ranks) else -1
            rows.append((rank.id, -1, -1, sid, sid, rank.cost, ability.level, -1, 0, 0, ability.expansion,
                         prev_id, next_id))
    return rows


def _effect_rows() -> list:
    return [(rank.id, 1, rank.effect, rank.base1, 0) for ability in NEW for rank in ability.ranks]


def _values(rows) -> str:
    return ", ".join("(" + ", ".join(str(value) for value in row) + ")" for row in rows)


def _upsert(table: str, columns, rows, keys=("id",)) -> str:
    updates = ", ".join(f"{column} = VALUES({column})" for column in columns if column not in keys)
    return f"INSERT INTO {table} ({', '.join(columns)}) VALUES {_values(rows)} ON DUPLICATE KEY UPDATE {updates};"


def apply_sql() -> str:
    lines = [f"UPDATE aa_ranks SET {column} = {ours} WHERE id = {rank} AND {column} IN ({stock}, {ours});"
             for rank, column, stock, ours in RANKS]
    lines += [f"UPDATE aa_ability SET {column} = {ours} WHERE id = {ability} AND {column} IN ({stock}, {ours});"
              for ability, column, stock, ours in ABILITIES]
    lines.append(_upsert("aa_ability", ABILITY_COLUMNS, _ability_rows()))
    lines.append(_upsert("aa_ranks", RANK_COLUMNS, _rank_rows()))
    lines.append(_upsert("aa_rank_effects", ("rank_id", "slot", "effect_id", "base1", "base2"), _effect_rows(),
                         keys=("rank_id", "slot")))
    return "\n".join(lines) + "\n"


def undo_sql() -> str:
    lines = [f"UPDATE aa_ranks SET {column} = {stock} WHERE id = {rank} AND {column} = {ours};"
             for rank, column, stock, ours in RANKS]
    lines += [f"UPDATE aa_ability SET {column} = {stock} WHERE id = {ability} AND {column} = {ours};"
              for ability, column, stock, ours in ABILITIES]
    lines += [f"DELETE FROM aa_rank_effects WHERE rank_id IN ({_ids(_rank_ids())});",
              f"DELETE FROM aa_ranks WHERE id IN ({_ids(_rank_ids())});",
              f"DELETE FROM aa_ability WHERE id IN ({_ids(a.id for a in NEW)});",
              f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"]
    return "\n".join(lines) + "\n"


def _expansion(ours) -> str:
    """aa_ranks.expansion is ours, or the AA level cap hid the rank above MaxLevel and recorded ours (aaswitch.cap_sql:
    below era 4 the max level is 60, so our level-63/65 ranks are capped there; proof pea-pok-3 step 2)."""
    from parallax_eqemu.eradata import aaswitch
    return (f"(expansion = {ours} OR (expansion = {aaswitch.OFF_EXPANSION} AND EXISTS (SELECT 1 FROM {aaswitch.CAP} c "
            f"WHERE c.id = aa_ranks.id AND c.expansion = {ours})))")


def check_sql() -> str:
    """One count (must be 0): a value not ours, or one of our rows missing or not as written."""
    wants = [f"(SELECT COUNT(*) FROM aa_ranks WHERE id = {rank} AND "
             + (_expansion(ours) if column == "expansion" else f"{column} = {ours}") + ")"
             for rank, column, _, ours in RANKS]
    wants += [f"(SELECT COUNT(*) FROM aa_ability WHERE id = {ability} AND {column} = {ours})"
              for ability, column, _, ours in ABILITIES]
    wants += [f"(SELECT COUNT(*) FROM aa_ability WHERE id = {a.id} AND classes = {a.classes} AND first_rank_id = "
              f"{a.ranks[0].id} AND enabled = 1 AND type = {a.type})" for a in NEW]
    wants += [f"(SELECT COUNT(*) FROM aa_ranks WHERE id = {row[0]} AND cost = {row[5]} AND level_req = {row[6]} AND "
              f"{_expansion(row[10])} AND prev_id = {row[11]} AND next_id = {row[12]} AND title_sid = {row[3]})"
              for row in _rank_rows()]
    wants += [f"(SELECT COUNT(*) FROM aa_rank_effects WHERE rank_id = {rank} AND slot = {slot} AND effect_id = "
              f"{effect} AND base1 = {base1})" for rank, slot, effect, base1, _ in _effect_rows()]
    return f"SELECT /* aafix-check */ {len(wants)} - ({' + '.join(wants)});\n"


def status_sql() -> str:
    return (f"SELECT /* aafix-status */ a.id, a.name, a.classes, a.races, r.id, r.expansion, r.level_req FROM aa_ability a "
            f"JOIN aa_ranks r ON r.id = a.first_rank_id WHERE a.id IN "
            f"({_ids([*(a.id for a in NEW), 1060, *(ability for ability, *_ in ABILITIES)])}) ORDER BY a.id;\n")


def held_sql() -> str:
    """Characters who own one of the new AAs (character_alternate_abilities.aa_id = the first rank id)."""
    return ("SELECT /* aafix-held */ CONCAT('aa ', h.aa_id), 'character', h.id, h.aa_value FROM "
            f"character_alternate_abilities h WHERE h.aa_id IN ({_ids(a.ranks[0].id for a in NEW)});\n")


def main(argv: list | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"apply-sql": apply_sql, "undo-sql": undo_sql, "check-sql": check_sql, "status-sql": status_sql,
                "held-sql": held_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.aafix " + " | ".join(commands), file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
