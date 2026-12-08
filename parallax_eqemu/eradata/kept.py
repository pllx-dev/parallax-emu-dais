"""Rows a source-of-truth rule keeps must be live in game, not only kept (coordinator, DECISIONS 8ee30b6).

A zone whose audit rule is "keep ours" matched by zone alone (pom-ours-is-source-of-truth) keeps its rows, but EQEmu
still loads each row through its content filter (common/repositories/criteria/content_filter_criteria.h:17-67):
min_expansion <= era or -1, max_expansion >= era or -1 (era -1, all expansions, compares as EXPANSION_FILTER_MAX
99), content_flags empty or one of them enabled, content_flags_disabled empty or one of them disabled. This module
writes the SQL that finds kept rows the filter leaves out; content/era/source-of-truth.json lists the zones (kept equal
to the audit rules by tests/test_kept_filter.py) and the rows approved to stay hidden, each with its reason."""
import argparse
import json
import os
import re
import sys

FILTER_MAX = 99  # common/content/world_content_service.h:21 EXPANSION_FILTER_MAX
DEFAULT_FILE = os.path.join(os.path.dirname(__file__), "..", "..", "content", "era", "source-of-truth.json")
_ZONE = re.compile(r"[a-z0-9_]{1,32}")

# table -> (key expression, how the row finds its zone); t is the row, s its spawn point for spawnentry
TABLES = {
    "traps": ("t.id", "t.zone IN ({zones})"),
    "spawn2": ("t.id", "t.zone IN ({zones})"),
    "spawnentry": ("CONCAT(t.spawngroupID, ':', t.npcID)", "s.zone IN ({zones})"),
    "doors": ("t.id", "t.zone IN ({zones})"),
    "zone_points": ("t.id", "t.zone IN ({zones})"),
    "ground_spawns": ("t.id", "t.zoneid IN ({ids})"),
    "object": ("t.id", "t.zoneid IN ({ids})"),
    "forage": ("t.id", "t.zoneid IN ({ids})"),
    "fishing": ("t.id", "t.zoneid IN ({ids})"),
}


def source_zones(rules: list[dict]) -> list[str]:
    """Zones whose audit rule keeps ours and matches by zone alone, sorted."""
    zones = set()
    for rule in rules:
        if rule.get("decision") == "keep ours" and set(rule.get("match", {})) == {"zone"}:
            zones.update(rule["match"]["zone"])
    return sorted(zones)


def load(path: str = DEFAULT_FILE) -> dict:
    with open(path) as handle:
        return json.load(handle)


def live_sql(era: int) -> str:
    """EQEmu's content filter on row t at era (0 to FILTER_MAX): true when the row loads."""
    return (f"(t.min_expansion <= {era} OR t.min_expansion = -1) AND (t.max_expansion >= {era} OR t.max_expansion = -1)"
            " AND (COALESCE(t.content_flags, '') = '' OR EXISTS (SELECT 1 FROM content_flags f WHERE f.enabled = 1"
            " AND FIND_IN_SET(f.flag_name, t.content_flags)))"
            " AND (COALESCE(t.content_flags_disabled, '') = '' OR EXISTS (SELECT 1 FROM content_flags f"
            " WHERE f.enabled = 0 AND FIND_IN_SET(f.flag_name, t.content_flags_disabled)))")


def _hidden(era: int) -> str:
    return f"NOT ({live_sql(era)})"


def hidden_sql(zones: list[str], era, approved: list[dict], listing: bool = False) -> str:
    """SELECT COUNT(*) (or, listing, the table and key of each row) of rows in the zones the filter hides at era,
    leaving out the approved ones."""
    if not isinstance(era, int) or isinstance(era, bool) or not -1 <= era <= FILTER_MAX:
        raise ValueError(f"not an era: {era!r}")
    for zone in zones:
        if not _ZONE.fullmatch(zone):
            raise ValueError(f"not a zone short name: {zone!r}")
    if not zones:
        return "SELECT 0"
    era = FILTER_MAX if era == -1 else era
    names = ", ".join(f"'{zone}'" for zone in zones)
    ids = f"SELECT zoneidnumber FROM zone WHERE short_name IN ({names})"
    parts = []
    for table, (key, where) in TABLES.items():
        join = " JOIN spawn2 s ON s.spawngroupID = t.spawngroupID" if table == "spawnentry" else ""
        parts.append(f"SELECT DISTINCT '{table}' AS tbl, {key} AS k FROM `{table}` t{join} "
                     f"WHERE {where.format(zones=names, ids=ids)} AND {_hidden(era)}")
    keys = sorted(f"{row['table']}:{row['key']}" for row in approved)
    for entry in keys:
        if not re.fullmatch(r"[a-z_0-9]+:[0-9]+(:[0-9]+)?", entry):
            raise ValueError(f"not an approved row: {entry!r}")
    skip = (" WHERE CONCAT(h.tbl, ':', h.k) NOT IN (" + ", ".join(f"'{entry}'" for entry in keys) + ")") if keys else ""
    head = "SELECT h.tbl, h.k FROM (" if listing else "SELECT COUNT(*) FROM ("
    return head + " UNION ALL ".join(parts) + ") h" + skip + (" ORDER BY h.tbl, h.k" if listing else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("count-sql", "list-sql", "approved"))
    parser.add_argument("--era", type=int)
    parser.add_argument("--file", default=DEFAULT_FILE)
    args = parser.parse_args(argv)
    data = load(args.file)
    if args.command == "approved":
        print(len(data["approved"]))
        return 0
    if args.era is None:
        parser.error("--era is required")
    print(hidden_sql(data["zones"], args.era, data["approved"], listing=args.command == "list-sql") + ";")
    return 0


if __name__ == "__main__":
    sys.exit(main())
