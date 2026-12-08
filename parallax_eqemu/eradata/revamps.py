"""The 2003 LDoN versions of citymist, droga, nurga, sirens and griegsend (owner 2026-11-15, option 1; plan
docs/superpowers/plans/2026-11-16-revamps-plan.md section 3).

At era 6 the zone rows of version 1 (min/max_expansion 6/99) and the global instances 7-11 route players to version 1
(common/content/world_content_service.cpp:292 FindZone), but ours has no version-1 rows, so the zones are empty. Our
template's source has none anywhere, so this is an every-run era step:
- The rows come from vanilla .72 (revamps_data/revamps.json, made by deploy/revamps_extract.py, settled against ours by
  deploy/import_extract; the engine is eradata/imports.py). Each goes in once, under a key that was free, recorded
  in parallax_revamps_added; only undo takes it out. The data's keys are reloaded every run into
  parallax_revamps_keys for the check.
- The added items' eras (revamps_data/item_eras.csv, revamps_items) go into parallax_item_eras after the pack reloads
  it; the loot rows of items past LDoN or undated carry their gate, recorded as their own tag original so the
  pack's stale-tag check accepts it.
- Each zone's version-0 row gets min_expansion = the zone's own era (1/1/1/2/3), its values before the step kept once
  in parallax_revamps_originals; the restore half (before the pack) puts them back. A Dais hand edit wins. Version 1
  and instance_list are not touched.
"""

import os
import sys

from parallax_eqemu.eradata import imports

DATA_DIR = os.path.join(os.path.dirname(__file__), "revamps_data")
DATA_FILE = "revamps.json"
ITEM_ERAS = "item_eras.csv"
STEP = "revamps"
# zone -> the min_expansion of its version-0 row (the zone's own era; version 0 stays up to 5)
ZONES = {"citymist": 1, "droga": 1, "nurga": 1, "sirens": 2, "griegsend": 3}
VERSION = 1

# tables the rows may hold, parents first, with their key columns (deletes run in reverse)
ROW_KEYS = {"items": ("id",), "npc_spells": ("id",), "npc_spells_entries": ("id",), "loottable": ("id",),
            "lootdrop": ("id",), "loottable_entries": ("loottable_id", "lootdrop_id"),
            "lootdrop_entries": ("lootdrop_id", "item_id"), "npc_types": ("id",), "grid": ("zoneid", "id"),
            "grid_entries": ("gridid", "zoneid", "number"), "spawngroup": ("id",),
            "spawnentry": ("spawngroupID", "npcID"), "spawn2": ("id",), "doors": ("id",), "zone_points": ("id",),
            "ground_spawns": ("id",), "object": ("id",)}
# a data row of these tables may meet the same thing on a server (same key and name): reused there, not a clash
NAMED = {"npc_types": "name", "spawngroup": "name", "loottable": "name", "lootdrop": "name", "npc_spells": "name"}
TAGGED = {"lootdrop_entries": ("lootdrop_id", "item_id"), "ground_spawns": ("id",)}   # items.TAG_TABLES among ours

STEP_CONFIG = imports.ImportStep(step=STEP, prefix="parallax_revamps", data_dir=DATA_DIR, data_file=DATA_FILE,
                                 item_eras=ITEM_ERAS, zones=ZONES, version=VERSION, zone_versions=None,
                                 row_keys=ROW_KEYS, named=NAMED, tagged=TAGGED)


def load(directory: str = DATA_DIR) -> dict:
    """{"tables": {table: {"columns", "rows"}}, "item_eras": {item: era or None}}."""
    return imports.load(STEP_CONFIG, directory)


def zones_sql() -> list[str]:
    return imports.zones_sql(STEP_CONFIG)


def apply_sql(data: dict) -> str:
    return imports.apply_sql(STEP_CONFIG, data)


def restore_sql() -> str:
    return imports.restore_sql(STEP_CONFIG)


def check_sql(data: dict) -> str:
    return imports.check_sql(STEP_CONFIG, data)


def status_sql() -> str:
    return imports.status_sql(STEP_CONFIG)


def held_sql() -> str:
    """(item, where, owner id, count) for every added item a character, shared bank or corpse holds; undo refuses
    while any row comes back."""
    return imports.held_sql(STEP_CONFIG)


def undo_sql() -> str:
    return imports.undo_sql(STEP_CONFIG)


def empty_routes_sql(era) -> str:
    """Zone versions a player is routed to at this era (FindZone: a zone row that passes the expansion filter and has
    no content flags, plus a global never-expiring instance of its version) that hold no spawn point. One row each."""
    if isinstance(era, bool) or not isinstance(era, int):
        raise ValueError(f"era must be a number, not {era!r}")
    return ("SELECT /* revamps-empty-routes */ z.short_name, z.version, i.id FROM zone z JOIN instance_list i ON "
            "i.zone = z.zoneidnumber AND i.version = z.version AND i.never_expires = 1 AND i.is_global = 1 WHERE "
            f"(z.min_expansion <= -1 OR {era} >= z.min_expansion) AND (z.max_expansion <= -1 OR {era} <= "
            "z.max_expansion) AND COALESCE(z.content_flags, '') = '' AND NOT EXISTS (SELECT 1 FROM spawn2 s WHERE "
            "s.zone = z.short_name AND s.version = z.version) ORDER BY z.short_name, z.version;\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql, "status-sql": status_sql, "held-sql": held_sql,
                    "apply-sql": lambda: apply_sql(load(directory)), "check-sql": lambda: check_sql(load(directory)),
                    "empty-routes-sql": lambda: empty_routes_sql(int(rest[rest.index("--era") + 1]))}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.revamps restore-sql | apply-sql | check-sql | undo-sql | "
                  "status-sql | held-sql | empty-routes-sql --era N [--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"revamps {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
