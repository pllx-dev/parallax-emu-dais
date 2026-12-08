"""Item eras, the min_expansion tags that hide later items, and the leak check."""

import sys
from dataclasses import dataclass

from parallax_eqemu import era as eras_module
from parallax_eqemu.eradata import Query, as_int, categories, handedits

LAST_ERA = eras_module.LAST_ERA
REFERENCE_CAP = 4   # TAKP and p2002 stop at Planes of Power


@dataclass(frozen=True)
class ItemEra:
    era: int | None
    source: str
    review: bool


@dataclass(frozen=True)
class Tag:
    table: str
    key: tuple[int, ...]
    min_expansion: int
    reason: str


def decide(in_reference: bool, drop: int | None, merchant: int | None) -> ItemEra:
    if in_reference:
        if drop is None:
            if merchant is None:
                return ItemEra(0, "reference", False)
            return ItemEra(min(merchant, REFERENCE_CAP), "reference+merchant", False)
        if drop <= REFERENCE_CAP:
            return ItemEra(drop, "reference+drop", False)
        return ItemEra(REFERENCE_CAP, f"conflict: in TAKP/p2002 but drops only from era {drop}", True)
    if drop is None:
        if merchant is None:
            return ItemEra(REFERENCE_CAP + 1, "not in TAKP/p2002; no drop or merchant", False)
        return ItemEra(max(REFERENCE_CAP + 1, merchant), "merchant", True)
    if drop > REFERENCE_CAP:
        return ItemEra(drop, "drop", False)
    return ItemEra(REFERENCE_CAP + 1, f"conflict: not in TAKP/p2002 but drops in era {drop}", True)


SPAWN_ZONE = ("JOIN {p}spawnentry se ON se.npcID = n.id "
              "JOIN {p}spawn2 s ON s.spawngroupID = se.spawngroupID "
              "JOIN {p}zone z ON z.short_name = s.zone AND z.version = 0 ")
DROP_SQL = ("SELECT le.item_id, MIN(z.expansion) FROM {p}lootdrop_entries le "
            "JOIN {p}loottable_entries lte ON lte.lootdrop_id = le.lootdrop_id "
            "JOIN {p}npc_types n ON n.loottable_id = lte.loottable_id " + SPAWN_ZONE + "GROUP BY le.item_id")
MERCHANT_SQL = ("SELECT m.item, MIN(z.expansion) FROM {p}merchantlist m "
                "JOIN {p}npc_types n ON n.merchant_id = m.merchantid " + SPAWN_ZONE + "GROUP BY m.item")


def _ids(query: Query, sql: str) -> set[int]:
    return {as_int(row[0]) for row in query(sql)}


def _pairs(query: Query, sql: str) -> dict[int, int]:
    return {as_int(row[0]): as_int(row[1]) for row in query(sql)}


def item_eras(query: Query, somw="somw.", peq="peq.", takp="takp.", p2002="p2002.") -> dict[int, ItemEra]:
    somw_items = _ids(query, f"SELECT id FROM {somw}items")
    peq_items = _ids(query, f"SELECT id FROM {peq}items")
    reference = _ids(query, f"SELECT id FROM {takp}items") | _ids(query, f"SELECT id FROM {p2002}items")
    drops = _pairs(query, DROP_SQL.format(p=peq))
    merchants = _pairs(query, MERCHANT_SQL.format(p=peq))
    result = {}
    for item in somw_items:
        if item not in peq_items:
            result[item] = ItemEra(None, "custom (SoM-W only)", False)
        else:
            result[item] = decide(item in reference, drops.get(item), merchants.get(item))
    return result


def apply_overrides(eras: dict[int, ItemEra], overrides: dict[int, int]) -> dict[int, ItemEra]:
    result = dict(eras)
    for item, era in overrides.items():
        result[item] = ItemEra(era, "owner", False)
    return result


TAG_TABLES = {
    "merchantlist": ("merchantid", "slot"),
    "lootdrop_entries": ("lootdrop_id", "item_id"),
    "ground_spawns": ("id",),
    "forage": ("id",),
    "fishing": ("id",),
    "starting_items": ("id",),
    "tradeskill_recipe": ("id",),
    "start_zones": ("player_choice", "player_class", "player_deity", "player_race", "start_zone"),
}

# Each query returns: key columns..., item, current min_expansion, zone era (NULL when no zone).
ROW_SQL = {
    "merchantlist": ("SELECT m.merchantid, m.slot, m.item, m.min_expansion, MIN(z.expansion) FROM {p}merchantlist m "
                     "LEFT JOIN {p}npc_types n ON n.merchant_id = m.merchantid "
                     "LEFT JOIN {p}spawnentry se ON se.npcID = n.id "
                     "LEFT JOIN {p}spawn2 s ON s.spawngroupID = se.spawngroupID "
                     "LEFT JOIN {p}zone z ON z.short_name = s.zone AND z.version = 0 "
                     "GROUP BY m.merchantid, m.slot, m.item, m.min_expansion"),
    "lootdrop_entries": ("SELECT le.lootdrop_id, le.item_id, le.item_id, le.min_expansion, MIN(z.expansion) "
                         "FROM {p}lootdrop_entries le "
                         "LEFT JOIN {p}loottable_entries lte ON lte.lootdrop_id = le.lootdrop_id "
                         "LEFT JOIN {p}npc_types n ON n.loottable_id = lte.loottable_id "
                         "LEFT JOIN {p}spawnentry se ON se.npcID = n.id "
                         "LEFT JOIN {p}spawn2 s ON s.spawngroupID = se.spawngroupID "
                         "LEFT JOIN {p}zone z ON z.short_name = s.zone AND z.version = 0 "
                         "GROUP BY le.lootdrop_id, le.item_id, le.min_expansion"),
    "ground_spawns": ("SELECT g.id, g.item, g.min_expansion, z.expansion FROM {p}ground_spawns g "
                      "LEFT JOIN {p}zone z ON z.zoneidnumber = g.zoneid AND z.version = 0"),
    "forage": ("SELECT f.id, f.Itemid, f.min_expansion, z.expansion FROM {p}forage f "
               "LEFT JOIN {p}zone z ON z.zoneidnumber = f.zoneid AND z.version = 0"),
    "fishing": ("SELECT f.id, f.Itemid, f.min_expansion, z.expansion FROM {p}fishing f "
                "LEFT JOIN {p}zone z ON z.zoneidnumber = f.zoneid AND z.version = 0"),
    "starting_items": "SELECT id, item_id, min_expansion, NULL FROM {p}starting_items",
    "tradeskill_recipe": ("SELECT r.id, e.item_id, r.min_expansion, NULL FROM {p}tradeskill_recipe r "
                          "JOIN {p}tradeskill_recipe_entries e ON e.recipe_id = r.id AND e.successcount > 0"),
}


def _peq_tags(query: Query, table: str, peq: str) -> dict[tuple, int]:
    """PEQ's own tags, keyed by the row key plus the item (so a reused slot never borrows another item's tag)."""
    rows = query(ROW_SQL[table].format(p=peq))
    width = len(TAG_TABLES[table])
    found = {}
    for row in rows:
        tag = as_int(row[width + 1])
        if tag is not None and tag >= 0:
            found[tuple(as_int(v) for v in row[:width + 1])] = tag
    return found


def _global_lootdrops(query: Query, somw: str) -> set[int]:
    """Lootdrops reachable from an enabled global_loot row: they drop everywhere, whatever zone an NPC is in."""
    return _ids(query, f"SELECT DISTINCT lte.lootdrop_id FROM {somw}global_loot g "
                       f"JOIN {somw}loottable_entries lte ON lte.loottable_id = g.loottable_id WHERE g.enabled = 1")


def compute_tags(query: Query, eras: dict[int, ItemEra], somw="somw.", peq="peq.") -> list[Tag]:
    """Tags only ever hide more: a row is tagged only when the wanted era is above its current min_expansion."""
    tags: dict[tuple[str, tuple], Tag] = {}
    everywhere = _global_lootdrops(query, somw)
    for table, sql in ROW_SQL.items():
        width = len(TAG_TABLES[table])
        peq_tags = _peq_tags(query, table, peq)
        for row in query(sql.format(p=somw)):
            key = tuple(as_int(v) for v in row[:width])
            item, current, zone_era = as_int(row[width]), as_int(row[width + 1]), as_int(row[width + 2]) or 0
            if table == "lootdrop_entries" and key[0] in everywhere:
                zone_era = 0
            item_era = eras.get(item)
            if item_era is None or item_era.era is None:
                continue
            copied = peq_tags.get(key + (item,))
            needed = item_era.era if item_era.era > zone_era else None
            candidates = [value for value in (copied, needed) if value is not None]
            if not candidates:
                continue
            wanted = max(candidates)
            if copied is not None and copied >= (needed if needed is not None else copied):
                reason = "PEQ tag"
            else:
                reason = f"item {item} era {item_era.era} ({item_era.source})"
            if current is not None and current >= wanted:
                continue
            # A recipe with several results keeps the latest era.
            previous = tags.get((table, key))
            if previous is None or wanted > previous.min_expansion:
                tags[(table, key)] = Tag(table, key, wanted, reason)
    for row in query(f"SELECT player_choice, player_class, player_deity, player_race, start_zone, min_expansion "
                     f"FROM {somw}start_zones"):
        key = tuple(as_int(v) for v in row[:5])
        current = as_int(row[5])
        wanted = eras_module.combo_min_era(key[3], key[1])
        if wanted > 0 and (current is None or current < wanted):
            tags[("start_zones", key)] = Tag("start_zones", key, wanted, "race/class era")
    return list(tags.values())


def _chunks(rows: list[str], size: int = 1000):
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


def item_eras_sql(eras: dict[int, ItemEra]) -> str:
    rows = [f"({item}, {value.era})" for item, value in sorted(eras.items()) if value.era is not None]
    lines = ["DELETE FROM parallax_item_eras;"]
    lines += [f"INSERT INTO parallax_item_eras (item_id, era) VALUES {', '.join(chunk)};" for chunk in _chunks(rows)]
    return "\n".join(lines) + "\n"


def tag_originals(query: Query, somw="somw.") -> list[Tag]:
    """Every template row that carries its own min_expansion: what a pack's tag would overwrite."""
    found = []
    for table, columns in {**TAG_TABLES, "spawn2": ("id",)}.items():   # spawn2: the translocator switch restores it
        for row in query(f"SELECT {', '.join(columns)}, min_expansion FROM {somw}{table} WHERE min_expansion <> -1"):
            found.append(Tag(table, tuple(as_int(v) for v in row[:-1]), as_int(row[-1]), "template"))
    return sorted(found, key=lambda t: (t.table, t.key))


def _rows(tags: list[Tag]) -> list[str]:
    out = []
    for tag in sorted(tags, key=lambda t: (t.table, t.key)):
        key = list(tag.key) + [0] * (5 - len(tag.key))
        out.append(f"('{tag.table}', {', '.join(str(k) for k in key)}, {tag.min_expansion})")
    return out


def _join_on(alias: str, table: str, columns: tuple[str, ...]) -> str:
    keys = " AND ".join(f"{alias}.k{i} = t.{column}" for i, column in enumerate(columns, 1))
    return f"{alias}.table_name = '{table}' AND {keys}"


def tags_sql(tags: list[Tag], originals: list[Tag]) -> str:
    """Load originals, restore every row the server's current tags touched, then apply the new tags."""
    lines = ["DELETE FROM parallax_tag_originals;"]
    lines += [f"INSERT INTO parallax_tag_originals (table_name, k1, k2, k3, k4, k5, min_expansion) "
              f"VALUES {', '.join(chunk)};" for chunk in _chunks(_rows(originals))]
    for table, columns in TAG_TABLES.items():
        free = handedits.where(table, columns, "min_expansion")
        lines.append(f"UPDATE {table} t JOIN parallax_tags p ON {_join_on('p', table, columns)} "
                     f"SET t.min_expansion = -1{free};")
        lines.append(f"UPDATE {table} t JOIN parallax_tags p ON {_join_on('p', table, columns)} "
                     f"JOIN parallax_tag_originals o ON {_join_on('o', table, columns)} "
                     f"SET t.min_expansion = o.min_expansion{free};")
    lines.append("DELETE FROM parallax_tags;")
    lines += [f"INSERT INTO parallax_tags (table_name, k1, k2, k3, k4, k5, min_expansion) VALUES {', '.join(chunk)};"
              for chunk in _chunks(_rows(tags))]
    for table, columns in TAG_TABLES.items():
        lines.append(f"UPDATE {table} t JOIN parallax_tags p ON {_join_on('p', table, columns)} "
                     f"SET t.min_expansion = p.min_expansion{handedits.where(table, columns, 'min_expansion')};")
    return "\n".join(lines) + "\n"


# v9.1: a dead fishing/forage/ground row the tradeskills step hid sits at 99 whatever its tags say.
HIDDEN = "CASE WHEN hd.k1 IS NOT NULL THEN 99 END"


def _hidden_join(prefix: str, table: str, columns: tuple[str, ...]) -> str:
    return f"LEFT JOIN {prefix}parallax_source_hides hd ON {_join_on('hd', table, columns)} "


def _untouched(prefix: str, table: str, columns: tuple[str, ...]) -> str:
    """Ruling C (Task 12): the row's key is not one the recorded audit layer touched (parallax_audit_keys)."""
    return f" AND NOT EXISTS (SELECT 1 FROM {prefix}parallax_audit_keys a WHERE {_join_on('a', table, columns)})"


def stale_sql(prefix: str = "", audit_keys: bool = False) -> str:
    """One count: rows whose min_expansion is neither the switch tag, the current tag nor the template original.
    audit_keys: leave out the keys the audit layer touched (its rows keep vanilla's own min_expansion)."""
    parts = []
    for table, columns in TAG_TABLES.items():
        parts.append(f"(SELECT COUNT(*) FROM {prefix}{table} t "
                     f"LEFT JOIN {prefix}parallax_switch_tags s ON {_join_on('s', table, columns)} "
                     f"LEFT JOIN {prefix}parallax_tags p ON {_join_on('p', table, columns)} "
                     f"LEFT JOIN {prefix}parallax_tag_originals o ON {_join_on('o', table, columns)} "
                     f"{_hidden_join(prefix, table, columns)}"
                     f"WHERE t.min_expansion <> COALESCE({HIDDEN}, s.min_expansion, p.min_expansion, o.min_expansion, -1)"
                     f"{handedits.guard(table, columns, 'min_expansion', prefix=prefix)}"
                     f"{_untouched(prefix, table, columns) if audit_keys else ''})")
    return "SELECT " + " + ".join(parts)


def tag_check_sql(prefix: str = "", audit_keys: bool = False) -> str:
    """(pack tags in place, pack tags): a row a category switch holds counts as in place (switch-check-sql checks
    it against its switch). audit_keys: a tag on a key the audit layer touched counts as in place too."""
    p = prefix
    parts = [f"(SELECT COUNT(*) FROM {p}{table} t JOIN {p}parallax_tags p ON {_join_on('p', table, columns)} "
             f"LEFT JOIN {p}parallax_switch_tags s ON {_join_on('s', table, columns)} "
             f"{_hidden_join(p, table, columns)}"
             f"WHERE (t.min_expansion = COALESCE({HIDDEN}, s.min_expansion, p.min_expansion) "
             f"OR {handedits.edited(table, columns, 'min_expansion', prefix=p)})"
             f"{_untouched(p, table, columns) if audit_keys else ''})"
             for table, columns in TAG_TABLES.items()]
    if audit_keys:
        same = " AND ".join(f"a.{key} = p.{key}" for key in KEYS)
        parts.append(f"(SELECT COUNT(*) FROM {p}parallax_tags p WHERE EXISTS (SELECT 1 FROM {p}parallax_audit_keys a "
                     f"WHERE a.table_name = p.table_name AND {same}))")
    return f"SELECT {' + '.join(parts)}, (SELECT COUNT(*) FROM {p}parallax_tags);\n"


# Category switches (L1 addendum §4): `off` hides an item's rows at every era, `on` opens them at every era.
SWITCH_GATE = {"off": 99, "on": -1}
SWITCH_KEYS = {**{table: columns for table, columns in TAG_TABLES.items() if table != "start_zones"},
               "spawn2": ("id",)}       # translocators (owner 2026-10-16): spawn points switched by their NPCs
SWITCH_TABLES = tuple(SWITCH_KEYS)
ITEM_COLUMN = {"merchantlist": "item", "lootdrop_entries": "item_id", "ground_spawns": "item", "forage": "Itemid",
               "fishing": "Itemid", "starting_items": "item_id"}
KEYS = ("k1", "k2", "k3", "k4", "k5")


def _key_columns(table: str) -> str:
    columns = [f"t.{column}" for column in SWITCH_KEYS[table]]
    columns += ["0"] * (len(KEYS) - len(columns))
    return ", ".join(f"{column} AS {key}" for column, key in zip(columns, KEYS))


def _switch_sources(table: str, p: str) -> list[str]:
    """SELECTs of (k1..k5, category) for every applying category behind a row of table."""
    def category(kind: str, item: str) -> str:
        return f"JOIN {p}parallax_item_categories c ON c.kind = '{kind}' AND c.id = {item} AND c.applies = 1"
    head = f"SELECT {_key_columns(table)}, c.category AS category FROM {p}{table} t "
    if table == "spawn2":
        # a spawn point goes with the category only when every NPC of its group carries it
        return [head + f"JOIN {p}spawnentry e ON e.spawngroupID = t.spawngroupID " + category("npc", "e.npcID")
                + f" WHERE NOT EXISTS (SELECT 1 FROM {p}spawnentry o LEFT JOIN {p}parallax_item_categories k "
                  "ON k.kind = 'npc' AND k.id = o.npcID AND k.applies = 1 AND k.category = c.category "
                  "WHERE o.spawngroupID = t.spawngroupID AND k.id IS NULL)"]
    if table == "tradeskill_recipe":
        return [head + category("recipe", "t.id"),
                head + f"JOIN {p}tradeskill_recipe_entries e ON e.recipe_id = t.id AND e.successcount > 0 "
                + category("item", "e.item_id")]
    sources = [head + category("item", f"t.{ITEM_COLUMN[table]}")]
    if table == "merchantlist":
        # kind 'merchant': an item off the merchants only, its drops and other sources untouched (spellvendors,
        # owner 2026-11-29)
        sources.append(head + category("merchant", "t.item"))
        # kind 'berserkerkit': only the merchant rows in PoK and the Berserker starting cities (owner 2026-11-29)
        from parallax_eqemu.eradata import berserkerkit
        sources.append(head + category("berserkerkit", "t.item") + f" WHERE t.merchantid IN "
                       f"({berserkerkit.zone_merchants(p)})")
    return sources


def _switch_select(table: str, p: str) -> str:
    """(k1..k5, gate) for every row of table that a category switched on or off decides; off wins over on."""
    gate = " ".join(f"WHEN '{state}' THEN {value}" for state, value in SWITCH_GATE.items())
    states = ", ".join(f"'{state}'" for state in SWITCH_GATE)
    keys = ", ".join(f"src.{key}" for key in KEYS)
    sources = " UNION ALL ".join(_switch_sources(table, p))
    return (f"SELECT {keys}, MAX(CASE w.state {gate} END) AS gate FROM ({sources}) src "
            f"JOIN {p}parallax_switches w ON w.category = src.category AND w.state IN ({states}) "
            f"GROUP BY {keys}")


def _same_key(left: str, right: str) -> str:
    return " AND ".join(f"{left}.{key} = {right}.{key}" for key in KEYS)


def switch_sql(states: dict[str, str]) -> str:
    """Store the given switch states (the rest stay as stored), restore every row the previous switch tags
    touched to its pack tag or template original, then tag and set every row an on/off category decides."""
    categories.check_switches(states)
    lines = []
    if states:
        values = ", ".join(f"('{category}', '{state}')" for category, state in states.items())
        lines.append(f"INSERT INTO parallax_switches (category, state) VALUES {values} "
                     "ON DUPLICATE KEY UPDATE state = VALUES(state);")
    for table in SWITCH_TABLES:
        columns = SWITCH_KEYS[table]
        lines.append(f"UPDATE {table} t JOIN parallax_switch_tags s ON {_join_on('s', table, columns)} "
                     f"LEFT JOIN parallax_tags p ON {_join_on('p', table, columns)} "
                     f"LEFT JOIN parallax_tag_originals o ON {_join_on('o', table, columns)} "
                     "SET t.min_expansion = COALESCE(p.min_expansion, o.min_expansion, -1)"
                     f"{handedits.where(table, columns, 'min_expansion')};")
    lines.append("DELETE FROM parallax_switch_tags;")
    for table in SWITCH_TABLES:
        lines.append(f"INSERT INTO parallax_switch_tags (table_name, {', '.join(KEYS)}, min_expansion) "
                     f"SELECT '{table}', {', '.join(f'g.{key}' for key in KEYS)}, g.gate "
                     f"FROM ({_switch_select(table, '')}) g;")
    for table in SWITCH_TABLES:
        lines.append(f"UPDATE {table} t JOIN parallax_switch_tags s ON {_join_on('s', table, SWITCH_KEYS[table])} "
                     f"SET t.min_expansion = s.min_expansion{handedits.where(table, SWITCH_KEYS[table], 'min_expansion')};")
    return "\n".join(lines) + "\n"


LATE_KINDS = ("merchant", "berserkerkit")


def late_switch_sql(kinds: tuple = LATE_KINDS) -> str:
    """The merchant-row kinds (spellvendors, berserkerkit; owner 2026-11-29) once more at the end of an era run. Steps
    that re-add their merchant rows after the switch pass (spec B's merchants, from its restore/apply pair) would
    otherwise keep their own gate: proof pea-vendors 2026-11-29 found the PoK Berserker and spec B rows untouched. Only
    rows those kinds decide and that have no switch tag yet are tagged (their gate from every category, off wins) and
    set; the next era run's switch pass restores them as any tagged row (their tag original), and undo the same."""
    table, columns = "merchantlist", SWITCH_KEYS["merchantlist"]
    kinds_in = ", ".join(f"'{k}'" for k in kinds)
    mine = (f"SELECT DISTINCT {_key_columns(table)} FROM {table} t JOIN parallax_item_categories c ON c.kind IN "
            f"({kinds_in}) AND c.id = t.item AND c.applies = 1")
    keys = ", ".join(f"g.{key}" for key in KEYS)
    return (f"INSERT INTO parallax_switch_tags (table_name, {', '.join(KEYS)}, min_expansion) "
            f"SELECT '{table}', {keys}, g.gate FROM ({_switch_select(table, '')}) g "
            f"JOIN ({mine}) m ON {_same_key('m', 'g')} "
            f"WHERE NOT EXISTS (SELECT 1 FROM parallax_switch_tags s WHERE s.table_name = '{table}' AND "
            f"{_same_key('s', 'g')});\n"
            f"UPDATE {table} t JOIN parallax_switch_tags s ON {_join_on('s', table, columns)} "
            f"JOIN parallax_item_categories c ON c.kind IN ({kinds_in}) AND c.id = t.item AND c.applies = 1 "
            f"SET t.min_expansion = s.min_expansion{handedits.where(table, columns, 'min_expansion')};\n")


def switch_check_sql(prefix: str = "") -> str:
    """One count (must be 0): rows an on/off category decides without the right switch tag, switch tags no on/off
    category stands behind (a category now at `era`), and rows whose min_expansion is not their switch tag."""
    p = prefix
    parts = []
    for table in SWITCH_TABLES:
        wanted = _switch_select(table, p)
        parts.append(f"(SELECT COUNT(*) FROM ({wanted}) g LEFT JOIN {p}parallax_switch_tags s "
                     f"ON s.table_name = '{table}' AND {_same_key('s', 'g')} "
                     "WHERE s.min_expansion IS NULL OR s.min_expansion <> g.gate)")
        parts.append(f"(SELECT COUNT(*) FROM {p}parallax_switch_tags s LEFT JOIN ({wanted}) g "
                     f"ON {_same_key('s', 'g')} WHERE s.table_name = '{table}' AND g.gate IS NULL)")
        parts.append(f"(SELECT COUNT(*) FROM {p}{table} t "
                     f"JOIN {p}parallax_switch_tags s ON {_join_on('s', table, SWITCH_KEYS[table])} "
                     f"{_hidden_join(p, table, SWITCH_KEYS[table])}"
                     f"WHERE t.min_expansion <> COALESCE({HIDDEN}, s.min_expansion)"
                     f"{handedits.guard(table, SWITCH_KEYS[table], 'min_expansion', prefix=p)})")
    return "SELECT " + " + ".join(parts)


LATER = LAST_ERA  # an item leaks when its era is later than LDoN and a row in an LDoN-or-earlier zone gives it


def _open(column: str) -> str:
    """True when the row is open at LDoN or earlier; a NULL counts as open, so it can never hide a leak."""
    return f"NOT COALESCE({column}, -1) > {LATER}"


def leak_sql(prefix: str = "", detail: bool = False, specb: bool = False) -> str:
    """specb: leave out spec B's Berserker merchant rows (the Berserker switch opens Gates of Discord tomes on
    purpose; parallax_eqemu/eradata/specb.py). Only on a server, whose era_schema.sql creates that table."""
    p = prefix
    era = f"JOIN {p}parallax_item_eras e ON e.item_id = {{item}} AND e.era > {LATER} "
    spawned = (f"JOIN {p}spawnentry se ON se.npcID = n.id "
               f"JOIN {p}spawn2 s ON s.spawngroupID = se.spawngroupID AND {_open('s.min_expansion')} "
               f"JOIN {p}zone z ON z.short_name = s.zone AND z.version = 0 AND {_open('z.expansion')} ")
    parts = [
        f"SELECT 'merchant' AS kind, m.item AS item_id FROM {p}merchantlist m " + era.format(item="m.item")
        + f"JOIN {p}npc_types n ON n.merchant_id = m.merchantid " + spawned
        + f"WHERE {_open('m.min_expansion')}"
        + (f" AND NOT EXISTS (SELECT 1 FROM {p}parallax_specb_merchant x WHERE x.merchantid = m.merchantid "
           "AND x.slot = m.slot AND x.switch_name = 'berserker')"
           # the Fellowships kits switch (fellowships.py) opens The Serpent's Spine aura kits on purpose
           f" AND NOT EXISTS (SELECT 1 FROM {p}parallax_fellowship_kits_added k WHERE k.table_name = 'merchantlist' "
           "AND k.k1 = m.merchantid AND k.k2 = m.slot)"
           # and the Fellowships switch's own list rows (the insignia; the bundles once listed)
           f" AND NOT EXISTS (SELECT 1 FROM {p}parallax_fellowships_added f WHERE f.table_name = 'merchantlist' "
           "AND f.k1 = m.merchantid AND f.k2 = m.slot)" if specb else ""),
        f"SELECT 'loot' AS kind, le.item_id AS item_id FROM {p}lootdrop_entries le " + era.format(item="le.item_id")
        + f"JOIN {p}loottable_entries lte ON lte.lootdrop_id = le.lootdrop_id "
        + f"JOIN {p}npc_types n ON n.loottable_id = lte.loottable_id " + spawned
        + f"WHERE {_open('le.min_expansion')}",
        f"SELECT 'global loot' AS kind, le.item_id AS item_id FROM {p}lootdrop_entries le "
        + era.format(item="le.item_id")
        + f"JOIN {p}loottable_entries lte ON lte.lootdrop_id = le.lootdrop_id "
        + f"JOIN {p}global_loot g ON g.loottable_id = lte.loottable_id AND g.enabled = 1 "
        + f"AND {_open('g.min_expansion')} WHERE {_open('le.min_expansion')}",
        f"SELECT 'ground spawn' AS kind, g.item AS item_id FROM {p}ground_spawns g " + era.format(item="g.item")
        + f"JOIN {p}zone z ON z.zoneidnumber = g.zoneid AND z.version = 0 AND {_open('z.expansion')} "
        + f"WHERE {_open('g.min_expansion')}",
    ]
    for kind, table in (("forage", "forage"), ("fishing", "fishing")):
        parts.append(f"SELECT '{kind}' AS kind, f.Itemid AS item_id FROM {p}{table} f " + era.format(item="f.Itemid")
                     + f"LEFT JOIN {p}zone z ON z.zoneidnumber = f.zoneid AND z.version = 0 "
                     + f"WHERE {_open('f.min_expansion')} "
                     + f"AND (f.zoneid = 0 OR (z.zoneidnumber IS NOT NULL AND {_open('z.expansion')}))")
    parts.append(f"SELECT 'starting item' AS kind, si.item_id AS item_id FROM {p}starting_items si "
                 + era.format(item="si.item_id") + f"WHERE {_open('si.min_expansion')}")
    parts.append(f"SELECT 'tradeskill' AS kind, te.item_id AS item_id FROM {p}tradeskill_recipe r "
                 + f"JOIN {p}tradeskill_recipe_entries te ON te.recipe_id = r.id AND te.successcount > 0 "
                 + era.format(item="te.item_id") + f"WHERE {_open('r.min_expansion')}")
    union = " UNION ALL ".join(parts)
    if detail:
        return f"SELECT DISTINCT kind, item_id FROM ({union}) leaks"
    return f"SELECT COUNT(*) FROM ({union}) leaks"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command = args[:1]
    if command == ["late-switch-sql"]:
        sys.stdout.write(late_switch_sql())
        return 0
    if command == ["switch-sql"]:
        try:
            states = dict(categories.parse_switch(token) for token in " ".join(args[1:]).split())
        except ValueError as error:
            print(f"switch-sql: {error}", file=sys.stderr)
            return 2
        sys.stdout.write(switch_sql(states))
    elif command == ["switch-check-sql"]:
        sys.stdout.write(switch_check_sql() + ";\n")
    elif command == ["tag-check-sql"]:
        sys.stdout.write(tag_check_sql(audit_keys="--audit-keys" in args[1:]))
    elif command == ["stale-sql"]:
        sys.stdout.write(stale_sql(audit_keys="--audit-keys" in args[1:]) + ";\n")
    elif command == ["leak-sql"]:
        sys.stdout.write(leak_sql(specb="--specb" in args[1:]) + ";\n")
    else:
        print("usage: python3 -m parallax_eqemu.eradata.items tag-check-sql|stale-sql [--audit-keys]|leak-sql|"
              "switch-check-sql|switch-sql [category=state ...]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
