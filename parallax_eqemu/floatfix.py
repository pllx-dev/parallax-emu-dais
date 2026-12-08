"""Float-exact dumps (design docs/superpowers/specs/2026-10-24-float-exact-backups-design.md).

mysqldump writes FLOAT columns with 6 significant digits, so a reload changes their low bits. A float fix is one
guarded UPDATE per row whose FLOAT values the dump does not carry exactly: it sets those columns to
CAST(c AS DOUBLE) (exact for a float; -0e0 for negative zero), keyed by the primary key or a unique NOT NULL key,
and only while each column still holds the value the dump wrote. A table with neither (ToB's undo-record tables on
.81, 2026-11-16) matches a row on every other column, null-safe, one row per UPDATE (LIMIT 1), so equal rows each
get their own value. A row that changed between the dump and the fix
keeps the dump's value, so a restore is always one snapshot. Only SELECTs run against the source.

    python3 -m parallax_eqemu.floatfix make --db DB --dump FILE     # the fix for FILE, on stdout
"""
import argparse
import hashlib
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

METADATA_SQL = (
    "SELECT 'F', table_name, column_name FROM information_schema.columns "
    "WHERE table_schema = DATABASE() AND data_type = 'float';\n"
    "SELECT 'K', s.table_name, s.index_name, s.column_name, s.seq_in_index, c.is_nullable "
    "FROM information_schema.statistics s JOIN information_schema.columns c ON c.table_schema = s.table_schema "
    "AND c.table_name = s.table_name AND c.column_name = s.column_name "
    "WHERE s.table_schema = DATABASE() AND s.non_unique = 0;\n"
    "SELECT 'C', table_name, column_name FROM information_schema.columns "
    "WHERE table_schema = DATABASE() AND data_type <> 'float' AND table_name IN (SELECT table_name FROM "
    "information_schema.columns WHERE table_schema = DATABASE() AND data_type = 'float') "
    "ORDER BY table_name, ordinal_position;\n")
HEADER = "-- parallax-floatfix v1 dump-sha256 "
COUNTER = "@parallax_floatfix_rows"
IDENT = re.compile(r"^[A-Za-z0-9_]+$")


@dataclass(frozen=True)
class Table:
    name: str
    floats: tuple[str, ...]
    key: tuple[str, ...]
    keyless: bool = False       # key is then every other column, matched null-safe, LIMIT 1


def _ident(name: str) -> str:
    if not IDENT.match(name):
        raise ValueError(f"unexpected identifier {name!r}")
    return name


def tables(metadata_text: str) -> list[Table]:
    """The tables with FLOAT columns and the key each fix keys on (keyless: every other column)."""
    floats: dict[str, list[str]] = {}
    others: dict[str, list[str]] = {}
    indexes: dict[str, dict[str, list[tuple[int, str, str]]]] = {}
    for line in metadata_text.splitlines():
        fields = line.split("\t")
        if fields[0] == "F" and len(fields) == 3:
            floats.setdefault(_ident(fields[1]), []).append(_ident(fields[2]))
        elif fields[0] == "K" and len(fields) == 6:
            table, index, column, seq, nullable = fields[1:]
            indexes.setdefault(table, {}).setdefault(index, []).append((int(seq), _ident(column), nullable))
        elif fields[0] == "C" and len(fields) == 3:
            others.setdefault(_ident(fields[1]), []).append(_ident(fields[2]))
    found = []
    for name in sorted(floats):
        candidates = {index: [c for _, c, _ in sorted(cols)] for index, cols in indexes.get(name, {}).items()
                      if all(nullable == "NO" for _, _, nullable in cols)}
        if "PRIMARY" in candidates:
            key = candidates["PRIMARY"]
        elif candidates:
            key = candidates[min(candidates, key=lambda index: (len(candidates[index]), index))]
        else:
            found.append(Table(name, tuple(floats[name]), tuple(others.get(name, [])), keyless=True))
            continue
        found.append(Table(name, tuple(floats[name]), tuple(key)))
    return found


def _exact(column: str) -> str:
    return f"IF(CAST(`{column}` AS CHAR) = '-0', '-0e0', IFNULL(CAST(CAST(`{column}` AS DOUBLE) AS CHAR), 'NULL'))"


def _rounds(column: str) -> str:
    return f"(NOT (`{column}` <=> CAST(CAST(`{column}` AS CHAR) AS FLOAT)) OR CAST(`{column}` AS CHAR) <=> '-0')"


def generator_sql(found: list[Table]) -> str:
    """One SELECT per table; run on the source, each prints the fix's lines for that table."""
    statements = []
    for table in found:
        sets = ", ".join(f"CONCAT('`{c}` = ', {_exact(c)})" for c in table.floats)
        match = "<=>" if table.keyless else "="
        keys = [f"CONCAT('`{k}` {match} ', QUOTE(`{k}`))" for k in table.key]
        limit = " LIMIT 1" if table.keyless else ""
        guards = [f"CONCAT('`{c}` <=> CAST(', QUOTE(CAST(`{c}` AS CHAR)), ' AS FLOAT)')" for c in table.floats]
        statements.append(
            f"SELECT CONCAT('UPDATE `{table.name}` SET ', CONCAT_WS(', ', {sets}), ' WHERE ', "
            f"CONCAT_WS(' AND ', {', '.join(keys + guards)}), '{limit}; SET {COUNTER} = {COUNTER} + ROW_COUNT();') "
            f"FROM `{table.name}` WHERE {' OR '.join(_rounds(c) for c in table.floats)};\n")
    return "".join(statements)


def framed(lines: list[str], dump_sha256: str | None) -> str:
    body = "".join(f"{line}\n" for line in lines)
    return (f"{HEADER}{dump_sha256 or 'pipe'}\nSET {COUNTER} = 0;\n{body}"
            f"SELECT 'floatfix rows matched', {COUNTER}, 'of', {len(lines)};\n")


def header_sha(first_line: str) -> str | None:
    if not first_line.startswith(HEADER):
        return None
    sha = first_line[len(HEADER):].strip()
    return sha if re.fullmatch(r"[0-9a-f]{64}", sha) else None


def make(run_sql: Callable[[str], str], dump_sha256: str | None) -> str:
    found = tables(run_sql(METADATA_SQL))
    lines = [line for line in run_sql(generator_sql(found)).splitlines() if line.strip()] if found else []
    return framed(lines, dump_sha256)


def copy_exact(source_run: Callable[[str], str], target_run: Callable[[str], subprocess.CompletedProcess]) -> str:
    """After `mysqldump | mysql copy`: the fix from the source, loaded into the copy; the matched line."""
    done = target_run(make(source_run, None))
    if done.returncode:
        raise RuntimeError(f"float fix did not load: {(done.stderr or done.stdout or '').strip()[-300:]}")
    matched = [line for line in (done.stdout or "").splitlines() if line.startswith("floatfix rows matched")]
    return " ".join(matched[-1].split("\t")) if matched else ""


def copy_hosts(source_host, source_db: str, target_host, target_db: str) -> str:
    """copy_exact between two remote.Host-like objects (run_input): SELECTs on the source, the fix into the copy."""
    return copy_exact(
        lambda sql: source_host.run_input(f"mysql -N --batch --raw {_ident(source_db)}", sql, check=True).stdout,
        lambda text: target_host.run_input(f"mysql -N {_ident(target_db)}", text))


def _mysql(db: str) -> Callable[[str], str]:
    def run(sql: str) -> str:
        return subprocess.run(["mysql", "-N", "--batch", "--raw", db], input=sql, capture_output=True, text=True,
                              check=True).stdout
    return run


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="floatfix")
    sub = parser.add_subparsers(dest="command", required=True)
    made = sub.add_parser("make")
    made.add_argument("--db", required=True)
    made.add_argument("--dump", required=True)
    args = parser.parse_args(argv)
    with open(args.dump, "rb") as handle:
        sha = hashlib.sha256(handle.read()).hexdigest()
    sys.stdout.write(make(_mysql(_ident(args.db)), sha))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
