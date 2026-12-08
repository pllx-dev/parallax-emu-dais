"""Personal tribute open early (owner GO 2026-12-01, writer-personal-tribute-20261201.txt; Dais switch qol.personaltribute,
parallax_server.personaltribute, NULL = off).

What .81 has (2026-12-01, read-only): the 52 personal tributes and their 225 levels, 171 of their benefit items
missing, and none of vanilla's city tribute masters (the era pack lacks them; only rathemtn's Quartermaster_Grik). The
engine has no expansion gate on tribute (the window opens at any class-63 NPC in use range, ToB's personal tribute
list is sent, World:ExpansionSettings already gives the client every bit), so the switch writes no rule:
- on: vanilla .72's 22 city tribute masters in era-6 zones, at vanilla's spots (crescent and freeportwest/east left
  out), and four new masters open to everyone: the PoK door-64 guild hall, beside each PoK bank, and by the Bazaar
  bankers; and the 171 missing benefit items (from .72; kept when off, as the guild tribute items are);
- off: none of the masters (only rows that are ours by id and name).
"""

import json
import os
import sys
from typing import NamedTuple

COLUMN = "personaltribute"
_DATA = os.path.join(os.path.dirname(__file__), "personaltribute_data")
FIRST_ID = 3361000

# PARALLAX_BUILD (release tar sha256) of the ToB builds that send the client the tribute ids its dbstr names are keyed
# by (420ada262, the db_string_unknown fix). On an older build the benefit names show as db_string_unknown, so the CLI
# refuses on (engine_has_personaltribute).
PERSONALTRIBUTE_BUILDS = ("cca4414ef5a8b653b6ff7dd0d95dc8edef3e4aafe9b4549f6455520a79ec1225",    # 420ada262
                          "eaf967ca115150cb2f55ed34d8da88491c2299f4fe6b26c047d42e1fb8b2dce5",    # 24cdc1b57
                          "c651524be123ddd798fe560c9f4649af5ad9ea1759af43876046572b152140eb",    # 58188e2b8 (Mercs A)
                          )


class Master(NamedTuple):
    npc: int               # npc_types id = spawngroup id = spawn2 id (ours)
    name: str
    template: int          # vanilla .72 npc id whose row (look) is copied
    zone: str
    spot: tuple            # x, y, z, heading


def _data() -> dict:
    with open(os.path.join(_DATA, "masters.json")) as handle:
        return json.load(handle)


def _vanilla_rows() -> dict:
    data = _data()
    return {row[0]: dict(zip(data["columns"], row)) for row in data["rows"]}


def _city() -> tuple:
    data, rows = _data(), _vanilla_rows()
    out = []
    for k, (vanilla, spot) in enumerate(sorted(data["spots"].items(), key=lambda item: int(item[0]))):
        zone, x, y, z, heading = spot
        out.append(Master(FIRST_ID + k, rows[int(vanilla)]["name"], int(vanilla), zone, (x, y, z, heading)))
    return tuple(out)


CITY = _city()
# The four new ones (open to all, owner may move them): the guild hall's mirrors the porter across the hall; the PoK
# banks' stand behind the counter in the bankers' row, as they face; the Bazaar's on the open south side of the
# bankers' kiosk (zone maps checked 2026-12-01).
NEW = (
    # PoK door-64 hall, back wall desk 1 (guildbank.DESK_XS[0]; owner 2026-12-02)
    Master(FIRST_ID + 22, "Tharvin_Oakvow", 1025, "poknowledge", (-155.82, 320.0, -152.62, 256.0)),
    Master(FIRST_ID + 23, "Merisa_Fairwind", 2049, "poknowledge", (484.0, 458.0, -124.2, 391.61)),
    Master(FIRST_ID + 24, "Dravia_Shadeholt", 40006, "poknowledge", (944.0, -294.0, -93.8, 385.5)),
    Master(FIRST_ID + 25, "Pellam_Brightcoin", 24031, "bazaar", (-199.0, -766.0, 4.0, 256.0)),
)
MASTERS = CITY + NEW


def _items_sql() -> str:
    with open(os.path.join(_DATA, "items.sql")) as handle:
        return handle.read()


def _items() -> tuple:
    import re
    return tuple(int(re.search(r"VALUES \((\d+),", line).group(1)) for line in _items_sql().splitlines() if line)


ITEMS = _items()


def _q(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "''") + "'"


def _value(v) -> str:
    if v is None:
        return "NULL"
    return _q(v) if isinstance(v, str) else repr(v)


def _group(m: Master) -> str:
    return f"parallax_ptribute_{m.name}"


def npc_row(m: Master) -> dict:
    row = dict(_vanilla_rows()[m.template])
    row.update(id=m.npc, name=m.name, lastname="Tribute Master", loottable_id=0, npc_faction_id=0, merchant_id=0,
               npc_spells_id=0)
    row["class"] = 63
    return row


def _delete(m: Master) -> str:
    return (f"DELETE FROM spawn2 WHERE id = {m.npc} AND spawngroupID = {m.npc};\n"
            f"DELETE FROM spawnentry WHERE spawngroupID = {m.npc} AND npcID = {m.npc};\n"
            f"DELETE FROM spawngroup WHERE id = {m.npc} AND name = {_q(_group(m))};\n"
            f"DELETE FROM npc_types WHERE id = {m.npc} AND name = {_q(m.name)};\n")


def _insert(m: Master) -> str:
    columns = _data()["columns"]
    row = npc_row(m)
    x, y, z, heading = m.spot
    return (f"INSERT INTO npc_types ({', '.join(f'`{c}`' for c in columns)}) VALUES "
            f"({', '.join(_value(row[c]) for c in columns)});\n"
            f"INSERT INTO spawngroup (id, name, spawn_limit) VALUES ({m.npc}, {_q(_group(m))}, 0);\n"
            f"INSERT INTO spawnentry (spawngroupID, npcID, chance) VALUES ({m.npc}, {m.npc}, 100);\n"
            f"INSERT INTO spawn2 (id, spawngroupID, zone, version, x, y, z, heading, respawntime, min_expansion, "
            f"max_expansion) VALUES ({m.npc}, {m.npc}, {_q(m.zone)}, 0, {x}, {y}, {z}, {heading}, 640, -1, -1);\n")


def on_sql() -> str:
    return "".join(_delete(m) + _insert(m) for m in MASTERS) + _items_sql()


def off_sql() -> str:
    return "".join(_delete(m) for m in MASTERS)


def _count(m: Master) -> str:
    return (f"(SELECT COUNT(*) FROM npc_types WHERE id = {m.npc} AND name = {_q(m.name)} AND class = 63) + "
            f"(SELECT COUNT(*) FROM spawngroup WHERE id = {m.npc} AND name = {_q(_group(m))}) + "
            f"(SELECT COUNT(*) FROM spawnentry WHERE spawngroupID = {m.npc} AND npcID = {m.npc}) + "
            f"(SELECT COUNT(*) FROM spawn2 WHERE id = {m.npc} AND spawngroupID = {m.npc} AND zone = {_q(m.zone)})")


def check_sql(state: str) -> str:
    """One count (must be 0): masters missing or items missing (on), or any master left (off)."""
    counts = " + ".join(_count(m) for m in MASTERS)
    if state == "on":
        items = f"(SELECT COUNT(*) FROM items WHERE id IN ({', '.join(map(str, ITEMS))}))"
        return f"SELECT /* personaltribute-check */ ({4 * len(MASTERS)} - ({counts})) + ({len(ITEMS)} - {items});\n"
    if state == "off":
        return f"SELECT /* personaltribute-check */ {counts};\n"
    raise ValueError(f"state must be on or off, not {state!r}")


def engine_has_personaltribute(build_sha: str) -> bool:
    return build_sha.strip() in PERSONALTRIBUTE_BUILDS


def main(argv: list | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"on-sql": on_sql, "off-sql": off_sql}
    if len(args) == 1 and args[0] in commands:
        sys.stdout.write(commands[args[0]]())
        return 0
    if len(args) == 2 and args[0] == "check-sql" and args[1] in ("on", "off"):
        sys.stdout.write(check_sql(args[1]))
        return 0
    if len(args) == 2 and args[0] == "has-engine":
        return 0 if engine_has_personaltribute(args[1]) else 1
    print("usage: python3 -m parallax_eqemu.eradata.personaltribute on-sql | off-sql | check-sql on|off | has-engine SHA",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
