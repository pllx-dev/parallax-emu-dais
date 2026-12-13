"""NPC fixes (owner 2026-11-28, coordinator writer-npc-titles.txt; tests/test_npcfix.py). A default-on step: every era
run applies it unless undone (`bin/parallax-eqemu npcfix --host H status|undo|allow`).

- Titles (owner 2026-11-29: every title with 'Mercenary', the 32 Guardians' '<Race> Mercenary Liaison', and the junk
  'mystic414' are cleared back to their recorded blank; the other 1,607 stay; spell-range and other titles await the
  owner's spell vendor review): 1,640 NPCs have a blank npc_types.lastname on .81/.71/.73 where vanilla .72 has a title, with the same id and
  name (npcfix_data/titles.json). The base data came from the TAKP/Quarm line: 1,633 of them are blank in TAKP and in
  Quarm too, and no Parallax step recorded a lastname change. The step writes vanilla's title only where ours is blank,
  recording the blank in parallax_npcfix_titles; a title we set ourselves and a Dais hand edit stay. Undo puts back a
  recorded blank only while the title is still vanilla's. The 20 NPCs whose name differs from vanilla's at the same id
  are left alone (titles.json "left_alone").
- Spots (owner /loc numbers exactly; EQ /loc is Y, X, Z): Warder_Elwysaie (spawn 40421) to her building's upper floor,
  facing west; Virtuoso_Legilwan (spawn 345830) keeps his place, facing northwest; Frostfell_Gift_Guide (spawn 3300008)
  to /loc 283.72, 333.82, -125.62 facing southwest. Each changed column's value before
  the step is kept in parallax_npcfix_spots; a hand edit wins; undo puts them back. The Ranger PoK start row moves
  with Elwysaie (spec B wants it within 20 of her), and back on undo.
"""

import json
import os
import sys

from parallax_eqemu import sqlsafe

STEP = "npcfix"
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "npcfix_data", "titles.json")
TITLES, SPOTS_TABLE, STAGE = "parallax_npcfix_titles", "parallax_npcfix_spots", "parallax_npcfix_keys"
DROPPED = "parallax_npcfix_dropped"
SPOTS = {40421: {"x": -240.0, "y": 192.0, "z": -110.62, "heading": 128.0},     # Warder_Elwysaie, owner /loc 192 -240 -110.62
         345830: {"heading": 64.0},                                            # Virtuoso_Legilwan, facing northwest
         # Frostfell_Gift_Guide 'The Gifty Giver' (npc 202990; a ToB base row no step owns): owner /loc 283.72, 333.82,
         # -125.62 facing southwest (2026-11-29)
         3300008: {"x": 333.82, "y": 283.72, "z": -125.62, "heading": 192.0}}
CHUNK = 400
# The Ranger PoK start (start_zones choice 204; specb's pok_starts.json) is 12 in front of Elwysaie, facing her: spec B's
# check wants every PoK start within 20 of the class GM (proof w2/w3 29 Nov failed on it). It moves with her, by
# deploy/pok_starts.spot, while she stands at the owner's spot; undo moves it back. x, y, z, heading.
RANGER_START_OLD = (-193.0, 314.0, -152.75, 0)
RANGER_START_NEW = (-228.0, 192.0, -110.62, 384)
_RANGER = "s.zone_id = 202 AND s.player_class = 4 AND s.player_choice = 204"


def _start_at(spot: tuple) -> str:
    return f"{_RANGER} AND ABS(s.x - ({spot[0]})) < 0.01 AND ABS(s.y - ({spot[1]})) < 0.01"


def _start_move(source: tuple, target: tuple) -> str:
    x, y, z, heading = target
    return (f"UPDATE start_zones s SET s.x = {x}, s.y = {y}, s.z = {z}, s.heading = {heading}, s.bind_x = {x}, "
            f"s.bind_y = {y}, s.bind_z = {z} WHERE {_start_at(source)}")


def _elwysaie_moved() -> str:
    her = SPOTS[40421]
    return (f"EXISTS (SELECT 1 FROM spawn2 t WHERE t.id = 40421 AND ABS(t.x - ({her['x']})) < 0.01 AND "
            f"ABS(t.y - ({her['y']})) < 0.01)")


def _data() -> dict:
    with open(DATA) as handle:
        return json.load(handle)


JUNK = ("mystic414",)     # owner 2026-11-29: a junk title in vanilla's data


def _cleared(title: str) -> bool:
    """Owner 2026-11-29: merc titles never apply on our servers; the junk ones go too."""
    return "Mercenary" in title or title in JUNK


# Owner GO 2026-11-29 ('spells yes'): the twelve PoK level-band spell vendors read the plain class title (vanilla too
# shows '... 71-80'). Seven are restored titles above (blank on ours), five were already titled in our base data.
_BAND = ((202175, "Channeler_Keatrem", "Wizard Spells"), (202180, "Mystic_Somas", "Shaman Spells"),
         (202185, "Reaver_Praden", "Shadowknight Spells"), (202190, "Pathfinder_Arelat", "Ranger Spells"),
         (202195, "Cavalier_Ethigom", "Paladin Spells"), (202200, "Heretic_Niraf", "Necromancer Spells"),
         (202205, "Elementalist_Onaec", "Magician Spells"), (202210, "Illusionist_Warek", "Enchanter Spells"),
         (202215, "Wanderer_Thermon", "Druid Spells"), (202220, "Vicar_Glaunn", "Cleric Spells"),
         (202225, "Primalist_Uliag", "Beastlord Spells"), (202230, "Minstrel_Cirsaelle", "Bard Songs"))
RETITLE = {i: (name, plain + " 71-80", plain) for i, name, plain in _BAND}
RETITLED = "parallax_npcfix_retitled"


def load_titles() -> list[tuple]:
    """The titles the step restores: every listed one not cleared (owner 2026-11-29), a band vendor's as the plain
    class title (RETITLE)."""
    rows = []
    for i, name, title in _data()["rows"]:
        if _cleared(title):
            continue
        band = RETITLE.get(i)
        rows.append((i, name, band[2] if band and band[0] == name and band[1] == title else title))
    return rows


def _retitle_apply() -> list[str]:
    """A band vendor titled '... 71-80' in the base data: the old title recorded, then the plain one (a hand edit wins)."""
    lines = []
    for i, (name, band, plain) in sorted(RETITLE.items()):
        lines.append(f"INSERT IGNORE INTO {RETITLED} (id, value) SELECT n.id, n.lastname FROM npc_types n WHERE n.id = {i} "
                     f"AND n.name = {sqlsafe.value(name)} AND n.lastname = {sqlsafe.value(band)} AND NOT "
                     f"{_edited('npc_types', 'n', 'lastname')};")
        lines.append(f"UPDATE npc_types n JOIN {RETITLED} o ON o.id = n.id SET n.lastname = {sqlsafe.value(plain)} "
                     f"WHERE n.id = {i} AND n.name = {sqlsafe.value(name)} AND NOT {_edited('npc_types', 'n', 'lastname')};")
    return lines


def _retitle_undo() -> list[str]:
    lines = [f"UPDATE npc_types n JOIN {RETITLED} o ON o.id = n.id SET n.lastname = o.value WHERE n.id = {i} AND "
             f"n.lastname = {sqlsafe.value(plain)} AND NOT {_edited('npc_types', 'n', 'lastname')};"
             for i, (_, _, plain) in sorted(RETITLE.items())]
    lines += [f"UPDATE npc_types n JOIN {TITLES} o ON o.id = n.id SET n.lastname = o.value WHERE n.id = {i} AND "
              f"n.lastname = {sqlsafe.value(band)} AND NOT {_edited('npc_types', 'n', 'lastname')};"
              for i, (_, band, _) in sorted(RETITLE.items())]
    return lines + [f"DELETE FROM {RETITLED};"]


def _case(index: int) -> str:
    return "CASE n.id " + " ".join(f"WHEN {i} THEN {sqlsafe.value(v[index])}" for i, v in sorted(RETITLE.items())) + " END"


def retitled_count() -> str:
    """How many of the twelve read the plain title (the proof's state)."""
    return (f"SELECT COUNT(*) FROM npc_types n WHERE n.id IN ({', '.join(map(str, sorted(RETITLE)))}) AND "
            f"n.name = {_case(0)} AND n.lastname = {_case(2)}")


def dropped_titles() -> list[tuple]:
    """Vanilla's cleared titles (the Guardians' '<Race> Mercenary Liaison', 'mystic414'): never restored; one the step
    wrote before the owner's ruling goes back to its recorded blank."""
    return [tuple(row) for row in _data()["rows"] if _cleared(row[2])]


def left_alone() -> list[dict]:
    return _data()["left_alone"]


def _edited(table: str, alias: str, column: str) -> str:
    return (f"EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = '{table}' AND h.k1 = {alias}.id "
            f"AND h.column_name = '{column}')")


PARCELS_TITLES, PARCELS = "parallax_parcelbank_titles", "Parcels"


def _parcels(alias: str) -> str:
    """The parcelbank switch's title on an NPC its ledger holds (claude-parcels, 2026-12-04; coordinator option A):
    npcfix's apply, check and undo leave it alone while it reads 'Parcels'."""
    return (f"EXISTS (SELECT 1 FROM {PARCELS_TITLES} p WHERE p.npc_id = {alias}.id AND p.name = {alias}.name AND "
            f"{alias}.lastname = '{PARCELS}')")


def _parcels_handover() -> str:
    """npcfix undo while parcels are on: the parcels ledger's value before (vanilla's title, which npcfix wrote) becomes
    npcfix's recorded value, so a later parcels OFF ends where this undo means. A hand edit and an original that is not
    npcfix's title are left alone."""
    return (f"UPDATE {PARCELS_TITLES} SET original = (SELECT o.value FROM {TITLES} o WHERE o.id = {PARCELS_TITLES}.npc_id) "
            f"WHERE EXISTS (SELECT 1 FROM npc_types n JOIN {STAGE} s ON s.id = n.id AND s.name = n.name JOIN {TITLES} o "
            f"ON o.id = n.id WHERE n.id = {PARCELS_TITLES}.npc_id AND n.name = {PARCELS_TITLES}.name AND "
            f"n.lastname = '{PARCELS}' AND {PARCELS_TITLES}.original = s.lastname AND NOT "
            f"{_edited('npc_types', 'n', 'lastname')});")


def _load(table: str, rows: list[tuple]) -> list[str]:
    lines = [f"DELETE FROM {table};"]
    for start in range(0, len(rows), CHUNK):
        values = ", ".join(f"({i}, {sqlsafe.value(n)}, {sqlsafe.value(t)})" for i, n, t in rows[start:start + CHUNK])
        lines.append(f"INSERT INTO {table} (id, name, lastname) VALUES {values};")
    return lines


def _stage() -> list[str]:
    """The listed titles and the dropped ones, reloaded into their tables every run (the check reads them)."""
    return _load(STAGE, load_titles()) + _load(DROPPED, dropped_titles())


_DROPPED_JOIN = f"npc_types n JOIN {DROPPED} s ON s.id = n.id AND s.name = n.name JOIN {TITLES} o ON o.id = n.id"


def _clear_dropped() -> list[str]:
    """A dropped title the step wrote, still vanilla's: back to the recorded value; then its record goes."""
    return [f"UPDATE {_DROPPED_JOIN} SET n.lastname = o.value WHERE n.lastname = s.lastname AND NOT "
            f"{_edited('npc_types', 'n', 'lastname')};",
            f"DELETE o FROM {TITLES} o JOIN {DROPPED} s ON s.id = o.id JOIN npc_types n ON n.id = o.id AND n.name = s.name "
            "WHERE n.lastname <> s.lastname;"]


_JOIN = f"npc_types n JOIN {STAGE} s ON s.id = n.id AND s.name = n.name"


def apply_sql() -> str:
    lines = _stage() + _clear_dropped()
    lines.append(f"INSERT IGNORE INTO {TITLES} (id, value) SELECT n.id, n.lastname FROM {_JOIN} WHERE n.lastname = '' "
                 f"AND NOT {_edited('npc_types', 'n', 'lastname')};")
    lines.append(f"UPDATE {_JOIN} JOIN {TITLES} o ON o.id = n.id SET n.lastname = s.lastname "
                 f"WHERE NOT {_edited('npc_types', 'n', 'lastname')} AND NOT {_parcels('n')};")
    lines += _retitle_apply()
    for spawn, values in sorted(SPOTS.items()):
        for column, value in values.items():
            lines.append(f"INSERT IGNORE INTO {SPOTS_TABLE} (spawn_id, column_name, value) SELECT t.id, '{column}', "
                         f"t.{column} FROM spawn2 t WHERE t.id = {spawn} AND NOT {_edited('spawn2', 't', column)};")
            lines.append(f"UPDATE spawn2 t SET t.{column} = {value} WHERE t.id = {spawn} AND EXISTS (SELECT 1 FROM "
                         f"{SPOTS_TABLE} o WHERE o.spawn_id = t.id AND o.column_name = '{column}') AND NOT "
                         f"{_edited('spawn2', 't', column)};")
    lines.append(f"{_start_move(RANGER_START_OLD, RANGER_START_NEW)} AND {_elwysaie_moved()};")
    return "\n".join(lines) + "\n"


def undo_sql() -> str:
    lines = _stage() + _clear_dropped() + _retitle_undo()
    lines.append(f"UPDATE {_JOIN} JOIN {TITLES} o ON o.id = n.id SET n.lastname = o.value WHERE n.lastname = s.lastname "
                 f"AND NOT {_edited('npc_types', 'n', 'lastname')};")
    for spawn, values in sorted(SPOTS.items()):
        for column, value in values.items():
            lines.append(f"UPDATE spawn2 t JOIN {SPOTS_TABLE} o ON o.spawn_id = t.id AND o.column_name = '{column}' "
                         f"SET t.{column} = o.value WHERE t.id = {spawn} AND ABS(t.{column} - ({value})) < 0.01 AND NOT "
                         f"{_edited('spawn2', 't', column)};")
    lines.append(f"{_start_move(RANGER_START_NEW, RANGER_START_OLD)};")
    lines.append(_parcels_handover())
    lines += [f"DELETE FROM {TITLES};", f"DELETE FROM {SPOTS_TABLE};",
              f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"]
    return "\n".join(lines) + "\n"


def _spot_misses() -> str:
    parts = []
    for spawn, values in sorted(SPOTS.items()):
        for column, value in values.items():
            parts.append(f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id = {spawn} AND ABS(t.{column} - ({value})) >= 0.01 "
                         f"AND NOT {_edited('spawn2', 't', column)})")
    return " + ".join(parts)


def check_sql() -> str:
    """One count (must be 0): a listed NPC (same id and name) still untitled, a title we wrote that is not vanilla's
    (a hand edit, or the parcelbank switch's 'Parcels' on an NPC its ledger holds, excused), a spot not at the owner's numbers (a hand edit excused)."""
    return ("SELECT /* npcfix-check */ "
            f"(SELECT COUNT(*) FROM {_JOIN} WHERE n.lastname = '' AND NOT {_edited('npc_types', 'n', 'lastname')}) + "
            f"(SELECT COUNT(*) FROM {_JOIN} JOIN {TITLES} o ON o.id = n.id WHERE n.lastname <> s.lastname AND NOT "
            f"{_edited('npc_types', 'n', 'lastname')} AND NOT {_parcels('n')}) + "
            f"({len(load_titles())} - (SELECT COUNT(*) FROM {STAGE})) + "
            f"(SELECT COUNT(*) FROM npc_types n WHERE n.id IN ({', '.join(map(str, sorted(RETITLE)))}) AND "
            f"n.name = {_case(0)} AND n.lastname <> {_case(2)} AND NOT {_edited('npc_types', 'n', 'lastname')}) + "
            f"(SELECT COUNT(*) FROM {_DROPPED_JOIN} WHERE n.lastname = s.lastname AND NOT "
            f"{_edited('npc_types', 'n', 'lastname')}) + "
            + _spot_misses() + f" + (SELECT COUNT(*) FROM start_zones s WHERE {_start_at(RANGER_START_OLD)} AND "
            f"{_elwysaie_moved()});\n")


def status_sql() -> str:
    return (f"SELECT /* npcfix-status */ 'titles written', (SELECT COUNT(*) FROM {TITLES}), 'spots kept', "
            f"(SELECT COUNT(*) FROM {SPOTS_TABLE});\n")


def held_sql() -> str:
    """The step adds no items: nothing can be held."""
    return "SELECT /* npcfix-held */ 1 FROM DUAL WHERE 0;\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"apply-sql": apply_sql, "undo-sql": undo_sql, "check-sql": check_sql, "status-sql": status_sql,
                "held-sql": held_sql}
    if len(args) != 1 or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.npcfix " + " | ".join(commands), file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
