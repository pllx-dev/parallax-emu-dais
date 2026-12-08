"""Settle vanilla .72's version-1 rows of the five revamped zones against the keys our servers already use (plan
docs/superpowers/plans/2026-11-16-revamps-plan.md section 1). Pure: deploy/import_extract.py reads the hosts.

The settle rules are the events step's (deploy/events_extract.py):
- a named row whose key ours holds under the same name on every server is reused (the row is dropped, and its
  child rows stay ours');
- a key ours holds for something else moves to REMAP + key;
- rows without a name (spawn points, doors, zone points, ground spawns, objects, spell entries) always move when
  the key is taken;
- grids are per zone and move to GRID_REMAP + id;
- a moved key must itself be free (check_free); every reference is rewritten (rewrite).
"""

from dataclasses import dataclass

from parallax_eqemu.eradata import revamps_items

REMAP = 3000000
GRID_REMAP = 10000
SUFFIX = "_rv"

# (table, column) -> the table whose key it names
REFERENCES = {
    ("npc_types", "loottable_id"): "loottable",
    ("npc_types", "npc_spells_id"): "npc_spells",
    ("npc_spells", "parent_list"): "npc_spells",
    ("npc_spells_entries", "npc_spells_id"): "npc_spells",
    ("spawnentry", "spawngroupID"): "spawngroup",
    ("spawnentry", "npcID"): "npc_types",
    ("spawn2", "spawngroupID"): "spawngroup",
    ("loottable_entries", "loottable_id"): "loottable",
    ("loottable_entries", "lootdrop_id"): "lootdrop",
    ("lootdrop_entries", "lootdrop_id"): "lootdrop",
}
# child table -> (its column naming the parent, the parent table)
CHILDREN = {
    "loottable_entries": ("loottable_id", "loottable"),
    "lootdrop_entries": ("lootdrop_id", "lootdrop"),
    "npc_spells_entries": ("npc_spells_id", "npc_spells"),
}


class KeptIdTaken(ValueError):
    """A row that must keep its id (another table points at it by number) is taken on ours."""

    def __init__(self, table: str, key: int):
        super().__init__(f"{table} {key} must keep its id but ours holds it for another row")
        self.table, self.key = table, key


@dataclass
class Table:
    columns: list[str]
    rows: list[list]

    def at(self, column: str) -> int:
        return self.columns.index(column)

    def copy(self) -> "Table":
        return Table(list(self.columns), [list(row) for row in self.rows])


def settle_named(table: str, rows: Table, name_column: str, ours: dict[int, set[str]],
                 report: list[str], same: set[int] | None = None,
                 keep: set[int] = frozenset()) -> tuple[Table, dict[int, int]]:
    """ours: key -> the names our servers hold under it, None for a server that lacks the key (such a row is added
    where it is free, and the step's check accepts the same named row where it is not; with same given it moves, as
    its child rows would otherwise merge into that server's own row). same: when given, only these keys may be reused (their
    contents match ours, same_entries); a same-named key outside it moves. keep: keys that may not move
    (KeptIdTaken instead). (rows to add, moved keys)."""
    key_at, name_at = rows.at("id"), rows.at(name_column)
    kept, moved = Table(list(rows.columns), []), {}
    for row in rows.rows:
        row = list(row)
        names = ours.get(row[key_at])
        partial = names == {row[name_at], None} and same is None    # child rows would merge where it exists
        if names is None or names == {None} or partial:
            if names and names != {None}:
                report.append(f"{table} {row[key_at]} {row[name_at]!r} is on some of our servers only: added where "
                              "free")
            kept.rows.append(row)
        elif names == {row[name_at]} and (same is None or row[key_at] in same):
            report.append(f"{table} {row[key_at]} {row[name_at]!r} is already on ours: reused")
        else:
            if row[key_at] in keep:
                raise KeptIdTaken(table, row[key_at])
            moved[row[key_at]] = REMAP + row[key_at]
            why = f"is {sorted(names, key=str)} on ours" if names != {row[name_at]} else "has other contents on ours"
            report.append(f"{table} {row[key_at]} {row[name_at]!r} {why}: moved to {REMAP + row[key_at]}")
            row[key_at] = REMAP + row[key_at]
            kept.rows.append(row)
    return kept, moved


def same_entries(vanilla: dict[int, list[tuple]], ours: list[dict[int, list[tuple]]],
                 children: dict[int, bool] | None = None) -> set[int]:
    """Parents whose child rows (tuples without the parent key, any order) are the same on every one of our
    servers. children: when given, the first tuple field is a child key, and a parent is the same only when each
    child is (children[key]): a loot table whose lootdrop moves must move too."""
    same = set()
    for key, entries in vanilla.items():
        if not all(sorted(server.get(key, [])) == sorted(entries) for server in ours):
            continue
        if children is not None and not all(children.get(entry[0], False) for entry in entries):
            continue
        same.add(key)
    return same


def reused_keys(original: Table, kept: Table, moved: dict[int, int]) -> set[int]:
    """Keys settle_named dropped because ours already holds the same thing."""
    key_at = original.at("id")
    added = {row[key_at] for row in kept.rows}
    return {row[key_at] for row in original.rows if row[key_at] not in added and row[key_at] not in moved}


def settle_keyed(table: str, rows: Table, taken: set[int], report: list[str],
                 keep: set[int] = frozenset()) -> tuple[Table, dict[int, int]]:
    """Rows with no name: a key ours uses always moves (a kept key raises KeptIdTaken)."""
    key_at = rows.at("id")
    out, moved = rows.copy(), {}
    for row in out.rows:
        if row[key_at] in taken and row[key_at] in keep:
            raise KeptIdTaken(table, row[key_at])
        if row[key_at] in taken:
            moved[row[key_at]] = REMAP + row[key_at]
            report.append(f"{table} {row[key_at]} is taken on ours: moved to {REMAP + row[key_at]}")
            row[key_at] = REMAP + row[key_at]
    return out, moved


def settle_grids(wanted: set[tuple[int, int]], taken: set[tuple[int, int]], report: list[str],
                 same: set[tuple[int, int]] = frozenset()) -> dict:
    """(zoneid, grid id) -> moved grid id, for each wanted grid ours already uses in that zone (taken: a grid row,
    grid entries or an approved removal there), unless ours holds the same grid on every server (same: reused)."""
    moved = {}
    for zone, grid in sorted(wanted & taken):
        if (zone, grid) in same:
            report.append(f"grid {zone}/{grid} is the same on ours: reused")
            continue
        moved[(zone, grid)] = GRID_REMAP + grid
        report.append(f"grid {zone}/{grid} is taken on ours: moved to {GRID_REMAP + grid}")
    return moved


def drop_rowless_paths(spawn: Table, zone_ids: dict[str, int], with_row: set[tuple[int, int]],
                       report: list[str]) -> Table:
    """A spawn point whose path grid has no grid row on vanilla gets pathgrid 0: the same behaviour, since
    NPC::AssignWaypoints returns when the grid row is missing (zone/waypoints.cpp:675-677), and no broken reference."""
    out = spawn.copy()
    at, zone_at = out.at("pathgrid"), out.at("zone")
    for row in out.rows:
        if row[at] and (zone_ids[row[zone_at]], row[at]) not in with_row:
            report.append(f"spawn2 {row[out.at('id')]}: path grid {row[zone_at]}/{row[at]} has no grid row on vanilla, so "
                          "its NPC never paths (zone/waypoints.cpp:675-677): pathgrid 0")
            row[at] = 0
    return out


def drop_rowless_entries(entries: Table, with_row: set[tuple[int, int]]) -> Table:
    """grid_entries of grids without a grid row stay out (nothing uses them)."""
    grid_at, zone_at = entries.at("gridid"), entries.at("zoneid")
    return Table(list(entries.columns), [list(r) for r in entries.rows if (r[zone_at], r[grid_at]) in with_row])


def drop_items_nowhere(drops: Table, nowhere: set[int], report: list[str]) -> Table:
    """Loot rows naming an item neither vanilla nor ours has: they give nothing, and would be broken references."""
    at = drops.at("item_id")
    for row in drops.rows:
        if row[at] in nowhere:
            report.append(f"lootdrop_entries {row[drops.at('lootdrop_id')]}/{row[at]}: item {row[at]} exists nowhere: "
                          "left out")
    return Table(list(drops.columns), [list(r) for r in drops.rows if r[at] not in nowhere])


def check_free(table: str, moved: dict, taken: set) -> None:
    """Raise when a moved key is itself taken on ours (taken: keys in use there, audit-layer keys included)."""
    clashes = [f"{table} {old} -> {new}" for old, new in sorted(moved.items()) if new in taken]
    if clashes:
        raise ValueError("moved keys taken on ours too, pick another base: " + ", ".join(clashes))


def rewrite(tables: dict[str, Table], moved: dict[str, dict], zone_ids: dict[str, int]) -> dict[str, Table]:
    """Copies of the tables with every reference to a moved key rewritten. moved: table -> {old: new}; grids under
    "grid" as {(zoneid, old): new}. zone_ids: spawn2.zone short name -> zone id (grids are per zone)."""
    out = {name: table.copy() for name, table in tables.items()}
    for (name, column), target in REFERENCES.items():
        if name not in out or not moved.get(target):
            continue
        at = out[name].at(column)
        for row in out[name].rows:
            if row[at]:
                row[at] = moved[target].get(row[at], row[at])
    grids = moved.get("grid") or {}
    if "spawn2" in out and grids:
        at, zone_at = out["spawn2"].at("pathgrid"), out["spawn2"].at("zone")
        for row in out["spawn2"].rows:
            if row[at]:
                row[at] = grids.get((zone_ids[row[zone_at]], row[at]), row[at])
    for name, column in (("grid", "id"), ("grid_entries", "gridid")):
        if name in out and grids:
            at, zone_at = out[name].at(column), out[name].at("zoneid")
            for row in out[name].rows:
                row[at] = grids.get((row[zone_at], row[at]), row[at])
    return out


def drop_reused_children(tables: dict[str, Table], reused: dict[str, set[int]]) -> dict[str, Table]:
    """Child rows of a reused parent stay ours': they are not added. Run before rewrite (reused keys never move)."""
    out = dict(tables)
    for child, (column, parent) in CHILDREN.items():
        if child in out and reused.get(parent):
            at = out[child].at(column)
            out[child] = Table(list(out[child].columns), [list(r) for r in out[child].rows
                                                          if r[at] not in reused[parent]])
    return out


def suffix_names(rows: Table, name_column: str, taken: set[str], report: list[str]) -> Table:
    """spawngroup.name is unique: a name ours already uses under another key gets SUFFIX."""
    out = rows.copy()
    at = out.at(name_column)
    for row in out.rows:
        if row[at] in taken:
            report.append(f"name {row[at]!r} is taken on ours: named {row[at]}{SUFFIX}")
            row[at] = row[at] + SUFFIX
    return out


def gate_loot(drops: Table, eras: dict[int, int | None]) -> Table:
    """lootdrop_entries with the imported items' era gates (revamps_items.gate_rows)."""
    return Table(list(drops.columns), revamps_items.gate_rows(drops.columns, drops.rows, eras))


def _keep(table: Table, column: str, keys: set) -> tuple[Table, int]:
    at = table.at(column)
    kept = [list(r) for r in table.rows if r[at] in keys]
    return Table(list(table.columns), kept), len(table.rows) - len(kept)


def prune_unreachable(tables: dict[str, Table], report: list[str]) -> dict[str, Table]:
    """Drop added loot tables no added NPC names, lootdrops no added loot table names, and spell sets no added NPC or kept set names, with their
    entries: they hang under a reused parent, whose contents stay ours'. Run after drop_reused_children."""
    out = dict(tables)
    if "loottable" in out:
        reach = {r[out["npc_types"].at("loottable_id")] for r in out["npc_types"].rows}
        out["loottable"], gone = _keep(out["loottable"], "id", reach)
        if "loottable_entries" in out:
            out["loottable_entries"], _ = _keep(out["loottable_entries"], "loottable_id", reach)
        report.append(f"loottable: {gone} only on reused NPCs, not added")
    if "lootdrop" in out:
        reach = {r[out["loottable_entries"].at("lootdrop_id")] for r in out.get(
            "loottable_entries", Table(["lootdrop_id"], [])).rows}
        out["lootdrop"], gone = _keep(out["lootdrop"], "id", reach)
        if "lootdrop_entries" in out:
            out["lootdrop_entries"], _ = _keep(out["lootdrop_entries"], "lootdrop_id", reach)
        report.append(f"lootdrop: {gone} only under reused loot tables, not added")
    if "npc_spells" in out:
        spells = out["npc_spells"]
        parent = {r[spells.at("id")]: r[spells.at("parent_list")] for r in spells.rows}
        todo = {r[out["npc_types"].at("npc_spells_id")] for r in out["npc_types"].rows} & set(parent)
        reach = set()
        while todo:
            reach |= todo
            todo = {parent[key] for key in todo if parent.get(key) in parent} - reach
        out["npc_spells"], gone = _keep(spells, "id", reach)
        if "npc_spells_entries" in out:
            out["npc_spells_entries"], _ = _keep(out["npc_spells_entries"], "npc_spells_id", reach)
        report.append(f"npc_spells: {gone} only under reused NPCs, not added")
    return out


def drop_dangling(tables: dict[str, Table], ours_groups: set[int], report: list[str]) -> dict[str, Table]:
    """Spawn points whose group is neither added nor on ours (vanilla's own dangling rows) stay out."""
    out = dict(tables)
    known = {r[out["spawngroup"].at("id")] for r in out["spawngroup"].rows} | ours_groups
    spawn = out["spawn2"]
    at = spawn.at("spawngroupID")
    for row in spawn.rows:
        if row[at] not in known:
            report.append(f"spawn2 {row[spawn.at('id')]}: its spawngroup {row[at]} exists nowhere; skipped")
    out["spawn2"], _ = _keep(spawn, "spawngroupID", known)
    return out


ITEM_COLUMNS = {"lootdrop_entries": "item_id", "ground_spawns": "item", "object": "itemid", "merchantlist": "item"}


def handed_out(tables: dict[str, Table]) -> set[int]:
    """Every item the rows to add hand out."""
    found = set()
    for name, column in ITEM_COLUMNS.items():
        if name in tables:
            at = tables[name].at(column)
            found |= {r[at] for r in tables[name].rows if r[at]}
    return found
