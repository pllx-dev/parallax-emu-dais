"""Spec B: the Drakkin, Berserker and Froglok switches (plan docs/superpowers/plans/2026-11-13-spec-b-plan.md, build
slices 2026-11-14-spec-b-build.md; owner build go 2026-11-14).

An every-run era step. Switches live in parallax_server (drakkin, berserker, froglok: 1 = on; 0 or NULL = off, which
for Froglok means "by the era dial", LoY = 5). froglok_home: NULL = by era (PoK below LoY, Gukta from LoY, owner Q5),
or 'pok' / 'gukta'.

Halves, run by remote/era.sh:
- restore_sql() before the pack files: every value this step changed goes back to its original
  (parallax_specb_originals), and every row it added is deleted (parallax_specb_added). A start_zones row with an
  active Dais hand edit of min_expansion is left alone, with its record.
- combos_sql(era) after the audit layer and before layer C (which rebuilds char_create_combinations from
  parallax_era_combos): character creation and start rows. It changes the pack's own reference rows, so layer C and
  the existing verify checks (combos match parallax_era_combos, no start zone for a later race/class visible, tags not
  stale) stay true by construction:
  - Drakkin on: vanilla's 13 combos (start moved from Crescent Reach to PoK, 202) are added, with a PoK start row each.
  - Berserker on: its 14 combos open (min_era 0), and so do its start rows and their era tags (min_expansion -1).
  - Froglok on: its combos open. Home PoK: a PoK copy of each combo and a PoK start row; the Rathe Mountains combos
    are hidden (min_era 99). Home Gukta: the Rathe Mountains start rows and tags open.
"""

import csv
import json
import os
import sys
from dataclasses import dataclass

from parallax_eqemu import era as eras
from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import handedits

DATA_DIR = os.path.join(os.path.dirname(__file__), "specb_data")
STEP = "specb"
SWITCHES = ("drakkin", "berserker", "froglok", "woodelf_beastlord", "froglok_monk", "beastlord")
OTHER_SWITCHES = ("research_vendor", "pok_all")  # parallax_server columns that are not race/class switches
MERCHANT_BASE = 1000000                          # spec B's PoK lists: merchantid = this + vanilla's merchant id
POK, GUKTA = 202, 50
POK_START = (-190.34, 61.89, -159.12, 127)       # ours' Berserker PoK start rows (x, y, z, heading)
POK_CHOICE = 200     # our PoK start rows: player_choice 200 + class (past the base rows' and the Berserker homes' 100+)
POK_NOTE_ROW = 970   # the class recruit notes' starting_items rows: 970 + class
NOTE_TEMPLATE = 18748   # vanilla's Tattered Note (NO DROP): the PoK recruit notes are copies of it
ALL_RACES = 65535       # the 16 playable race bits (Human 1 ... Drakkin 32768): our PoK gear copies carry all of them
POP_ERA = 4             # PoK's expansion (zone.expansion); below it PoK opens as a hub only with a PoK home
SOULBINDER_JERA = 202120
# Vaedra_Ashscale's spot (owner 2026-11-28: /loc -27.17, -19.36, -157.62, facing east; was -38, -221 beside Jera):
# her rows go in once, so every run moves the spawn the step added (a Dais hand edit wins)
VAEDRA_SPAWN, VAEDRA_SPOT = 3202900, (-19.36, -27.17, -157.62, 384.0)
LOY = 5
DRAKKIN, FROGLOK, BERSERKER = 522, 330, 16
# the 2014 anniversary combos (plan docs/superpowers/plans/2026-11-19-anniversary-combos-plan.md): Wood Elf
# Beastlord from Luclin (era 3), Froglok Monk while Frogloks are playable
WOODELF, BEASTLORD, MONK = 4, 15, 7
WE_BST_ERA = 3
HIDDEN_ERA = 99
COMBO_KEYS = ("race", "class", "deity", "start_zone")
START_KEYS = ("player_choice", "player_class", "player_deity", "player_race", "start_zone")
TAG_KEYS = ("k1", "k2", "k3", "k4", "k5")
KEYS = ("k1", "k2", "k3", "k4", "k5")
KIT_COPY = 1000                                  # Froglok home PoK: starting_items row id + 1000 = its PoK copy
# spec B's starting rows use 800 + vanilla's id: the pack's cleanup removed vanilla's 138-146 ("item missing") and
# verify keeps them gone; spec B brings the items, so the rows come back under ids of its own
CHUNK = 500
# the anniversary notes moved under the item link limit, 1,048,574 (coordinator GO 2026-11-23; tests/test_item_id_limit)
RENUMBERED = {3018850: 500101, 3018851: 500102}
INTERMEDIATE_NOTE_IDS = {1000101: 500101, 1000102: 500102}


@dataclass(frozen=True)
class Combo:
    allocation_id: int
    race: int
    klass: int
    deity: int
    start_zone: int
    expansions_req: int


@dataclass(frozen=True)
class StartingItem:
    id: int
    class_list: str
    race_list: str
    deity_list: str
    zone_id_list: str
    item_id: int
    item_charges: int
    switch: str


@dataclass(frozen=True)
class RowBlock:
    """Rows from vanilla added while one switch is on: table -> {"columns": [...], "rows": [[...], ...]}."""
    switch: str
    tables: dict
    gate: str = ""                  # "", "era3" (Luclin or Beastlords early), "frogloks" (playable), "ldon6" (era 6 + ldon)


GATES = ("", "era3", "frogloks", "ldon6")

# tables a row block may hold, in insert order, with their key columns (deletes run in reverse)
ROW_KEYS = {"npc_types": ("id",), "spawngroup": ("id",), "spawnentry": ("spawngroupID", "npcID"),
            "spawn2": ("id",), "merchantlist": ("merchantid", "slot"),
            "start_zones": ("player_choice", "player_class", "player_deity", "player_race", "start_zone"),
            "char_create_point_allocations": ("id",), "books": ("id",), "pets_beastlord_data": ("player_race",)}
ROW_BLOCKS = ("guildmasters", "pok-npcs", "pok-berserker", "berserker-starts", "berserker-cities",
              "woodelf-beastlord", "froglok-monk", "drakkin-agent")
ANNIVERSARY = {"woodelf_beastlord": (WOODELF, BEASTLORD), "froglok_monk": (FROGLOK, MONK)}


@dataclass(frozen=True)
class Data:
    drakkin_combos: tuple
    item_columns: tuple = ()
    item_rows: dict = None          # item id -> vanilla row (values in item_columns order), id already ours
    starting_items: tuple = ()
    row_blocks: dict = None         # name -> RowBlock
    berserker_combos: tuple = ()    # vanilla's Berserker home-city combos (berserker-combos.csv)
    pok_lists: dict = None          # pok-lists.json: columns, repoint [{npc_id, name, merchant_id}], rows [{row, era, switch}]
    anniversary_combos: tuple = ()  # anniversary-combos.csv: Wood Elf Beastlord, Froglok Monk


def load(directory: str = DATA_DIR) -> Data:
    combos = []
    with open(os.path.join(directory, "drakkin-combos.csv"), newline="") as handle:
        for row in csv.DictReader(handle):
            combo = Combo(int(row["allocation_id"]), int(row["race"]), int(row["class"]), int(row["deity"]),
                          int(row["start_zone"]), int(row["expansions_req"]))
            if combo.race != DRAKKIN or combo.start_zone != POK:
                raise ValueError(f"drakkin-combos.csv: {combo} is not a Drakkin combo starting in PoK")
            combos.append(combo)
    if len({(c.klass, c.deity) for c in combos}) != len(combos):
        raise ValueError("drakkin-combos.csv: a class/deity twice")
    drakkin = tuple(combos)
    combos = []
    with open(os.path.join(directory, "berserker-combos.csv"), newline="") as handle:
        for row in csv.DictReader(handle):
            combo = Combo(int(row["allocation_id"]), int(row["race"]), int(row["class"]), int(row["deity"]),
                          int(row["start_zone"]), int(row["expansions_req"]))
            if combo.klass != BERSERKER or combo.start_zone == POK:
                raise ValueError(f"berserker-combos.csv: {combo} is not a Berserker home-city combo")
            combos.append(combo)
    anniversary = []
    with open(os.path.join(directory, "anniversary-combos.csv"), newline="") as handle:
        for row in csv.DictReader(handle):
            combo = Combo(int(row["allocation_id"]), int(row["race"]), int(row["class"]), int(row["deity"]),
                          int(row["start_zone"]), int(row["expansions_req"]))
            if ANNIVERSARY.get(row["switch"]) != (combo.race, combo.klass):
                raise ValueError(f"anniversary-combos.csv: {combo} is not the {row['switch']} combo")
            anniversary.append(combo)
    with open(os.path.join(directory, "item-rows.json")) as handle:
        items = json.load(handle)
    at = items["columns"].index("id")
    rows = {row[at]: row for row in items["rows"]}
    with open(os.path.join(directory, "items.csv"), newline="") as handle:
        listed = {int(row["item_id"]) for row in csv.DictReader(handle)}
    if listed != set(rows):
        raise ValueError(f"items.csv and item-rows.json differ: {sorted(listed ^ set(rows))}")
    starting = []
    with open(os.path.join(directory, "starting-items.csv"), newline="") as handle:
        for row in csv.DictReader(handle):
            item = StartingItem(int(row["id"]), row["class_list"], row["race_list"], row["deity_list"],
                                row["zone_id_list"], int(row["item_id"]), int(row["item_charges"]), row["switch"])
            if item.switch not in SWITCHES or item.id >= KIT_COPY:
                raise ValueError(f"starting-items.csv: bad row {item}")
            starting.append(item)
    blocks = {}
    for name in ROW_BLOCKS:
        with open(os.path.join(directory, f"{name}.json")) as handle:
            block = json.load(handle)
        if (block["switch"] not in SWITCHES + ("",) or not set(block["tables"]) <= set(ROW_KEYS)
                or block.get("gate", "") not in GATES):
            raise ValueError(f"{name}.json: bad switch, table or gate")
        blocks[name] = RowBlock(block["switch"], block["tables"], block.get("gate", ""))
    with open(os.path.join(directory, "pok-lists.json")) as handle:
        pok = json.load(handle)
    if {row["switch"] for row in pok["rows"]} - {"", "berserker", "research_vendor"}:
        raise ValueError("pok-lists.json: unknown switch")
    return Data(drakkin_combos=drakkin, item_columns=tuple(items["columns"]), item_rows=rows,
                starting_items=tuple(starting), row_blocks=blocks, pok_lists=pok, berserker_combos=tuple(combos),
                anniversary_combos=tuple(anniversary))


def load_pok_starts(directory: str = DATA_DIR) -> dict:
    """pok_starts.json (deploy/pok_starts.py): class -> its PoK GM, start spot, recruit note and first gear."""
    with open(os.path.join(directory, "pok_starts.json")) as handle:
        return {int(klass): row for klass, row in json.load(handle)["classes"].items()}


def load_gear_copies(directory: str = DATA_DIR) -> dict:
    """pok_starts.json gear_copies: our all-race copy id -> the vanilla gear item it copies (owner bug 2026-11-25)."""
    with open(os.path.join(directory, "pok_starts.json")) as handle:
        return {int(copy): int(source) for copy, source in json.load(handle).get("gear_copies", {}).items()}


def switch_on(name: str) -> str:
    if name == "":
        return "(1 = 1)"
    if name not in SWITCHES + OTHER_SWITCHES:
        raise ValueError(f"unknown switch {name!r}")
    return f"(COALESCE((SELECT {name} FROM parallax_server WHERE id = 1), 0) = 1)"


def froglok_pok(era: int) -> str:
    default = "pok" if era < LOY else "gukta"
    return f"(COALESCE((SELECT froglok_home FROM parallax_server WHERE id = 1), '{default}') = 'pok')"


def pok_home_sql(era: int, alias: str = "c", race: str | None = None, klass: str | None = None) -> str:
    """A combo whose home is PoK (owner 2026-11-25): Drakkin (its switch), Froglok with the PoK home (any era), or every
    race while pok_all is on."""
    race = race or f"{alias}.race"
    return (f"(({switch_on('drakkin')} AND {race} = {DRAKKIN}) OR ({switch_on('froglok')} AND {froglok_pok(era)} AND "
            f"{race} = {FROGLOK}) OR {switch_on('pok_all')})")


def pok_homes_active(era: int) -> str:
    """Some race's home is PoK on this server: Drakkin on, Froglok on with the PoK home, or pok_all on."""
    return (f"({switch_on('drakkin')} OR ({switch_on('froglok')} AND {froglok_pok(era)}) OR "
            f"{switch_on('pok_all')})")


def hub_sql(era: int) -> str:
    """Below PoP with a PoK home active, PoK opens as a start and bind hub only (owner 2026-11-25)."""
    return "(1 = 0)" if era >= POP_ERA else f"({pok_homes_active(era)})"


def _hub_lines(era: int) -> list[str]:
    """The hub (hub_sql): PoK's zone row passes the expansion check; every PoK spawn but the 16 class GMs and
    Soulbinder Jera, its objects and ground spawns, and its books to cities out of era stay gated (min_expansion POP).
    Recorded like every spec B change; nothing at all from PoP on."""
    if era >= POP_ERA:
        return []
    hub = hub_sql(era)
    keep = ", ".join(str(n) for n in sorted([s["gm_npc"] for s in load_pok_starts().values()] + [SOULBINDER_JERA]))
    in_era = (f"EXISTS (SELECT 1 FROM zone z WHERE z.version = 0 AND LOWER(z.short_name) = LOWER(t.dest_zone) AND "
              f"(z.expansion <= {era} OR z.bypass_expansion_check = 1))")
    return (_set("zone", 1, f"{hub} AND t.short_name = 'poknowledge' AND t.version = 0")
            + _set("spawn2", POP_ERA, f"{hub} AND {_hub_spawn('t')} AND NOT EXISTS (SELECT 1 FROM spawnentry e "
                                      f"WHERE e.spawngroupID = t.spawngroupID AND e.npcID IN ({keep}))")
            + _set("object", POP_ERA, f"{hub} AND t.zoneid = {POK}")
            + _set("doors", POP_ERA, f"{hub} AND LOWER(t.zone) = 'poknowledge' AND t.opentype IN (57, 58) AND NOT "
                                     f"{in_era}"))


def _hub_spawn(alias: str) -> str:
    """A plain base PoK spawn the hub may gate: not a row another step or package added and gates itself (3000000+:
    the PoM guide, the gift guide, the events' goblins), not content-flagged, not under a category switch (proof
    pea-pok-3b step 3). Ground spawns are left to the pack's era tags."""
    return (f"{alias}.zone = 'poknowledge' AND {alias}.id < 3000000 AND IFNULL({alias}.content_flags, '') = '' AND "
            f"IFNULL({alias}.content_flags_disabled, '') = '' AND NOT EXISTS (SELECT 1 FROM parallax_switch_tags w "
            f"WHERE w.table_name = 'spawn2' AND w.k1 = {alias}.id)")


def frogloks_open(era: int) -> str:
    """Frogloks are playable: their switch is on, or the era dial reached LoY."""
    return f"({switch_on('froglok')} OR {era} >= {LOY})"


def gate_sql(gate: str, era: int) -> str:
    """era3: Luclin, or earlier with the Beastlord switch on (Beastlords early, owner 2026-11-19)."""
    return {"": "(1 = 1)", "era3": f"({era} >= {WE_BST_ERA} OR {switch_on('beastlord')})",
            "frogloks": frogloks_open(era),
            # the Drakkin Wayfarer agent (owner 2026-11-19): the LDoN era and the ldon step allowed
            "ldon6": f"({era} >= 6 AND EXISTS (SELECT 1 FROM parallax_steps_on WHERE step = 'ldon'))"}[gate]


def anniversary_open(switch: str, era: int) -> str:
    """The anniversary combo is offered: its switch is on and its gate open."""
    return f"({switch_on(switch)} AND {gate_sql('era3' if switch == 'woodelf_beastlord' else 'frogloks', era)})"


def _match(alias: str, columns: tuple, other: str = "o") -> str:
    return " AND ".join(f"{other}.{key} = {alias}.{column}" for key, column in zip(KEYS, columns)) + \
        "".join(f" AND {other}.{key} = 0" for key in KEYS[len(columns):])


def _keys_select(alias: str, columns: tuple) -> str:
    return ", ".join([f"{alias}.{column}" for column in columns] + ["0"] * (len(KEYS) - len(columns)))


# (table, key columns, the column this step changes, hand-edit guarded)
TABLES = {"parallax_era_combos": (COMBO_KEYS, "min_era", False),
          "start_zones": (START_KEYS, "min_expansion", True),
          "parallax_tags": (TAG_KEYS, "min_expansion", False),
          "bot_create_combinations": (("race",), "classes", False),
          "npc_types": (("id",), "merchant_id", True),
          "tradeskill_recipe_entries": (("id",), "item_id", False),
          "spawn2": (("id",), "min_expansion", True),
          # the PoK hub below PoP (owner 2026-11-25)
          "zone": (("id",), "bypass_expansion_check", True),
          "doors": (("id",), "min_expansion", True),
          "object": (("id",), "min_expansion", True),
          "ground_spawns": (("id",), "min_expansion", True)}
EMBLEM, EMBLEM_VANILLA = 32013, 32000
EMBLEM_RECIPES = (*range(9798, 9805), *range(9844, 9851))   # Galladan's Stormwrath, Jymall's ... of Frenzy
BERSERKER_BIT = 1 << (BERSERKER - 1)


def _guard(table: str, alias: str = "t") -> str:
    keys, column, guarded = TABLES[table]
    return handedits.guard(table, keys, column, alias) if guarded else ""


def _set(table: str, value, where: str) -> list[str]:
    """Record the original of every row `where` selects (alias t), then set the step's value on them."""
    keys, column, _ = TABLES[table]
    tag = " AND t.table_name = 'start_zones'" if table == "parallax_tags" else ""
    return [f"INSERT IGNORE INTO parallax_specb_originals (table_name, {', '.join(KEYS)}, column_name, original) "
            f"SELECT '{table}', {_keys_select('t', keys)}, '{column}', t.`{column}` FROM {table} t "
            f"WHERE {where}{tag} AND t.`{column}` <> {value}{_guard(table)};",
            f"UPDATE {table} t JOIN parallax_specb_originals o ON o.table_name = '{table}' AND {_match('t', keys)} "
            f"AND o.column_name = '{column}' SET t.`{column}` = {value} WHERE {where}{tag}{_guard(table)};"]


def _reference_sql(data: Data) -> list[str]:
    values = ", ".join(f"({c.allocation_id}, {c.race}, {c.klass}, {c.deity}, {c.start_zone}, {c.expansions_req})"
                       for c in data.drakkin_combos + data.berserker_combos + data.anniversary_combos)
    return ["DELETE FROM parallax_specb_combos;",
            "INSERT INTO parallax_specb_combos (allocation_id, race, class, deity, start_zone, expansions_req) "
            f"VALUES {values};"]


def _add_combos(source: str, where: str, min_era: str = "0") -> list[str]:
    """Add combos from `source` (alias r, columns as parallax_era_combos) that ours lacks, recorded first; min_era is
    0 unless given (pok_all copies keep the home combo's)."""
    missing = ("NOT EXISTS (SELECT 1 FROM parallax_era_combos c WHERE c.race = r.race AND c.class = r.class "
               "AND c.deity = r.deity AND c.start_zone = r.start_zone)")
    return [f"INSERT IGNORE INTO parallax_specb_added (table_name, {', '.join(KEYS)}) SELECT 'parallax_era_combos', "
            f"{_keys_select('r', COMBO_KEYS)} FROM {source} WHERE {where} AND {missing};",
            "INSERT IGNORE INTO parallax_era_combos (allocation_id, race, class, deity, start_zone, expansions_req, "
            f"min_era) SELECT r.allocation_id, r.race, r.class, r.deity, r.start_zone, r.expansions_req, {min_era} "
            f"FROM {source} JOIN parallax_specb_added a ON a.table_name = 'parallax_era_combos' "
            f"AND {_match('r', COMBO_KEYS, 'a')} WHERE {where} AND {missing};"]


def _spot_case(index: int, column: str) -> str:
    starts = load_pok_starts()
    return (f"CASE {column} " + " ".join(f"WHEN {klass} THEN {row['start'][index]}" for klass, row in sorted(starts.items()))
            + " END")


def _add_starts(where: str, era: int) -> list[str]:
    """A start row in front of the class's PoK GM (pok_starts.json), bound there, for each PoK combo `where` selects
    (alias c): player_choice POK_CHOICE + class, recorded (owner 2026-11-25, the generic PoK home start)."""
    key = f"{POK_CHOICE} + c.class"
    missing = (f"NOT EXISTS (SELECT 1 FROM start_zones s WHERE s.player_choice = {key} AND s.player_class = c.class "
               "AND s.player_deity = c.deity AND s.player_race = c.race)")
    picked = (f"c.start_zone = {POK} AND c.min_era <= {era} AND c.class IN "
              f"({', '.join(str(k) for k in sorted(load_pok_starts()))}) AND {where}")
    x, y, z, heading = (_spot_case(i, "c.class") for i in range(4))
    return [f"INSERT IGNORE INTO parallax_specb_added (table_name, {', '.join(KEYS)}) SELECT 'start_zones', {key}, "
            f"c.class, c.deity, c.race, c.start_zone FROM parallax_era_combos c WHERE {picked} AND {missing};",
            "INSERT IGNORE INTO start_zones (x, y, z, heading, zone_id, bind_id, player_choice, player_class, "
            "player_deity, player_race, start_zone, bind_x, bind_y, bind_z, select_rank, min_expansion, max_expansion) "
            f"SELECT {x}, {y}, {z}, {heading}, c.start_zone, {POK} AS bind_id, {key}, c.class, c.deity, c.race, "
            f"c.start_zone, {x}, {y}, {z}, 50, -1, -1 FROM parallax_era_combos c JOIN parallax_specb_added a ON "
            f"a.table_name = 'start_zones' AND a.k1 = {key} AND a.k2 = c.class AND a.k3 = c.deity AND a.k4 = c.race "
            f"AND a.k5 = c.start_zone WHERE {picked} AND {missing};"]


def _open(combos: str, starts: str, tags: str) -> list[str]:
    return (_set("parallax_era_combos", 0, combos) + _set("start_zones", -1, starts)
            + _set("parallax_tags", -1, tags))


def combos_sql(data: Data, era: int) -> str:
    drakkin, berserker, froglok = (switch_on(name) for name in ("drakkin", "berserker", "froglok"))
    pok = froglok_pok(era)
    gukta_combo = f"t.race = {FROGLOK} AND t.start_zone = {GUKTA}"
    lines = _reference_sql(data)
    # items (added once, kept until undo) and the Emblem recipes' entries come first: the tradeskills apply half, which
    # runs between this half and the apply half, keeps a switch recipe off while one of its items is missing
    names = ", ".join(f"`{column}`" for column in data.item_columns)
    for item_id, row in sorted(data.item_rows.items()):
        lines.append(_record("items", item_id).replace("FROM DUAL WHERE 1 AND", "FROM DUAL WHERE"))
        lines.append(f"INSERT IGNORE INTO items ({names}) VALUES ({', '.join(sqlsafe.value(v) for v in row)});")
    # the PoK class gear every race can wear (owner bug 2026-11-25: a Drakkin mage's robe was Human-only): our copies of
    # vanilla's race-limited gear, all 16 race bits, the item's own classes; vanilla's items stay for the city quests
    for copy, source in sorted(load_gear_copies().items()):
        lines.append(_record("items", copy).replace("FROM DUAL WHERE 1 AND", "FROM DUAL WHERE"))
        lines += ["DROP TEMPORARY TABLE IF EXISTS parallax_pok_gear;",
                  f"CREATE TEMPORARY TABLE parallax_pok_gear SELECT * FROM items WHERE id = {source};",
                  f"UPDATE parallax_pok_gear SET id = {copy}, races = {ALL_RACES};",
                  f"INSERT IGNORE INTO items SELECT * FROM parallax_pok_gear WHERE {_added('items', str(copy))};",
                  "DROP TEMPORARY TABLE parallax_pok_gear;"]
    # the PoK recruit notes (owner 2026-11-25, block 500103-500118): copies of the Tattered Note, one per class
    for klass, start in sorted(load_pok_starts().items()):
        note, name = int(start["note"]), start["note_name"]
        if not all(ch.isalnum() or ch in " ()" for ch in name):
            raise ValueError(f"pok_starts.json: note name {name!r}")
        lines.append(_record("items", note).replace("FROM DUAL WHERE 1 AND", "FROM DUAL WHERE"))
        lines += ["DROP TEMPORARY TABLE IF EXISTS parallax_pok_note;",
                  f"CREATE TEMPORARY TABLE parallax_pok_note SELECT * FROM items WHERE id = {NOTE_TEMPLATE};",
                  f"UPDATE parallax_pok_note SET id = {note}, Name = '{name}', lore = '{name}';",
                  f"INSERT IGNORE INTO items SELECT * FROM parallax_pok_note WHERE {_added('items', str(note))};",
                  "DROP TEMPORARY TABLE parallax_pok_note;"]
    # the Berserker Emblem is 32013 on ours (TAKP numbers 32000 as another item); its 14 recipes point at it. The
    # tradeskills step switches them with Berserker (recipes.csv group id32000).
    lines += _set("tradeskill_recipe_entries", EMBLEM,
                  f"t.item_id = {EMBLEM_VANILLA} AND t.recipe_id IN ({', '.join(map(str, EMBLEM_RECIPES))})")
    # Drakkin: vanilla's combos at PoK, and a PoK start row each
    lines += _add_combos("parallax_specb_combos r", f"{drakkin} AND r.race = {DRAKKIN}")
    # Berserker (owner 2026-11-14): vanilla's home-city combos (Halas, North Kaladim, Grobb, Oggok, Shar Vahl), with
    # their start rows (row block berserker-starts); ours' PoK combos hidden, their start rows left as the pack tagged
    lines += _add_combos("parallax_specb_combos r", f"{berserker} AND r.class = {BERSERKER}")
    lines += _set("parallax_era_combos", HIDDEN_ERA,
                  f"{berserker} AND NOT {switch_on('pok_all')} AND t.class = {BERSERKER} AND t.start_zone = {POK}")
    # the Beastlord switch (owner 2026-11-19: a later class opened early, like Berserker). The pack opens Beastlord
    # combos at the race's own era (Barbarian/Troll/Ogre 0, Iksar 1, Vah Shir 3), so on keeps them; off is vanilla:
    # Beastlord combos from Luclin (3) for every race. Start rows and tags stay the pack's (proof pea-specb-bst-1:
    # moving them left stale tags); below era 3 their gate belongs in the pack (era.CLASS_MIN_ERA), a later pack
    bst = switch_on("beastlord")
    lines += _set("parallax_era_combos", WE_BST_ERA, f"NOT {bst} AND t.class = {BEASTLORD} AND t.min_era < {WE_BST_ERA}")
    # the anniversary combos (owner 2026-11-18): Wood Elf Beastlord at Kelethin from era 3; Froglok Monk at Gukta while
    # Frogloks are playable, added before the Froglok home rows below so its PoK copy and Gukta hiding follow them
    for switch, (race, klass) in ANNIVERSARY.items():
        lines += _add_combos("parallax_specb_combos r",
                             f"{anniversary_open(switch, era)} AND r.race = {race} AND r.class = {klass}")
    # Froglok, home PoK: a PoK copy of each combo and a start row; the Rathe Mountains combos hidden
    lines += _add_combos(f"(SELECT allocation_id, race, class, deity, {POK} AS start_zone, expansions_req "
                         f"FROM parallax_era_combos WHERE race = {FROGLOK} AND start_zone = {GUKTA}) r",
                         f"{froglok} AND {pok}")
    lines += _set("parallax_era_combos", HIDDEN_ERA, f"{froglok} AND {pok} AND {gukta_combo}")
    # Froglok, home Gukta: the Rathe Mountains combos, start rows and tags open
    lines += _open(f"{froglok} AND NOT {pok} AND {gukta_combo}",
                   f"{froglok} AND NOT {pok} AND t.player_race = {FROGLOK} AND t.start_zone = {GUKTA}",
                   f"{froglok} AND NOT {pok} AND t.k4 = {FROGLOK} AND t.k5 = {GUKTA}")
    # pok_all (owner 2026-11-25, default off): every enabled combo of every race gets a PoK copy (its era kept), and its
    # home-city combo is hidden
    pok_all = switch_on("pok_all")
    lines += _add_combos(f"(SELECT MIN(allocation_id) AS allocation_id, race, class, deity, {POK} AS start_zone, "
                         f"MIN(expansions_req) AS expansions_req, MIN(min_era) AS min_era FROM parallax_era_combos "
                         f"WHERE start_zone <> {POK} AND min_era <> {HIDDEN_ERA} GROUP BY race, class, deity) r",
                         pok_all, min_era="r.min_era")
    # a PoK combo that is closed while its home combo is open (the pack's Berserker PoK combos sit at min_era 7 until
    # spec B) opens at the home combo's era, recorded, before the home combos are hidden (proof pea-pok-4c step 5)
    lines += ["DROP TEMPORARY TABLE IF EXISTS parallax_pok_home_era;",
              "CREATE TEMPORARY TABLE parallax_pok_home_era SELECT race, class, deity, MIN(min_era) AS min_era FROM "
              f"parallax_era_combos WHERE start_zone <> {POK} AND min_era <= {era} GROUP BY race, class, deity;",
              f"INSERT IGNORE INTO parallax_specb_originals (table_name, {', '.join(KEYS)}, column_name, original) "
              f"SELECT 'parallax_era_combos', t.race, t.class, t.deity, t.start_zone, 0, 'min_era', t.min_era FROM "
              f"parallax_era_combos t JOIN parallax_pok_home_era h ON h.race = t.race AND h.class = t.class AND "
              f"h.deity = t.deity WHERE {pok_all} AND t.start_zone = {POK} AND t.min_era > h.min_era;",
              f"UPDATE parallax_era_combos t JOIN parallax_specb_originals o ON o.table_name = 'parallax_era_combos' "
              f"AND {_match('t', COMBO_KEYS)} AND o.column_name = 'min_era' JOIN parallax_pok_home_era h ON "
              f"h.race = t.race AND h.class = t.class AND h.deity = t.deity SET t.min_era = h.min_era WHERE {pok_all} "
              f"AND t.start_zone = {POK} AND t.min_era > h.min_era;",
              "DROP TEMPORARY TABLE parallax_pok_home_era;"]
    lines += _set("parallax_era_combos", HIDDEN_ERA, f"{pok_all} AND t.start_zone <> {POK}")
    # every PoK-home combo starts in front of its class GM, bound there; the base data's own PoK rows for those combos
    # (the LoY-tagged Froglok ones, ours' Berserker ones) are hidden with their tags, so only ours apply
    lines += _add_starts(pok_home_sql(era, "c"), era)
    lines += _set("start_zones", HIDDEN_ERA, f"t.start_zone = {POK} AND t.player_choice < {POK_CHOICE} AND "
                                             f"{pok_home_sql(era, 't', race='t.player_race', klass='t.player_class')}")
    lines += _set("parallax_tags", HIDDEN_ERA, f"t.k5 = {POK} AND t.k1 < {POK_CHOICE} AND "
                                               f"{pok_home_sql(era, 't', race='t.k4')}")
    return "\n".join(lines) + "\n"


def _record(table: str, key: int, where: str = "1") -> str:
    return (f"INSERT IGNORE INTO parallax_specb_added (table_name, {', '.join(KEYS)}) SELECT '{table}', {key}, 0, 0, 0, 0 "
            f"FROM DUAL WHERE {where} AND NOT EXISTS (SELECT 1 FROM {table} WHERE id = {key});")


def _block_sql(block: RowBlock, era: int = 0) -> list[str]:
    """Each row of the block: recorded by key when its switch is on and the key is free, then inserted if recorded."""
    lines = []
    for table, keys in ROW_KEYS.items():
        if table not in block.tables:
            continue
        columns = block.tables[table]["columns"]
        names = ", ".join(f"`{column}`" for column in columns)
        for row in block.tables[table]["rows"]:
            key = [row[columns.index(column)] for column in keys]
            padded = ", ".join(str(int(v)) for v in key + [0] * (len(KEYS) - len(key)))
            free = " AND ".join(f"x.`{column}` = {int(v)}" for column, v in zip(keys, key))
            recorded = " AND ".join(f"a.{k} = {v}" for k, v in zip(KEYS, padded.split(", ")))
            lines.append(f"INSERT IGNORE INTO parallax_specb_added (table_name, {', '.join(KEYS)}) SELECT '{table}', "
                         f"{padded} FROM DUAL WHERE {switch_on(block.switch)} AND {gate_sql(block.gate, era)} AND NOT EXISTS (SELECT 1 FROM {table} x "
                         f"WHERE {free});")
            lines.append(f"INSERT IGNORE INTO {table} ({names}) SELECT {', '.join(sqlsafe.value(v) for v in row)} "
                         f"FROM DUAL WHERE EXISTS (SELECT 1 FROM parallax_specb_added a WHERE a.table_name = '{table}' "
                         f"AND {recorded});")
    return lines


_CATEGORY = ("EXISTS (SELECT 1 FROM parallax_item_categories c JOIN parallax_switches w ON w.category = c.category "
             "AND w.state IN ('on', 'off') WHERE c.kind = 'item' AND c.id = r.item AND c.applies = 1)")


def _pok_sql(pok: dict) -> list[str]:
    """PoK class spell merchants (owner Q7): each listed NPC points at its own spec B list (merchantid = 1000000 +
    vanilla's), the rows come from .72 and open by era (99 past LDoN), Berserker rows with the Berserker switch,
    research-only rows with research_vendor. An item an on/off category decides is left out (that category owns it)."""
    columns = pok["columns"]
    names = ", ".join(f"`{column}`" for column in columns)
    lines = ["DELETE FROM parallax_specb_merchant;"]
    rows = pok["rows"]
    for start in range(0, len(rows), CHUNK):
        values = ", ".join("(" + ", ".join(sqlsafe.value(v) for v in r["row"]) + f", {int(r['era'])}, "
                           f"{sqlsafe.value(r['switch'])})" for r in rows[start:start + CHUNK])
        lines.append(f"INSERT INTO parallax_specb_merchant ({names}, era, switch_name) VALUES {values};")
    # a merchant whose whole list is Berserker rows (Gaddi_Buruca) follows the switch whole: repointed only while it
    # is on, its spawn hidden while it is off (an empty spec B list would be a broken reference)
    berserker = switch_on("berserker")
    by_merchant = {}
    for r in pok["rows"]:
        by_merchant.setdefault(r["row"][columns.index("merchantid")], set()).add(r["switch"])
    whole = [r["npc_id"] for r in pok["repoint"] if by_merchant.get(r["merchant_id"]) == {"berserker"}]
    rest = [r["npc_id"] for r in pok["repoint"] if r["npc_id"] not in whole]
    lines += _set("npc_types", f"{MERCHANT_BASE} + t.id", f"t.id IN ({', '.join(map(str, rest))})")
    if whole:
        listed = ", ".join(map(str, whole))
        lines += _set("npc_types", f"{MERCHANT_BASE} + t.id", f"{berserker} AND t.id IN ({listed})")
        lines += _set("spawn2", HIDDEN_ERA,
                      f"NOT {berserker} AND t.spawngroupID IN (SELECT se.spawngroupID FROM spawnentry se WHERE "
                      f"se.npcID IN ({listed})) AND NOT EXISTS (SELECT 1 FROM spawnentry so WHERE "
                      f"so.spawngroupID = t.spawngroupID AND so.npcID NOT IN ({listed}))")
    allowed = (f"(r.switch_name = '' OR (r.switch_name = 'berserker' AND {switch_on('berserker')}) OR "
               f"(r.switch_name = 'research_vendor' AND {switch_on('research_vendor')}))")
    free = "NOT EXISTS (SELECT 1 FROM merchantlist x WHERE x.merchantid = r.merchantid AND x.slot = r.slot)"
    lines.append(f"INSERT IGNORE INTO parallax_specb_added (table_name, {', '.join(KEYS)}) SELECT 'merchantlist', "
                 f"r.merchantid, r.slot, 0, 0, 0 FROM parallax_specb_merchant r WHERE {allowed} AND NOT {_CATEGORY} "
                 f"AND {free};")
    later = f"GREATEST(r.era, COALESCE(e.era, -1))"
    gate = (f"CASE WHEN r.switch_name = 'berserker' THEN r.era WHEN {later} > {eras.LAST_ERA} THEN {HIDDEN_ERA} "
            f"ELSE {later} END")
    picked = ", ".join(gate if column == "min_expansion" else f"r.`{column}`" for column in columns)
    lines.append(f"INSERT IGNORE INTO merchantlist ({names}) SELECT {picked} FROM parallax_specb_merchant r "
                 "JOIN parallax_specb_added a ON a.table_name = 'merchantlist' AND a.k1 = r.merchantid AND a.k2 = r.slot "
                 f"LEFT JOIN parallax_item_eras e ON e.item_id = r.item WHERE {free};")
    # each gated row's own value is its "template original", so the pack's stale-tag check accepts it
    lines.append("INSERT IGNORE INTO parallax_tag_originals (table_name, k1, k2, k3, k4, k5, min_expansion) "
                 "SELECT 'merchantlist', m.merchantid, m.slot, 0, 0, 0, m.min_expansion FROM merchantlist m "
                 "JOIN parallax_specb_added a ON a.table_name = 'merchantlist' AND a.k1 = m.merchantid AND a.k2 = m.slot "
                 "WHERE m.min_expansion <> -1;")
    return lines


def _added(table: str, key: str) -> str:
    return f"EXISTS (SELECT 1 FROM parallax_specb_added a WHERE a.table_name = '{table}' AND a.k1 = {key})"


def apply_sql(data: Data, era: int) -> str:
    """The half after layer C: items (added once, kept until undo) and starting items (re-added each run while their
    switch is on; Froglok home PoK gets a PoK copy of each Froglok letter row, id + 1000)."""
    berserker = switch_on("berserker")
    # Berserker on: its spells and disciplines at level 65 and below open again (Q6), after layer C's lock; then the
    # owner's overrides for class 16 again (layer C applied them before this)
    lines = [f"UPDATE spells_new s JOIN parallax_spell_originals o ON o.spell_id = s.id SET s.classes16 = o.classes16 "
             f"WHERE o.classes16 <= 65 AND {berserker};",
             f"UPDATE spells_new s JOIN parallax_spell_overrides v ON v.spell_id = s.id SET s.classes16 = v.level "
             f"WHERE v.class = {BERSERKER} AND {berserker};"]
    # Beastlord on: its spells dated up to Luclin open at every era, so a Beastlord made before Luclin learns its kit
    # (90 are dated Classic already; 23 are dated Kunark-Luclin); later spells keep their own era
    lines.append(f"UPDATE spells_new s JOIN parallax_spell_originals o ON o.spell_id = s.id JOIN parallax_spell_eras e "
                 f"ON e.spell_id = s.id SET s.classes15 = o.classes15 WHERE o.classes15 < 254 AND e.era <= {WE_BST_ERA} "
                 f"AND s.classes15 <> o.classes15 AND {switch_on('beastlord')};")
    lines.append(f"UPDATE spells_new s JOIN parallax_spell_overrides v ON v.spell_id = s.id SET s.classes15 = v.level "
                 f"WHERE v.class = {BEASTLORD} AND {switch_on('beastlord')};")
    # bot creation follows the switches (bot_create_combinations is the only data limit on bot race and class)
    lines += _set("bot_create_combinations", f"t.classes & ~{BERSERKER_BIT}",
                  f"NOT {berserker} AND t.classes & {BERSERKER_BIT}")
    lines += _set("bot_create_combinations", 0, f"NOT {switch_on('drakkin')} AND t.race = {DRAKKIN}")
    lines += _set("bot_create_combinations", 0,
                  f"NOT ({switch_on('froglok')} OR {era} >= {LOY}) AND t.race = {FROGLOK}")
    for block in data.row_blocks.values():
        lines += _block_sql(block, era)
    lines += _pok_sql(data.pok_lists)
    # the Gukta outpost (B3b): its froglok-only spawn points in the Rathe Mountains are hidden while frogloks are not
    # available (switch off and the era before LoY)
    frogs_only = ("NOT EXISTS (SELECT 1 FROM spawnentry se JOIN npc_types n ON n.id = se.npcID WHERE "
                  f"se.spawngroupID = t.spawngroupID AND n.race <> {FROGLOK}) AND EXISTS (SELECT 1 FROM spawnentry se "
                  "WHERE se.spawngroupID = t.spawngroupID)")
    lines += _set("spawn2", HIDDEN_ERA, f"NOT ({switch_on('froglok')} OR {era} >= {LOY}) AND t.zone = 'rathemtn' "
                                        f"AND {frogs_only}")
    # switch_off_chars = lock (owner Q2): the races and classes whose switch is off, for global_player.lua
    # (specb_quests.py); one bucket row, kept between runs, value "|c16|r522|" style ("|" when none)
    lock = "(COALESCE((SELECT switch_off_chars FROM parallax_server WHERE id = 1), 'keep') = 'lock')"
    frog_open = f"({switch_on('froglok')} OR {era} >= {LOY})"
    lines.append("INSERT INTO data_buckets (`key`, value, expires) SELECT 'parallax_specb_locked', CONCAT('|', "
                 f"IF({lock} AND NOT {berserker}, 'c{BERSERKER}|', ''), "
                 f"IF({lock} AND NOT {switch_on('drakkin')}, 'r{DRAKKIN}|', ''), "
                 f"IF({lock} AND NOT {frog_open}, 'r{FROGLOK}|', ''), "
                 + ", ".join(f"IF({lock} AND NOT {switch_on(switch)}, 'r{race}c{klass}|', '')"
                             for switch, (race, klass) in ANNIVERSARY.items())
                 + "), 0 FROM DUAL "
                 "ON DUPLICATE KEY UPDATE value = VALUES(value);")
    x, y, z, heading = VAEDRA_SPOT
    lines.append(f"UPDATE spawn2 t SET t.x = {x}, t.y = {y}, t.z = {z}, t.heading = {heading} WHERE t.id = {VAEDRA_SPAWN} "
                 "AND EXISTS (SELECT 1 FROM parallax_specb_added a WHERE a.table_name = 'spawn2' AND a.k1 = t.id) "
                 "AND NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'spawn2' AND "
                 "h.k1 = t.id AND h.column_name IN ('x', 'y', 'z', 'heading'));")
    # Vaedra's Nedaria port only while Nedaria is in (owner 2026-11-25): the nedaria step allowed and not undone
    lines.append("INSERT INTO data_buckets (`key`, value, expires) SELECT 'parallax_specb_nedaria', IF((SELECT COUNT(*) "
                 "FROM parallax_steps_on WHERE step = 'nedaria') > 0 AND (SELECT COUNT(*) FROM parallax_steps_off WHERE "
                 "step = 'nedaria') = 0, '1', '0'), 0 FROM DUAL ON DUPLICATE KEY UPDATE value = VALUES(value);")
    # the camp magi's PoK port only while PoK is open (owner 2026-11-27): from PoP, or as the PoK-home hub below it
    lines.append("INSERT INTO data_buckets (`key`, value, expires) SELECT 'parallax_specb_pok', "
                 f"IF({era} >= {POP_ERA} OR {hub_sql(era)}, '1', '0'), 0 FROM DUAL "
                 "ON DUPLICATE KEY UPDATE value = VALUES(value);")
    columns = "id, class_list, race_list, deity_list, zone_id_list, item_id, item_charges, status, inventory_slot"
    for item in data.starting_items:
        lines.append(_record("starting_items", item.id, switch_on(item.switch)))
        values = ", ".join([str(item.id)] + [sqlsafe.value(v) for v in (item.class_list, item.race_list,
                                                                          item.deity_list, item.zone_id_list)]
                           + [str(item.item_id), str(item.item_charges), "0", "-1"])
        lines.append(f"INSERT IGNORE INTO starting_items ({columns}) SELECT {values} FROM DUAL "
                     f"WHERE {_added('starting_items', str(item.id))};")
    # each class's PoK recruit note, for anyone who starts in PoK (only our PoK start rows lead there)
    for klass, start in sorted(load_pok_starts().items()):
        rid = POK_NOTE_ROW + klass
        lines.append(_record("starting_items", rid))
        lines.append(f"INSERT IGNORE INTO starting_items ({columns}) SELECT {rid}, '{klass}', '0', '0', '{POK}', "
                     f"{int(start['note'])}, 1, 0, -1 FROM DUAL WHERE {_added('starting_items', str(rid))};")
    lines.append(renumber_sql(data).strip())
    # a home-city kit gets a PoK copy where that home moved to PoK: the Froglok PoK home, or every city with pok_all
    copy = (f"t.id < {KIT_COPY} AND (({switch_on('froglok')} AND {froglok_pok(era)} AND t.race_list = '{FROGLOK}' "
            f"AND t.zone_id_list = '{GUKTA}') OR ({switch_on('pok_all')} AND t.zone_id_list NOT IN ('0', '', '{POK}')))")
    lines.append(f"INSERT IGNORE INTO parallax_specb_added (table_name, {', '.join(KEYS)}) SELECT 'starting_items', "
                 f"{KIT_COPY} + t.id, 0, 0, 0, 0 FROM starting_items t WHERE {copy} AND NOT EXISTS (SELECT 1 FROM "
                 f"starting_items c WHERE c.id = {KIT_COPY} + t.id);")
    lines.append(f"INSERT IGNORE INTO starting_items ({columns}) SELECT {KIT_COPY} + t.id, t.class_list, t.race_list, "
                 f"t.deity_list, '{POK}', t.item_id, t.item_charges, t.status, t.inventory_slot FROM starting_items t "
                 f"WHERE {copy} AND {_added('starting_items', f'{KIT_COPY} + t.id')};")
    lines += _hub_lines(era)
    return "\n".join(lines) + "\n"


def renumber_sql(data: Data) -> str:
    """In the apply half, after the combos half added the new items: every held copy, augment and starting row of a
    renumbered item moves to its new id, then the old item row and its record go once nothing holds it. A no-op once
    done. Holders as undo's (tradeskills._HOLDERS); a scan of .81's item columns found only inventory and
    starting_items (2026-11-23). The game is stopped during an era run, so no zone holds a copy in memory."""
    from parallax_eqemu.eradata import tradeskills
    lines = []
    for old, new in sorted({**RENUMBERED, **INTERMEDIATE_NOTE_IDS}.items()):
        if new not in data.item_rows:
            raise ValueError(f"renumbered item {new} is not in item-rows.json")
        # read first: MariaDB refuses a DELETE from items that reads items in a subquery (ERROR 1093)
        lines.append(f"SET @parallax_renumber_{new} = (SELECT COUNT(*) FROM items WHERE id = {new});")
        ready = f"@parallax_renumber_{new} > 0"
        holders = [(table, column) for table, _alias, _owner, augments in tradeskills._HOLDERS
                   for column in ("item_id", *augments)] + [("starting_items", "item_id")]
        for table, column in holders:
            lines.append(f"UPDATE {table} SET `{column}` = {new} WHERE `{column}` = {old} AND {ready};")
        still = " AND ".join(f"NOT EXISTS (SELECT 1 FROM {table} h WHERE h.`{column}` = {old})"
                             for table, column in holders)
        lines.append(f"DELETE t FROM items t JOIN parallax_specb_added a ON a.table_name = 'items' AND a.k1 = t.id "
                     f"WHERE t.id = {old} AND {ready} AND {still};")
        lines.append(f"DELETE a FROM parallax_specb_added a WHERE a.table_name = 'items' AND a.k1 = {old} "
                     f"AND NOT EXISTS (SELECT 1 FROM items t WHERE t.id = {old});")
    return "\n".join(lines) + "\n"


def restore_sql() -> str:
    lines = []
    for table, (keys, column, guarded) in TABLES.items():
        where = handedits.where(table, keys, column) if guarded else ""
        lines.append(f"UPDATE {table} t JOIN parallax_specb_originals o ON o.table_name = '{table}' "
                     f"AND {_match('t', keys)} AND o.column_name = '{column}' SET t.`{column}` = o.original{where};")
    for table, keys in (("parallax_era_combos", COMBO_KEYS), ("start_zones", START_KEYS)):
        lines.append(f"DELETE t FROM {table} t JOIN parallax_specb_added a ON a.table_name = '{table}' "
                     f"AND {_match('t', keys, 'a')}{handedits.where(table, keys, 'min_expansion') if table == 'start_zones' else ''};")
    # spec B's own lists only: a row the spellunlock step added on one (a PoK tome vendor's) keeps its tag original
    lines.append(f"DELETE FROM parallax_tag_originals WHERE table_name = 'merchantlist' AND k1 >= {MERCHANT_BASE} AND "
                 "NOT EXISTS (SELECT 1 FROM parallax_spellunlock_added a WHERE a.table_name = 'merchantlist' AND "
                 "a.k1 = parallax_tag_originals.k1 AND a.k2 = parallax_tag_originals.k2);")
    for table in reversed(list(ROW_KEYS)):
        keys = ROW_KEYS[table]
        on = " AND ".join(f"a.{k} = t.`{column}`" for k, column in zip(KEYS, keys))
        edit = " AND ".join(f"h.{k} = t.`{column}`" for k, column in zip(KEYS, keys))
        lines.append(f"DELETE t FROM {table} t JOIN parallax_specb_added a ON a.table_name = '{table}' AND {on} "
                     f"WHERE NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = '{table}' "
                     f"AND {edit});")
    any_edit = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'starting_items' "
                "AND h.k1 = t.id)")
    lines.append("DELETE t FROM starting_items t JOIN parallax_specb_added a ON a.table_name = 'starting_items' "
                 f"AND a.k1 = t.id WHERE {any_edit};")
    edited = handedits.edited("start_zones", START_KEYS, "min_expansion", "s")
    lines.append("DELETE o FROM parallax_specb_originals o WHERE NOT (o.table_name = 'start_zones' AND EXISTS "
                 f"(SELECT 1 FROM start_zones s WHERE {_match('s', START_KEYS)} AND {edited}));")
    survivors = [f"(SELECT 1 FROM start_zones s WHERE a.table_name = 'start_zones' AND {_match('s', START_KEYS, 'a')})",
                 "(SELECT 1 FROM starting_items t WHERE a.table_name = 'starting_items' AND t.id = a.k1)"]
    for table, keys in ROW_KEYS.items():
        on = " AND ".join(f"t.`{column}` = a.{k}" for k, column in zip(KEYS, keys))
        survivors.append(f"(SELECT 1 FROM {table} t WHERE a.table_name = '{table}' AND {on})")
    lines.append("DELETE a FROM parallax_specb_added a WHERE a.table_name <> 'items' AND "
                 + " AND ".join(f"NOT EXISTS {survivor}" for survivor in survivors) + ";")
    return "\n".join(lines) + "\n"


def check_sql(data: Data, era: int) -> str:
    """One count of problems (must be 0): a switch that is on whose combos or start rows are not in place."""
    drakkin, berserker, froglok = (switch_on(name) for name in ("drakkin", "berserker", "froglok"))
    # the Froglok start: PoK with the PoK home or pok_all (owner 2026-11-25), else Gukta
    home_any = f"IF(({froglok} AND {froglok_pok(era)}) OR {switch_on('pok_all')}, {POK}, {GUKTA})"
    parts = [
        f"(SELECT COUNT(*) FROM parallax_specb_combos r WHERE {drakkin} AND r.race = {DRAKKIN} AND NOT EXISTS (SELECT 1 FROM "
        f"char_create_combinations c WHERE c.race = r.race AND c.class = r.class AND c.deity = r.deity "
        f"AND c.start_zone = r.start_zone))",
        f"(SELECT COUNT(*) FROM parallax_specb_combos r WHERE {berserker} AND r.class = {BERSERKER} AND NOT EXISTS "
        f"(SELECT 1 FROM char_create_combinations c WHERE c.race = r.race AND c.class = r.class AND c.deity = r.deity "
        f"AND c.start_zone = IF({switch_on('pok_all')}, {POK}, r.start_zone)))",
        f"(SELECT COUNT(*) FROM char_create_combinations c WHERE {berserker} AND c.class = {BERSERKER} "
        f"AND c.start_zone = {POK} AND NOT {switch_on('pok_all')})",
        f"(SELECT COUNT(*) FROM char_create_combinations c WHERE {froglok} AND c.race = {FROGLOK} "
        f"AND c.start_zone <> {home_any})",
        f"(SELECT COUNT(*) FROM parallax_era_combos t WHERE {froglok} AND t.race = {FROGLOK} AND t.min_era > {era} "
        f"AND t.start_zone = {home_any})",
        f"(SELECT COUNT(*) FROM char_create_combinations c WHERE NOT EXISTS (SELECT 1 FROM start_zones s WHERE "
        f"s.zone_id = c.start_zone AND s.player_class = c.class AND s.player_deity = c.deity AND s.player_race = c.race "
        f"AND (s.min_expansion <= {era} OR s.min_expansion = -1)) AND (c.race IN ({DRAKKIN}, {FROGLOK}) "
        f"OR c.class = {BERSERKER} OR (c.race = {WOODELF} AND c.class = {BEASTLORD})))",
    ]
    # the anniversary combos: offered exactly while switch and gate are open (Froglok Monk where the Frogloks start),
    # their spawns and the warder row with them
    parts.append(f"(SELECT COUNT(*) FROM char_create_combinations c WHERE c.class = {BEASTLORD} AND NOT "
                 f"({switch_on('beastlord')} OR {era} >= {WE_BST_ERA}))")
    home = home_any
    for switch, (race, klass) in ANNIVERSARY.items():
        offered = anniversary_open(switch, era)
        start = home if race == FROGLOK else f"IF({switch_on('pok_all')}, {POK}, r.start_zone)"
        parts.append(f"(SELECT COUNT(*) FROM parallax_specb_combos r WHERE {offered} AND r.race = {race} "
                     f"AND r.class = {klass} AND NOT EXISTS (SELECT 1 FROM char_create_combinations c WHERE "
                     f"c.race = r.race AND c.class = r.class AND c.deity = r.deity AND c.start_zone = {start}))")
        parts.append(f"(SELECT COUNT(*) FROM char_create_combinations c WHERE NOT {offered} AND c.race = {race} "
                     f"AND c.class = {klass})")
        spawns = sorted({row[0] for block in data.row_blocks.values() if block.switch == switch
                         for row in block.tables.get("spawn2", {}).get("rows", [])})
        if spawns:
            parts.append(f"(SELECT IF({offered}, {len(spawns)} - COUNT(*), 0) FROM spawn2 WHERE id IN "
                         f"({', '.join(map(str, spawns))}))")
    # the Drakkin Wayfarer agent's spawn, while the Drakkin switch is on and its gate open
    agent = data.row_blocks.get("drakkin-agent")
    if agent:
        ids = [row[0] for row in agent.tables["spawn2"]["rows"]]
        open_ = f"({switch_on(agent.switch)} AND {gate_sql(agent.gate, era)})"
        parts.append(f"(SELECT IF({open_}, {len(ids)} - COUNT(*), COUNT(*)) FROM spawn2 WHERE id IN "
                     f"({', '.join(map(str, ids))}))")
    # the warder row, while offered, only with the look the block names (an old 154 FayDrake row is a problem)
    we = anniversary_open("woodelf_beastlord", era)
    pet = next((block.tables["pets_beastlord_data"] for block in data.row_blocks.values()
                if "pets_beastlord_data" in block.tables), None)
    look = "1"
    if pet:
        row = dict(zip(pet["columns"], pet["rows"][0]))
        look = " AND ".join(f"ROUND(p.size_modifier, 2) = {float(row[c])}" if c == "size_modifier"
                            else f"p.{c} = {int(row[c])}"
                            for c in ("pet_race", "texture", "helm_texture", "gender", "size_modifier", "face"))
    parts.append(f"(SELECT IF({we}, 1 - COALESCE(SUM({look}), 0), COUNT(*)) FROM pets_beastlord_data p "
                 f"JOIN parallax_specb_added a ON a.table_name = 'pets_beastlord_data' AND a.k1 = p.player_race "
                 f"WHERE p.player_race = {WOODELF})")
    # PoK starts (owner 2026-11-25): every offered PoK combo has an in-era start row within 20 units of its class GM
    starts = load_pok_starts()
    gm_case = "CASE c.class " + " ".join(f"WHEN {k} THEN {v['gm_npc']}" for k, v in sorted(starts.items())) + " END"
    parts.append(f"(SELECT COUNT(*) FROM char_create_combinations c WHERE c.start_zone = {POK} AND NOT EXISTS (SELECT 1 "
                 f"FROM start_zones s JOIN spawnentry e ON e.npcID = {gm_case} JOIN spawn2 g ON g.spawngroupID = "
                 f"e.spawngroupID AND g.zone = 'poknowledge' WHERE s.player_race = c.race AND s.player_class = c.class "
                 f"AND s.player_deity = c.deity AND s.zone_id = {POK} AND (s.min_expansion <= {era}) AND "
                 f"POW(s.x - g.x, 2) + POW(s.y - g.y, 2) <= 400))")
    # every Berserker start city has a Berserker GM and a tome vendor up (owner 2026-11-25)
    gms = sorted(r[0] for r in data.row_blocks["guildmasters"].tables["npc_types"]["rows"])
    vendors = sorted(r[0] for r in data.row_blocks["berserker-cities"].tables["npc_types"]["rows"])

    def up_in_city(ids: list) -> str:
        return (f"EXISTS (SELECT 1 FROM spawn2 g JOIN spawnentry e ON e.spawngroupID = g.spawngroupID AND e.npcID IN "
                f"({', '.join(map(str, ids))}) WHERE g.zone = z.short_name AND (g.min_expansion <= {era}))")
    parts.append(f"(SELECT IF({berserker}, COUNT(*), 0) FROM (SELECT DISTINCT c.start_zone FROM char_create_combinations "
                 f"c WHERE c.class = {BERSERKER} AND c.start_zone <> {POK}) h JOIN zone z ON z.zoneidnumber = h.start_zone "
                 f"AND z.version = 0 WHERE NOT {up_in_city(gms)} OR NOT {up_in_city(vendors)})")
    # every PoK combo can wear its class gear (owner bug 2026-11-25): the item's race bit and class bit
    race_bit = ("CASE c.race WHEN 128 THEN 4096 WHEN 130 THEN 8192 WHEN 330 THEN 16384 WHEN 522 THEN 32768 "
                "ELSE IF(c.race BETWEEN 1 AND 12, 1 << (c.race - 1), 0) END")
    pairs = " UNION ALL ".join(f"SELECT {k} AS class, {item} AS item" for k, v in sorted(starts.items()) for item in v["gear"])
    parts.append(f"(SELECT COUNT(*) FROM char_create_combinations c JOIN ({pairs}) g ON g.class = c.class LEFT JOIN "
                 f"items i ON i.id = g.item WHERE c.start_zone = {POK} AND (i.id IS NULL OR (i.races & {race_bit}) = 0 "
                 f"OR (i.classes & (1 << (c.class - 1))) = 0))")
    # the recruit notes come only to PoK starters
    notes = ", ".join(str(v["note"]) for _, v in sorted(starts.items()))
    parts.append(f"(SELECT COUNT(*) FROM starting_items t WHERE t.item_id IN ({notes}) AND t.zone_id_list <> '{POK}')")
    # the PoK hub below PoP (owner 2026-11-25): the zone row open, every GM and Jera up, nothing else of PoK up, no book
    # to a city out of era
    if era < POP_ERA:
        keep = ", ".join(str(n) for n in sorted([s["gm_npc"] for s in load_pok_starts().values()] + [SOULBINDER_JERA]))
        up = f"(t.min_expansion <= {era})"
        others = (f"(SELECT COUNT(*) FROM spawn2 t WHERE {_hub_spawn('t')} AND {up} AND NOT EXISTS (SELECT 1 FROM "
                  f"spawnentry e WHERE e.spawngroupID = t.spawngroupID AND e.npcID IN ({keep})))")
        # Trelli (the Berserker GM) exists only with the Berserker switch on (spec B's guildmasters block)
        wanted = len(keep.split(","))
        kept = (f"(SELECT IF({switch_on('berserker')}, {wanted}, {wanted - 1}) - COUNT(DISTINCT e.npcID) FROM spawn2 t "
                f"JOIN spawnentry e ON "
                f"e.spawngroupID = t.spawngroupID WHERE t.zone = 'poknowledge' AND {up} AND e.npcID IN ({keep}))")
        books = (f"(SELECT COUNT(*) FROM doors t WHERE LOWER(t.zone) = 'poknowledge' AND t.opentype IN (57, 58) AND {up} "
                 f"AND NOT EXISTS (SELECT 1 FROM zone z WHERE z.version = 0 AND LOWER(z.short_name) = LOWER(t.dest_zone) "
                 f"AND (z.expansion <= {era} OR z.bypass_expansion_check = 1)))")
        zone = ("(SELECT COUNT(*) FROM zone t WHERE t.short_name = 'poknowledge' AND t.version = 0 AND "
                "t.bypass_expansion_check <> 1)")
        parts.append(f"(SELECT IF({hub_sql(era)}, {zone} + {others} + {kept} + {books}, 0))")
    return "SELECT /* specb-check */ " + " + ".join(parts) + ";\n"


# SPECB="name=value ...": what each name takes and the stored value (NULL = the default)
_VALUES = {"drakkin": {"on": "1", "off": "0", "default": "NULL"},
           "berserker": {"on": "1", "off": "0", "default": "NULL"},
           "froglok": {"on": "1", "off": "0", "era": "NULL"},
           "froglok_home": {"pok": "'pok'", "gukta": "'gukta'", "era": "NULL"},
           "switch_off_chars": {"keep": "'keep'", "lock": "'lock'"},
           "research_vendor": {"on": "1", "off": "0"},
           "woodelf_beastlord": {"on": "1", "off": "0", "default": "NULL"},
           "froglok_monk": {"on": "1", "off": "0", "default": "NULL"},
           "beastlord": {"on": "1", "off": "0", "default": "NULL"},
           "pok_all": {"on": "1", "off": "0", "default": "NULL"}}


def switches_sql(spec: str) -> str:
    """The parallax_server UPDATE for the named switches (era.sh SPECB); the rest keep their stored values."""
    sets = []
    for word in spec.split():
        name, _, value = word.partition("=")
        if name not in _VALUES or value not in _VALUES[name]:
            raise ValueError(f"SPECB: {word!r} is not one of " + "; ".join(
                f"{n}={'|'.join(v)}" for n, v in _VALUES.items()))
        sets.append(f"{name} = {_VALUES[name][value]}")
    return f"UPDATE parallax_server SET {', '.join(sets)} WHERE id = 1;\n" if sets else ""


def held_sql() -> str:
    """(item, where, owner id, count) for every item spec B added that a character, shared bank or corpse holds (also
    as an augment); undo refuses while any row comes back (the tradeskills step's holders)."""
    from parallax_eqemu.eradata import tradeskills
    parts = []
    for table, alias, owner, augments in tradeskills._HOLDERS:
        slots = ", ".join([f"{alias}.item_id"] + [f"{alias}.{column}" for column in augments])
        parts.append(f"SELECT r.k1, '{table}', {alias}.{owner}, COUNT(*) FROM parallax_specb_added r "
                     f"JOIN {table} {alias} ON r.k1 IN ({slots}) WHERE r.table_name = 'items' "
                     f"GROUP BY r.k1, {alias}.{owner}")
    return "SELECT /* held-items */ * FROM (" + " UNION ALL ".join(parts) + ") held;\n"


def status_sql() -> str:
    """Read-only: the switches and what the step holds (name, value) rows."""
    return ("SELECT 'switches', CONCAT_WS(' ', CONCAT('drakkin=', COALESCE(drakkin, 'off')), "
            "CONCAT('berserker=', COALESCE(berserker, 'off')), CONCAT('froglok=', COALESCE(froglok, 'by era')), "
            "CONCAT('froglok_home=', COALESCE(froglok_home, 'by era')), "
            "CONCAT('switch_off_chars=', COALESCE(switch_off_chars, 'keep')), "
            "CONCAT('research_vendor=', COALESCE(research_vendor, 'off')), "
            "CONCAT('woodelf_beastlord=', COALESCE(woodelf_beastlord, 'off')), "
            "CONCAT('froglok_monk=', COALESCE(froglok_monk, 'off')), "
            "CONCAT('beastlord=', COALESCE(beastlord, 'off'))) FROM parallax_server WHERE id = 1 "
            "UNION ALL SELECT CONCAT('added ', table_name), COUNT(*) FROM parallax_specb_added GROUP BY table_name "
            "UNION ALL SELECT CONCAT('changed ', table_name), COUNT(*) FROM parallax_specb_originals "
            "GROUP BY table_name;\n")


def undo_sql() -> str:
    # an undo runs no layer C: lock class 16 as layer C does for a closed class, then its overrides; the Emblem
    # recipes point at 32000 again, so they go off (the tradeskills step owns them from the next era run)
    recipe_guard = handedits.guard("tradeskill_recipe", ("id",), "enabled")
    return restore_sql() + "\n".join([
        "UPDATE spells_new s JOIN parallax_spell_eras e ON e.spell_id = s.id "
        "SET s.classes16 = IF(s.classes16 < 254, 255, s.classes16);",
        f"UPDATE spells_new s JOIN parallax_spell_overrides v ON v.spell_id = s.id SET s.classes16 = v.level "
        f"WHERE v.class = {BERSERKER};",
        f"UPDATE tradeskill_recipe t SET t.enabled = 0 WHERE t.id IN ({', '.join(map(str, EMBLEM_RECIPES))})"
        f"{recipe_guard};",
        # character creation as layer C builds it, from the restored combos at the recorded era
        "DELETE FROM char_create_combinations;",
        "INSERT INTO char_create_combinations (allocation_id, race, class, deity, start_zone, expansions_req) "
        "SELECT allocation_id, race, class, deity, start_zone, expansions_req FROM parallax_era_combos "
        "WHERE min_era <= (SELECT era FROM parallax_server WHERE id = 1);",
        # recipes that use an item about to go are switched off first (the tradeskills step keeps a recipe off
        # while an item is missing, but only at the next era run)
        "UPDATE tradeskill_recipe t SET t.enabled = 0 WHERE EXISTS (SELECT 1 FROM tradeskill_recipe_entries e "
        "JOIN parallax_specb_added a ON a.table_name = 'items' AND a.k1 = e.item_id WHERE e.recipe_id = t.id "
        "AND NOT EXISTS (SELECT 1 FROM merchantlist m WHERE m.item = e.item_id))"
        f"{handedits.guard('tradeskill_recipe', ('id',), 'enabled')};",
        # an item another step's list still sells stays (ldon and commons reuse spec B's items by id and name: 286 rows
        # on .71, found by the anniversary proof 2026-11-19); spec B's own list rows are gone by now (restore half)
        "DELETE t FROM items t JOIN parallax_specb_added a ON a.table_name = 'items' AND a.k1 = t.id "
        "WHERE NOT EXISTS (SELECT 1 FROM merchantlist m WHERE m.item = t.id);",
        "DELETE FROM data_buckets WHERE `key` = 'parallax_specb_locked' AND character_id = 0 AND npc_id = 0 "
        "AND bot_id = 0 AND account_id = 0 AND zone_id = 0 AND instance_id = 0;",
        "DELETE FROM data_buckets WHERE `key` = 'parallax_specb_nedaria' AND character_id = 0 AND npc_id = 0 "
        "AND bot_id = 0 AND account_id = 0 AND zone_id = 0 AND instance_id = 0;",
        "DELETE FROM data_buckets WHERE `key` = 'parallax_specb_pok' AND character_id = 0 AND npc_id = 0 "
        "AND bot_id = 0 AND account_id = 0 AND zone_id = 0 AND instance_id = 0;",
        "DELETE FROM parallax_specb_originals;",
        "DELETE FROM parallax_specb_added;",
        "DELETE FROM parallax_specb_combos;",
        f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');",
    ]) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        era = eras.parse_era(rest[rest.index("--era") + 1]) if "--era" in rest else None
        if command in ("combos-sql", "check-sql", "apply-sql") and era is None:
            raise ValueError("--era is required")
        if command == "switches-sql":
            sys.stdout.write(switches_sql(rest[0] if rest else ""))
            return 0
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql,
                    "combos-sql": lambda: combos_sql(load(directory), era),
                    "apply-sql": lambda: apply_sql(load(directory), era),
                    "held-sql": held_sql, "status-sql": status_sql,
                    "check-sql": lambda: check_sql(load(directory), era)}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.specb restore-sql | combos-sql --era E | check-sql --era E "
                  "| undo-sql  [--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"specb {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
