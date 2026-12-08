"""v9.2 npc flags from vanilla and the parcels switch (DECISIONS 2026-11-13: 5431b7a, 2ad7f72, 41609b9).

The template base data (EMU-SOM-W emuww) lost npc_types flags vanilla .72 has, the way it lost the research books'
bagtype (records docs/superpowers/records/2026-11-13-npc-flags/). This step puts them back at every era run, in two
halves like the tradeskills step: restore_sql() before the pack files puts every value it wrote back to its original
and forgets it; apply_sql() last reloads the vanilla reference and fills the approved COLUMNS by id+name, only where
ours holds the column default (a value of ours is never overwritten). Every npc_types UPDATE skips a (row, column)
with an active Dais hand edit, and a hand-edited row keeps its original record.

The parcels switch (parallax_server.parcels, NULL = on, the owner's default) sets the rule
Parcel:EnableParcelMerchants and is_parcel_merchant on vanilla's 20 parcel merchants: by id+name, or, for one absent
by id+name, the single class-41 NPC of that name spawned in vanilla's zone ("matched by name+zone"). Off: the rule is
false and the flags stay at their originals.

Data (read-only from .72 peq, 2026-11-13): npcflags_data/vanilla-flags.csv = every npc_types row with a non-default
value in COLUMNS (npc_id, name, column, value); parcel-merchants.csv = is_parcel_merchant = 1 rows with their
spawn2 zone (npc_id, name, zone). parcel-zone-exceptions.csv = the coordinator's rulings on a same-name NPC of
ours in another zone (name, zone, allow|refuse, reason), shown in the parcels report.
"""

import csv
import os
import sys
from dataclasses import dataclass

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import handedits

DATA_DIR = os.path.join(os.path.dirname(__file__), "npcflags_data")
STEP = "npcflags"
# column -> the default ours holds where the template lost vanilla's value (only those are filled)
COLUMNS = {"ignore_despawn": 0, "findable": 0, "rare_spawn": 0, "stuck_behavior": 0, "skip_global_loot": 0,
           "underwater": 0, "unique_spawn_by_name": 0, "charm_min_dmg": 0, "charm_max_dmg": 0, "Avoidance": 0,
           "flymode": -1}
PARCEL = "is_parcel_merchant"
PARCEL_RULE = "Parcel:EnableParcelMerchants"
MERCHANT_CLASS = 41
RULESET = 1
PARCELS_ON = "COALESCE((SELECT parcels FROM parallax_server WHERE id = 1), 1) = 1"
CHUNK = 1000
BY_ZONE = "matched by name+zone"
BY_EXCEPTION = "name+zone exception"


@dataclass(frozen=True)
class Data:
    flags: tuple        # (npc_id, name, column, value) of vanilla .72
    parcels: tuple      # (npc_id, name, zone) of vanilla .72's parcel merchants
    exceptions: tuple = ()  # (name, our zone, 1 allow | 0 refuse, reason)


def _read(path: str) -> list[dict]:
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def load(directory: str = DATA_DIR) -> Data:
    flags, seen = [], set()
    for row in _read(os.path.join(directory, "vanilla-flags.csv")):
        flag = (int(row["npc_id"]), row["name"], row["column"], int(row["value"]))
        if flag[2] not in COLUMNS or flag[3] == COLUMNS[flag[2]] or flag[:3:2] in seen:
            raise ValueError(f"vanilla-flags.csv: bad or repeated row {flag}")
        seen.add(flag[:3:2])
        flags.append(flag)
    parcels = []
    for row in _read(os.path.join(directory, "parcel-merchants.csv")):
        parcel = (int(row["npc_id"]), row["name"], row["zone"])
        if not parcel[1] or not parcel[2]:
            raise ValueError(f"parcel-merchants.csv: row {parcel} lacks a name or zone")
        parcels.append(parcel)
    exceptions = []
    path = os.path.join(directory, "parcel-zone-exceptions.csv")
    names = {name for _, name, _ in parcels}
    for row in (_read(path) if os.path.exists(path) else []):
        if row["name"] not in names or not row["zone"] or row["decision"] not in ("allow", "refuse") \
                or not row["reason"]:
            raise ValueError(f"parcel-zone-exceptions.csv: bad row {row}")
        exceptions.append((row["name"], row["zone"], 1 if row["decision"] == "allow" else 0, row["reason"]))
    return Data(tuple(flags), tuple(parcels), tuple(exceptions))


def _guard(column: str, alias: str = "t") -> str:
    return handedits.guard("npc_types", ("id",), column, alias)


def _active_edit(alias: str = "o") -> str:
    """A hand edit of the original's own (npc, column)."""
    return (f"EXISTS (SELECT 1 FROM {handedits.ACTIVE} h WHERE h.table_name = 'npc_types' AND h.k1 = {alias}.npc_id "
            f"AND h.k2 = 0 AND h.k3 = 0 AND h.k4 = 0 AND h.k5 = 0 AND h.column_name = {alias}.column_name)")


def _all_columns() -> list[str]:
    return list(COLUMNS) + [PARCEL]


def restore_sql() -> str:
    """Put back every value this step wrote; forget the originals of rows without a hand edit."""
    lines = [f"UPDATE npc_types t JOIN parallax_npc_flag_originals o ON o.npc_id = t.id AND o.column_name = '{column}' "
             f"SET t.`{column}` = o.original{handedits.where('npc_types', ('id',), column)};"
             for column in _all_columns()]
    lines.append(f"DELETE o FROM parallax_npc_flag_originals o WHERE NOT {_active_edit()};")
    return "\n".join(lines) + "\n"


def _chunks(rows: tuple) -> list[tuple]:
    return [rows[start:start + CHUNK] for start in range(0, len(rows), CHUNK)]


def _reference_sql(data: Data) -> list[str]:
    lines = ["DELETE FROM parallax_npc_vanilla_flags;"]
    for chunk in _chunks(data.flags):
        values = ", ".join(f"({npc}, {sqlsafe.value(name)}, '{column}', {value})" for npc, name, column, value in chunk)
        lines.append(f"INSERT INTO parallax_npc_vanilla_flags (npc_id, name, column_name, value) VALUES {values};")
    lines.append("DELETE FROM parallax_parcel_merchants;")
    if data.parcels:
        values = ", ".join(f"({npc}, {sqlsafe.value(name)}, {sqlsafe.value(zone)})" for npc, name, zone in data.parcels)
        lines.append(f"INSERT INTO parallax_parcel_merchants (npc_id, name, zone) VALUES {values};")
    lines.append("DELETE FROM parallax_parcel_zone_exceptions;")
    if data.exceptions:
        values = ", ".join(f"({sqlsafe.value(name)}, {sqlsafe.value(zone)}, {allow}, {sqlsafe.value(reason)})"
                           for name, zone, allow, reason in data.exceptions)
        lines.append(f"INSERT INTO parallax_parcel_zone_exceptions (name, zone, allow, reason) VALUES {values};")
    return lines


def _vanilla(column: str) -> str:
    return (f"parallax_npc_vanilla_flags r ON r.npc_id = t.id AND r.column_name = '{column}' "
            "AND r.name = CAST(t.name AS BINARY)")


def _flags_sql() -> list[str]:
    lines = []
    for column, default in COLUMNS.items():
        lines.append(f"INSERT IGNORE INTO parallax_npc_flag_originals (npc_id, column_name, original, reason) "
                     f"SELECT t.id, '{column}', t.`{column}`, 'id+name' FROM npc_types t JOIN {_vanilla(column)} "
                     f"WHERE t.`{column}` = {default}{_guard(column)};")
        lines.append(f"UPDATE npc_types t JOIN parallax_npc_flag_originals o ON o.npc_id = t.id "
                     f"AND o.column_name = '{column}' JOIN {_vanilla(column)} SET t.`{column}` = r.value "
                     f"WHERE t.`{column}` = o.original{_guard(column)};")
    return lines


_BY_ID = "r.npc_id = t.id AND r.name = CAST(t.name AS BINARY)"
_ABSENT = "NOT EXISTS (SELECT 1 FROM npc_types x WHERE x.id = r.npc_id AND CAST(x.name AS BINARY) = r.name)"
_IN_ZONE = ("EXISTS (SELECT 1 FROM spawnentry se JOIN spawn2 s ON s.spawngroupID = se.spawngroupID "
            "WHERE se.npcID = t.id AND CAST(s.zone AS BINARY) = r.zone)")


def _parcels_sql() -> list[str]:
    rule = f"'{PARCEL_RULE}'"
    return [
        f"INSERT IGNORE INTO parallax_rule_originals (ruleset_id, rule_name, original) SELECT {RULESET}, {rule}, "
        f"(SELECT rule_value FROM rule_values WHERE ruleset_id = {RULESET} AND rule_name = {rule}) FROM DUAL;",
        f"INSERT INTO rule_values (ruleset_id, rule_name, rule_value, notes) VALUES ({RULESET}, {rule}, "
        f"IF({PARCELS_ON}, 'true', 'false'), '') ON DUPLICATE KEY UPDATE rule_value = VALUES(rule_value);",
        f"INSERT IGNORE INTO parallax_npc_flag_originals (npc_id, column_name, original, reason) "
        f"SELECT t.id, '{PARCEL}', t.`{PARCEL}`, 'id+name' FROM npc_types t JOIN parallax_parcel_merchants r ON {_BY_ID} "
        f"WHERE {PARCELS_ON} AND t.`{PARCEL}` = 0{_guard(PARCEL)};",
        # one NPC of the name, a merchant, spawned in vanilla's zone; none of these when the id+name row exists
        f"INSERT IGNORE INTO parallax_npc_flag_originals (npc_id, column_name, original, reason) "
        f"SELECT MIN(t.id), '{PARCEL}', MIN(t.`{PARCEL}`), '{BY_ZONE}' FROM parallax_parcel_merchants r "
        f"JOIN npc_types t ON CAST(t.name AS BINARY) = r.name AND t.class = {MERCHANT_CLASS} AND {_IN_ZONE} "
        f"WHERE {PARCELS_ON} AND {_ABSENT} GROUP BY r.npc_id "
        f"HAVING COUNT(DISTINCT t.id) = 1 AND MIN(t.`{PARCEL}`) = 0;",
        # an allowed zone exception: the one merchant of the name spawned in the ruled zone
        f"INSERT IGNORE INTO parallax_npc_flag_originals (npc_id, column_name, original, reason) "
        f"SELECT MIN(t.id), '{PARCEL}', MIN(t.`{PARCEL}`), '{BY_EXCEPTION}' FROM parallax_parcel_merchants r "
        f"JOIN parallax_parcel_zone_exceptions e ON e.name = r.name AND e.allow = 1 "
        f"JOIN npc_types t ON CAST(t.name AS BINARY) = r.name AND t.class = {MERCHANT_CLASS} AND EXISTS (SELECT 1 "
        f"FROM spawnentry se JOIN spawn2 s ON s.spawngroupID = se.spawngroupID WHERE se.npcID = t.id "
        f"AND CAST(s.zone AS BINARY) = e.zone) "
        f"WHERE {PARCELS_ON} AND {_ABSENT} GROUP BY r.npc_id, e.zone "
        f"HAVING COUNT(DISTINCT t.id) = 1 AND MIN(t.`{PARCEL}`) = 0;",
        f"UPDATE npc_types t JOIN parallax_npc_flag_originals o ON o.npc_id = t.id AND o.column_name = '{PARCEL}' "
        f"SET t.`{PARCEL}` = 1 WHERE {PARCELS_ON} AND t.`{PARCEL}` = o.original{_guard(PARCEL)};",
    ]


def apply_sql(data: Data) -> str:
    return "\n".join(_reference_sql(data) + _flags_sql() + _parcels_sql()) + "\n"


def check_sql(data: Data) -> str:
    """One count of problems (must be 0): reference not loaded, a vanilla value of COLUMNS still at our default on an
    id+name row, the rule not following the switch, a parcel merchant the switch flags not flagged (on), or a flag
    still recorded (off). Hand-edited rows are left out."""
    parts = [f"((SELECT COUNT(*) FROM parallax_npc_vanilla_flags) <> {len(data.flags)})",
             f"((SELECT COUNT(*) FROM parallax_parcel_merchants) <> {len(data.parcels)})"]
    for column, default in COLUMNS.items():
        parts.append(f"(SELECT COUNT(*) FROM npc_types t JOIN {_vanilla(column)} WHERE t.`{column}` = {default}"
                     f"{_guard(column)})")
    rule = f"'{PARCEL_RULE}'"
    parts.append(f"(SELECT COUNT(*) = 0 FROM rule_values WHERE ruleset_id = {RULESET} AND rule_name = {rule})")
    parts.append(f"(SELECT COUNT(*) FROM rule_values WHERE ruleset_id = {RULESET} AND rule_name = {rule} "
                 f"AND rule_value <> IF({PARCELS_ON}, 'true', 'false'))")
    parts.append(f"(SELECT COUNT(*) FROM npc_types t JOIN parallax_parcel_merchants r ON {_BY_ID} "
                 f"WHERE {PARCELS_ON} AND t.`{PARCEL}` <> 1{_guard(PARCEL)})")
    parts.append(f"(SELECT COUNT(*) FROM npc_types t JOIN parallax_npc_flag_originals o ON o.npc_id = t.id "
                 f"AND o.column_name = '{PARCEL}' WHERE t.`{PARCEL}` <> IF({PARCELS_ON}, 1, o.original){_guard(PARCEL)})")
    return "SELECT /* npcflags-check */ " + " + ".join(parts) + ";\n"


def counts_sql() -> str:
    """Read-only: values this step holds per column (column, count)."""
    return ("SELECT column_name, COUNT(*) FROM parallax_npc_flag_originals GROUP BY column_name "
            "ORDER BY column_name;\n")


def _flagged_by(reason: str) -> str:
    return (f"(SELECT MIN(o.npc_id) FROM parallax_npc_flag_originals o JOIN npc_types t ON t.id = o.npc_id "
            f"WHERE o.column_name = '{PARCEL}' AND o.reason = '{reason}' AND CAST(t.name AS BINARY) = r.name)")


def parcels_report_sql() -> str:
    """Read-only: each vanilla parcel merchant (vanilla id, name, how ours has it): id+name, name+zone <id>,
    name+zone exception <id>: <reason>, missing; exception refused: <reason>, or missing."""
    refused = ("(SELECT MIN(e.reason) FROM parallax_parcel_zone_exceptions e WHERE e.name = r.name AND e.allow = 0)")
    return (f"SELECT /* parcels-report */ r.npc_id, r.name, CASE "
            f"WHEN EXISTS (SELECT 1 FROM npc_types t WHERE {_BY_ID}) THEN 'id+name' "
            f"WHEN {_flagged_by(BY_ZONE)} IS NOT NULL THEN CONCAT('name+zone ', {_flagged_by(BY_ZONE)}) "
            f"WHEN {_flagged_by(BY_EXCEPTION)} IS NOT NULL THEN CONCAT('name+zone exception ', "
            f"{_flagged_by(BY_EXCEPTION)}, ': ', (SELECT MIN(e.reason) FROM parallax_parcel_zone_exceptions e "
            f"WHERE e.name = r.name AND e.allow = 1)) "
            f"WHEN {refused} IS NOT NULL THEN CONCAT('missing; exception refused: ', {refused}) "
            f"ELSE 'missing' END FROM parallax_parcel_merchants r ORDER BY r.npc_id;\n")


def undo_sql() -> str:
    """Put back every write of this step (rule included) and mark the step off (era runs skip it until `allow`)."""
    rule = (f"o.ruleset_id = v.ruleset_id AND o.rule_name = v.rule_name")
    return restore_sql() + "\n".join([
        f"UPDATE rule_values v JOIN parallax_rule_originals o ON {rule} SET v.rule_value = o.original "
        "WHERE o.original IS NOT NULL;",
        f"DELETE v FROM rule_values v JOIN parallax_rule_originals o ON {rule} WHERE o.original IS NULL;",
        f"DELETE FROM parallax_rule_originals WHERE rule_name = '{PARCEL_RULE}';",
        "DELETE FROM parallax_npc_flag_originals;",
        "DELETE FROM parallax_npc_vanilla_flags;",
        "DELETE FROM parallax_parcel_merchants;",
        "DELETE FROM parallax_parcel_zone_exceptions;",
        f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');",
    ]) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        if command == "restore-sql":
            sys.stdout.write(restore_sql())
        elif command == "apply-sql":
            sys.stdout.write(apply_sql(load(directory)))
        elif command == "check-sql":
            sys.stdout.write(check_sql(load(directory)))
        elif command == "undo-sql":
            sys.stdout.write(undo_sql())
        elif command == "counts-sql":
            sys.stdout.write(counts_sql())
        elif command == "parcels-report-sql":
            sys.stdout.write(parcels_report_sql())
        else:
            print("usage: python3 -m parallax_eqemu.eradata.npcflags restore-sql | apply-sql | check-sql | undo-sql | "
                  "counts-sql | parcels-report-sql  [--dir D]", file=sys.stderr)
            return 2
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"npcflags {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
