"""Zones live at the server's era that only a GM may enter (coordinator, 2026-11-06).

EQEmu refuses a zone request when the character's account status is below zone.min_status (zone/zoning.cpp
CanEnterZone), on every route but a GM summon and the bind point. A zone the era opens but a player cannot enter is a
fault: hateplane kept PEQ's min_status 80. content/era/gm-only-zones.json lists the zones GM-only on purpose
("approved", the GM zone) and the faults known and waiting for their fix ("known": shown, not counted)."""
import argparse
import json
import os
import re
import sys

FILTER_MAX = 99  # an era of -1 (all expansions) opens every zone
DEFAULT_FILE = os.path.join(os.path.dirname(__file__), "..", "..", "content", "era", "gm-only-zones.json")
_ZONE = re.compile(r"[a-z0-9_]{1,32}")


def load(path: str = DEFAULT_FILE) -> dict:
    with open(path) as handle:
        return json.load(handle)


def _live(era) -> str:
    if not isinstance(era, int) or isinstance(era, bool) or not -1 <= era <= FILTER_MAX:
        raise ValueError(f"not an era: {era!r}")
    era = FILTER_MAX if era == -1 else era
    return f"version = 0 AND min_status > 0 AND (expansion <= {era} OR expansion = -1)"


def _names(zones) -> str:
    for zone in zones:
        if not _ZONE.fullmatch(zone):
            raise ValueError(f"not a zone short name: {zone!r}")
    return ", ".join(f"'{zone}'" for zone in sorted(zones))


def count_sql(era, approved: dict, known: dict) -> str:
    """How many zones live at era are GM-only, the approved and the known ones left out."""
    skip = set(approved) | set(known)
    return (f"SELECT COUNT(*) FROM zone WHERE {_live(era)}"
            + (f" AND short_name NOT IN ({_names(skip)})" if skip else ""))


def known_sql(era, known: dict) -> str:
    """The known faults still GM-only at era (each is shown as KNOWN FAIL)."""
    if not known:
        return "SELECT ''"
    return f"SELECT short_name FROM zone WHERE {_live(era)} AND short_name IN ({_names(known)}) ORDER BY short_name"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("count-sql", "known-sql", "approved", "reason"))
    parser.add_argument("--era", type=int)
    parser.add_argument("--file", default=DEFAULT_FILE)
    parser.add_argument("--zone")
    args = parser.parse_args(argv)
    data = load(args.file)
    approved, known = data.get("approved", {}), data.get("known", {})
    if args.command == "approved":
        print(len(approved))
    elif args.command == "reason":
        print(known.get(args.zone, ""))
    elif args.era is None:
        parser.error("--era is required")
    else:
        print((count_sql(args.era, approved, known) if args.command == "count-sql" else known_sql(args.era, known)) + ";")
    return 0


if __name__ == "__main__":
    sys.exit(main())
