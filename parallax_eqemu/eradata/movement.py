"""Classic movement from TAKP (coordinator GO 2026-11-23; report writer-pathgrid-20261123.md).

An every-run era step, on unless undone (parallax_steps_off), like aafix. Our base database came without most of its
movement (spawn2.pathgrid and grids, before 2026-10-19). deploy/movement_build.py maps TAKP's classic movement onto our
spawn rows, read-only, into movement_data/:
  - spawns.csv: a still spawn point gets a grid: TAKP's grid copied into our zone (ids GRID_LOW..GRID_HIGH), or, in the
    four zones whose points are PEQ's layout (rathemtn, sleeper, hollowshade, dawnshroud), PEQ's grid as the fallback
    (fallback.csv lists those points);
  - groups.csv: a spawngroup gets TAKP's roam box (min/max x and y, delay, mindelay; dist, the engine's roam hop,
    zone/npc.cpp:3753, 0 meaning no roaming, zone/spawn2.cpp:315). Rows whose spawngroup_id is FORK_LOW or above are
    copies of from_group (same spawn entries) for the points forks.csv moves onto them, where the group is shared with
    points that do not take that box.
apply_sql() writes a value only while it is the stock value or ours (anything else is someone's edit and stays); our
grids and group copies are rewritten whole, so a rerun is a no-op. undo_sql() puts the stock values back where ours
stand, removes our grids and copies and marks the step off. Runs after the eralock and dedupe applies (era.sh), which
rewrite spawn rows. A zone picks up new movement on its next boot.
"""

import argparse
import csv
import json
import os
import sys

from parallax_eqemu import sqlsafe

STEP = "movement"
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "movement_data")
GRID_LOW, GRID_HIGH = 1000000, 2999999          # our grids (movement_build GRID_TAKP, GRID_PEQ)
FORK_LOW, FORK_HIGH = 6000000, 6999999          # our spawngroup copies (movement_build FORK_BASE)
BOX = ("min_x", "max_x", "min_y", "max_y", "dist", "delay", "mindelay")
SPAWNENTRY = ("npcID", "chance", "condition_value_filter", "min_time", "max_time", "min_expansion", "max_expansion",
              "content_flags", "content_flags_disabled")
CHUNK = 500
RECORD_TABLES = ("parallax_movement_spawns", "parallax_movement_groups", "parallax_movement_forks")


def _csv(directory: str, name: str) -> list[dict]:
    with open(os.path.join(directory, name), newline="") as handle:
        return list(csv.DictReader(handle))


def load(directory: str = DATA) -> dict:
    with open(os.path.join(directory, "grids.json")) as handle:
        grids = json.load(handle)
    return {"spawns": _csv(directory, "spawns.csv"), "groups": _csv(directory, "groups.csv"),
            "forks": _csv(directory, "forks.csv"), "grids": grids, "anchors": _csv(directory, "anchors.csv")}


def _m(group) -> str:
    """The server's id of a data group (built from .81): the map apply_sql builds from the anchors. NULL when the
    server has no group with that NPC set at the anchor spawns, so the statement using it changes nothing (.73's
    verify, coordinator 2026-11-24: its groups carry other ids)."""
    return f"(SELECT server_id FROM parallax_movement_groupmap WHERE data_id = {int(group)})"


def _map_sql(data: dict) -> list[str]:
    """Anchor spawn points (same spawn2 ids on every server; unforked ones, or the forked ones when every point of the
    group is forked: the put-back has returned them) and each data group's NPC names ('' for an empty group), then
    the map: a data group -> the group its anchor stands on, when that group holds the same NPC set (our merge and
    fork copies never count)."""
    lines = ["SET SESSION group_concat_max_len = 1000000;", "DELETE FROM parallax_movement_anchors;"]
    rows = [f"({int(a['group_id'])}, {int(a['spawn_id'])}, {sqlsafe.literal(a['npcs'])})" for a in data["anchors"]]
    for chunk in _chunks(rows):
        lines.append(f"INSERT INTO parallax_movement_anchors (group_id, spawn_id, npcs) VALUES {', '.join(chunk)};")
    lines += ["DELETE FROM parallax_movement_groupmap;",
              "INSERT IGNORE INTO parallax_movement_groupmap (data_id, server_id) SELECT a.group_id, s.spawngroupID FROM "
              "parallax_movement_anchors a JOIN spawn2 s ON s.id = a.spawn_id WHERE s.spawngroupID NOT BETWEEN "
              f"{FORK_LOW} AND {FORK_HIGH} AND s.spawngroupID NOT BETWEEN 3500001 AND 3509999 AND COALESCE((SELECT "
              "GROUP_CONCAT(DISTINCT n.name ORDER BY n.name SEPARATOR ',') FROM spawnentry se JOIN npc_types n ON "
              "n.id = se.npcID WHERE se.spawngroupID = s.spawngroupID), '') = a.npcs;"]
    return lines


def _num(text: str) -> str:
    value = float(text)
    return str(int(value)) if value.is_integer() else repr(value)


def _box_is(row: dict, prefix: str = "") -> str:
    """The group's box equals the row's values (prefix 'stock_' for the stock ones); floats within 0.01."""
    return " AND ".join(f"ABS({column} - {_num(row[prefix + column])}) < 0.01" for column in BOX)


def _set_box(row: dict, prefix: str = "") -> str:
    return ", ".join(f"{column} = {_num(row[prefix + column])}" for column in BOX)


def _by_value(rows: list, key: str) -> dict:
    out = {}
    for row in rows:
        out.setdefault(row[key], []).append(row["spawn_id"])
    return out


def _chunks(values: list):
    for start in range(0, len(values), CHUNK):
        yield values[start:start + CHUNK]


def _grid_sql(data: dict) -> list[str]:
    lines = [f"DELETE FROM grid_entries WHERE gridid BETWEEN {GRID_LOW} AND {GRID_HIGH};",
             f"DELETE FROM grid WHERE id BETWEEN {GRID_LOW} AND {GRID_HIGH};"]
    grid_rows = [f"({g['id']}, {g['zoneid']}, {g['type']}, {g['type2']})" for g in data["grids"]]
    for chunk in _chunks(grid_rows):
        lines.append(f"INSERT INTO grid (id, zoneid, type, type2) VALUES {', '.join(chunk)};")
    entries = [f"({g['id']}, {g['zoneid']}, {e[0]}, {_num(str(e[1]))}, {_num(str(e[2]))}, {_num(str(e[3]))}, "
               f"{_num(str(e[4]))}, {e[5]}, {e[6]})" for g in data["grids"] for e in g["entries"]]
    for chunk in _chunks(entries):
        lines.append("INSERT INTO grid_entries (gridid, zoneid, number, x, y, z, heading, pause, centerpoint) VALUES "
                     f"{', '.join(chunk)};")
    return lines


def _revert_recorded() -> list[str]:
    """What an earlier apply recorded goes back to its stock value where ours still stands (a data version that no
    longer lists a point leaves nothing behind), and any pathgrid in our grid range goes to 0 (no stock grid id is in
    it: ours top out at 546,889)."""
    box = " AND ".join(f"ABS(g.{c} - r.{c}) < 0.01" for c in BOX)
    return ["UPDATE spawn2 s JOIN parallax_movement_forks r ON r.spawn_id = s.id SET s.spawngroupID = r.from_group "
            "WHERE s.spawngroupID = r.to_group AND r.from_group <> 0;",
            "UPDATE spawn2 s JOIN parallax_movement_spawns r ON r.spawn_id = s.id SET s.pathgrid = r.stock WHERE "
            "s.pathgrid = r.pathgrid;",
            f"UPDATE spawn2 SET pathgrid = 0 WHERE pathgrid BETWEEN {GRID_LOW} AND {GRID_HIGH};",
            f"UPDATE spawngroup g JOIN parallax_movement_groups r ON r.id = g.id SET "
            + ", ".join(f"g.{c} = r.stock_{c}" for c in BOX) + f" WHERE g.id < {FORK_LOW} AND {box};"]


def apply_sql(directory: str = DATA) -> str:
    data = load(directory)
    lines = _revert_recorded() + _map_sql(data) + _grid_sql(data)
    for (grid, stock), ids in sorted(_pairs(data["spawns"]).items()):
        for chunk in _chunks(ids):
            lines.append(f"UPDATE spawn2 SET pathgrid = {grid} WHERE id IN ({', '.join(chunk)}) AND pathgrid IN "
                         f"({stock}, {grid});")
    forks = [g for g in data["groups"] if int(g["spawngroup_id"]) >= FORK_LOW]
    for g in data["groups"]:
        if int(g["spawngroup_id"]) < FORK_LOW:
            lines.append(f"UPDATE spawngroup SET {_set_box(g)} WHERE id = {_m(g['spawngroup_id'])} AND "
                         f"(({_box_is(g, 'stock_')}) OR ({_box_is(g)}));")
    lines.append(f"DELETE FROM spawnentry WHERE spawngroupID BETWEEN {FORK_LOW} AND {FORK_HIGH};")
    for g in forks:
        fork, source = g["spawngroup_id"], g["from_group"]
        name = sqlsafe.value(f"_pmv{fork}")
        lines.append(f"INSERT INTO spawngroup (id, name, spawn_limit, {', '.join(BOX)}, despawn, despawn_timer, "
                     f"wp_spawns) SELECT {fork}, CONCAT(LEFT(name, 180), {name}), spawn_limit, "
                     f"{', '.join(_num(g[c]) for c in BOX)}, despawn, despawn_timer, wp_spawns FROM spawngroup WHERE "
                     f"id = {_m(source)} ON DUPLICATE KEY UPDATE {_set_box(g)};")
        lines.append(f"INSERT INTO spawnentry (spawngroupID, {', '.join(SPAWNENTRY)}) SELECT {fork}, "
                     f"{', '.join(SPAWNENTRY)} FROM spawnentry WHERE spawngroupID = {_m(source)};")
    for row in data["forks"]:
        lines.append(f"UPDATE spawn2 SET spawngroupID = {row['to_group']} WHERE id = {row['spawn_id']} AND "
                     f"spawngroupID IN ({_m(row['from_group'])}, {row['to_group']}) AND EXISTS (SELECT 1 FROM spawngroup "
                     f"WHERE id = {row['to_group']});")
    return "\n".join(lines + _record_sql(data)) + "\n"


def _record_sql(data: dict) -> list[str]:
    """What the step sets, into parallax_movement_* (era_schema.sql), for check_sql's joins."""
    lines = [f"DELETE FROM {table};" for table in RECORD_TABLES]
    for chunk in _chunks([f"({row['spawn_id']}, {row['pathgrid']}, {row['stock_pathgrid']})" for row in data["spawns"]]):
        lines.append(f"INSERT INTO parallax_movement_spawns (spawn_id, pathgrid, stock) VALUES {', '.join(chunk)};")
    stock = ", ".join(f"stock_{c}" for c in BOX)
    values = lambda g: ", ".join([_num(g[c]) for c in BOX] + [_num(g["stock_" + c]) for c in BOX])  # noqa: E731
    forks = [g for g in data["groups"] if int(g["spawngroup_id"]) >= FORK_LOW]
    for chunk in _chunks([f"({g['spawngroup_id']}, {values(g)})" for g in forks]):
        lines.append(f"INSERT INTO parallax_movement_groups (id, {', '.join(BOX)}, {stock}) VALUES {', '.join(chunk)};")
    for g in data["groups"]:
        if int(g["spawngroup_id"]) < FORK_LOW:   # under the server's id; none when the server lacks the group
            lines.append(f"INSERT INTO parallax_movement_groups (id, {', '.join(BOX)}, {stock}) SELECT server_id, "
                         f"{values(g)} FROM parallax_movement_groupmap WHERE data_id = {int(g['spawngroup_id'])};")
    for row in data["forks"]:
        lines.append(f"INSERT INTO parallax_movement_forks (spawn_id, to_group, from_group) SELECT {row['spawn_id']}, "
                     f"{row['to_group']}, server_id FROM parallax_movement_groupmap WHERE data_id = "
                     f"{int(row['from_group'])};")
    return lines


def _pairs(spawns: list) -> dict:
    out = {}
    for row in spawns:
        out.setdefault((int(row["pathgrid"]), int(row["stock_pathgrid"])), []).append(row["spawn_id"])
    return out


def undo_sql(directory: str = DATA) -> str:
    data = load(directory)
    lines = _revert_recorded()
    lines += [f"UPDATE spawn2 SET spawngroupID = {_m(row['from_group'])} WHERE id = {row['spawn_id']} AND spawngroupID = "
              f"{row['to_group']} AND EXISTS (SELECT 1 FROM parallax_movement_groupmap WHERE data_id = "
              f"{int(row['from_group'])});" for row in data["forks"]]
    lines += [f"DELETE FROM spawnentry WHERE spawngroupID BETWEEN {FORK_LOW} AND {FORK_HIGH};",
              f"DELETE FROM spawngroup WHERE id BETWEEN {FORK_LOW} AND {FORK_HIGH};"]
    lines += [f"UPDATE spawngroup SET {_set_box(g, 'stock_')} WHERE id = {_m(g['spawngroup_id'])} AND ({_box_is(g)});"
              for g in data["groups"] if int(g["spawngroup_id"]) < FORK_LOW]
    for (grid, stock), ids in sorted(_pairs(data["spawns"]).items()):
        for chunk in _chunks(ids):
            lines.append(f"UPDATE spawn2 SET pathgrid = {stock} WHERE id IN ({', '.join(chunk)}) AND pathgrid = {grid};")
    lines += [f"DELETE FROM grid_entries WHERE gridid BETWEEN {GRID_LOW} AND {GRID_HIGH};",
              f"DELETE FROM grid WHERE id BETWEEN {GRID_LOW} AND {GRID_HIGH};",
              *(f"DELETE FROM {table};" for table in RECORD_TABLES),
              f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"]
    return "\n".join(lines) + "\n"


def check_sql(directory: str = DATA) -> str:
    """One count (must be 0): the record not complete, a point not on its grid or copy, a box not as recorded, our grids
    not all there. Joins against what the apply recorded (parallax_movement_*), sized by the data."""
    data = load(directory)
    entries = sum(len(g["entries"]) for g in data["grids"])
    box = " AND ".join(f"ABS(g.{c} - r.{c}) < 0.01" for c in BOX)
    # groups and forks: as many records as this server maps (a data group the server lacks, by its NPC set at the
    # anchors, is skipped: .73, coordinator 2026-11-24; status_sql counts them)
    plain = sorted({int(g["spawngroup_id"]) for g in data["groups"] if int(g["spawngroup_id"]) < FORK_LOW})
    copies = sum(1 for g in data["groups"] if int(g["spawngroup_id"]) >= FORK_LOW)
    per_source = {}
    for row in data["forks"]:
        per_source[int(row["from_group"])] = per_source.get(int(row["from_group"]), 0) + 1
    cases = " ".join(f"WHEN {g} THEN {n}" for g, n in sorted(per_source.items()))
    parts = [f"ABS({len(data['spawns'])} - (SELECT COUNT(*) FROM parallax_movement_spawns))",
             f"ABS({copies} + (SELECT COUNT(*) FROM parallax_movement_groupmap WHERE data_id IN "
             f"({', '.join(map(str, plain)) or '0'})) - (SELECT COUNT(*) FROM parallax_movement_groups))",
             f"ABS((SELECT COALESCE(SUM(CASE data_id {cases} ELSE 0 END), 0) FROM parallax_movement_groupmap) - "
             "(SELECT COUNT(*) FROM parallax_movement_forks))",
             "(SELECT COUNT(*) FROM parallax_movement_spawns r JOIN spawn2 s ON s.id = r.spawn_id WHERE s.pathgrid "
             "<> r.pathgrid)",
             f"(SELECT COUNT(*) FROM parallax_movement_groups r JOIN spawngroup g ON g.id = r.id WHERE NOT ({box}))",
             "(SELECT COUNT(*) FROM parallax_movement_forks r JOIN spawn2 s ON s.id = r.spawn_id WHERE s.spawngroupID "
             "<> r.to_group)",
             f"ABS({len(data['grids'])} - (SELECT COUNT(*) FROM grid WHERE id BETWEEN {GRID_LOW} AND {GRID_HIGH}))",
             f"ABS({entries} - (SELECT COUNT(*) FROM grid_entries WHERE gridid BETWEEN {GRID_LOW} AND {GRID_HIGH}))"]
    return f"SELECT /* movement-check */ {' + '.join(parts)};\n"


def status_sql(directory: str = DATA) -> str:
    data = load(directory)
    return ("SELECT /* movement-status */ 'points walking a grid', COUNT(*) FROM parallax_movement_spawns r JOIN "
            "spawn2 s ON s.id = r.spawn_id AND s.pathgrid <> 0 "
            "UNION ALL SELECT 'groups with a roam box', COUNT(*) FROM parallax_movement_groups r JOIN spawngroup g ON "
            "g.id = r.id AND g.dist > 0 "
            f"UNION ALL SELECT 'our grids', COUNT(*) FROM grid WHERE id BETWEEN {GRID_LOW} AND {GRID_HIGH} "
            f"UNION ALL SELECT 'points on group copies', COUNT(*) FROM spawn2 WHERE spawngroupID BETWEEN {FORK_LOW} "
            f"AND {FORK_HIGH} "
            f"UNION ALL SELECT 'data groups this server lacks', {len({int(a['group_id']) for a in data['anchors']})} - "
            "(SELECT COUNT(*) FROM parallax_movement_groupmap);\n")


def main(argv: list | None = None) -> int:
    commands = {"apply-sql": apply_sql, "undo-sql": undo_sql, "check-sql": check_sql, "status-sql": status_sql}
    parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.movement")
    parser.add_argument("command", choices=sorted(commands))
    parser.add_argument("--dir", default=DATA)
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    sys.stdout.write(commands[args.command](args.dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
