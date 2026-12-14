"""Mercs A slice 1: the approved catalogue, and the installer step (plan tasks 1.2 and 1.9; tests/test_mercs_a.py,
tests/test_mercs_a_step.py).

Catalogue: the approval digest seals the reviewed lab kit. New kit versions require a new owner manifest review. The
catalogue does not make a class/level hireable by itself.

Step `mercs_a`, opt-in per server (`bin/parallax-eqemu mercs-a --host H allow`), on the banners model. Three child
switches in parallax_server, NULL = off: mercs_a (root), mercs_a_hiring_pok, mercs_a_autonomy. Every era run writes them
as the engine rules MercsA:SystemOn / HiringPoK / RolePolicy; the root dominates (a child is true only with it), and the
root stays false while Spells:MaxTotalSlotsNPC is under 63 (the engine default 60 overflows a bot's buff array; verify
reports it). Tessa (npc/spawngroup/spawn2 3362000, ours in id_ranges.json) and her script exist only while the step and
the root are on: default OFF shows no liaison. Only her own rows are written or removed (a foreign row at her ids stays
and the check reports it). Off/undo sets the rules false: the engine suspends an active merc at its next tick (root OFF)
and keeps its kit. The engine's runtime state (parallax_mercs_contracts/_operations, bot rows and their kit) is never
written by the era run.
"""

import argparse
from parallax_eqemu.rule_capabilities import ENGINE_SWITCHES
import hashlib
import json
import sys
from pathlib import Path
from typing import NamedTuple

from parallax_eqemu import sqlsafe

DATA_DIR = Path(__file__).with_name("mercs_a_data")
BUILD3_CLASSES = ("enchanter", "shaman", "rogue")
BUILD3_RULES = {f"MercsA:{name.title()}" for name in BUILD3_CLASSES}
SWITCHES = ("mercs_a", "mercs_a.hiring_pok", "mercs_a.hiring_cities", "mercs_a.hiring_other",
            "mercs_a.group_hire", "mercs_a.raid_hire", "mercs_a.autonomy", "mercs_a.upkeep",
            "mercs_a.merc_window", "mercs_a.merc_equipment", "mercs_a.merc_aa", "mercs_a.cleric",
            "mercs_a.auto_roles", *(f"mercs_a.{name}" for name in BUILD3_CLASSES))


KIT_ERAS = (4, 6)       # reviewed eras; one kit per class and era (owner 2026-12-02). Any other era: no kit, no hire.


def validate_catalog(data: dict, sealed: bool = True) -> None:
    """Refuse malformed, unbounded or unreviewed kit content before it can be used. sealed=False skips only the
    approval digest (tests of the structural rules on a changed copy)."""
    if not isinstance(data, dict) or not data:
        raise ValueError("approved catalogue must contain an entry")
    seen = set()
    for entry in data.values():
        if not isinstance(entry, dict) or not isinstance(entry.get("kit"), list) or not entry["kit"]:
            raise ValueError("catalogue entry must contain equipment")
        slots = set()
        for row in entry["kit"]:
            if not isinstance(row, dict) or not {"slot", "item_id", "charges"} <= row.keys():
                raise ValueError("equipment requires slot, item_id and charges")
            slot, item_id, charges = row["slot"], row["item_id"], row["charges"]
            if type(slot) is not int or not 0 <= slot <= 22 or slot == 21:   # 0 charm (2026-12-02); 21 power source never
                raise ValueError("equipment slot outside supported range")
            if slot in slots:
                raise ValueError(f"duplicate equipment slot {slot}")
            slots.add(slot)
            if type(item_id) is not int or not 1 <= item_id <= 1048574:
                raise ValueError("item ID outside the client link limit")
            if type(charges) is not int or charges != (20 if slot == 22 else 1):
                raise ValueError("kit charges exceed approved supply")
        eras = entry.get("eras")
        if not isinstance(eras, list) or len(eras) != 1 or eras[0] not in KIT_ERAS or type(eras[0]) is not int:
            raise ValueError(f"a kit names exactly one reviewed era {KIT_ERAS}: {eras!r}")
        if (entry.get("race"), entry.get("class"), eras[0]) in seen:
            raise ValueError(f"not an approved catalogue: two kits for race {entry.get('race')} class {entry.get('class')} era {eras[0]}")
        seen.add((entry.get("race"), entry.get("class"), eras[0]))
    if not sealed:
        return
    actual = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    approved = json.loads((DATA_DIR / "approval.json").read_text())["catalog_sha256"]
    if actual != approved:
        raise ValueError("catalogue differs from the owner-approved kit manifest")


def live_items() -> dict[int, set[int]]:
    """Item ids on every live base of each kit era (mercs_a_data/live_bases.json: servers and read date recorded)."""
    data = json.loads((DATA_DIR / "live_bases.json").read_text())
    return {era: {i for low, high in data[f"era{era}"]["ranges"] for i in range(low, high + 1)} for era in KIT_ERAS}


def check_live(data: dict) -> None:
    """The guard: every kit item is on every live base of the kit's era (a .72-only item failed the .74 proof)."""
    live = live_items()
    for key, entry in data.items():
        for era in entry["eras"]:
            missing = sorted({row["item_id"] for row in entry["kit"]} - live[era])
            if missing:
                raise ValueError(f"{key}: items {missing} are not on every era-{era} live base (live_bases.json)")


def catalog() -> dict:
    data = json.loads((DATA_DIR / "kits.json").read_text())
    validate_catalog(data)
    check_live(data)
    return data


def liaisons() -> tuple[dict, ...]:
    return tuple(json.loads((DATA_DIR / "liaisons.json").read_text()))


def initial_settings() -> dict[str, bool]:
    return dict.fromkeys(SWITCHES, False)


# ---- installer step -------------------------------------------------------------------------------------------------
STEP = "mercs_a"
SLOT_RULE, SLOT_MIN, SLOT_DEFAULT = "Spells:MaxTotalSlotsNPC", 63, 60


def _switch(column: str) -> str:
    return f"COALESCE((SELECT {column} FROM parallax_server WHERE id = 1), 0) = 1"


ROOT_ON = _switch("mercs_a")
SLOTS_OK = (f"COALESCE((SELECT CAST(rule_value AS SIGNED) FROM rule_values WHERE ruleset_id = 1 AND rule_name = "
            f"'{SLOT_RULE}'), {SLOT_DEFAULT}) >= {SLOT_MIN}")
# rule -> the condition it is true under (the root dominates every child but auto roles, which cover plain bots too)
RULES = {"MercsA:SystemOn": f"{ROOT_ON} AND {SLOTS_OK}",
         "MercsA:HiringPoK": f"{ROOT_ON} AND {SLOTS_OK} AND {_switch('mercs_a_hiring_pok')}",
         "MercsA:RolePolicy": f"{ROOT_ON} AND {SLOTS_OK} AND {_switch('mercs_a_autonomy')}",
         "MercsA:Cleric": f"{ROOT_ON} AND {SLOTS_OK} AND {_switch('mercs_a_cleric')}",
         "MercsA:AutoGroupRoles": _switch("mercs_a_auto_roles")}


RULES.update({f"MercsA:{name.title()}": f"{ROOT_ON} AND {SLOTS_OK} AND {_switch('mercs_a_' + name)}"
              for name in BUILD3_CLASSES})


class Npc(NamedTuple):
    npc: int
    group: int
    spawn: int
    name: str
    group_name: str
    spot: tuple            # x, y, z, heading


def _tessa() -> Npc:
    actor, = liaisons()
    x, y, z = actor["xyz"]
    return Npc(actor["npc_id"], actor["spawngroup_id"], actor["spawn2_id"], actor["name"], actor["flag"],
               (x, y, z, actor["heading"]))


TESSA = _tessa()


def tessa_row() -> dict:
    data = json.loads((DATA_DIR / "tessa.json").read_text())
    return dict(zip(data["columns"], data["row"]))


def _tessa_edited() -> str:
    """'EXISTS (...)': any of Tessa's four rows has an active Dais hand edit (handedits.py). The Dais's edits win: such a
    Tessa is never deleted and re-made; she is shown while the root is on and hidden (min_expansion 99) while off."""
    t = TESSA
    keys = (("spawn2", t.spawn), ("npc_types", t.npc), ("spawngroup", t.group), ("spawnentry", t.group))
    return ("EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE " +
            " OR ".join(f"(h.table_name = '{table}' AND h.k1 = {key})" for table, key in keys) + ")")


def _delete_tessa() -> str:
    t = TESSA
    keep = f" AND NOT {_tessa_edited()}"
    return (f"DELETE FROM spawn2 WHERE id = {t.spawn} AND spawngroupID = {t.group}{keep};\n"
            f"DELETE FROM spawnentry WHERE spawngroupID = {t.group} AND npcID = {t.npc}{keep};\n"
            f"DELETE FROM spawngroup WHERE id = {t.group} AND name = '{t.group_name}'{keep};\n"
            f"DELETE FROM npc_types WHERE id = {t.npc} AND name = '{t.name}'{keep};\n")


def _show_edited_tessa(shown: str) -> str:
    """An edited Tessa's spawn shown (-1) or hidden (99), unless her min_expansion itself is the edit."""
    t = TESSA
    return (f"UPDATE spawn2 SET min_expansion = {shown} WHERE id = {t.spawn} AND spawngroupID = {t.group} AND "
            f"{_tessa_edited()} AND NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'spawn2' "
            f"AND h.k1 = {t.spawn} AND h.column_name = 'min_expansion');\n")


def _insert_tessa() -> str:
    """Only while the root is on (INSERT ... SELECT ... WHERE), over free ids only (INSERT IGNORE)."""
    t = TESSA
    data = json.loads((DATA_DIR / "tessa.json").read_text())
    x, y, z, heading = t.spot
    when = f"FROM DUAL WHERE {ROOT_ON}"
    return (f"INSERT IGNORE INTO npc_types ({', '.join(data['columns'])}) SELECT "
            f"{', '.join(sqlsafe.value(v) for v in data['row'])} {when};\n"
            f"INSERT IGNORE INTO spawngroup (id, name, spawn_limit) SELECT {t.group}, '{t.group_name}', 0 {when};\n"
            f"INSERT IGNORE INTO spawnentry (spawngroupID, npcID, chance) SELECT {t.group}, {t.npc}, 100 {when};\n"
            f"INSERT IGNORE INTO spawn2 (id, spawngroupID, zone, version, x, y, z, heading, respawntime, min_expansion, "
            f"max_expansion) SELECT {t.spawn}, {t.group}, 'poknowledge', 0, {x}, {y}, {z}, {heading}, 640, -1, -1 "
            f"{when};\n")


def _tessa_count() -> str:
    """Her four rows, visible: spawn2 at every era with both content flag columns empty."""
    t = TESSA
    return (f"(SELECT COUNT(*) FROM npc_types WHERE id = {t.npc} AND name = '{t.name}') + "
            f"(SELECT COUNT(*) FROM spawngroup WHERE id = {t.group} AND name = '{t.group_name}') + "
            f"(SELECT COUNT(*) FROM spawnentry WHERE spawngroupID = {t.group} AND npcID = {t.npc}) + "
            f"(SELECT COUNT(*) FROM spawn2 WHERE id = {t.spawn} AND spawngroupID = {t.group} AND zone = 'poknowledge' "
            "AND min_expansion = -1 AND max_expansion = -1 AND COALESCE(content_flags, '') = '' "
            "AND COALESCE(content_flags_disabled, '') = '')")


def _tessa_shown() -> str:
    """Her spawn row not hidden: what counts against 'off' for a hand-edited Tessa, whose rows are kept."""
    t = TESSA
    return f"(SELECT COUNT(*) FROM spawn2 WHERE id = {t.spawn} AND spawngroupID = {t.group} AND min_expansion <> 99)"


def _tessa_any() -> str:
    t = TESSA
    return (f"(SELECT COUNT(*) FROM npc_types WHERE id = {t.npc} AND name = '{t.name}') + "
            f"(SELECT COUNT(*) FROM spawngroup WHERE id = {t.group} AND name = '{t.group_name}') + "
            f"(SELECT COUNT(*) FROM spawnentry WHERE spawngroupID = {t.group} AND npcID = {t.npc}) + "
            f"(SELECT COUNT(*) FROM spawn2 WHERE id = {t.spawn} AND spawngroupID = {t.group})")


def _rules_sql(rules: dict[str, str]) -> str:
    lines = []
    for rule, condition in rules.items():
        lines.append(f"INSERT IGNORE INTO rule_values (ruleset_id, rule_name, rule_value, notes) VALUES (1, '{rule}', "
                     "'false', 'Mercs A (parallax mercs_a step and switches)');\n")
        lines.append(f"UPDATE rule_values SET rule_value = IF({condition}, 'true', 'false') WHERE ruleset_id = 1 AND "
                     f"rule_name = '{rule}';\n")
    return "".join(lines)


def apply_sql() -> str:
    capacity = ("INSERT INTO rule_values (ruleset_id, rule_name, rule_value, notes) "
                "VALUES (1, 'MercsA:MaxActive', '5', '') ON DUPLICATE KEY UPDATE rule_value = VALUES(rule_value);\n")
    return _rules_sql(RULES) + capacity + _delete_tessa() + _insert_tessa() + _show_edited_tessa(f"IF({ROOT_ON}, -1, 99)")


def seat_defaults_sql() -> str:
    """Seed the new switches on a 9060 swap and refresh their rules before world starts."""
    columns = (SWITCH_COLUMNS["cleric"], SWITCH_COLUMNS["auto_roles"])
    defaults = ", ".join(f"{column} = COALESCE({column}, 1)" for column in columns)
    allowed = ("EXISTS (SELECT 1 FROM parallax_steps_on WHERE step = 'mercs_a') AND "
               "NOT EXISTS (SELECT 1 FROM parallax_steps_off WHERE step = 'mercs_a')")
    rules = {rule: f"{allowed} AND {RULES[rule]}" for rule in ("MercsA:Cleric", "MercsA:AutoGroupRoles")}
    return f"UPDATE parallax_server SET {defaults} WHERE id = 1;\n" + _rules_sql(rules)


def off_sql() -> str:
    return "".join(f"UPDATE rule_values SET rule_value = 'false' WHERE ruleset_id = 1 AND rule_name = '{rule}';\n"
                   for rule in RULES) + _delete_tessa() + _show_edited_tessa("99")


def undo_sql() -> str:
    """Off, the step marked undone, and the switches back to NULL (default OFF): a later allow starts with all off."""
    return (off_sql() + f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n"
            "UPDATE parallax_server SET " + ", ".join(f"{column} = {0 if name in BUILD3_CLASSES else 'NULL'}"
                                                      for name, column in SWITCH_COLUMNS.items()) + " WHERE id = 1;\n")


# Older packages can lack later switch columns. MariaDB resolves an absent inner
# column against this outer row, preserving OFF on those baselines.
_LATER_COLUMNS = ("mercs_a_cleric", "mercs_a_auto_roles", *(f"mercs_a_{name}" for name in BUILD3_CLASSES))
_MISSING_OFF = " FROM (SELECT " + ", ".join(f"0 AS {column}" for column in _LATER_COLUMNS) + ") no_column"


def check_sql(*, barter_baseline: bool = False, build2_baseline: bool = False) -> str:
    """One count (must be 0) while the step is on: a rule not as the switches say (a missing row is not counted: absent
    is the engine's default, false), Tessa's four visible rows not all there with the root on, any of them with it off,
    and the root on while the NPC buff slots are too few (the engine stays off: verify says why)."""
    rules = " + ".join(f"(SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = '{rule}' AND "
                       f"rule_value <> IF({condition}, 'true', 'false'))" for rule, condition in RULES.items()
                       if not ((barter_baseline or build2_baseline) and rule in BUILD3_RULES)
                       and not (barter_baseline and rule in ("MercsA:Cleric", "MercsA:AutoGroupRoles")))
    if not (barter_baseline or build2_baseline):
        rules += (" + (NOT EXISTS (SELECT 1 FROM rule_values WHERE ruleset_id = 1 "
                  "AND rule_name = 'MercsA:MaxActive' AND rule_value = '5'))")
    return ("SELECT /* mercs-a-check */ " + rules +
            f" + IF({ROOT_ON}, 4 - ({_tessa_count()}), IF({_tessa_edited()}, {_tessa_shown()}, {_tessa_any()}))"
            f" + IF({ROOT_ON} AND NOT ({SLOTS_OK}), 1, 0){_MISSING_OFF};\n")


def off_check_sql() -> str:
    """Not allowed or undone (must be 0): no rule true, none of Tessa's rows (a hand-edited Tessa: kept, but hidden)."""
    rules = " + ".join(f"(SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = '{rule}' AND "
                       "rule_value <> 'false')" for rule in RULES)
    return (f"SELECT /* mercs-a-off-check */ {rules} + IF({_tessa_edited()}, {_tessa_shown()}, {_tessa_any()});\n")


def status_sql() -> str:
    switches = ", ".join(f"'{c}', IF({_switch(c)}, 'on', 'off')" for c in SWITCH_COLUMNS.values())
    rules = ", ".join(f"'{rule}', COALESCE((SELECT rule_value FROM rule_values WHERE ruleset_id = 1 AND rule_name = "
                      f"'{rule}'), 'unset')" for rule in RULES)
    return (f"SELECT /* mercs-a-status */ {switches}, {rules}, 'npc_slots', COALESCE((SELECT rule_value FROM rule_values "
            f"WHERE ruleset_id = 1 AND rule_name = '{SLOT_RULE}'), 'default {SLOT_DEFAULT}'), 'tessa', "
            f"({_tessa_count()}){_MISSING_OFF};\n")


# Runtime state is the engine's (contracts, operations, managed bots, issued kits): the step never writes it, verify
# only reads it. The schema is checked through information_schema first, so a server without it reads, not errors.
RUNTIME_SCHEMA_ITEMS = 4


def runtime_schema_sql() -> str:
    """How many of the 4 runtime schema items exist (4 = the engine's Mercs schema is in place)."""
    return ("SELECT /* mercs-a-runtime-schema */ (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = "
            "DATABASE() AND table_name IN ('parallax_mercs_contracts', 'parallax_mercs_operations')) + "
            "(SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND ((table_name = "
            "'bot_data' AND column_name = 'mercs_managed') OR (table_name = 'parallax_mercs_contracts' AND column_name "
            "= 'down_epoch')));\n")


def runtime_check_sql() -> str:
    """One count (must be 0), read only: every live contract has its managed bot (same owner), an accepted operation, a
    known catalogue key and exactly its catalogue kit (every slot's item, no extra rows); every managed bot has a live
    contract; a dead merc (down_epoch) is suspended; a dismissed merc left no bot row."""
    entries = catalog()
    keys = ", ".join(f"'{key}'" for key in entries)
    # a leading empty row names the columns (MariaDB takes no column list on a derived table)
    expected = " UNION ALL ".join(["SELECT '' AS catalog_key, 0 AS slot_id, 0 AS item_id FROM DUAL WHERE 0"] + [
        f"SELECT '{key}', {item['slot']}, {item['item_id']}" for key, entry in entries.items() for item in entry["kit"]])
    sizes = " ".join(f"WHEN '{key}' THEN {len(entry['kit'])}" for key, entry in entries.items())
    live = "c.lifecycle IN ('active', 'suspended')"
    parts = (
        f"(SELECT COUNT(*) FROM parallax_mercs_contracts c WHERE {live} AND NOT EXISTS (SELECT 1 FROM bot_data b "
        "WHERE b.bot_id = c.bot_id AND b.owner_id = c.owner_id AND b.mercs_managed = 1))",
        f"(SELECT COUNT(*) FROM bot_data b WHERE b.mercs_managed = 1 AND NOT EXISTS (SELECT 1 FROM "
        f"parallax_mercs_contracts c WHERE c.bot_id = b.bot_id AND {live}))",
        f"(SELECT COUNT(*) FROM parallax_mercs_contracts c WHERE {live} AND NOT EXISTS (SELECT 1 FROM "
        "parallax_mercs_operations o WHERE o.owner_id = c.owner_id AND o.nonce = c.operation_nonce AND o.bot_id = "
        "c.bot_id AND o.phase = 'accepted'))",
        f"(SELECT COUNT(*) FROM parallax_mercs_contracts c WHERE {live} AND c.catalog_key NOT IN ({keys}))",
        f"(SELECT COUNT(*) FROM parallax_mercs_contracts c WHERE {live} AND (SELECT COUNT(*) FROM bot_inventories i "
        f"WHERE i.bot_id = c.bot_id) <> CASE c.catalog_key {sizes} ELSE -1 END)",
        f"(SELECT COUNT(*) FROM parallax_mercs_contracts c JOIN ({expected}) e ON "
        f"e.catalog_key = c.catalog_key WHERE {live} AND NOT EXISTS (SELECT 1 FROM bot_inventories i WHERE i.bot_id = "
        "c.bot_id AND i.slot_id = e.slot_id AND i.item_id = e.item_id AND i.augment_1 = 0))",
        "(SELECT COUNT(*) FROM parallax_mercs_contracts c WHERE c.lifecycle = 'active' AND c.down_epoch > 0)",
        "(SELECT COUNT(*) FROM parallax_mercs_contracts c WHERE c.lifecycle = 'dismissed' AND EXISTS (SELECT 1 FROM "
        "bot_data b WHERE b.bot_id = c.bot_id))",
    )
    return "SELECT /* mercs-a-runtime-check */ " + " + ".join(parts) + ";\n"


# MERCS_A="root=on hiring_pok=off autonomy=on" (era.sh; `mercs-a-switch NAME on|off`): names not given keep theirs
SWITCH_COLUMNS = {"root": "mercs_a", "hiring_pok": "mercs_a_hiring_pok", "autonomy": "mercs_a_autonomy",
                  "cleric": "mercs_a_cleric", "auto_roles": "mercs_a_auto_roles",
                  **{name: f"mercs_a_{name}" for name in BUILD3_CLASSES}}
INDEPENDENT = ("auto_roles",)   # the root does not turn it off


# .81 rollback R2 (coordinator 0400Z): back to 24cdc1b57 keeping play, with the server stopped. Every table the 9057
# schema keys by bot_id (24cdc1b57; bot_pet_* and bot_heal_rotation_targets through their parent's index).
_MANAGED = "SELECT bot_id FROM bot_data WHERE mercs_managed = 1"
_RULE_PREFIX = "MercsA:"
_REGISTRY = "id = 'mercs_a' OR id LIKE 'mercs\\_a.%'"
_BOT_TABLES = ("bot_blocked_buffs", "bot_buffs", "bot_heal_rotation_members", "bot_inspect_messages", "bot_inventories",
               "bot_settings", "bot_spell_settings", "bot_stances", "bot_timers", "data_buckets", "group_id",
               "raid_members")


# PARALLAX_BUILD (release tar sha256) of the ToB builds with the Mercs A engine (bots 9058/9059): a switch-on on any
# other build refuses (Tessa's script would call an engine API that is not there), as guild bank's does
MERCS_BUILDS = (*ENGINE_SWITCHES, "9886996ab1ec10b7fdb3f3edf50f40e6cfc5ec4792b3db411b872b8c171fb638",
                "8efd016917ee25858f9936b50ae952f99aaf51e7871e456155bdd9f4ad370639",    # 971d4ca23 (public; empty client list replies [])
                "62eb0a863b958b32da77551d9f15a7633c204f000c9f4f83302234d03416c9fb",  # Mercs build 3
                      "8cd30d69e4205e90ba976948649cb0c4075ec4a454a0a53a49ebcd6a9c2d9753",  # Free Grab charges
                "96337de24b0e9242bb41ab749bb5b165cd42c63f23e3c570a83decf3710d796b",  # combined Mercs and Close Instance
    "b8f69abe3acf5533280a46ebf64782dca96682fb97d1dae623ddef9456538c9e",    # 755fdb7f6 barter receipts
                "c651524be123ddd798fe560c9f4649af5ad9ea1759af43876046572b152140eb",    # 58188e2b8
                "70936635753b47b6dc2ed18b5ef72f035669938ba1de45840335e5740dad3800",    # bc3a435a8 (orders fix)
                "80de97e42f9210aa101203d67e5e5d0d049ac9583862cbff50c5a7848fc9a424")    # e1b98a8e4 combined engine: parcel help + Advanced Loot (.81, 2026-12-06)


def engine_has_mercs(build: str) -> bool:
    return build.strip() in MERCS_BUILDS


def _bot_rows(managed: str) -> list[str]:
    """Every row of the bots `managed` selects, children first, then the bots."""
    rows = [f"DELETE FROM bot_pet_buffs WHERE pets_index IN (SELECT pets_index FROM bot_pets WHERE bot_id IN ({managed}))",
            f"DELETE FROM bot_pet_inventories WHERE pets_index IN "
            f"(SELECT pets_index FROM bot_pets WHERE bot_id IN ({managed}))",
            f"DELETE FROM bot_heal_rotation_targets WHERE heal_rotation_index IN "
            f"(SELECT heal_rotation_index FROM bot_heal_rotations WHERE bot_id IN ({managed}))",
            f"DELETE FROM bot_pets WHERE bot_id IN ({managed})",
            f"DELETE FROM bot_heal_rotations WHERE bot_id IN ({managed})"]
    rows += [f"DELETE FROM {table} WHERE bot_id IN ({managed})" for table in _BOT_TABLES]
    return [*rows, "DELETE FROM bot_data WHERE " + managed.split(" WHERE ", 1)[1]]


def rollback_sql() -> str:
    """Every Mercs bot and all its rows, then the bots 9058/9059 schema; bots_version 9057: 24cdc1b57's schema exactly,
    so a later upgrade runs 9058 and 9059 again. The engine's own state; only for tob_move.sh undo KEEP_DB=1."""
    rows = _bot_rows(_MANAGED)
    # the step's own rows (coordinator 1900Z): none was there before the swap, none may act or come back on re-upgrade
    rows += [f"DELETE FROM rule_values WHERE rule_name LIKE '{_RULE_PREFIX}%'",
             f"DELETE FROM parallax_steps_on WHERE step = '{STEP}'", f"DELETE FROM parallax_steps_off WHERE step = '{STEP}'",
             f"DELETE FROM parallax_switch_registry WHERE {_REGISTRY}"]
    rows += [s.rstrip(";") for s in _delete_tessa().splitlines()]
    schema = ["DROP TABLE IF EXISTS parallax_mercs_contracts", "DROP TABLE IF EXISTS parallax_mercs_operations",
              "ALTER TABLE bot_data DROP COLUMN IF EXISTS mercs_managed",
              "ALTER TABLE parallax_server " + ", ".join(f"DROP COLUMN IF EXISTS {c}" for c in SWITCH_COLUMNS.values()),
              "UPDATE db_version SET bots_version = 9057"]
    return "".join(f"{statement};\n" for statement in ["START TRANSACTION", *rows, "COMMIT", *schema])


# R3: bots 9060 back to 9059 (bc3a435a8) keeping play, with the server stopped. That engine holds one merc per owner,
# Warriors only: each owner keeps the live Warrior in the lowest seat, untouched; every other merc is dismissed.
_KEEP = "SELECT bot_id FROM parallax_mercs_keep"
_SEAT_CHECK = ("owner_id > 0 AND bot_id > 0 AND CHAR_LENGTH(operation_nonce) > 0 AND CHAR_LENGTH(catalog_key) > 0 "
               "AND CHAR_LENGTH(kit_version) > 0 AND tier = 'solo' AND lifecycle IN ('active','suspended','dismissed')")


def seat_rollback_sql() -> str:
    """Safe to run again after any statement. bots_version is the caller's, after seat_rollback_check_sql says 0."""
    rows = _bot_rows(f"{_MANAGED} AND bot_id NOT IN ({_KEEP})")
    rows += [f"UPDATE parallax_mercs_contracts SET lifecycle = 'dismissed' WHERE lifecycle <> 'dismissed' "
             f"AND bot_id NOT IN ({_KEEP})",
             f"UPDATE parallax_mercs_operations SET phase = 'released' WHERE phase <> 'released' "
             f"AND (bot_id IS NULL OR bot_id NOT IN ({_KEEP}))",
             "UPDATE parallax_mercs_contracts SET tier = 'solo' WHERE tier <> 'solo'",
             "DELETE FROM data_buckets WHERE `key` LIKE 'parallax.merc\\_healer.%'",
             "UPDATE rule_values SET rule_value = 'false' WHERE rule_name IN ('MercsA:Cleric', 'MercsA:AutoGroupRoles', "
             "'MercsA:Enchanter', 'MercsA:Shaman', 'MercsA:Rogue')"]
    return "".join(f"{statement};\n" for statement in [
        # a rerun may find the seat column gone already: then one merc per owner is left, in seat 1
        "ALTER TABLE parallax_mercs_contracts ADD COLUMN IF NOT EXISTS slot TINYINT UNSIGNED NOT NULL DEFAULT 1",
        "CREATE OR REPLACE TEMPORARY TABLE parallax_mercs_keep AS SELECT bot_id FROM (SELECT c.bot_id, ROW_NUMBER() OVER "
        "(PARTITION BY c.owner_id ORDER BY c.slot, c.contract_id) AS n FROM parallax_mercs_contracts c JOIN bot_data b "
        "ON b.bot_id = c.bot_id WHERE c.lifecycle IN ('active','suspended') AND b.mercs_managed = 1 AND b.class = 1) w "
        "WHERE n = 1",
        "START TRANSACTION", *rows, "COMMIT",
        "ALTER TABLE parallax_mercs_operations ADD UNIQUE KEY IF NOT EXISTS mercs_operation_owner (active_owner), "
        "DROP INDEX IF EXISTS mercs_operation_seat, DROP COLUMN IF EXISTS slot",
        "ALTER TABLE parallax_mercs_contracts ADD UNIQUE KEY IF NOT EXISTS mercs_contract_owner (retained_owner), "
        "DROP INDEX IF EXISTS mercs_contract_seat, DROP COLUMN IF EXISTS slot, DROP COLUMN IF EXISTS away, "
        f"DROP CONSTRAINT IF EXISTS mercs_valid_contract, ADD CONSTRAINT mercs_valid_contract CHECK ({_SEAT_CHECK})",
        "ALTER TABLE parallax_server " + ", ".join(f"DROP COLUMN IF EXISTS {c}" for c in _LATER_COLUMNS)])


def seat_rollback_check_sql() -> str:
    """0 after seat_rollback_sql: 9059's columns, keys and tier rule, and no merc without its contract."""
    tables = "table_schema = DATABASE() AND table_name IN ('parallax_mercs_contracts', 'parallax_mercs_operations')"
    return (f"SELECT (SELECT COUNT(*) FROM information_schema.columns WHERE {tables} AND column_name IN ('slot', 'away')) "
            f"+ (SELECT COUNT(*) FROM information_schema.statistics WHERE {tables} AND index_name IN "
            "('mercs_contract_seat', 'mercs_operation_seat')) "
            f"+ (SELECT 2 - COUNT(*) FROM information_schema.statistics WHERE {tables} AND non_unique = 0 AND index_name IN "
            "('mercs_contract_owner', 'mercs_operation_owner')) "
            "+ (SELECT COUNT(*) FROM information_schema.check_constraints WHERE constraint_schema = DATABASE() "
            "AND constraint_name = 'mercs_valid_contract' AND check_clause LIKE '%raid%') "
            "+ (SELECT COUNT(*) FROM bot_data b WHERE b.mercs_managed = 1 AND NOT EXISTS (SELECT 1 FROM "
            "parallax_mercs_contracts c WHERE c.bot_id = b.bot_id AND c.lifecycle <> 'dismissed'))")


def rollback_check_sql() -> str:
    """0 after rollback_sql: no Mercs table, no mercs_managed or switch column, bots_version 9057, no MercsA rule, no
    step ledger or registry row, none of Tessa's rows (a hand-edited Tessa is kept by the Dais's rule and counted)."""
    columns = ", ".join(f"'{c}'" for c in SWITCH_COLUMNS.values())
    return ("SELECT (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name IN "
            "('parallax_mercs_contracts', 'parallax_mercs_operations')) + (SELECT COUNT(*) FROM "
            "information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'bot_data' AND column_name = "
            "'mercs_managed') + (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND "
            f"table_name = 'parallax_server' AND column_name IN ({columns})) + (SELECT COUNT(*) FROM db_version WHERE "
            f"bots_version <> 9057) + (SELECT COUNT(*) FROM rule_values WHERE rule_name LIKE '{_RULE_PREFIX}%') + "
            f"(SELECT COUNT(*) FROM parallax_steps_on WHERE step = '{STEP}') + (SELECT COUNT(*) FROM parallax_steps_off "
            f"WHERE step = '{STEP}') + (SELECT COUNT(*) FROM parallax_switch_registry WHERE {_REGISTRY}) + "
            f"{_tessa_any()}")


def parse_switches(spec: str) -> dict[str, str]:
    found: dict[str, str] = {}
    words = spec.split()
    if not words:
        raise ValueError(f"no switch given ({'|'.join(SWITCH_COLUMNS)}=on|off)")
    for word in words:
        name, sep, state = word.partition("=")
        if not sep or name not in SWITCH_COLUMNS or state not in ("on", "off"):
            raise ValueError(f"{word!r}: expected {'|'.join(SWITCH_COLUMNS)}=on|off")
        if name in found:
            raise ValueError(f"{name} given twice")
        found[name] = state
    return found


def switch_sql(spec: str) -> str:
    """root=off is the owner's OFF: every child goes off with it, so a later root on starts with both off."""
    found = parse_switches(spec)
    if found.get("root") == "off":
        found = {**dict.fromkeys((n for n in SWITCH_COLUMNS if n not in INDEPENDENT), "off"),
                 **{n: s for n, s in found.items() if n in INDEPENDENT}}
    return "".join(f"UPDATE parallax_server SET {SWITCH_COLUMNS[name]} = {1 if state == 'on' else 0} WHERE id = 1;\n"
                   for name, state in found.items())


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] in (["parse"], ["switch-sql"]) and len(args) == 2:
        try:
            text = switch_sql(args[1])
        except ValueError as error:
            print(f"mercs_a: {error}", file=sys.stderr)
            return 2
        if args[0] == "switch-sql":
            sys.stdout.write(text)
        return 0
    if args[:1] == ["quest"]:
        from parallax_eqemu.eradata import mercs_a_quest
        parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.mercs_a quest")
        parser.add_argument("--quests", required=True)
        parser.add_argument("--state", required=True)
        try:
            options = parser.parse_args(args[1:])
        except SystemExit as stop:
            return int(stop.code or 0)
        if options.state not in ("on", "off"):
            print("--state must be on or off", file=sys.stderr)
            return 2
        print(f"mercs_a quest: {mercs_a_quest.sync_quest(options.quests, options.state == 'on')} "
              f"{mercs_a_quest.QUEST_FILE}")
        return 0
    commands = {"apply-sql": apply_sql, "off-sql": off_sql, "undo-sql": undo_sql, "check-sql": check_sql,
                "build2-check-sql": lambda: check_sql(build2_baseline=True),
                "barter-check-sql": lambda: check_sql(barter_baseline=True), "off-check-sql": off_check_sql, "status-sql": status_sql, "runtime-schema-sql": runtime_schema_sql,
                "runtime-check-sql": runtime_check_sql, "seat-defaults-sql": seat_defaults_sql, "rollback-sql": rollback_sql,
                "rollback-check-sql": rollback_check_sql, "seat-rollback-sql": seat_rollback_sql,
                "seat-rollback-check-sql": seat_rollback_check_sql}
    if len(args) != 1 or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.mercs_a " + " | ".join(commands)
              + " | parse SPEC | switch-sql SPEC | quest --quests DIR --state on|off", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
