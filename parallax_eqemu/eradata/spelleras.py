"""Spell eras (owner 2026-10-11): a learnable spell past the server's era stop is locked, not deleted. The pack
records each learnable spell's era and its original class levels; the era layer restores the originals, sets every
class level under 254 to 255 on spells past the stop (no scroll, GM scribe command or script can teach them), then
applies the owner's overrides (content/era/spell-overrides.csv: chosen later spells opened, e.g. end-game spells).

Dating: TAKP and Quarm cover classic to PoP; a spell they have takes its scroll's era, else EQResource's expansion
up to PoP, else 0. Any other spell is open only with a scroll dated LDoN or earlier or when EQResource says LoY or
LDoN; everything else is LATER. EQResource marks each spell page with an expansion icon (spell-eqresource.csv).
"""

import csv
import os
import sys
from dataclasses import dataclass

from parallax_eqemu import era

LATER = 99                       # past LDoN: locked at every stop
CLASSES = era.SPELL_CLASSES      # spells_new.classes1..classes16; 16 is Berserker (era.CLASS_MIN_ERA)
ICON_ERAS = {"eq": 0, "rok": 1, "sov": 2, "sol": 3, "pop": 4, "loy": 5, "ldon": 6}
REFERENCE_LAST = 4               # TAKP and Quarm end at PoP
ICONS_CSV = "spell-eqresource.csv"
ERAS_CSV = "spell-eras.csv"
OVERRIDES_CSV = "spell-overrides.csv"
OVERRIDE_COLUMNS = ("spell_id", "class", "level", "note")


@dataclass(frozen=True)
class SpellEra:
    spell_id: int
    name: str
    era: int
    reason: str


@dataclass(frozen=True)
class Override:
    spell_id: int
    klass: int
    level: int
    note: str


def decide(in_refs: bool, scroll_eras: list[int], icon: str) -> tuple[int, str]:
    """(era, reason) for one learnable spell."""
    icon_era = ICON_ERAS.get(icon)
    if in_refs:                  # TAKP and Quarm end at PoP, so their spells are never later than that
        if scroll_eras:
            return min(min(scroll_eras), REFERENCE_LAST), "scroll"
        if icon_era is not None and icon_era <= REFERENCE_LAST:
            return icon_era, f"TAKP/Quarm; EQResource: {icon}"
        return 0, "TAKP/Quarm; " + (f"EQResource says {icon}" if icon else "no era found")
    if scroll_eras and min(scroll_eras) <= era.LAST_ERA:
        return min(scroll_eras), "scroll (not in TAKP/Quarm)"
    if icon_era is not None and icon_era > REFERENCE_LAST:
        return icon_era, f"EQResource: {icon}"
    if scroll_eras:
        return LATER, "scroll dated after LDoN"
    if icon and icon_era is None:
        return LATER, f"EQResource: {icon}"
    return LATER, "not in TAKP/Quarm; " + (f"EQResource: {icon}" if icon else "no era found")


def compute(learnable: dict[int, str], refs: set[int], scrolls: dict[int, list[int]], item_eras: dict[int, int],
            icons: dict[int, str]) -> list[SpellEra]:
    """learnable: spell -> name; scrolls: spell -> scroll items; item_eras: item -> era (dated items only)."""
    rows = []
    for spell, name in sorted(learnable.items()):
        dated = [item_eras[item] for item in scrolls.get(spell, []) if item in item_eras]
        value, reason = decide(spell in refs, dated, icons.get(spell, ""))
        rows.append(SpellEra(spell, name, value, reason))
    return rows


def read_icons(path: str) -> dict[int, str]:
    with open(path, newline="") as handle:
        return {int(row["spell_id"]): row["icon"].strip().lower() for row in csv.DictReader(handle)}


def _number(value: str, low: int, high: int, what: str) -> int:
    text = (value or "").strip()
    if not (text.isascii() and text.isdigit() and low <= int(text) <= high):
        raise ValueError(f"{what} must be {low}-{high}, not {value!r}")
    return int(text)


def read_overrides(path: str) -> list[Override]:
    """The owner's spell overrides; a missing file means none. Raises ValueError on a bad or repeated row. An
    override wins over every lock, a closed class's (Berserker) included."""
    if not os.path.exists(path):
        return []
    found, seen = [], set()
    with open(path, newline="") as handle:
        for line, row in enumerate(csv.DictReader(handle), 2):
            try:
                override = Override(_number(row["spell_id"], 1, 2**31 - 1, "spell_id"),
                                    _number(row["class"], 1, CLASSES, "class"),
                                    _number(row["level"], 1, 255, "level"), (row.get("note") or "").strip())
            except ValueError as error:
                raise ValueError(f"{path} line {line}: {error}") from None
            if (override.spell_id, override.klass) in seen:
                raise ValueError(f"{path} line {line}: spell {override.spell_id} class {override.klass} twice")
            seen.add((override.spell_id, override.klass))
            found.append(override)
    return found


def _chunks(rows: list[str], size: int = 1000):
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


def spells_sql(eras: list[SpellEra], originals: dict[int, tuple[int, ...]], overrides: list[Override]) -> str:
    """Pack file spells.sql: spell eras, the template's class levels (for every dated or overridden spell) and the
    overrides. The era layer (era.spell_lock_sql) applies them."""
    columns = ", ".join(f"classes{n}" for n in range(1, CLASSES + 1))
    restore = ", ".join(f"s.classes{n} = o.classes{n}" for n in range(1, CLASSES + 1))
    # The previous pack's originals first: a spell this pack no longer lists (an override removed) goes back too.
    lines = [f"UPDATE spells_new s JOIN parallax_spell_originals o ON o.spell_id = s.id SET {restore};",
             "DELETE FROM parallax_spell_eras;", "DELETE FROM parallax_spell_originals;",
             "DELETE FROM parallax_spell_overrides;"]
    lines += [f"INSERT INTO parallax_spell_eras (spell_id, era) VALUES {', '.join(chunk)};"
              for chunk in _chunks([f"({row.spell_id}, {row.era})" for row in eras])]
    lines += [f"INSERT INTO parallax_spell_originals (spell_id, {columns}) VALUES {', '.join(chunk)};"
              for chunk in _chunks([f"({spell}, {', '.join(str(v) for v in levels)})"
                                    for spell, levels in sorted(originals.items())])]
    lines += [f"INSERT INTO parallax_spell_overrides (spell_id, class, level) VALUES {', '.join(chunk)};"
              for chunk in _chunks([f"({o.spell_id}, {o.klass}, {o.level})" for o in overrides])]
    return "\n".join(lines) + "\n"


def _no_override(prefix: str, n: int) -> str:
    return f"NOT EXISTS (SELECT 1 FROM {prefix}parallax_spell_overrides v WHERE v.spell_id = s.id AND v.class = {n})"


def _specb_allowed(prefix: str, n: int) -> str:
    """Spec B (parallax_eqemu/eradata/specb.py): with the Berserker switch on, class 16 may learn a spell at its
    original level when that level is 65 or below (owner Q6); with the Beastlord switch on, class 15 its spells dated
    up to Luclin."""
    if n == 15:
        # the Beastlord switch (spec B, owner 2026-11-19): Beastlord spells dated up to Luclin open at every era
        return (f" AND NOT ((COALESCE((SELECT beastlord FROM {prefix}parallax_server WHERE id = 1), 0) = 1) AND "
                f"EXISTS (SELECT 1 FROM {prefix}parallax_spell_originals o15 JOIN {prefix}parallax_spell_eras e15 "
                f"ON e15.spell_id = o15.spell_id WHERE o15.spell_id = s.id AND e15.era <= 3 "
                f"AND s.classes15 = o15.classes15))")
    if n != 16:
        return ""
    return (f" AND NOT ((COALESCE((SELECT berserker FROM {prefix}parallax_server WHERE id = 1), 0) = 1) AND EXISTS "
            f"(SELECT 1 FROM {prefix}parallax_spell_originals o16 WHERE o16.spell_id = s.id "
            f"AND o16.classes16 <= 65 AND s.classes16 = o16.classes16))")


def _spellunlock_allowed(prefix: str, n: int) -> str:
    """The spellunlock step (owner 2026-11-27; eradata.spellunlock): class n's opened pairs, at their level, while the
    step is on. Its own check (spellunlock check-sql) verifies the levels and the travel rule."""
    from parallax_eqemu.eradata import spellunlock
    levels = {int(p["spell_id"]): int(p["level"]) for p in spellunlock.load()["pairs"] if int(p["class"]) == n}
    if not levels:
        return ""
    ids = ", ".join(str(spell) for spell in sorted(levels))
    cases = " ".join(f"WHEN {spell} THEN {level}" for spell, level in sorted(levels.items()))
    return (f" AND NOT (s.id IN ({ids}) AND s.classes{n} = CASE s.id {cases} END AND (SELECT COUNT(*) FROM "
            f"{prefix}parallax_steps_off WHERE step = 'spellunlock') = 0)")


def check_sql(stop: int, prefix: str = "", specb: bool = False) -> str:
    """One count: dated spells a class can still learn past the stop, or that a class not open at the stop can
    learn, other than through an override. specb: leave out the Berserker levels spec B opens and the pairs the
    spellunlock step opens (a server only)."""
    def term(n: int) -> str:
        allowed = f"{_specb_allowed(prefix, n)}{_spellunlock_allowed(prefix, n)}" if specb else ""
        return f"(s.classes{n} < 254 AND {_no_override(prefix, n)}{allowed})"
    learnable = " OR ".join(term(n) for n in range(1, CLASSES + 1))
    closed = " OR ".join(term(n) for n in era.closed_classes(stop))
    return (f"SELECT COUNT(*) FROM {prefix}spells_new s JOIN {prefix}parallax_spell_eras e ON e.spell_id = s.id "
            f"WHERE (e.era > {int(stop)} AND ({learnable})){f' OR {closed}' if closed else ''}")


def restored_sql(stop: int, prefix: str = "") -> str:
    """One count: spells dated at or before the stop whose class levels differ from the template's (no override),
    leaving out classes not open at the stop."""
    closed = set(era.closed_classes(stop))
    differ = " OR ".join(f"s.classes{n} <> o.classes{n}" for n in range(1, CLASSES + 1) if n not in closed)
    return (f"SELECT COUNT(*) FROM {prefix}spells_new s JOIN {prefix}parallax_spell_eras e ON e.spell_id = s.id "
            f"JOIN {prefix}parallax_spell_originals o ON o.spell_id = s.id WHERE e.era <= {int(stop)} AND ({differ}) "
            f"AND NOT EXISTS (SELECT 1 FROM {prefix}parallax_spell_overrides v WHERE v.spell_id = s.id)")


def write_eras(path: str, rows: list[SpellEra]) -> None:
    temp = path + ".tmp"
    with open(temp, "w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("spell_id", "name", "era", "locked_after_ldon", "reason"))
        for row in rows:
            writer.writerow((row.spell_id, row.name, row.era, int(row.era > era.LAST_ERA), row.reason))
    os.replace(temp, path)


def read_eras(path: str) -> list[SpellEra]:
    with open(path, newline="") as handle:
        return [SpellEra(int(r["spell_id"]), r["name"], int(r["era"]), r["reason"]) for r in csv.DictReader(handle)]


def main(argv: list[str] | None = None) -> int:
    """check-sql STOP | restored-sql STOP: the spell lock checks for a live server (remote/verify_era.sh)."""
    args = argv if argv is not None else sys.argv[1:]
    commands = {"check-sql": check_sql, "restored-sql": restored_sql}
    specb = "--specb" in args
    args = [arg for arg in args if arg != "--specb"]
    if len(args) != 2 or args[0] not in commands or not args[1].isdigit() or int(args[1]) > era.LAST_ERA:
        print(f"usage: python3 -m parallax_eqemu.eradata.spelleras check-sql|restored-sql 0-{era.LAST_ERA}",
              file=sys.stderr)
        return 2
    sql = check_sql(int(args[1]), specb=specb) if args[0] == "check-sql" else commands[args[0]](int(args[1]))
    sys.stdout.write(sql + ";\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
