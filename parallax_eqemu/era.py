"""The era dial: era stops, editions, per-era rules and the SQL that sets them."""

import argparse
import json
import os
import re
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK_DIR = os.path.join(REPO_DIR, "content", "era")

ERA_NAMES = ("classic", "kunark", "velious", "luclin", "pop", "loy", "ldon")
LEVEL_CAPS = (50, 60, 60, 60, 65, 65, 65)
LAST_ERA = len(ERA_NAMES) - 1
# Expansion titles in release order; the index is the era (0-6 our stops, later ones past LDoN as EQEmu numbers
# them: Gates of Discord 7 ... The Outer Brood 31, then Shattering of Ro).
EXPANSION_TITLES = (
    "Classic", "The Ruins of Kunark", "The Scars of Velious", "The Shadows of Luclin", "The Planes of Power",
    "The Legacy of Ykesha", "Lost Dungeons of Norrath", "Gates of Discord", "Omens of War", "Dragons of Norrath",
    "Depths of Darkhollow", "Prophecy of Ro", "The Serpent's Spine", "The Buried Sea", "Secrets of Faydwer",
    "Seeds of Destruction", "Underfoot", "House of Thule", "Veil of Alaris", "Rain of Fear", "Call of the Forsaken",
    "The Darkened Sea", "The Broken Mirror", "Empires of Kunark", "Ring of Scale", "The Burning Lands",
    "Torment of Velious", "Claws of Veeshan", "Terror of Luclin", "Night of Shadows", "Laurion's Song",
    "The Outer Brood", "Shattering of Ro",
)
_TITLE_ERA = {title.lower(): index for index, title in enumerate(EXPANSION_TITLES)}

EDITIONS = {
    "vanilla": None,
    "classic-pop": {"era": 4, "throne": False},
    "parallax-ldon": {"era": 6, "throne": True, "specb": "drakkin=on berserker=on froglok=on beastlord=on"},   # B1: spec B all on
}
TEMPLATE_EDITIONS = ("classic-pop", "parallax-ldon")

# Post-LDoN rebuilds that skip the engine's expansion check (audit of .70, 2026-10-09).
BYPASS_ZONES = (
    "befallenb", "commonlands", "freeportacademy", "freeportarena", "freeportcityhall", "freeporteast",
    "freeporthall", "freeportmilitia", "freeportsewers", "freeportwest", "guildhall", "guildlobby",
    "highpasshold", "highpasskeep", "innothuleb", "kithforest", "mistythicket", "moors", "nektulosa",
    "northro", "oceanoftears", "southro", "steamfontmts", "toxxulia",
)
THRONE_AA = 511
THRONE_SPELLS = (9177, 24075)
RACE_MIN_ERA = {128: 1, 130: 3, 330: 5}   # Iksar, Vah Shir, Froglok
CLASS_MIN_ERA = {16: LAST_ERA + 1}          # Berserker: off at every stop until spec B (owner, 2026-10-09)


def parse_era(value: str) -> int:
    text = str(value).strip().lower()
    if text in ERA_NAMES:
        return ERA_NAMES.index(text)
    if text.isdigit() and int(text) <= LAST_ERA:
        return int(text)
    raise ValueError(f"unknown era {value!r}; use {', '.join(ERA_NAMES)} or 0-{LAST_ERA}")


def expansion_era(title) -> int | None:
    """The era of an expansion title ("The Scars of Velious" -> 2); None for "Not Set" or any unknown title."""
    return _TITLE_ERA.get(title.strip().lower()) if isinstance(title, str) else None


def era_name(era: int) -> str:
    return ERA_NAMES[era]


def bot_mask(era: int) -> int:
    return (1 << era) - 1


def rules(era: int) -> dict[str, str]:
    cap = str(LEVEL_CAPS[era])
    return {"Expansion:CurrentExpansion": str(era), "Character:MaxLevel": cap,
            "Spells:SacrificeMaxLevel": cap, "Bots:BotExpansionSettings": str(bot_mask(era))}


def combo_min_era(race: int, klass: int) -> int:
    return max(RACE_MIN_ERA.get(race, 0), CLASS_MIN_ERA.get(klass, 0))


def resolve(edition: str, era: int | None, throne: bool | None) -> tuple[int | None, bool | None]:
    defaults = EDITIONS[edition]
    if defaults is None:
        if era is not None or throne is not None:
            raise ValueError("vanilla has no era dial or Throne switch")
        return None, None
    return (defaults["era"] if era is None else era), (defaults["throne"] if throne is None else throne)


def layer_c_sql(era: int) -> str:
    values = ",\n  ".join(f"(1, '{name}', '{value}', 'parallax-eqemu: era {era_name(era)}')"
                          for name, value in rules(era).items())
    return (f"INSERT INTO rule_values (ruleset_id, rule_name, rule_value, notes) VALUES\n  {values}\n"
            "ON DUPLICATE KEY UPDATE rule_value = VALUES(rule_value), notes = VALUES(notes);\n"
            "DELETE FROM char_create_combinations;\n"
            "INSERT INTO char_create_combinations (allocation_id, race, class, deity, start_zone, expansions_req)\n"
            "  SELECT allocation_id, race, class, deity, start_zone, expansions_req\n"
            f"  FROM parallax_era_combos WHERE min_era <= {era};\n" + spell_lock_sql(era) + bot_masks_sql(era))


SPELL_CLASSES = 16


def closed_classes(era: int) -> list[int]:
    """Classes not yet open at the stop (Berserker until spec B): the spell lock closes their spells everywhere."""
    return sorted(klass for klass, first in CLASS_MIN_ERA.items() if first > era)


def spell_lock_sql(era: int) -> str:
    """Spells past the stop are locked (owner 2026-10-11; eradata.spelleras): restore the template's class levels,
    set every level under 254 (254 is AA-only) to 255 on spells dated past the stop and, for a class not open at
    the stop, on every dated spell; then apply the overrides."""
    columns = range(1, SPELL_CLASSES + 1)
    restore = ", ".join(f"s.classes{n} = o.classes{n}" for n in columns)
    lock = ", ".join(f"s.classes{n} = IF(s.classes{n} < 254, 255, s.classes{n})" for n in columns)
    lines = [f"UPDATE spells_new s JOIN parallax_spell_originals o ON o.spell_id = s.id SET {restore};",
             f"UPDATE spells_new s JOIN parallax_spell_eras e ON e.spell_id = s.id SET {lock} WHERE e.era > {era};"]
    lines += [f"UPDATE spells_new s JOIN parallax_spell_eras e ON e.spell_id = s.id "
              f"SET s.classes{n} = IF(s.classes{n} < 254, 255, s.classes{n});" for n in closed_classes(era)]
    lines += [f"UPDATE spells_new s JOIN parallax_spell_overrides v ON v.spell_id = s.id "
              f"SET s.classes{n} = v.level WHERE v.class = {n};" for n in columns]
    return "\n".join(lines) + "\n"


# Where a bot keeps its own expansion mask, which beats the rule (ToB proof, 2026-10-23): 9331 (bots 9055) moved it to
# bot_data.expansion_bitmask, and the rule only reaches new bots; 9328 keeps it as a bot_settings row (setting_id 0,
# setting_type 0, ExpansionBitmask), and only there: on 9331 bot_settings keeps its value column but its 0/0 rows are
# no longer the mask (9055 moved them out). (table, column, WHERE for the bot's own value, as SQL, or-not-where.)
BOT_MASKS = (("bot_data", "expansion_bitmask", "", None),
             ("bot_settings", "value", " WHERE setting_id = 0 AND setting_type = 0", ("bot_data", "expansion_bitmask")))


def _column_count(table: str, column: str) -> str:
    return (f"(SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND "
            f"table_name = '{table}' AND column_name = '{column}')")


def _when_column(table: str, column: str, statement: str, otherwise: str, unless=None) -> str:
    """statement run only where table.column exists, and (unless given) the unless table.column does not (dynamic
    SQL: a missing column is not an error)."""
    condition = f"{_column_count(table, column)} > 0" + (f" AND {_column_count(*unless)} = 0" if unless else "")
    return (f"SET @parallax_bots_sql = IF({condition}, '{statement}', '{otherwise}');\n"
            "PREPARE parallax_bots FROM @parallax_bots_sql; EXECUTE parallax_bots; DEALLOCATE PREPARE parallax_bots;\n")


def bot_masks_sql(era: int) -> str:
    """Every bot's own expansion mask set to the era's, on whichever schema holds one (a no-op on the other)."""
    mask = bot_mask(era)
    return "".join(_when_column(table, column, f"UPDATE {table} SET {column} = {mask}{where}", "DO 0", unless)
                   for table, column, where, unless in BOT_MASKS)


def bots_differ_sql(era: int) -> str:
    """How many bots keep an own expansion mask other than the era's (0 where the schema holds none)."""
    mask = bot_mask(era)
    parts = []
    for name, (table, column, where, unless) in zip("ab", BOT_MASKS):
        condition = (f"{where} AND {column} <> {mask}" if where else f" WHERE {column} <> {mask}")
        parts.append(_when_column(table, column, f"SELECT COUNT(*) INTO @parallax_bots_{name} FROM {table}{condition}",
                                  f"SELECT 0 INTO @parallax_bots_{name}", unless))
    return "".join(parts) + "SELECT @parallax_bots_a + @parallax_bots_b;\n"


def throne_sql(on: bool) -> str:
    return f"UPDATE aa_ability SET enabled = {1 if on else 0} WHERE id = {THRONE_AA};\n"


def pack_version(pack_dir: str = PACK_DIR) -> str:
    with open(os.path.join(pack_dir, "pack.json")) as handle:
        version = json.load(handle)["version"]
    if not re.fullmatch(r"era-pack-v\d+", version):
        raise ValueError(f"bad pack version {version!r}")
    return version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("layer-c", "rules", "bots-differ-sql"):
        command = commands.add_parser(name)
        command.add_argument("--era", required=True, type=parse_era)
    commands.add_parser("throne-sql").add_argument("state", choices=("on", "off"))
    args = parser.parse_args(argv)
    if args.command == "layer-c":
        sys.stdout.write(layer_c_sql(args.era))
    elif args.command == "bots-differ-sql":
        sys.stdout.write(bots_differ_sql(args.era))
    elif args.command == "rules":
        sys.stdout.write("".join(f"{name}\t{value}\n" for name, value in rules(args.era).items()))
    else:
        sys.stdout.write(throne_sql(args.state == "on"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
