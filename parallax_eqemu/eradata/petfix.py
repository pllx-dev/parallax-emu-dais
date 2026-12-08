"""Pet NPC repoint (ToB veteran-AA report, inbox/done/tob-veteran-aas-20261124.md; coordinator GO 2026-11-24, steps 1-2).

62 `pets` rows (25 pet types) point at npc ids 770-839 that hold other NPCs on .71/.73/.81 (the base data's npc_types and
pets disagree; deploy/pets_build.py has the cause). The veteran AAs summoned ships and an air elemental; a mage's
Elementalkin: Fire with a power-5 focus summoned the Stormbreaker ship. Every era run, unless undone:

- vanilla PEQ's 62 NPC rows (.72) go in at our ids, 3400000 + vanilla id (770-774 stay: the boats sail 770-773);
- those `pets` rows point there, the stock npcID recorded in parallax_petfix_originals (put back by undo);
- the Resupply Agent's merchant list 1000001 (vanilla's 24 rows, all on ours) goes in;
- a reference our copy cannot resolve (a spell set the pets step brings, when that step is undone) is set to 0;
- verify compares every pets row's NPC name with vanilla's (the names ship in the data, so the check also counts on a
  server where the step is off or never ran).

Writes are ours or stock: a pets row is repointed only from its stock npcID or ours. Undo puts every recorded row back,
removes our NPCs and the list, and marks the step off.
"""

import argparse
import json
import os
import re
import sys

from parallax_eqemu import sqlsafe

STEP = "petfix"
DATA = os.path.join(os.path.dirname(__file__), "pets_data")
NPC_LOW, NPC_HIGH = 3400000, 3409999
MERCHANT = 1000001
ORIGINALS = "parallax_petfix_originals"
RECORD_TABLES = (ORIGINALS,)
REFS = {"npc_spells_id": ("npc_spells", "id"), "npc_spells_effects_id": ("npc_spells_effects", "id"),
        "npc_faction_id": ("npc_faction", "id"), "loottable_id": ("loottable", "id"),
        "emoteid": ("npc_emotes", "emoteid"), "armortint_id": ("npc_types_tint", "id"),
        "merchant_id": ("merchantlist", "merchantid")}
CHUNK = 200
NUMBER = re.compile(r"-?\d+(\.\d+)?(e-?\d+)?")


def load(directory: str = DATA) -> dict:
    out = {}
    for name in ("expected", "swapped", "npcs", "merchant"):
        with open(os.path.join(directory, f"{name}.json")) as handle:
            out[name] = json.load(handle)
    return out


def _value(item) -> str:
    if isinstance(item, str) and NUMBER.fullmatch(item):
        return item
    return sqlsafe.value(item)


def _insert(table: str, rows: list[dict]) -> list[str]:
    lines = []
    for start in range(0, len(rows), CHUNK):
        chunk = rows[start:start + CHUNK]
        columns = sorted(chunk[0])
        if any(sorted(r) != columns for r in chunk):
            raise ValueError(f"{table}: rows with different columns")
        values = ", ".join("(" + ", ".join(_value(r[c]) for c in columns) + ")" for r in chunk)
        lines.append(f"INSERT INTO {table} ({', '.join(f'`{c}`' for c in columns)}) VALUES {values};")
    return lines


def _revert_recorded() -> list[str]:
    """What an earlier apply set goes back first (a data version that no longer lists a row leaves nothing behind)."""
    return [f"UPDATE pets p JOIN {ORIGINALS} r ON r.pet_id = p.id SET p.npcID = r.stock WHERE p.npcID = r.npc;"]


def apply_sql(directory: str = DATA) -> str:
    data = load(directory)
    lines = _revert_recorded()
    lines += [f"DELETE FROM npc_types WHERE id BETWEEN {NPC_LOW} AND {NPC_HIGH};"]
    lines += _insert("npc_types", data["npcs"])
    for column, (table, key) in REFS.items():
        lines.append(f"UPDATE npc_types SET {column} = 0 WHERE id BETWEEN {NPC_LOW} AND {NPC_HIGH} AND {column} <> 0 "
                     f"AND {column} <> {MERCHANT} AND {column} NOT IN (SELECT {key} FROM {table});"
                     if column == "merchant_id" else
                     f"UPDATE npc_types SET {column} = 0 WHERE id BETWEEN {NPC_LOW} AND {NPC_HIGH} AND {column} <> 0 "
                     f"AND {column} NOT IN (SELECT {key} FROM {table});")
    lines += [f"DELETE FROM merchantlist WHERE merchantid = {MERCHANT};"]
    lines += _insert("merchantlist", data["merchant"])
    # an item the server lacks is held back (a PoP server has no 59740 Purified Crystal: the LDoN step brings it at
    # era 6; coordinator 2026-11-24, .73's verify)
    lines += [f"DELETE m FROM merchantlist m LEFT JOIN items i ON i.id = m.item WHERE m.merchantid = {MERCHANT} AND "
              "i.id IS NULL;"]
    lines += [f"UPDATE pets SET npcID = {s['npc']} WHERE id = {s['pet_id']} AND npcID IN ({s['stock_npc']}, {s['npc']});"
              for s in data["swapped"]]
    lines += [f"DELETE FROM {table};" for table in RECORD_TABLES]
    lines += _insert(ORIGINALS, [{"pet_id": s["pet_id"], "stock": s["stock_npc"], "npc": s["npc"]}
                                 for s in data["swapped"]])
    return "\n".join(lines) + "\n"


def undo_sql(directory: str = DATA) -> str:
    load(directory)
    lines = _revert_recorded()
    lines += [f"DELETE FROM npc_types WHERE id BETWEEN {NPC_LOW} AND {NPC_HIGH};",
              f"DELETE FROM merchantlist WHERE merchantid = {MERCHANT};",
              *(f"DELETE FROM {table};" for table in RECORD_TABLES),
              f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"]
    return "\n".join(lines) + "\n"


def names_sql(directory: str = DATA) -> str:
    """Pets rows whose NPC is not the expected one (vanilla's name): the verify check that catches a base build whose
    npc_types and pets disagree (coordinator 2026-11-24). The names are inline (about 25 KB, under mysql -e's 128 KB),
    so it needs no record and counts whether or not the step ran."""
    expected = " UNION ALL ".join(f"SELECT {e['pet_id']} AS pet_id, {sqlsafe.literal(e['name'])} AS name"
                                  for e in load(directory)["expected"])
    return (f"SELECT /* petfix-names */ COUNT(*) FROM pets p JOIN ({expected}) e ON e.pet_id = p.id LEFT JOIN "
            "npc_types n ON n.id = p.npcID WHERE n.name IS NULL OR BINARY n.name <> BINARY e.name;\n")


def _items(data: dict) -> str:
    """The list's items (one row each): the check expects as many rows as the server has of them."""
    return ", ".join(map(str, sorted({int(m["item"]) for m in data["merchant"]})))


def check_sql(directory: str = DATA) -> str:
    """One count (must be 0): the record not complete, a pets row not on our NPC, our NPCs or the list not all there,
    a reference our NPCs cannot resolve."""
    data = load(directory)
    refs = " + ".join(f"(SELECT COUNT(*) FROM npc_types WHERE id BETWEEN {NPC_LOW} AND {NPC_HIGH} AND {c} <> 0 AND "
                      f"{c} NOT IN (SELECT {k} FROM {t}))" for c, (t, k) in REFS.items())
    parts = [f"ABS({len(data['swapped'])} - (SELECT COUNT(*) FROM {ORIGINALS}))",
             f"(SELECT COUNT(*) FROM {ORIGINALS} r JOIN pets p ON p.id = r.pet_id WHERE p.npcID <> r.npc)",
             f"ABS({len(data['npcs'])} - (SELECT COUNT(*) FROM npc_types WHERE id BETWEEN {NPC_LOW} AND {NPC_HIGH}))",
             f"ABS((SELECT COUNT(*) FROM items WHERE id IN ({_items(data)})) - (SELECT COUNT(*) FROM merchantlist WHERE "
             f"merchantid = {MERCHANT}))",
             refs]
    return f"SELECT /* petfix-check */ {' + '.join(parts)};\n"


def status_sql(directory: str = DATA) -> str:
    return (f"SELECT /* petfix-status */ 'pets rows on our NPCs', COUNT(*) FROM {ORIGINALS} r JOIN pets p ON p.id = "
            f"r.pet_id AND p.npcID = r.npc "
            f"UNION ALL SELECT 'our pet NPCs', COUNT(*) FROM npc_types WHERE id BETWEEN {NPC_LOW} AND {NPC_HIGH} "
            f"UNION ALL SELECT 'Resupply Agent list rows', COUNT(*) FROM merchantlist WHERE merchantid = {MERCHANT};\n")


def main(argv: list | None = None) -> int:
    commands = {"apply-sql": apply_sql, "undo-sql": undo_sql, "check-sql": check_sql, "status-sql": status_sql,
                "names-sql": names_sql}
    parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.petfix")
    parser.add_argument("command", choices=sorted(commands))
    parser.add_argument("--dir", default=DATA)
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    sys.stdout.write(commands[args.command](args.dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
