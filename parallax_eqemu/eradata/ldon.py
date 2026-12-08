"""The whole LDoN adventure system at era 6 (owner option (a), 2026-11-17; plan
docs/superpowers/plans/2026-11-17-ldon-adventures-plan.md task 2). The second step on the shared import engine
(eradata/imports.py), opt-in like revamps: nothing until `ldon --host H allow`.

- The rows come from vanilla .72 (ldon_data/ldon.json.gz, made by deploy/ldon_extract.py and settled against ours by
  deploy/import_extract): the five Wayfarers camps (doors, NPCs, the 10 adventure merchants and their lists, gated
  at 6 in their classic zones), the 8 portals, Adventurer's Stone 41000, and the 26 dungeons' rows of every
  instanced version (adventure_template.zone_version, 1-20) with their NPCs, loot, grids and trap templates.
  Ids other tables name by number (portal doors.id, objective NPCs and collect items, 41000, the merchant lists)
  keep vanilla's.
- Every zone row of the 26 dungeons (31, all versions) gets min_expansion 6, its values before kept once; a Dais
  hand edit wins. So do the server's own adventure recruiter spawns (class 60) below 6 (Escon_Quickbow, -1 on
  .71/.81; parallax_ldon_spawn_originals).
- The city Wayfarer agents (AGENTS; coordinator GO 2026-11-18) set qglobal Wayfarer=1, the first step to the
  Adventurer's Stone; ours had only rathemtn's two. Their rows (ldon_data/agents.json, deploy/ldon_extract.py agents)
  are a second import config, AGENTS_CONFIG, with no zones: their spawns carry the gate (max(vanilla's, 6)), the
  cities stay as they are.
- adventure_template, _entry and _entry_flavor already match vanilla on every server: never written; checks_sql
  counts them against the digest the extract recorded.
"""

import os
import re
import sys

from parallax_eqemu.eradata import handedits, imports, revamps

DATA_DIR = os.path.join(os.path.dirname(__file__), "ldon_data")
DATA_FILE = "ldon.json.gz"
ITEM_ERAS = "item_eras.csv"
STEP = "ldon"
ERA = 6
STONE = 41000                      # Adventure:ItemIDToEnablePorts
# the distinct adventure_template.zone (vanilla .72, 2026-11-17), every zone row of each at 6
ZONES = {zone: ERA for zone in (
    "guka", "gukc", "gukf", "gukh", "mira", "mird", "mirg", "mirj", "mmca", "mmcb", "mmcc", "mmcd", "mmce", "mmcf",
    "mmcg", "mmch", "mmci", "mmcj", "ruja", "rujd", "rujf", "rujj", "taka", "takb", "takd", "takg")}
VERSION = list(range(1, 21))       # the instanced versions (distinct adventure_template.zone_version)

ROW_KEYS = dict(revamps.ROW_KEYS)
ROW_KEYS.update({"merchantlist": ("merchantid", "slot"), "ldon_trap_templates": ("id",),
                 "ldon_trap_entries": ("id", "trap_id")})
# items too: one a server already has under the same name is that item, not a clash (.71 holds 78 that .73 lacks)
NAMED = dict(revamps.NAMED, items="Name")
TAGGED = dict(revamps.TAGGED, merchantlist=("merchantid", "slot"))   # items.TAG_TABLES among the step's tables

STEP_CONFIG = imports.ImportStep(step=STEP, prefix="parallax_ldon", data_dir=DATA_DIR, data_file=DATA_FILE,
                                 item_eras=ITEM_ERAS, zones=ZONES, version=VERSION, zone_versions="all",
                                 row_keys=ROW_KEYS, named=NAMED, tagged=TAGGED, extra=("templates",))

# the classic-zone agents vanilla spawns (scripts setting Wayfarer=1, vanilla .72 2026-11-18), less rathemtn's two
# (ours has them), the revamped Freeport copies (freeportwest/freeporteast), Crescent Reach (2006) and neriakb's
# Kwilrz_Vn-Ycxa (not spawned on vanilla)
AGENTS = (("akanon", "Flapti_Bizttrin"), ("cabeast", "Zauz_Malgorne"), ("cabwest", "Yzilimn_Pxikn"),
          ("erudnext", "Orwin_Flintmaker"), ("erudnint", "Ienala_Eceiaiu"), ("felwithea", "Larroniae_Huial"),
          ("felwitheb", "Thwinose_Vilgarn"), ("freporte", "Miocaei_Herlsas"), ("freportn", "Genniau_Noghce"),
          ("gfaydark", "Enyaanuia_Windancer"), ("grobb", "Blorgok_Gkapbron"), ("halas", "Jowra_McGynnall"),
          ("kaladima", "Kennelia_Gwieal"), ("kaladimb", "Halthar_Mowestone"), ("neriakc", "Torxal_Smalane"),
          ("oggok", "Puwdap"), ("paineel", "Yenlr_Undraie"), ("qcat", "Dollin_Nusmag"),
          ("qey2hh1", "Melaara_Tenwinds"), ("qeynos", "Warehnn_Awlne"), ("qeynos2", "Drun_Vorwig"),
          ("qrg", "Narwkend_Falgon"), ("rivervale", "Jimbledorp_Heptybak"), ("sharvahl", "Vlarha_Myticla"))
# the camp contact who gives the stone in Everfrost: vanilla spawns it ("Everfrost", -1), ours never had it, and the
# reviewed 2026-11-16 camp list left it out (code review 2026-11-18)
CONTACTS_MISSING = (("everfrost", "Teria_Grinntli"),)
STONE_PATH = AGENTS + CONTACTS_MISSING             # the NPCs AGENTS_CONFIG adds (zones lower-case)
if not all(re.fullmatch(r"[a-z0-9]+", zone) and re.fullmatch(r"[A-Za-z_-]+", name) for zone, name in STONE_PATH):
    raise ValueError("ldon.AGENTS: a zone or name outside [a-z0-9] / [A-Za-z_-] (written into SQL as is)")
AGENTS_FILE = "agents.json"
AGENTS_VERSION = "agents-1"
AGENTS_CONFIG = imports.ImportStep(step=STEP, prefix="parallax_ldon_agents", data_dir=DATA_DIR, data_file=AGENTS_FILE,
                                   item_eras=ITEM_ERAS, zones={}, version=AGENTS_VERSION, zone_versions=None,
                                   row_keys=dict(revamps.ROW_KEYS), named=dict(revamps.NAMED),
                                   tagged=dict(revamps.TAGGED))

# the adventure tables the step never writes, digested (row count, BIT_XOR of each row's CRC32) for templates_changed
TEMPLATE_COLUMNS = {
    "adventure_template": ("id", "zone", "zone_version", "is_hard", "is_raid", "min_level", "max_level", "type",
                           "type_data", "type_count", "assa_x", "assa_y", "assa_z", "assa_h", "text", "duration",
                           "zone_in_time", "win_points", "lose_points", "theme", "zone_in_zone_id", "zone_in_x",
                           "zone_in_y", "zone_in_object_id", "dest_x", "dest_y", "dest_z", "dest_h",
                           "graveyard_zone_id", "graveyard_x", "graveyard_y", "graveyard_z", "graveyard_radius"),
    "adventure_template_entry": ("id", "template_id"),
    "adventure_template_entry_flavor": ("id", "text"),
}
CHECKS = ("portal_missing", "objective_npc_missing", "collect_item_missing", "stone_missing", "merchant_list_empty",
          "templates_changed", "live_below_6", "recruiter_below_6", "agent_missing")
ADVENTURE_MERCHANT = 61            # npc_types.class
RECRUITER = 60                     # npc_types.class
SPAWN_ORIGINALS = "parallax_ldon_spawn_originals"
_SPAWN_GUARD = handedits.guard("spawn2", ("id",), "min_expansion", "s")
# the server's own recruiter spawns below 6 (Escon_Quickbow, nro, -1 on .71/.81; coordinator GO 2026-11-17) follow the
# LDoN gate: raised to 6 after the pack, their values kept once and put back before it; a hand edit wins
_RECRUITERS = ("SELECT DISTINCT s.id, s.min_expansion FROM spawn2 s JOIN spawnentry se ON se.spawngroupID = "
               "s.spawngroupID JOIN npc_types n ON n.id = se.npcID WHERE "
               f"n.class = {RECRUITER} AND s.version = 0 AND s.min_expansion < {ERA} AND NOT EXISTS (SELECT 1 FROM "
               "parallax_ldon_added a WHERE a.table_name = 'spawn2' AND a.k1 = s.id)")


def load(directory: str = DATA_DIR) -> dict:
    """{"tables", "item_eras", "templates": {table: [count, digest]}, "agents": {"tables", "item_eras"}}."""
    loaded = imports.load(STEP_CONFIG, directory)
    loaded["agents"] = imports.load(AGENTS_CONFIG, directory)
    return loaded


def zones_sql() -> list[str]:
    return imports.zones_sql(STEP_CONFIG)


def recruiters_sql() -> str:
    return (f"INSERT IGNORE INTO {SPAWN_ORIGINALS} (spawn2_id, min_expansion) {_RECRUITERS};\n"
            f"UPDATE spawn2 s JOIN {SPAWN_ORIGINALS} o ON o.spawn2_id = s.id SET s.min_expansion = {ERA} "
            f"WHERE 1{_SPAWN_GUARD};\n")


def _recruiters_back() -> str:
    return (f"UPDATE spawn2 s JOIN {SPAWN_ORIGINALS} o ON o.spawn2_id = s.id SET s.min_expansion = o.min_expansion "
            f"WHERE 1{_SPAWN_GUARD};\n")


def apply_sql(data: dict) -> str:
    return imports.apply_sql(STEP_CONFIG, data) + recruiters_sql() + imports.apply_sql(AGENTS_CONFIG, data["agents"])


def restore_sql() -> str:
    return imports.restore_sql(STEP_CONFIG) + _recruiters_back()


def check_sql(data: dict) -> str:
    parts = imports.check_parts(STEP_CONFIG, data) + imports.check_parts(AGENTS_CONFIG, data["agents"])
    return f"SELECT /* {STEP}-check */ " + " + ".join(parts) + ";\n"


def status_sql() -> str:
    return imports.status_sql(STEP_CONFIG)


def undo_sql() -> str:
    return (_recruiters_back() + f"DELETE FROM {SPAWN_ORIGINALS};\n" + imports.undo_sql(STEP_CONFIG)
            + imports.undo_sql(AGENTS_CONFIG))


def held_sql() -> str:
    """Every added item a character, shared bank or corpse holds, and every adventure in progress (undo refuses
    while any row comes back)."""
    parts = (imports.held_parts(STEP_CONFIG) + imports.held_parts(AGENTS_CONFIG)
             + ["SELECT 0, 'adventure_details', id, 1 FROM adventure_details"])
    return "SELECT /* ldon-held */ * FROM (" + " UNION ALL ".join(parts) + ") held;\n"


def _digest(table: str) -> str:
    columns = ", ".join(f"`{column}`" for column in TEMPLATE_COLUMNS[table])
    return f"COALESCE(BIT_XOR(CRC32(CONCAT_WS('|', {columns}))), 0)"


def template_digest_sql() -> str:
    """(table, rows, digest) per adventure table; the extract records vanilla's, checks_sql compares."""
    return " UNION ALL ".join(f"SELECT '{table}', COUNT(*), {_digest(table)} FROM {table}"
                              for table in TEMPLATE_COLUMNS) + ";\n"


def _dungeons() -> str:
    return ", ".join(f"'{zone}'" for zone in ZONES)


def checks_sql(data: dict) -> str:
    """(check, count) per CHECKS name, each count must be 0."""
    added = f"{STEP_CONFIG.prefix}_added"
    templates = data["templates"]
    changed = " + ".join(f"((SELECT COUNT(*) FROM {table}) <> {int(templates[table][0])} OR (SELECT {_digest(table)} "
                         f"FROM {table}) <> {int(templates[table][1])})" for table in TEMPLATE_COLUMNS)
    below = [f"(SELECT COUNT(*) FROM spawn2 t JOIN {added} a ON a.table_name = 'spawn2' AND a.k1 = t.id WHERE "
             f"t.zone NOT IN ({_dungeons()}) AND t.min_expansion < 6)",
             f"(SELECT COUNT(*) FROM doors t JOIN {added} a ON a.table_name = 'doors' AND a.k1 = t.id WHERE "
             f"t.zone NOT IN ({_dungeons()}) AND t.min_expansion < 6)",
             f"(SELECT COUNT(*) FROM object t JOIN {added} a ON a.table_name = 'object' AND a.k1 = t.id JOIN zone z ON "
             f"z.zoneidnumber = t.zoneid AND z.version = 0 WHERE z.short_name NOT IN ({_dungeons()}) AND "
             "t.min_expansion < 6)",
             f"(SELECT COUNT(*) FROM merchantlist t JOIN {added} a ON a.table_name = 'merchantlist' AND a.k1 = "
             "t.merchantid AND a.k2 = t.slot WHERE t.min_expansion < 6)",
             imports.check_parts(STEP_CONFIG, data)[-1],                # dungeon zone rows below 6, not hand-edited
             f"(SELECT COUNT(*) FROM spawn2 t JOIN {AGENTS_CONFIG.prefix}_added a ON a.table_name = 'spawn2' AND "
             "a.k1 = t.id WHERE t.min_expansion < 6)"]
    wanted = " UNION ALL ".join(f"SELECT '{zone}' z, '{name}' n" for zone, name in STONE_PATH)
    agents = (f"SELECT COUNT(*) FROM ({wanted}) w WHERE NOT EXISTS (SELECT 1 FROM spawn2 s JOIN spawnentry se ON "
              "se.spawngroupID = s.spawngroupID JOIN npc_types n ON n.id = se.npcID WHERE LOWER(s.zone) = w.z AND "
              "n.name = w.n AND s.version = 0)")
    recruiters = (f"SELECT COUNT(*) FROM ({_RECRUITERS}) s WHERE NOT "
                  f"{handedits.edited('spawn2', ('id',), 'min_expansion', 's')}")
    rows = {
        "portal_missing": "SELECT COUNT(DISTINCT t.zone_in_object_id) FROM adventure_template t WHERE NOT EXISTS "
                          "(SELECT 1 FROM doors d WHERE d.id = t.zone_in_object_id AND d.is_ldon_door = 1)",
        "objective_npc_missing": "SELECT COUNT(DISTINCT t.type_data) FROM adventure_template t WHERE t.type IN (1, 4) "
                                 "AND NOT EXISTS (SELECT 1 FROM npc_types n WHERE n.id = t.type_data)",
        "collect_item_missing": "SELECT COUNT(DISTINCT t.type_data) FROM adventure_template t WHERE t.type = 3 AND "
                                "NOT EXISTS (SELECT 1 FROM items i WHERE i.id = t.type_data)",
        "stone_missing": f"SELECT COUNT(*) = 0 FROM items WHERE id = {STONE}",
        "merchant_list_empty": f"SELECT COUNT(*) FROM npc_types n JOIN {added} a ON a.table_name = 'npc_types' AND "
                               f"a.k1 = n.id WHERE n.class = {ADVENTURE_MERCHANT} AND NOT EXISTS (SELECT 1 FROM "
                               "merchantlist m WHERE m.merchantid = n.merchant_id)",
        "templates_changed": f"SELECT {changed}",
        "live_below_6": "SELECT " + " + ".join(below),
        "recruiter_below_6": recruiters,
        "agent_missing": agents,
    }
    return "SELECT /* ldon-checks */ * FROM (" + " UNION ALL ".join(
        f"SELECT '{name}', ({rows[name]})" for name in CHECKS) + ") checks;\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql, "status-sql": status_sql, "held-sql": held_sql,
                    "apply-sql": lambda: apply_sql(load(directory)), "check-sql": lambda: check_sql(load(directory)),
                    "checks-sql": lambda: checks_sql(load(directory)), "template-digest-sql": template_digest_sql}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.ldon restore-sql | apply-sql | check-sql | checks-sql | "
                  "undo-sql | status-sql | held-sql | template-digest-sql [--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"ldon {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
