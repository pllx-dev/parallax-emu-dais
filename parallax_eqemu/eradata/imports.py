"""The shared import engine of the every-run era steps that add vanilla rows once (revamps, ldon; plan
docs/superpowers/plans/2026-11-17-ldon-adventures-plan.md task 1). Moved out of revamps.py unchanged.

A step is an ImportStep config:
- Its rows (data_file, made by its extractor and settled against ours by deploy/import_extract.settle) go in once,
  under a key that was free, recorded in <prefix>_added; only undo takes them out. The data's keys are reloaded every
  run into <prefix>_keys for the check.
- The added items' eras (item_eras, revamps_items' CSV) go into parallax_item_eras after the pack reloads it; rows of
  the TAGGED tables carry their gate, recorded as their own tag original so the pack's stale-tag check accepts it.
- The step's zone rows get min_expansion = the zone's era (zone_versions None: version 0 only; "all": every
  version), their values before the step kept once in <prefix>_originals; the restore half (before the pack) puts
  them back. A Dais hand edit wins. A step with no zones (zones {}) writes and keeps no zone row.
"""

import gzip
import json
import os
from dataclasses import dataclass

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import handedits, revamps_items

KEYS = ("k1", "k2", "k3")
CHUNK = 500
_ZONE_GUARDS = handedits.guard("zone", ("id",), "min_expansion") + handedits.guard("zone", ("id",), "max_expansion")


@dataclass(frozen=True)
class ImportStep:
    step: str                 # the step's name (parallax_steps_on/off, the SQL comments)
    prefix: str               # its tables: <prefix>_added, _keys, _originals, _stage_<table>
    data_dir: str
    data_file: str            # .json or .json.gz
    item_eras: str            # the CSV beside it
    zones: dict               # short_name -> the era its zone rows get
    version: object           # the data block's "version" (load refuses another)
    zone_versions: object     # None: the zones' version-0 rows only; "all": every version
    row_keys: dict            # table -> key columns, parents first (deletes run in reverse)
    named: dict               # table -> name column: same key and name on a server is the same row, not a clash
    tagged: dict              # table -> tag key columns (items.TAG_TABLES among the step's tables)
    extra: tuple = ()         # other top-level keys of the data block load passes through (ldon: "templates")


def load(cfg: ImportStep, directory: str | None = None) -> dict:
    """{"tables": {table: {"columns", "rows"}}, "item_eras": {item: era or None}}."""
    directory = directory or cfg.data_dir
    path = os.path.join(directory, cfg.data_file)
    opener = gzip.open if cfg.data_file.endswith(".gz") else open
    with opener(path, "rt") as handle:
        block = json.load(handle)
    if sorted(block.get("zones", [])) != sorted(cfg.zones) or block.get("version") != cfg.version:
        raise ValueError(f"{cfg.data_file}: zones {block.get('zones')} version {block.get('version')} are not the "
                         "step's")
    unknown = set(block["tables"]) - set(cfg.row_keys)
    if unknown:
        raise ValueError(f"{cfg.data_file}: unknown table(s) {sorted(unknown)}")
    with open(os.path.join(directory, cfg.item_eras)) as handle:
        eras = revamps_items.eras_of(revamps_items.from_csv(handle.read()))
    items = block["tables"].get("items", {"columns": ["id"], "rows": []})
    undated = sorted({row[items["columns"].index("id")] for row in items["rows"]} - set(eras))
    if undated:
        raise ValueError(f"{cfg.item_eras}: no era for imported item(s) {undated[:10]} (run the extractor's date)")
    loaded = {"tables": block["tables"], "item_eras": eras}
    for key in cfg.extra:
        if key not in block:
            raise ValueError(f"{cfg.data_file}: no {key!r}")
        loaded[key] = block[key]
    return loaded


def _stage(cfg: ImportStep, table: str) -> str:
    return f"{cfg.prefix}_stage_{table}"


def _padded(columns, alias: str) -> str:
    """The key columns as k1..k3 (0 for the unused ones)."""
    parts = [f"{alias}.`{column}`" for column in columns]
    return ", ".join(parts + ["0"] * (len(KEYS) - len(parts)))


def _on_added(cfg: ImportStep, table: str, alias: str) -> str:
    columns = cfg.row_keys[table]
    parts = [f"a.table_name = '{table}'"]
    for index, key in enumerate(KEYS):
        parts.append(f"a.{key} = {alias}.`{columns[index]}`" if index < len(columns) else f"a.{key} = 0")
    return " AND ".join(parts)


def _values(rows: list[list]) -> list[str]:
    return ["(" + ", ".join(sqlsafe.value(v) for v in row) + ")" for row in rows]


def _rows_sql(cfg: ImportStep, table: str, block: dict) -> list[str]:
    columns = block["columns"]
    names = ", ".join(f"`{column}`" for column in columns)
    picked = ", ".join(f"s.`{column}`" for column in columns)
    stage = _stage(cfg, table)
    key = cfg.row_keys[table]
    added = f"{cfg.prefix}_added"
    free = " AND ".join(f"x.`{column}` = s.`{column}`" for column in key)
    lines = [f"DROP TEMPORARY TABLE IF EXISTS {stage};", f"CREATE TEMPORARY TABLE {stage} LIKE {table};"]
    values = _values(block["rows"])
    for start in range(0, len(values), CHUNK):
        lines.append(f"INSERT INTO {stage} ({names}) VALUES {', '.join(values[start:start + CHUNK])};")
    lines.append(f"INSERT IGNORE INTO {added} (table_name, {', '.join(KEYS)}) SELECT '{table}', "
                 f"{_padded(key, 's')} FROM {stage} s WHERE NOT EXISTS (SELECT 1 FROM {table} x WHERE {free});")
    lines.append(f"INSERT IGNORE INTO {table} ({names}) SELECT {picked} FROM {stage} s JOIN {added} a "
                 f"ON {_on_added(cfg, table, 's')};")
    if table in cfg.tagged:
        # a gated row's own value is its "template original", so the pack's stale-tag check accepts it; taken from
        # the data, never the live row (a category switch may have tagged that since)
        lines.append("INSERT IGNORE INTO parallax_tag_originals (table_name, k1, k2, k3, k4, k5, min_expansion) "
                     f"SELECT '{table}', {_padded(cfg.tagged[table], 's')}, 0, 0, s.min_expansion FROM {stage} s JOIN "
                     f"{added} a ON {_on_added(cfg, table, 's')} WHERE s.min_expansion <> -1;")
    lines.append(f"DROP TEMPORARY TABLE {stage};")
    return lines


def _keys_sql(cfg: ImportStep, tables: dict) -> list[str]:
    """The data's keys (and names, for named tables), reloaded every run, for check_sql."""
    keys = []
    for table in cfg.row_keys:
        if table in tables:
            columns = tables[table]["columns"]
            for row in tables[table]["rows"]:
                key = [int(row[columns.index(column)]) for column in cfg.row_keys[table]]
                name = sqlsafe.value(row[columns.index(cfg.named[table])]) if table in cfg.named else "NULL"
                keys.append(f"('{table}', {', '.join(str(v) for v in key + [0] * (len(KEYS) - len(key)))}, {name})")
    lines = [f"DELETE FROM {cfg.prefix}_keys;"]
    for start in range(0, len(keys), CHUNK):
        lines.append(f"INSERT IGNORE INTO {cfg.prefix}_keys (table_name, k1, k2, k3, name) VALUES "
                     f"{', '.join(keys[start:start + CHUNK])};")
    return lines


def _eras_sql(cfg: ImportStep, eras: dict) -> list[str]:
    rows = [f"({item}, {era})" for item, era in sorted(eras.items()) if era is not None]
    stage = _stage(cfg, "eras")
    lines = [f"DROP TEMPORARY TABLE IF EXISTS {stage};",
             f"CREATE TEMPORARY TABLE {stage} (item_id INT NOT NULL PRIMARY KEY, era INT NOT NULL);"]
    for start in range(0, len(rows), CHUNK):
        lines.append(f"INSERT INTO {stage} (item_id, era) VALUES {', '.join(rows[start:start + CHUNK])};")
    lines.append(f"INSERT INTO parallax_item_eras (item_id, era) SELECT s.item_id, s.era FROM {stage} s JOIN "
                 f"{cfg.prefix}_added a ON a.table_name = 'items' AND a.k1 = s.item_id ON DUPLICATE KEY UPDATE "
                 "era = VALUES(era);")
    lines.append(f"DROP TEMPORARY TABLE {stage};")
    return lines


def _zone_list(cfg: ImportStep) -> str:
    return ", ".join(f"'{zone}'" for zone in cfg.zones)


def _zone_era(cfg: ImportStep) -> str:
    return "CASE t.short_name " + " ".join(f"WHEN '{zone}' THEN {era}" for zone, era in cfg.zones.items()) + " END"


def _zone_rows(cfg: ImportStep, alias: str = "t") -> str:
    """The step's zone rows (by short name, and version 0 unless zone_versions is "all")."""
    version = "" if cfg.zone_versions == "all" else f"{alias}.version = 0 AND "
    return f"{version}{alias}.short_name IN ({_zone_list(cfg)})"


def zones_sql(cfg: ImportStep) -> list[str]:
    if not cfg.zones:
        return []
    return [
        f"INSERT IGNORE INTO {cfg.prefix}_originals (zone_id, short_name, version, min_expansion, max_expansion) "
        f"SELECT t.id, t.short_name, t.version, t.min_expansion, t.max_expansion FROM zone t WHERE {_zone_rows(cfg)};",
        f"UPDATE zone t SET t.min_expansion = {_zone_era(cfg)} WHERE {_zone_rows(cfg)}"
        f"{handedits.guard('zone', ('id',), 'min_expansion')};",
    ]


def apply_sql(cfg: ImportStep, data: dict) -> str:
    tables = data["tables"]
    lines = _keys_sql(cfg, tables)
    for table in cfg.row_keys:
        if table in tables:
            lines += _rows_sql(cfg, table, tables[table])
    lines += _eras_sql(cfg, data["item_eras"]) + zones_sql(cfg)
    return "\n".join(lines) + "\n"


def restore_sql(cfg: ImportStep) -> str:
    """Before the pack: the zone rows' values from before the step (the rows stay; they were added once)."""
    if not cfg.zones:
        return ""
    return (f"UPDATE zone t JOIN {cfg.prefix}_originals o ON o.zone_id = t.id SET t.min_expansion = "
            f"o.min_expansion, t.max_expansion = o.max_expansion WHERE 1{_ZONE_GUARDS};\n")


def check_parts(cfg: ImportStep, data: dict) -> list[str]:
    """Counts of problems (each must be 0): the key list not loaded; a data key this server held for another row
    (never recorded, and not the same named row); a recorded row missing; a zone row not at its era (a hand edit is
    in place by definition)."""
    total = sum(len(block["rows"]) for table, block in data["tables"].items() if table in cfg.row_keys)
    keys, added = f"{cfg.prefix}_keys", f"{cfg.prefix}_added"
    same = " OR ".join(f"(k.table_name = '{table}' AND EXISTS (SELECT 1 FROM {table} x WHERE x.id = k.k1 AND "
                       f"x.`{column}` = k.name))" for table, column in cfg.named.items()) or "FALSE"   # no named tables
    parts = [f"((SELECT COUNT(*) FROM {keys}) <> {total})",
             f"(SELECT COUNT(*) FROM {keys} k WHERE NOT EXISTS (SELECT 1 FROM {added} a "
             f"WHERE a.table_name = k.table_name AND a.k1 = k.k1 AND a.k2 = k.k2 AND a.k3 = k.k3) AND NOT ({same}))"]
    for table, columns in cfg.row_keys.items():
        match = " AND ".join(f"x.`{column}` = k.{key}" for column, key in zip(columns, KEYS))
        parts.append(f"(SELECT COUNT(*) FROM {keys} k WHERE k.table_name = '{table}' AND NOT EXISTS "
                     f"(SELECT 1 FROM {table} x WHERE {match}))")
    if not cfg.zones:
        parts.append("0")
        return parts
    edited = handedits.edited("zone", ("id",), "min_expansion", "t")
    parts.append(f"(SELECT COUNT(*) FROM zone t WHERE {_zone_rows(cfg)} AND "
                 f"t.min_expansion <> {_zone_era(cfg)} AND NOT {edited})")
    return parts


def check_sql(cfg: ImportStep, data: dict) -> str:
    """One count of problems (must be 0), the sum of check_parts."""
    return f"SELECT /* {cfg.step}-check */ " + " + ".join(check_parts(cfg, data)) + ";\n"


def status_sql(cfg: ImportStep) -> str:
    """Read-only: per zone, each version's era and spawn points, and the rows the step added."""
    if not cfg.zones:
        return f"SELECT /* {cfg.step}-status */ 'rows added', (SELECT COUNT(*) FROM {cfg.prefix}_added);\n"
    return (f"SELECT /* {cfg.step}-status */ z.short_name, GROUP_CONCAT(CONCAT('v', z.version, ' ', z.min_expansion, "
            "'/', z.max_expansion, ' spawns ', (SELECT COUNT(*) FROM spawn2 s WHERE s.zone = z.short_name AND "
            f"s.version = z.version)) ORDER BY z.version SEPARATOR ', '), (SELECT COUNT(*) FROM {cfg.prefix}_added) "
            f"FROM zone z WHERE z.short_name IN ({_zone_list(cfg)}) GROUP BY z.short_name ORDER BY z.short_name;\n")


def held_parts(cfg: ImportStep) -> list[str]:
    """(item, where, owner id, count) selects for every added item a character, shared bank or corpse holds."""
    from parallax_eqemu.eradata import tradeskills
    parts = []
    for table, alias, owner, augments in tradeskills._HOLDERS:
        slots = ", ".join([f"{alias}.item_id"] + [f"{alias}.{column}" for column in augments])
        parts.append(f"SELECT r.k1, '{table}', {alias}.{owner}, COUNT(*) FROM {cfg.prefix}_added r "
                     f"JOIN {table} {alias} ON r.k1 IN ({slots}) WHERE r.table_name = 'items' "
                     f"GROUP BY r.k1, {alias}.{owner}")
    return parts


def held_sql(cfg: ImportStep) -> str:
    """Undo refuses while any row comes back."""
    return f"SELECT /* {cfg.step}-held */ * FROM (" + " UNION ALL ".join(held_parts(cfg)) + ") held;\n"


def undo_sql(cfg: ImportStep) -> str:
    """Delete every added row (children first; a hand-edited row stays), the zone rows back, the step marked off."""
    added = f"{cfg.prefix}_added"
    lines = []
    for table in reversed(list(cfg.row_keys)):
        columns = cfg.row_keys[table]
        edit = " AND ".join(f"h.{key} = t.`{column}`" for key, column in zip(KEYS, columns))
        lines.append(f"DELETE t FROM {table} t JOIN {added} a ON {_on_added(cfg, table, 't')} "
                     f"WHERE NOT EXISTS (SELECT 1 FROM {handedits.ACTIVE} h WHERE h.table_name = '{table}' "
                     f"AND {edit});")
    if cfg.zones:
        lines.append(restore_sql(cfg).strip())
    lines += [f"DELETE FROM parallax_item_eras WHERE item_id IN (SELECT k1 FROM {added} WHERE "
              "table_name = 'items');"]
    for table in cfg.tagged:
        lines.append(f"DELETE o FROM parallax_tag_originals o JOIN {added} a ON a.table_name = "
                     f"'{table}' AND o.table_name = '{table}' AND o.k1 = a.k1 AND o.k2 = a.k2;")
    lines += [f"DELETE FROM {cfg.prefix}_originals;", f"DELETE FROM {added};",
              f"DELETE FROM {cfg.prefix}_keys;", f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{cfg.step}');"]
    return "\n".join(lines) + "\n"
