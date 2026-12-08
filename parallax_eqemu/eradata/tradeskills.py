"""v9.1 tradeskills step (docs/superpowers/specs/2026-11-11-tradeskills-fix-plan.md, DECISIONS 2026-11-11).

Runs at every era run in two halves. restore_sql() comes first, before any pack file: it puts back each recipe's
`enabled` and each hidden source row's `min_expansion`. apply_sql() comes last, after the switches: it restores the
missing items the era allows, disables the listed recipes and every recipe past the era, and hides fishing, forage
and ground_spawns rows whose item is missing (min_expansion 99). The other steps never see this step's writes, and
it follows the era dial. It also adds the classic research recipes the server lacks (classic-recipes.json) and turns
the Berserker and Froglok recipe groups on or off by their parallax_server switch. Every UPDATE skips rows with an active Dais hand edit (handedits.guard).
"""

import csv
import json
import os
import sys
from dataclasses import dataclass

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import handedits

DATA_DIR = os.path.join(os.path.dirname(__file__), "tradeskills_data")
LAST_ERA = 6
HIDE = 99
SOURCES = {"fishing": "Itemid", "forage": "Itemid", "ground_spawns": "item"}   # table -> item column
RECIPE_KEY = ("id",)
SWITCH_ERAS = {"berserker": 7, "froglok": 5}   # parallax_era_combos min_era: the default when the switch is NULL


@dataclass(frozen=True)
class Recipe:
    id: int
    name: str
    group: str
    action: str             # disable (at every era), era (disabled below min_era), restore (never disabled),
    min_era: int | None     # switch (on only while parallax_server.<switch> is on; NULL follows SWITCH_ERAS)
    switch: str | None = None


@dataclass(frozen=True)
class Restore:
    item_id: int
    era: int
    reference: str
    expected_name: str


@dataclass(frozen=True)
class Classic:
    """A classic research recipe the server lacks (TAKP rows, or P99-sourced), added by the pack and undone by it."""
    id: int
    name: str
    tradeskill: int
    skillneeded: int
    trivial: int
    nofail: int
    replace_container: int
    notes: str
    quest: int
    entries: tuple          # (item_id, successcount, failcount, componentcount, iscontainer) per entry


@dataclass(frozen=True)
class Data:
    recipes: list[Recipe]
    restores: list[Restore]
    columns: list[str]                  # the items columns of the vanilla rows, in order
    rows: dict[int, list]               # item id -> values in columns order (vanilla .72)
    classic: tuple = ()                 # Classic recipes
    containers: tuple = ()              # (item_id, name, bagtype) of vanilla .72's recipe containers


def _read(path: str) -> list[dict]:
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def _load_classic(directory: str) -> tuple:
    path = os.path.join(directory, "classic-recipes.json")
    if not os.path.exists(path):
        return ()
    with open(path) as handle:
        stored = json.load(handle)
    classic, seen = [], set()
    for r in stored["recipes"]:
        entries = tuple(tuple(int(v) for v in entry) for entry in r["entries"])
        recipe = Classic(int(r["id"]), r["name"], int(r["tradeskill"]), int(r["skillneeded"]), int(r["trivial"]),
                         int(r["nofail"]), int(r["replace_container"]), r["notes"], int(r["quest"]), entries)
        if recipe.id in seen:
            raise ValueError(f"classic-recipes.json: recipe {recipe.id} twice")
        seen.add(recipe.id)
        # zone/tradeskills.cpp:1360-1363: a container matches by iscontainer and adds nothing to SUM(componentcount)
        if any(e[4] == 1 and e[3] != 0 for e in entries) or len(set(entries)) != len(entries):
            raise ValueError(f"classic-recipes.json: recipe {recipe.id} has a counted container or a repeated entry")
        classic.append(recipe)
    return tuple(classic)


def load(directory: str = DATA_DIR, rows: bool = True) -> Data:
    recipes = [Recipe(int(r["recipe_id"]), r["name"], r["group"], r["action"],
                      int(r["min_era"]) if r["min_era"] else None, r.get("switch") or None)
               for r in _read(os.path.join(directory, "recipes.csv"))]
    for recipe in recipes:
        if recipe.action not in ("disable", "era", "restore", "switch") \
                or (recipe.action == "era") != (recipe.min_era is not None) \
                or (recipe.action == "switch") != (recipe.switch is not None) \
                or (recipe.switch is not None and recipe.switch not in SWITCH_ERAS):
            raise ValueError(f"recipes.csv: recipe {recipe.id} has action {recipe.action!r}, min_era {recipe.min_era}, "
                             f"switch {recipe.switch!r}")
    restores = [Restore(int(r["item_id"]), int(r["era"]), r["reference"], r["expected_name"])
                for r in _read(os.path.join(directory, "item-restores.csv"))]
    columns, found = [], {}
    if rows:
        with open(os.path.join(directory, "item-rows.json")) as handle:
            stored = json.load(handle)
        columns = stored["columns"]
        found = {int(key): value for key, value in stored["rows"].items()}
    path = os.path.join(directory, "container-bagtypes.csv")
    containers = tuple((int(r["item_id"]), r["name"], int(r["bagtype"])) for r in _read(path)) \
        if os.path.exists(path) else ()
    return Data(recipes, restores, columns, found, _load_classic(directory), containers)


def _check_era(era: int) -> None:
    if not isinstance(era, int) or not 0 <= era <= LAST_ERA:
        raise ValueError(f"era must be 0-{LAST_ERA}, not {era!r}")


def disabled_ids(era: int, recipes: list[Recipe]) -> list[int]:
    return sorted(r.id for r in recipes
                  if r.action == "disable" or (r.action == "era" and era < r.min_era))


def switch_ids(recipes: list[Recipe]) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for recipe in recipes:
        if recipe.action == "switch":
            found.setdefault(recipe.switch, []).append(recipe.id)
    return {name: sorted(ids) for name, ids in sorted(found.items())}


_MISSING_ITEM = ("EXISTS (SELECT 1 FROM tradeskill_recipe_entries e LEFT JOIN items i ON i.id = e.item_id "
                 "WHERE e.recipe_id = t.id AND e.iscontainer = 0 AND i.id IS NULL)")


def _switch_off(era: int, name: str, ids: list[int]) -> str:
    """WHERE condition: the switch group's recipes that must be off (switch not on, or an entry item missing)."""
    default = 1 if era >= SWITCH_ERAS[name] else 0
    return (f"t.id IN ({', '.join(map(str, ids))}) AND (NOT COALESCE((SELECT {name} FROM parallax_server WHERE id = 1), "
            f"{default}) = 1 OR {_MISSING_ITEM})")


def _past_era(era: int, data: Data) -> str:
    """WHERE condition: recipes past the era; the switch groups follow their switch instead."""
    switched = sorted(i for ids in switch_ids(data.recipes).values() for i in ids)
    others = f" AND t.id NOT IN ({', '.join(map(str, switched))})" if switched else ""
    return f"t.min_expansion > {era}{others}"


_KEEP_EDITED = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'tradeskill_recipe' "
                "AND h.k1 = p.id)")


def _unlisted(data: Data) -> str:
    """WHERE condition on parallax_restored_recipes p: added by the pack, no longer listed, and not hand edited."""
    listed = f"p.id NOT IN ({', '.join(str(c.id) for c in data.classic)})" if data.classic else "TRUE"
    return f"{listed} AND {_KEEP_EDITED}"


def _classic_sql(data: Data) -> list[str]:
    # a recipe the pack added and the data no longer lists goes, with everything the pack kept for it (ruling 2026-11-12)
    gone = _unlisted(data)
    lines = [f"DELETE e FROM tradeskill_recipe_entries e JOIN parallax_restored_recipes p ON p.id = e.recipe_id WHERE {gone};",
             f"DELETE t FROM tradeskill_recipe t JOIN parallax_restored_recipes p ON p.id = t.id WHERE {gone};",
             f"DELETE o FROM parallax_recipe_originals o JOIN parallax_restored_recipes p ON p.id = o.id WHERE {gone};",
             f"DELETE p FROM parallax_restored_recipes p WHERE {gone};"]
    for c in data.classic:
        # recorded only when the pack adds it: undo never removes a recipe the server already had
        lines.append(f"INSERT IGNORE INTO parallax_restored_recipes (id) SELECT {c.id} FROM DUAL WHERE NOT EXISTS "
                     f"(SELECT 1 FROM tradeskill_recipe WHERE id = {c.id});")
        values = ", ".join(sqlsafe.value(v) for v in (c.id, c.name, c.tradeskill, c.skillneeded, c.trivial, c.nofail,
                                                       c.replace_container, c.notes, c.quest, 1, -1, -1))
        lines.append("INSERT IGNORE INTO tradeskill_recipe (id, name, tradeskill, skillneeded, trivial, nofail, "
                     f"replace_container, notes, quest, enabled, min_expansion, max_expansion) VALUES ({values});")
        for item, success, fail, count, container in c.entries:
            lines.append("INSERT INTO tradeskill_recipe_entries (recipe_id, item_id, successcount, failcount, "
                         f"componentcount, iscontainer) SELECT {c.id}, {item}, {success}, {fail}, {count}, {container} "
                         f"FROM DUAL WHERE EXISTS (SELECT 1 FROM parallax_restored_recipes WHERE id = {c.id}) AND NOT "
                         f"EXISTS (SELECT 1 FROM tradeskill_recipe_entries WHERE recipe_id = {c.id} AND item_id = {item} AND "
                         f"successcount = {success} AND failcount = {fail} AND componentcount = {count} AND "
                         f"iscontainer = {container});")
    return lines


# The template source (EMU-SOM-W emuww) gave the 8 class research books bagtype 5, a backpack (common/item_data.h:245):
# no Combine button. The pack puts vanilla .72's bagtype back on every recipe container whose name matches.
TRADESKILL_BAGTYPE = 9      # BagTypeMedicineBag and up are tradeskill containers; below are plain bags and chests
_BAGTYPE_GUARD = handedits.where("items", ("id",), "bagtype")


def _reference(data: Data) -> str:
    return "(" + " UNION ALL ".join(f"SELECT {i} AS id, {sqlsafe.value(name)} AS name, {bagtype} AS bagtype"
                                    for i, name, bagtype in data.containers) + ") r ON r.id = t.id AND r.name = t.Name"


def _bagtype_sql(data: Data) -> list[str]:
    if not data.containers:
        return []
    ref = _reference(data)
    return [f"INSERT IGNORE INTO parallax_bagtype_originals (item_id, bagtype) SELECT t.id, t.bagtype FROM items t JOIN {ref} "
            f"WHERE t.bagtype <> r.bagtype{handedits.guard('items', ('id',), 'bagtype')};",
            f"UPDATE items t JOIN parallax_bagtype_originals o ON o.item_id = t.id JOIN {ref} SET t.bagtype = r.bagtype"
            f"{_BAGTYPE_GUARD};"]


def _bagtype_check(data: Data) -> list[str]:
    if not data.containers:
        return []
    listed = ", ".join(str(c[0]) for c in data.containers)
    return [f"(SELECT COUNT(*) FROM items t JOIN {_reference(data)} WHERE t.bagtype <> r.bagtype"
            f"{handedits.guard('items', ('id',), 'bagtype')})",
            "(SELECT COUNT(DISTINCT i.id) FROM tradeskill_recipe r JOIN tradeskill_recipe_entries e ON e.recipe_id = r.id "
            "AND e.iscontainer = 1 JOIN items i ON i.id = e.item_id "
            f"WHERE r.enabled <> 0 AND i.bagtype < {TRADESKILL_BAGTYPE} AND i.id NOT IN ({listed}))"]


def _source_key(table: str) -> str:
    return f"s.table_name = '{table}' AND s.k1 = t.id"


def restore_sql() -> str:
    """Undo this step's writes from the previous run (hand-edited rows keep the edit)."""
    lines = ["UPDATE tradeskill_recipe t JOIN parallax_recipe_originals o ON o.id = t.id SET t.enabled = o.enabled"
             f"{handedits.where('tradeskill_recipe', RECIPE_KEY, 'enabled')};"]
    for table in SOURCES:
        lines.append(f"UPDATE {table} t JOIN parallax_source_hides s ON {_source_key(table)} "
                     f"SET t.min_expansion = s.original{handedits.where(table, ('id',), 'min_expansion')};")
    lines.append("DELETE FROM parallax_source_hides;")
    lines.append(f"UPDATE items t JOIN parallax_bagtype_originals o ON o.item_id = t.id SET t.bagtype = o.bagtype{_BAGTYPE_GUARD};")
    return "\n".join(lines) + "\n"


def _item_insert(columns: list[str], values: list) -> str:
    names = ", ".join(f"`{column}`" for column in columns)
    return f"INSERT IGNORE INTO items ({names}) VALUES ({', '.join(sqlsafe.value(v) for v in values)});"


def apply_sql(era: int, data: Data) -> str:
    _check_era(era)
    lines = _classic_sql(data) + _bagtype_sql(data)
    lines.append("INSERT IGNORE INTO parallax_recipe_originals (id, enabled) SELECT id, enabled FROM tradeskill_recipe;")
    allowed = [r for r in data.restores if era >= r.era]
    for restore in allowed:
        if restore.item_id not in data.rows:
            raise ValueError(f"no vanilla row for restored item {restore.item_id}")
        # recorded only when the pack adds it: undo never removes an item the server already had
        lines.append(f"INSERT IGNORE INTO parallax_restored_items (item_id, era) SELECT {restore.item_id}, {restore.era} "
                     f"FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM items WHERE id = {restore.item_id});")
    for restore in allowed:
        lines.append(_item_insert(data.columns, data.rows[restore.item_id]))
    if allowed:
        values = ", ".join(f"({r.item_id}, {r.era})" for r in allowed)
        lines.append(f"INSERT INTO parallax_item_eras (item_id, era) VALUES {values} "
                     "ON DUPLICATE KEY UPDATE era = VALUES(era);")
    guard = handedits.guard("tradeskill_recipe", RECIPE_KEY, "enabled")
    ids = disabled_ids(era, data.recipes)
    if ids:
        lines.append(f"UPDATE tradeskill_recipe t SET t.enabled = 0 WHERE t.id IN ({', '.join(map(str, ids))}){guard};")
    lines.append(f"UPDATE tradeskill_recipe t SET t.enabled = 0 WHERE {_past_era(era, data)}{guard};")
    for name, switched in switch_ids(data.recipes).items():
        lines.append(f"UPDATE tradeskill_recipe t SET t.enabled = 0 WHERE {_switch_off(era, name, switched)}{guard};")
    lines.append("UPDATE tradeskill_recipe t SET t.enabled = 0 WHERE t.id IN (SELECT id FROM parallax_restored_recipes) "
                 f"AND {_MISSING_ITEM}{guard};")
    for table, column in SOURCES.items():
        lines.append(f"INSERT IGNORE INTO parallax_source_hides (table_name, k1, original) "
                     f"SELECT '{table}', t.id, t.min_expansion FROM {table} t LEFT JOIN items i ON i.id = t.{column} "
                     f"WHERE i.id IS NULL{handedits.guard(table, ('id',), 'min_expansion')};")
        lines.append(f"UPDATE {table} t JOIN parallax_source_hides s ON {_source_key(table)} "
                     f"SET t.min_expansion = {HIDE}{handedits.where(table, ('id',), 'min_expansion')};")
    return "\n".join(lines) + "\n"


def name_problems(data: Data) -> list[str]:
    """One line per restore with no vanilla row or a vanilla name that is not the reference's (the 32000 case)."""
    problems = []
    name_at = data.columns.index("Name") if "Name" in data.columns else None
    for restore in data.restores:
        row = data.rows.get(restore.item_id)
        if row is None:
            problems.append(f"item {restore.item_id}: no vanilla row")
        elif name_at is None or row[name_at] != restore.expected_name:
            name = row[name_at] if name_at is not None else None
            problems.append(f"item {restore.item_id}: vanilla name {name!r}, expected {restore.expected_name!r} "
                            f"({restore.reference})")
    return problems


def columns_check_sql(data: Data) -> str:
    """1 when the server's items table has every column of the vanilla rows, else 0."""
    names = ", ".join(sqlsafe.value(column) for column in data.columns)
    return (f"SELECT COUNT(*) = {len(data.columns)} FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'items' "
            f"AND column_name IN ({names});\n")


_NUMERIC = {"tinyint", "smallint", "mediumint", "int", "bigint", "float", "double", "decimal"}
_ESCAPES = {"\\\\": "\\", "\\t": "\t", "\\n": "\n", "\\0": "\0"}


def _unescape(text: str) -> str:
    out, index = [], 0
    while index < len(text):
        pair = text[index:index + 2]
        if pair in _ESCAPES:
            out.append(_ESCAPES[pair])
            index += 2
        else:
            out.append(text[index])
            index += 1
    return "".join(out)


def rows_from_tsv(tsv: str, types: str) -> tuple[list[str], dict[int, list]]:
    """`mysql --batch` output of SELECT * FROM items (header line, NULL as NULL) and of (column, data type) pairs."""
    kinds = dict(line.split("\t") for line in types.splitlines() if line)
    lines = [line for line in tsv.splitlines() if line]
    columns = lines[0].split("\t")
    rows = {}
    for line in lines[1:]:
        values = []
        for column, raw in zip(columns, line.split("\t"), strict=True):
            if raw == "NULL":
                values.append(None)
            elif kinds[column] in _NUMERIC:
                number = float(raw)
                values.append(int(number) if kinds[column] not in ("float", "double", "decimal") else number)
            else:
                values.append(_unescape(raw))
        rows[int(values[columns.index("id")])] = values
    return columns, rows


def check_sql(era: int, data: Data) -> str:
    """One count of problems at era (must be 0): listed recipes still enabled, enabled recipes past the era, source
    rows visible at the era whose item is missing, and restored items the era wants missing or misnamed. Rows with
    an active hand edit of the column are left out."""
    _check_era(era)
    guard = handedits.guard("tradeskill_recipe", RECIPE_KEY, "enabled")
    parts = []
    ids = disabled_ids(era, data.recipes)
    if ids:
        parts.append(f"(SELECT COUNT(*) FROM tradeskill_recipe t WHERE t.id IN ({', '.join(map(str, ids))}) "
                     f"AND t.enabled <> 0{guard})")
    parts.append(f"(SELECT COUNT(*) FROM tradeskill_recipe t WHERE {_past_era(era, data)} AND t.enabled <> 0{guard})")
    for name, switched in switch_ids(data.recipes).items():
        parts.append(f"(SELECT COUNT(*) FROM tradeskill_recipe t WHERE {_switch_off(era, name, switched)} "
                     f"AND t.enabled <> 0{guard})")
    parts.append(f"(SELECT COUNT(*) FROM parallax_restored_recipes p WHERE {_unlisted(data)})")
    parts += _bagtype_check(data)
    if data.classic:
        pairs = " OR ".join(f"(id = {c.id} AND name = {sqlsafe.value(c.name)})" for c in data.classic)
        parts.append(f"(SELECT {len(data.classic)} - COUNT(*) FROM tradeskill_recipe WHERE {pairs})")
    for table, column in SOURCES.items():
        parts.append(f"(SELECT COUNT(*) FROM {table} t LEFT JOIN items i ON i.id = t.{column} WHERE i.id IS NULL "
                     f"AND NOT t.min_expansion > {era}{handedits.guard(table, ('id',), 'min_expansion')})")
    wanted = [r for r in data.restores if era >= r.era]
    if wanted:
        pairs = " OR ".join(f"(id = {r.item_id} AND Name = {sqlsafe.value(r.expected_name)})" for r in wanted)
        parts.append(f"(SELECT {len(wanted)} - COUNT(*) FROM items WHERE {pairs})")
    return "SELECT /* tradeskills-check */ " + " + ".join(parts) + ";\n"


_INVENTORY_AUGS = ("augment_one", "augment_two", "augment_three", "augment_four", "augment_five", "augment_six")
_HOLDERS = (("inventory", "i", "character_id", _INVENTORY_AUGS),
            ("sharedbank", "b", "account_id", _INVENTORY_AUGS),
            ("character_corpse_items", "c", "corpse_id", tuple(f"aug_{n}" for n in range(1, 7))))


def held_sql() -> str:
    """(item, where, owner id, count) for every restored item a character, shared bank or corpse holds (also as an
    augment). Undo refuses while any row comes back."""
    parts = []
    for table, alias, owner, augments in _HOLDERS:
        slots = ", ".join([f"{alias}.item_id"] + [f"{alias}.{column}" for column in augments])
        parts.append(f"SELECT r.item_id, '{table}', {alias}.{owner}, COUNT(*) FROM parallax_restored_items r "
                     f"JOIN {table} {alias} ON r.item_id IN ({slots}) GROUP BY r.item_id, {alias}.{owner}")
    return "SELECT /* held-items */ * FROM (" + " UNION ALL ".join(parts) + ") held;\n"


def undo_sql() -> str:
    """Put back every write of this step, remove the items it added, and mark the step off (era runs skip it until
    `tradeskills allow`). Run only after held_sql() came back empty, with the server stopped."""
    return restore_sql() + "\n".join([
        "DELETE FROM tradeskill_recipe_entries WHERE recipe_id IN (SELECT id FROM parallax_restored_recipes);",
        "DELETE FROM tradeskill_recipe WHERE id IN (SELECT id FROM parallax_restored_recipes);",
        "DELETE FROM parallax_restored_recipes;",
        "DELETE FROM parallax_bagtype_originals;",
        "DELETE FROM parallax_recipe_originals;",
        "DELETE FROM items WHERE id IN (SELECT item_id FROM parallax_restored_items);",
        "DELETE FROM parallax_item_eras WHERE item_id IN (SELECT item_id FROM parallax_restored_items);",
        "DELETE FROM parallax_restored_items;",
        "INSERT IGNORE INTO parallax_steps_off (step) VALUES ('tradeskills');",
    ]) + "\n"


RESEARCH_GROUPS = ("research-revamp", "BC-research-", "G3-research-")


def research_ids(recipes: list[Recipe]) -> list[int]:
    return sorted(r.id for r in recipes if r.group.startswith(RESEARCH_GROUPS))


def scroll_report_sql(era: int, data: Data) -> str:
    """Read-only: each result item of a disabled research recipe, with its other sources at era (loot rows,
    merchant rows, other enabled recipes). An item with all three at 0 has no source left but a quest, which the
    report checks separately (DECISIONS 2026-11-11, ruling 3)."""
    _check_era(era)
    disabled = ", ".join(map(str, disabled_ids(era, data.recipes)))
    return (f"SELECT e.item_id, it.Name, "
            f"(SELECT COUNT(*) FROM lootdrop_entries le WHERE le.item_id = e.item_id AND NOT le.min_expansion > {era}), "
            f"(SELECT COUNT(*) FROM merchantlist m WHERE m.item = e.item_id AND NOT m.min_expansion > {era}), "
            f"(SELECT COUNT(*) FROM tradeskill_recipe_entries e2 JOIN tradeskill_recipe r2 ON r2.id = e2.recipe_id "
            f"WHERE e2.item_id = e.item_id AND e2.successcount > 0 AND r2.enabled = 1 AND NOT r2.min_expansion > {era} "
            f"AND r2.id NOT IN ({disabled})) "
            f"FROM tradeskill_recipe_entries e LEFT JOIN items it ON it.id = e.item_id "
            f"WHERE e.recipe_id IN ({', '.join(map(str, research_ids(data.recipes)))}) AND e.successcount > 0 "
            f"GROUP BY e.item_id, it.Name ORDER BY e.item_id;\n")


def _option(args: list[str], name: str, default: str | None = None) -> str | None:
    if name in args:
        index = args.index(name)
        if index + 1 < len(args):
            return args[index + 1]
        raise ValueError(f"{name} needs a value")
    return default


def _era(args: list[str]) -> int:
    value = _option(args, "--era")
    if value is None or not value.isdigit():
        raise ValueError(f"--era must be 0-{LAST_ERA}, not {value!r}")
    era = int(value)
    _check_era(era)
    return era


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = _option(rest, "--dir", DATA_DIR)
        if command == "restore-sql":
            sys.stdout.write(restore_sql())
        elif command == "apply-sql":
            data = load(directory)
            problems = name_problems(data)
            if problems:
                raise ValueError("restored item rows do not match their references: " + "; ".join(problems))
            sys.stdout.write(apply_sql(_era(rest), data))
        elif command == "check-sql":
            sys.stdout.write(check_sql(_era(rest), load(directory)))
        elif command == "scroll-report-sql":
            sys.stdout.write(scroll_report_sql(_era(rest), load(directory, rows=False)))
        elif command == "held-sql":
            sys.stdout.write(held_sql())
        elif command == "undo-sql":
            sys.stdout.write(undo_sql())
        elif command == "columns-check-sql":
            sys.stdout.write(columns_check_sql(load(directory)))
        elif command == "fetch-rows":       # fetch-rows ROWS.tsv TYPES.tsv: write item-rows.json into --dir
            with open(rest[0]) as rows_file, open(rest[1]) as types_file:
                columns, rows = rows_from_tsv(rows_file.read(), types_file.read())
            with open(os.path.join(directory, "item-rows.json"), "w") as handle:
                json.dump({"columns": columns, "rows": {str(k): v for k, v in sorted(rows.items())}}, handle, indent=0)
                handle.write("\n")
        else:
            print("usage: python3 -m parallax_eqemu.eradata.tradeskills restore-sql | apply-sql --era N | columns-check-sql | "
                  "check-sql --era N | held-sql | undo-sql | fetch-rows ROWS.tsv TYPES.tsv  [--dir D]",
                  file=sys.stderr)
            return 2
    except (ValueError, OSError, KeyError) as error:
        print(f"tradeskills {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
