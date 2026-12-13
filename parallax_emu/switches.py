"""The edition switches (parallax_server's switch columns): each edition's designed defaults from the pack
(content/era/switch-defaults.json), or a switches.json exported from a live server to clone it, applied to a new
server's record before its first era run (coordinator DECISIONS 2026-12-05, A = b). Standard library only.

  python3 -m parallax_emu.switches sql --edition E [--defaults FILE] [--from SWITCHES_JSON]   the UPDATE, on stdout
  python3 -m parallax_emu.switches export   a parallax_server row (mysql --batch with its header) on stdin -> JSON
"""
import argparse
import json
import sys

CATEGORIES = ("custom", "gm", "unobtainable", "era-neutral", "legacy", "event", "unconfirmed", "translocator")
STATES = ("era", "on", "off")   # era: tag normally; on: available at every era; off: hidden at every era


def check_switches(states: dict) -> None:
    """Raise ValueError unless states maps known categories to era, on or off."""
    if not isinstance(states, dict):
        raise ValueError("switches must map a category to a state")
    for category, state in states.items():
        if category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r} (use one of {', '.join(CATEGORIES)})")
        if state not in STATES:
            raise ValueError(f"{category}: unknown switch state {state!r} (use one of {', '.join(STATES)})")


def parse_switch(token: str) -> tuple[str, str]:
    """`category=state` -> (category, state); raises ValueError on anything else."""
    category, separator, state = token.partition("=")
    if not separator:
        raise ValueError(f"switch {token!r} is not category=state")
    check_switches({category: state})
    return category, state


FLAG = (0, 1, None)
# name -> the values it takes (None: NULL, the step's own default; see the defaults file's doc for each)
COLUMNS = {
    "drakkin": FLAG, "berserker": FLAG, "froglok": FLAG, "parcels": FLAG,
    "froglok_home": ("pok", "gukta", None), "switch_off_chars": ("keep", "lock", None),
    "research_vendor": FLAG, "woodelf_beastlord": FLAG, "froglok_monk": FLAG, "beastlord": FLAG, "pok_all": FLAG,
    "boats": FLAG, "banners": FLAG, "mercs_a": FLAG, "mercs_a_hiring_pok": FLAG, "mercs_a_autonomy": FLAG,
    "parcelbank": FLAG, "mercs_a_cleric": FLAG, "mercs_a_auto_roles": FLAG,
    "mercs_a_enchanter": (0, 1), "mercs_a_shaman": (0, 1), "mercs_a_rogue": (0, 1),
    "hott": FLAG, "guildbank": FLAG, "personaltribute": FLAG,
    "dais_buttons": FLAG, "gd_pom_castle": FLAG, "hotzones": (0, 1),
}
# parallax_server columns that are not edition switches: identity, the record, time, the era run's own (throne and
# features come from the edition and the features step), and translocators (era.sh mirrors parallax_switches into it)
NOT_SWITCHES = ("id", "edition", "era", "pack_version", "hardening_version", "features", "throne", "updated_at",
                "time_zone", "time_zone_applied", "hott_since", "translocators")
EDITIONS = ("classic-pop", "parallax-ldon")      # renamed with the public names in the hygiene step
DEFAULTS = "content/era/switch-defaults.json"


def check(name: str, value) -> None:
    if name not in COLUMNS:
        raise ValueError(f"'{name}' is not an edition switch")
    if value not in COLUMNS[name] or isinstance(value, bool):
        raise ValueError(f"{name} takes {', '.join('NULL' if v is None else repr(v) for v in COLUMNS[name])}, "
                         f"not {value!r}")


def _literal(value) -> str:
    return "NULL" if value is None else str(value) if isinstance(value, int) else f"'{value}'"


def sql(values: dict) -> str:
    """One UPDATE of the record row (id 1); every name and value checked against COLUMNS first."""
    for name, value in values.items():
        check(name, value)
    sets = ", ".join(f"`{name}` = {_literal(values[name])}" for name in sorted(values))
    return f"UPDATE parallax_server SET {sets} WHERE id = 1;\n"


def defaults(edition: str, path: str = DEFAULTS) -> dict:
    with open(path) as handle:
        data = json.load(handle)
    if edition not in EDITIONS:
        raise ValueError(f"no switch defaults for edition '{edition}'")
    values = {name: entry[edition] for name, entry in data["switches"].items()}
    if set(values) != set(COLUMNS):
        raise ValueError(f"{path} does not list exactly the edition switches")
    for name, value in values.items():
        check(name, value)
    return values


def _value(text):
    if text is None or text == "NULL":
        return None
    return int(text) if str(text).lstrip("-").isdigit() else text


def export(row: dict) -> dict:
    """A live server's switch columns from its parallax_server row (strings, as mysql prints them)."""
    values = {name: _value(row[name]) for name in sorted(row) if name in COLUMNS}
    for name, value in values.items():
        check(name, value)
    return values


def load_export(text: str) -> dict:
    values = json.loads(text)
    if not isinstance(values, dict):
        raise ValueError("switches.json is not an object")
    for name, value in values.items():
        check(name, value)
    return values


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("sql")
    make.add_argument("--edition", required=True)
    make.add_argument("--defaults", default=DEFAULTS)
    make.add_argument("--from", dest="source", help="a switches.json exported from a live server, instead")
    commands.add_parser("export")
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            lines = sys.stdin.read().splitlines()
            header, values = lines[0].split("\t"), lines[1].split("\t")
            print(json.dumps(export(dict(zip(header, values))), indent=1, sort_keys=True))
            return 0
        if args.source:
            with open(args.source) as handle:
                values = load_export(handle.read())
        else:
            values = defaults(args.edition, args.defaults)
        sys.stdout.write(sql(values))
    except (ValueError, KeyError, OSError, IndexError) as error:
        print(f"switches: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
