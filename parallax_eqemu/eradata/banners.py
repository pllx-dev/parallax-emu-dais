"""Guild banners and their server-side data.



The PoK guild hall includes banner placement. The installer maintains parallax_guild_banner_zones, the zones a
guild may plant its banner in: outdoor overland Classic-LDoN, excluding cities, planes, guild halls and PoK (41 zones,
northro/southro replaced by our classic nro/sro). Every era run writes a row for each listed zone the server has at
version 0 and eligible in this era, keeps per-zone enabled choices, and removes ineligible rows.

The child switch banners.place (parallax_server.banners; `bin/parallax-eqemu banners-switch --host H
on|off`) is written as the engine's master rule Guild:BannersEnabled: true only while the guild hall and placement are
on. The step writes no other rule (quorum, range, duration and banner race keep the engine's defaults or a hand-set
rule_values row). Not allowed or undone: no zone rows, the rule false (where the row exists).

The banner NPCs (owner roles 2026-11-28; PORTER and VENDOR below), both spawned only while the hall and placement are on (only over
rows that are theirs: a foreign row at those ids stays and the check reports it) and removed otherwise:
- the porter Herald_Tamsin (3350000, ours in id_ranges.json; 3000000+, so spec B's PoK hub never gates her; row
  banners_data/herald.json, vanilla's Halas agent as Vaedra has it, as a human woman) on a platform in PoK, with the
  banner script (quests/poknowledge/Herald_Tamsin.lua, `quest --quests DIR --state on|off`): on a server without the banners
  build she says the banner roads are closed;
- the vendor Rhondda_the_Flagger, "Guild Banners" (vanilla .72's npc 202399, spawn 148637; banners_data/rhondda.json),
  with no script; her list (merchant id 3350000, ours) is only Guild Banner Materials (owner picks 2026-11-29).
Vanilla's Sephorra_the_Flagger (202398) stays out: the owner names only Rhondda.

parallax_guild_banners is the engine's runtime state (one planted banner per guild): the era run never writes,
truncates or undoes it; the engine ignores its rows while the rule is off.
"""

import argparse
import json
import os
import sys
from typing import NamedTuple

from parallax_eqemu import sqlsafe

STEP = "banners"
ZONES_TABLE = "parallax_guild_banner_zones"
RULE = "Guild:BannersEnabled"
SWITCH = "COALESCE((SELECT guildbank = 1 AND banners = 1 FROM parallax_server WHERE id = 1), 0)"
ZONES = ("qeytoqrg", "northkarana", "southkarana", "eastkarana", "lakerathe", "rathemtn", "commons", "ecommons",
         "nektulos", "lavastorm", "kithicor", "nro", "sro", "oasis", "innothule", "feerrott", "everfrost", "butcher",
         "steamfont", "dreadlands", "burningwood", "frontiermtns", "fieldofbone", "emeraldjungle", "trakanon",
         "overthere", "timorous", "cobaltscar", "greatdivide", "wakening", "eastwastes", "westwastes", "iceclad",
         "dawnshroud", "scarlet", "tenebrous", "twilight", "grimling", "hollowshade", "letalis", "maiden")
_LIST = ", ".join(f"'{zone}'" for zone in ZONES)
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "banners_data")
MARK = "-- parallax banners: written by parallax_eqemu/eradata/banners.py"


class Npc(NamedTuple):
    npc: int
    group: int
    spawn: int
    name: str
    group_name: str
    spot: tuple            # x, y, z, heading
    data: str              # its npc_types row (banners_data/)


# the porter (owner 2026-11-28): the banner script. Owner 2026-11-29: at 160.62 (no surface there) she dropped onto the
# roof; new spot, the owner's MQ readout in /loc order (Y X Z) 225.75 -238.70 -156.60, facing west (heading 128)
PORTER = Npc(3350000, 3350000, 3350000, "Herald_Tamsin", "parallax_banners_herald", (-238.70, 225.75, -156.60, 128.0),
             "herald.json")
# the vendor (owner 2026-11-28): vanilla .72's Rhondda_the_Flagger and her spawn 148637; no script; her list is MERCHANT
VENDOR = Npc(202399, 110152, 148637, "Rhondda_the_Flagger", "poknowledge110152", (86.0, 417.0, -156.125, 500.0),
             "rhondda.json")
NPCS = (PORTER, VENDOR)
# Owner picks 2026-11-29 (DECISIONS "Guild banners, two tiers"): Rhondda sells only Guild Banner Materials (planting the
# paid "Standard of Glory" needs and uses 1; the basic banner is free), 1,000pp, stack 1000, live's lore text, no
# expansion gate; vanilla's 78 kits are not imported. The item (ours, id_ranges.json) is a copy of Bone Chips (plain
# stackable, on every server) with vanilla's kit look (icon 2145, IT63, type 58, NO DROP like the kits). It is added once
# and kept (players may hold it); her list has its own id (ours), so no base merchantlist row is touched.
ITEM_TEMPLATE = 13073
MERCHANT = 3350000
MATERIALS = {"id": 500136, "Name": "Guild Banner Materials",
             "lore": "Contains everything necessary to craft an empowered banner", "price": 1000000, "stacksize": 1000,
             "stackable": 1, "icon": 2145, "idfile": "IT63", "itemtype": 58, "nodrop": 0, "norent": 1, "weight": 1,
             "size": 1, "loregroup": 0, "magic": 0, "classes": 65535, "races": 65535}
_ITEM_NAMED = f"id = {MATERIALS['id']} AND Name = {sqlsafe.value(MATERIALS['Name'])}"
QUEST_FILE = f"poknowledge/{PORTER.name}.lua"
STRAY_FILES = (f"poknowledge/{VENDOR.name}.lua",)      # the proof of 30fa976c gave her the script (never live)


def _data(npc: Npc) -> dict:
    with open(os.path.join(DATA_DIR, npc.data)) as handle:
        return json.load(handle)


def npc_row(npc: Npc = PORTER) -> dict:
    data = _data(npc)
    return dict(zip(data["columns"], data["row"]))


def _delete_npc(npc: Npc) -> str:
    """Only rows that are this NPC's (by id and name): another owner's row at an id stays."""
    return (f"DELETE FROM spawn2 WHERE id = {npc.spawn} AND spawngroupID = {npc.group};\n"
            f"DELETE FROM spawnentry WHERE spawngroupID = {npc.group} AND npcID = {npc.npc};\n"
            f"DELETE FROM spawngroup WHERE id = {npc.group} AND name = '{npc.group_name}';\n"
            f"DELETE FROM npc_types WHERE id = {npc.npc} AND name = '{npc.name}';\n")


def _insert_npc(npc: Npc) -> str:
    data = _data(npc)
    x, y, z, heading = npc.spot
    return (f"INSERT IGNORE INTO npc_types ({', '.join(data['columns'])}) VALUES "
            f"({', '.join(sqlsafe.value(v) for v in data['row'])});\n"
            f"INSERT IGNORE INTO spawngroup (id, name, spawn_limit) VALUES ({npc.group}, '{npc.group_name}', 0);\n"
            f"INSERT IGNORE INTO spawnentry (spawngroupID, npcID, chance) VALUES ({npc.group}, {npc.npc}, 100);\n"
            f"INSERT IGNORE INTO spawn2 (id, spawngroupID, zone, version, x, y, z, heading, respawntime, min_expansion, "
            f"max_expansion) SELECT {npc.spawn}, {npc.group}, 'poknowledge', 0, {x}, {y}, {z}, {heading}, 640, -1, -1 WHERE {SWITCH} = 1;\n")


def _npc_sql() -> str:
    return "".join(_delete_npc(npc) + _insert_npc(npc) for npc in NPCS)


def _npc_off_sql() -> str:
    return "".join(_delete_npc(npc) for npc in NPCS)


def _npc_count(where_name: bool = True) -> str:
    """Both NPCs' four rows each (by name where a name exists)."""
    return " + ".join(
        f"(SELECT COUNT(*) FROM npc_types WHERE id = {npc.npc} AND name = '{npc.name}') + "
        f"(SELECT COUNT(*) FROM spawngroup WHERE id = {npc.group} AND name = '{npc.group_name}') + "
        f"(SELECT COUNT(*) FROM spawnentry WHERE spawngroupID = {npc.group} AND npcID = {npc.npc}) + "
        f"(SELECT COUNT(*) FROM spawn2 WHERE id = {npc.spawn} AND spawngroupID = {npc.group} AND zone = 'poknowledge' "
        f"AND min_expansion = -1)" for npc in NPCS)


def _materials_sql() -> str:
    fields = ", ".join(f"{k} = {sqlsafe.value(v)}" for k, v in MATERIALS.items() if k != "id")
    item = MATERIALS["id"]
    return ("DROP TEMPORARY TABLE IF EXISTS parallax_banner_item;\n"
            f"CREATE TEMPORARY TABLE parallax_banner_item SELECT * FROM items WHERE id = {ITEM_TEMPLATE};\n"
            f"UPDATE parallax_banner_item SET id = {item}, {fields};\n"
            "INSERT IGNORE INTO items SELECT * FROM parallax_banner_item;\n"
            "DROP TEMPORARY TABLE parallax_banner_item;\n"
            f"UPDATE items SET {fields} WHERE {_ITEM_NAMED};\n"
            f"DELETE FROM merchantlist WHERE merchantid = {MERCHANT};\n"
            "INSERT INTO merchantlist (merchantid, slot, item, faction_required, level_required, min_status, max_status, "
            "alt_currency_cost, classes_required, probability, min_expansion, max_expansion) VALUES "
            f"({MERCHANT}, 1, {item}, -100, 0, 0, 255, 0, 65535, 100, -1, -1);\n")


# The paid Standard of Glory uses MATERIAL_RULES’ item and count. UPDATE
# only: the engine creates the rows at its first start and an engine without the rules deletes them (no-op there).
MATERIAL_RULES = (("Guild:BannerMaterialItem", str(MATERIALS["id"]), "0"), ("Guild:BannerMaterialCount", "1", None))


def _material_rules(on: bool) -> str:
    lines = []
    for name, value, off in MATERIAL_RULES:
        target = value if on else off
        if target is not None:
            lines.append(f"UPDATE rule_values SET rule_value = '{target}' WHERE ruleset_id = 1 AND rule_name = '{name}';\n")
    return "".join(lines)


def _material_rules_check() -> str:
    return " + ".join(f"(SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = '{name}' AND "
                      f"rule_value <> '{value}')" for name, value, _ in MATERIAL_RULES)


def _materials_check() -> str:
    item = MATERIALS["id"]
    return (f"(1 - (SELECT COUNT(*) FROM items WHERE {_ITEM_NAMED} AND price = {MATERIALS['price']} AND "
            f"stacksize = {MATERIALS['stacksize']})) + "
            f"(SELECT COUNT(*) FROM merchantlist WHERE merchantid = {MERCHANT} AND NOT (slot = 1 AND item = {item} "
            "AND min_expansion = -1 AND max_expansion = -1)) + "
            f"(1 - (SELECT COUNT(*) FROM merchantlist WHERE merchantid = {MERCHANT} AND slot = 1 AND item = {item}))")


def _rule_set(value_sql: str) -> str:
    return f"UPDATE rule_values SET rule_value = {value_sql} WHERE ruleset_id = 1 AND rule_name = '{RULE}';\n"


def eligible_zones(era: int | None = None) -> str:
    # Layer C has already set CurrentExpansion to the requested era (the server record is updated last).
    limit = ("(SELECT CAST(rule_value AS SIGNED) FROM rule_values WHERE ruleset_id = 1 "
             "AND rule_name = 'Expansion:CurrentExpansion')") if era is None else str(int(era))
    return (f"SELECT z.short_name FROM zone z WHERE z.version = 0 AND z.short_name IN ({_LIST}) "
            f"AND (z.expansion <= {limit} OR z.bypass_expansion_check = 1 OR {limit} = -1)")


def apply_sql() -> str:
    return (f"INSERT INTO {ZONES_TABLE} (zone, version, enabled) SELECT z.short_name, 0, 1 FROM zone z "
            f"WHERE z.version = 0 AND z.short_name IN ({eligible_zones()}) ON DUPLICATE KEY UPDATE enabled = enabled;\n"
            f"DELETE FROM {ZONES_TABLE} WHERE version <> 0 OR LOWER(zone) NOT IN ({eligible_zones()});\n"
            f"INSERT IGNORE INTO rule_values (ruleset_id, rule_name, rule_value, notes) VALUES (1, '{RULE}', 'false', "
            "'Guild banners (parallax banners step; banners.place switch)');\n"
            + _rule_set(f"IF({SWITCH} = 1, 'true', 'false')") + _npc_sql() + _materials_sql() + _material_rules(True))


def off_sql() -> str:
    return (f"DELETE FROM {ZONES_TABLE};\n" + _rule_set("'false'") + _npc_off_sql()
            + f"DELETE FROM merchantlist WHERE merchantid = {MERCHANT};\n" + _material_rules(False))


def undo_sql() -> str:
    return off_sql() + f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n"


def check_sql() -> str:
    """One count (must be 0) while the step is on: a listed zone the server has without its row, a row for a zone not
    listed, the rule not as the switch says, the herald's four rows not all there. A missing rule row is not counted:
    an engine without the guild-banners build deletes it as orphaned at world start (common/rulesys.cpp:534), and absent
    is the engine's default; verify prints a NOTE (seen on .81 2026-11-28)."""
    spawns = " + ".join(f"(SELECT COUNT(*) FROM spawn2 WHERE id = {npc.spawn} AND spawngroupID = {npc.group})"
                        for npc in NPCS)
    return ("SELECT /* banners-check */ "
            f"(SELECT COUNT(*) FROM zone z WHERE z.version = 0 AND z.short_name IN ({eligible_zones()}) AND NOT EXISTS "
            f"(SELECT 1 FROM {ZONES_TABLE} b WHERE LOWER(b.zone) = LOWER(z.short_name) AND b.version = 0)) + "
            f"(SELECT COUNT(*) FROM {ZONES_TABLE} WHERE version <> 0 OR LOWER(zone) NOT IN ({eligible_zones()})) + "
            f"(SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = '{RULE}' AND "
            f"rule_value <> IF({SWITCH} = 1, 'true', 'false')) + "
            f"IF({SWITCH} = 1, {4 * len(NPCS)} - (SELECT {_npc_count(True)}), {spawns}) + {_materials_check()} + {_material_rules_check()};\n")


def off_check_sql() -> str:
    """Not allowed or undone (must be 0): no zone rows, the rule not on, none of the herald's rows."""
    return (f"SELECT /* banners-off-check */ (SELECT COUNT(*) FROM {ZONES_TABLE}) + (SELECT COUNT(*) FROM rule_values "
            f"WHERE ruleset_id = 1 AND rule_name = '{RULE}' AND rule_value <> 'false') + {_npc_count(False)};\n")


def status_sql() -> str:
    return (f"SELECT /* banners-status */ 'zones', (SELECT COUNT(*) FROM {ZONES_TABLE} WHERE enabled = 1), "
            f"'switch', IF({SWITCH} = 1, 'on', 'off'), 'rule', COALESCE((SELECT rule_value FROM rule_values "
            f"WHERE ruleset_id = 1 AND rule_name = '{RULE}'), 'unset'), 'herald', (SELECT {_npc_count(True)});\n")


def held_sql() -> str:
    """The step adds no items: nothing can be held."""
    return "SELECT /* banners-held */ 1 FROM DUAL WHERE 0;\n"


def npc_script() -> str:
    return f"""{MARK}
-- Herald_Tamsin sends a guild member to the planted banner (the engine checks
-- the switch, the banner, the zone and zoning, and tells the player why when it will not move them).
function event_say(e)
  if eq.get_guild_banner == nil then
    e.self:Say("The banner roads are closed for now.")
    return
  end
  if e.message:findi("send you to it") then
    e.other:TravelToGuildBanner()
  elseif e.message:findi("hail") then
    if e.other:GuildID() > 0 and eq.get_guild_banner(e.other:GuildID()) then
      e.self:Say("Your guild's banner stands. Shall I [" .. eq.say_link("send you to it") .. "]?")
    else
      e.self:Say("Plant your guild's banner out in the wilds, and I can send your guild to it.")
    end
  end
end
"""


def sync_quest(quests: str, on: bool) -> str:
    """The porter's script while the step is on, none otherwise; a file this step did not write is left alone. A stray
    script of ours (STRAY_FILES) goes either way."""
    for stray in STRAY_FILES:
        old = os.path.join(quests, stray)
        if os.path.exists(old):
            with open(old) as handle:
                if handle.read().startswith(MARK):
                    os.remove(old)
    path = os.path.join(quests, QUEST_FILE)
    current = None
    if os.path.exists(path):
        with open(path) as handle:
            current = handle.read()
        if not current.startswith(MARK):
            return "left alone (not ours)"
    if not on:
        if current is None:
            return "absent"
        os.remove(path)
        return "removed"
    text = npc_script()
    if current == text:
        return "in place"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    os.chmod(path, 0o644)
    if os.geteuid() == 0:                          # era.sh runs as root; the server reads as the quests' owner
        folder = os.stat(os.path.dirname(path))
        os.chown(path, folder.st_uid, folder.st_gid)
    return "installed"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] == ["quest"]:
        parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.banners quest")
        parser.add_argument("--quests", required=True)
        parser.add_argument("--state", required=True)
        try:
            options = parser.parse_args(args[1:])
        except SystemExit as stop:
            return int(stop.code or 0)
        if options.state not in ("on", "off"):
            print("--state must be on or off", file=sys.stderr)
            return 2
        print(f"banners quest: {sync_quest(options.quests, options.state == 'on')} {QUEST_FILE}")
        return 0
    commands = {"apply-sql": apply_sql, "off-sql": off_sql, "undo-sql": undo_sql, "check-sql": check_sql,
                "off-check-sql": off_check_sql, "status-sql": status_sql, "held-sql": held_sql}
    if len(args) != 1 or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.banners " + " | ".join(commands)
              + " | quest --quests DIR --state on|off", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
