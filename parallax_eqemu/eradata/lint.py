"""Find broken references and dead zone lines; turn owner-approved findings into reversible cleanup SQL."""

import csv
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass

from parallax_eqemu import era
from parallax_eqemu.eradata import Query, as_int, literal

KEY_COLUMNS = {
    "spawnentry": ("spawngroupID", "npcID"),
    "spawn2": ("id",),
    "lootdrop_entries": ("lootdrop_id", "item_id"),
    "merchantlist": ("merchantid", "slot"),
    "starting_items": ("id",),
    "npc_types": ("id",),
    "doors": ("id",),
    "zone_points": ("id",),
    "grid": ("id", "zoneid"),
    "global_loot": ("id",),
}

# (table, check, SQL returning the key columns then one detail value, suggested action[: fix])
BROKEN = [
    ("spawnentry", "npc missing", "SELECT se.spawngroupID, se.npcID, se.npcID AS detail FROM {p}spawnentry se "
     "LEFT JOIN {p}npc_types n ON n.id = se.npcID WHERE n.id IS NULL", "delete"),
    ("spawn2", "spawngroup missing", "SELECT s.id, s.spawngroupID FROM {p}spawn2 s "
     "LEFT JOIN {p}spawngroup g ON g.id = s.spawngroupID WHERE g.id IS NULL", "delete"),
    ("spawn2", "path grid missing", "SELECT s.id, s.pathgrid FROM {p}spawn2 s "
     "JOIN {p}zone z ON z.short_name = s.zone AND z.version = 0 "
     "LEFT JOIN {p}grid g ON g.id = s.pathgrid AND g.zoneid = z.zoneidnumber "
     "WHERE s.pathgrid > 0 AND g.id IS NULL", "fix:pathgrid=0"),
    ("lootdrop_entries", "item missing", "SELECT le.lootdrop_id, le.item_id, le.item_id AS detail FROM {p}lootdrop_entries le "
     "LEFT JOIN {p}items i ON i.id = le.item_id WHERE i.id IS NULL", "delete"),
    ("merchantlist", "item missing", "SELECT m.merchantid, m.slot, m.item FROM {p}merchantlist m "
     "LEFT JOIN {p}items i ON i.id = m.item WHERE i.id IS NULL", "delete"),
    ("starting_items", "item missing", "SELECT si.id, si.item_id FROM {p}starting_items si "
     "LEFT JOIN {p}items i ON i.id = si.item_id WHERE i.id IS NULL", "delete"),
    ("npc_types", "loottable missing", "SELECT n.id, n.loottable_id FROM {p}npc_types n "
     "LEFT JOIN {p}loottable lt ON lt.id = n.loottable_id WHERE n.loottable_id > 0 AND lt.id IS NULL",
     "fix:loottable_id=0"),
    ("npc_types", "merchant list missing", "SELECT n.id, n.merchant_id FROM {p}npc_types n "
     "WHERE n.merchant_id > 0 AND NOT EXISTS (SELECT 1 FROM {p}merchantlist m WHERE m.merchantid = n.merchant_id)",
     "fix:merchant_id=0"),
    ("doors", "target zone missing", "SELECT d.id, d.dest_zone FROM {p}doors d "
     "LEFT JOIN {p}zone z ON z.short_name = d.dest_zone AND z.version = 0 "
     "WHERE d.dest_zone IS NOT NULL AND d.dest_zone NOT IN ('NONE', '') AND z.short_name IS NULL",
     "fix:dest_zone='NONE'"),
    ("zone_points", "target zone missing", "SELECT zp.id, zp.target_zone_id FROM {p}zone_points zp "
     "LEFT JOIN {p}zone z ON z.zoneidnumber = zp.target_zone_id AND z.version = 0 WHERE z.zoneidnumber IS NULL",
     "delete"),
    ("grid", "no waypoints", "SELECT g.id, g.zoneid, g.id AS detail FROM {p}grid g "
     "LEFT JOIN {p}grid_entries e ON e.gridid = g.id AND e.zoneid = g.zoneid WHERE e.gridid IS NULL", "delete"),
    ("global_loot", "loottable missing", "SELECT g.id, g.loottable_id FROM {p}global_loot g "
     "LEFT JOIN {p}loottable lt ON lt.id = g.loottable_id WHERE lt.id IS NULL", "keep"),
]

REVIEW_COLUMNS = ("table", "key", "check", "detail", "suggested", "action", "fix_set")
FIX_SET = re.compile(r"^[A-Za-z_]+=(-?\d+(\.\d+)?|'[A-Za-z0-9_ ]*')(,[A-Za-z_]+=(-?\d+(\.\d+)?|'[A-Za-z0-9_ ]*'))*$")


@dataclass(frozen=True)
class Finding:
    table: str
    key: str
    check: str
    detail: str
    suggested: str
    fix_set: str = ""


@dataclass(frozen=True)
class ReviewRow:
    table: str
    key: str
    check: str
    detail: str
    suggested: str
    action: str
    fix_set: str


def _key(table: str, values) -> str:
    return ";".join(f"{column}={as_int(value)}" for column, value in zip(KEY_COLUMNS[table], values))


def parse_key(table: str, key: str) -> dict[str, int]:
    if table not in KEY_COLUMNS:
        raise ValueError(f"cleanup does not handle table {table!r}")
    pairs = dict(part.split("=", 1) for part in key.split(";"))
    if tuple(pairs) != KEY_COLUMNS[table]:
        raise ValueError(f"bad key {key!r} for {table}")
    return {column: int(value) for column, value in pairs.items()}


def broken_references(query: Query, prefix: str = "somw.") -> list[Finding]:
    findings = []
    for table, check, sql, suggested in BROKEN:
        width = len(KEY_COLUMNS[table])
        action, _, fix_set = suggested.partition(":")
        for row in query(sql.format(p=prefix)):
            findings.append(Finding(table, _key(table, row[:width]), check, str(row[width]), action, fix_set))
    return findings


def broken_count_sql(prefix: str = "") -> str:
    parts = [f"(SELECT COUNT(*) FROM ({sql.format(p=prefix)}) broken)" for _, _, sql, _ in BROKEN]
    return "SELECT " + " + ".join(parts)


def duplicate_zone_points(query: Query, prefix: str = "somw.") -> list[Finding]:
    rows = query(f"SELECT a.id, MIN(b.id), a.zone, a.number FROM {prefix}zone_points a "
                 f"JOIN {prefix}zone_points b ON b.zone = a.zone AND b.version = a.version AND b.number = a.number "
                 f"AND b.id < a.id GROUP BY a.id, a.zone, a.number ORDER BY a.id")
    return [Finding("zone_points", f"id={as_int(row[0])}", "duplicate zone point",
                    f"{row[2]} #{as_int(row[3])} duplicates id {as_int(row[1])}", "review") for row in rows]


def dead_triggers(query: Query, client_points: dict[str, set[int] | None],
                  prefix: str = "somw.") -> tuple[list[Finding], list[str]]:
    expansions = {as_int(row[0]): as_int(row[1]) for row in
                  query(f"SELECT zoneidnumber, expansion FROM {prefix}zone WHERE version = 0")}
    rows = query(f"SELECT id, zone, number, target_zone_id FROM {prefix}zone_points "
                 f"WHERE version = 0 AND x = 0 AND y = 0 AND z = 0 ORDER BY zone, number")
    findings, unchecked = [], set()
    for point_id, zone, number, target in rows:
        points = client_points.get(zone)
        if points is None:
            unchecked.add(zone)
            continue
        if as_int(number) in points:
            continue
        target_era = expansions.get(as_int(target))
        later = target_era is None or target_era > era.LAST_ERA
        findings.append(Finding("zone_points", f"id={as_int(point_id)}", "dead trigger",
                                f"{zone} #{as_int(number)} -> zone {as_int(target)}", "delete" if later else "keep"))
    return findings, sorted(unchecked)


def merge_review(findings: list[Finding], previous: list[ReviewRow]) -> list[ReviewRow]:
    decided = {(row.table, row.key, row.check): row for row in previous}
    merged = []
    for finding in findings:
        old = decided.get((finding.table, finding.key, finding.check))
        action = old.action if old else ""
        fix_set = old.fix_set if old and old.fix_set else finding.fix_set
        merged.append(ReviewRow(finding.table, finding.key, finding.check, finding.detail, finding.suggested,
                                action, fix_set))
    return merged


def write_review(path: str, rows: list[ReviewRow]) -> None:
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(REVIEW_COLUMNS)
        for row in rows:
            writer.writerow([row.table, row.key, row.check, row.detail, row.suggested, row.action, row.fix_set])


def read_review(path: str) -> list[ReviewRow]:
    with open(path, newline="") as handle:
        reader = csv.DictReader(handle)
        return [ReviewRow(*(entry[column] for column in REVIEW_COLUMNS)) for entry in reader]


def _where(key: dict[str, int]) -> str:
    return " AND ".join(f"{column} = {value}" for column, value in key.items())


def _approved_fix(rows: list[ReviewRow], table: str, check: str) -> str | None:
    fixes = {row.fix_set for row in rows if (row.table, row.check, row.action) == (table, check, "fix")}
    if len(fixes) > 1:
        raise ValueError(f"cannot cascade {table} '{check}': the approved fixes differ ({sorted(fixes)})")
    return fixes.pop() if fixes else None


def cascade_rows(rows: list[ReviewRow], query: Query, prefix: str = "somw.") -> list[ReviewRow]:
    """Rows the approved deletes strand: spawn points on a deleted grid, merchants whose stock is all deleted.

    They get the same fix the owner approved for that check, so the cleaned database has no new broken references.
    """
    extra = []
    reviewed = {(row.table, row.key) for row in rows}
    grids = [parse_key("grid", row.key) for row in rows if (row.table, row.action) == ("grid", "delete")]
    fix = _approved_fix(rows, "spawn2", "path grid missing")
    if grids and fix:
        pairs = ", ".join(f"({g['id']}, {g['zoneid']})" for g in grids)
        for spawn_id, grid_id in query(f"SELECT s.id, s.pathgrid FROM {prefix}spawn2 s JOIN {prefix}zone z ON z.short_name = s.zone "
                                 f"AND z.version = 0 WHERE s.pathgrid > 0 AND (s.pathgrid, z.zoneidnumber) IN ({pairs}) "
                                 f"ORDER BY s.id"):
            key = f"id={as_int(spawn_id)}"
            if ("spawn2", key) not in reviewed:
                extra.append(ReviewRow("spawn2", key, "path grid removed with its grid", f"grid {as_int(grid_id)}", "fix", "fix", fix))
    stock = [parse_key("merchantlist", row.key) for row in rows if (row.table, row.action) == ("merchantlist", "delete")]
    fix = _approved_fix(rows, "npc_types", "merchant list missing")
    if stock and fix:
        pairs = ", ".join(f"({m['merchantid']}, {m['slot']})" for m in stock)
        merchants = ", ".join(sorted({str(m["merchantid"]) for m in stock}))
        for npc_id, merchant_id in query(f"SELECT n.id, n.merchant_id FROM {prefix}npc_types n WHERE n.merchant_id IN ({merchants}) AND NOT EXISTS "
                               f"(SELECT 1 FROM {prefix}merchantlist m WHERE m.merchantid = n.merchant_id "
                               f"AND (m.merchantid, m.slot) NOT IN ({pairs})) ORDER BY n.id"):
            key = f"id={as_int(npc_id)}"
            if ("npc_types", key) not in reviewed:
                extra.append(ReviewRow("npc_types", key, "merchant stock removed", f"merchant {as_int(merchant_id)}", "fix", "fix", fix))
    return extra


def cleanup_sql(rows: list[ReviewRow], fetch_row: Callable[[str, dict[str, int]], dict | None],
                version: str) -> tuple[str, int]:
    lines, saved = ["-- Era pack layer (a): owner-approved cleanup. Each row is saved before it changes."], 0
    for row in rows:
        if row.action not in ("delete", "fix"):
            continue
        key = parse_key(row.table, row.key)
        if row.action == "fix" and not FIX_SET.match(row.fix_set):
            raise ValueError(f"unsafe fix_set {row.fix_set!r} for {row.table} {row.key}")
        original = fetch_row(row.table, key)
        if original is None:
            continue
        columns = ", ".join(original)
        values = ", ".join(literal(value) for value in original.values())
        restore = f"REPLACE INTO {row.table} ({columns}) VALUES ({values});"
        lines.append("INSERT IGNORE INTO parallax_removed_rows (table_name, row_key, pack_version, reason, restore_sql) "
                     f"VALUES ('{row.table}', '{row.key}', '{version}', {literal(row.check)}, {literal(restore)});")
        if row.action == "delete":
            lines.append(f"DELETE FROM {row.table} WHERE {_where(key)};")
        else:
            lines.append(f"UPDATE {row.table} SET {row.fix_set} WHERE {_where(key)};")
        saved += 1
    return "\n".join(lines) + "\n", saved


def cleanup_check_sql(rows: list[ReviewRow]) -> str:
    """Rows still present, and rows saved, counted by this pack's own (table_name, row_key) keys.

    A row first saved by an older pack keeps its old pack_version (INSERT IGNORE), so it still counts.
    """
    present = [f"(SELECT COUNT(*) FROM {row.table} WHERE {_where(parse_key(row.table, row.key))})"
               for row in rows if row.action == "delete"]
    still_there = " + ".join(present) if present else "0"
    keys = sorted({(row.table, row.key) for row in rows if row.action in ("delete", "fix")
                   and parse_key(row.table, row.key)})
    if keys:
        match = " OR ".join(f"(table_name = '{table}' AND row_key = '{key}')" for table, key in keys)
        saved = f"(SELECT COUNT(*) FROM parallax_removed_rows WHERE {match})"
    else:
        saved = "0"
    return f"SELECT {still_there}, {saved};\n"


def main(argv: list[str] | None = None) -> int:
    command = (argv if argv is not None else sys.argv[1:])[:1]
    if command != ["broken-count-sql"]:
        print("usage: python3 -m parallax_eqemu.eradata.lint broken-count-sql", file=sys.stderr)
        return 2
    sys.stdout.write(broken_count_sql() + ";\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
