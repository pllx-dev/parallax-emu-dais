"""Parcel merchant at every bank (owner design 2026-12-03, DECISIONS "Parcel merchants at the banks"; claude-parcels
2026-12-04). Dais switch parcels.bank, parallax_server.parcelbank. NULL = untouched: never set, so an era run neither
checks nor writes anything of this step (coordinator ruling on codex-review-parcels3 finding 1; the owner's "prefer it
on" is honoured by setting it on explicitly at deployment). Once set, it is on only while the parcels switch
(parallax_server.parcels, NULL = on) is on as well.

What .81 has (a4f768fa, read-only 2026-12-04): 36 zones with a banker (class 40); 11 of them already have a parcel
merchant (parcelbank_data/merchants.json "already"). Vanilla .72 has parcel merchants in six more of them that .81
lacks outright (npcflags reports them missing). The owner's design: one parcel merchant beside the bank in every
city/outpost with a bank and none yet, opening with its bank; dungeon bankers skipped ("skipped"); cshome's
Quartermaster (npc 26022, near Banker Yalon) flagged; no send fee; the 30 s wait kept (both are the engine's and
rule_values' as they are; this step writes no rule).

- on: 19 merchants, ids 3363001-3363019 (npc_types = spawngroup = spawn2; coordinator block 3363000-3363199): one in
  each of the 18 zones, and a second in the bazaar at its other bank kiosk (3363019 beside Banker_Arendell, owner
  2026-12-05). The six vanilla ones keep vanilla's name, look and merchant list (on .81 already); the other thirteen
  copy their bank NPC's look as "<name> Parcels" with one shared list (3363000: vanilla's parcel-merchant gems, as
  Frans_Henkal's).
  Rows are inserted only where missing and recorded in parallax_parcelbank_owned; on a rerun only the managed columns
  are written, each skipped while it has an active Dais hand edit. Each spawn's era fields, spawn condition and its
  spawnentry's filters are copied from its bank's live spawn on every ON, so it opens with the bank.
  cshome's Quartermaster gets is_parcel_merchant 1; its original is recorded first and a Dais hand edit wins.
- off (the undo): deletes only ledger rows matched by key and identity; the Quartermaster gets its original back.
- refusal (review codex-review-parcels-20261204T024944Z): a row at this step's keys the ledger does not hold, a
  foreign row pointing at them, a changed bank anchor (ON) or a hand-edited owned row (OFF) refuses before any DML:
  era.sh checks conflicts_sql before the server stops, and each stream's first statement errors on any conflict, so
  the transaction (switch write included) rolls back. The streams carry no DDL (remote/era_schema.sql has the tables).

merchant_id is never 0: with 0 the engine opens the window but starts no merchant session and sends no parcels
(zone/client_packet.cpp Handle_OP_ShopRequest).
"""

import json
import os
import sys
from typing import NamedTuple

COLUMN = "parcelbank"
_DATA = os.path.join(os.path.dirname(__file__), "parcelbank_data")
MERCHANT_LIST = 3363000
# vanilla .72's parcel-merchant gems (Frans_Henkal's list without Palladium), every one on .81
GEMS = (10011, 10015, 10016, 10017, 10018, 10019, 10020, 10021, 10022, 10023, 10024, 10025, 10026, 10027, 10028,
        10029, 10030, 10031, 10034, 10035)
CSHOME_NPC, CSHOME_NAME = 26022, "Quartermaster"
ORIGINALS = "parallax_parcelbank_originals"
# Titles (coordinator 2026-12-04, from the owner's .81 test): every parcel merchant is titled "Parcels" while on, ours
# and the existing ones. The existing ones by id and exact name, the same on .81/.71/.73 (read-only 2026-12-04): the
# eleven of .81's own plus the Quartermaster. Not here: Zok_Malka 999349 keeps "Town Crier" (owner), Frans_Henkal
# 202492 and Dalvin_Quickstep 3360003 are the guildbank step's rows (it sets their titles). Each original is recorded
# before the first write (parallax_parcelbank_titles) and put back by OFF; a Dais hand edit of lastname wins both ways.
TITLE = "Parcels"
TITLES = "parallax_parcelbank_titles"
TITLED = ((1032, "Ren_Pinemyer"), (3036, "Grathin_Nilm"), (8123, "Lindie_Rains"), (19031, "Teelie_Meegles"),
          (23017, "Sparlus_Penfold"), (41021, "Lynsalai_T`Nyal"), (55150, "Zenrel_Ottonoggin"),
          (61065, "Laernian_Caelael"), (67058, "Marsha_Stonepenner"), (75113, "Henly_Nictropus"),
          (202129, "Caden_Zharik"), (CSHOME_NPC, CSHOME_NAME))


class Merchant(NamedTuple):
    npc: int               # npc_types id = spawngroup id = spawn2 id (ours)
    name: str
    zone: str
    template: int          # npc_types row copied for the look (vanilla .72's merchant, or .81's bank NPC)
    template_from: str     # "72" or "81"
    spot: tuple            # x, y, z, heading
    bank: tuple            # bank npc ids and names
    min_expansion: int
    max_expansion: int
    bank_spawn2: int       # the bank's spawn2 id on .81 (its era fields are copied live on every ON)
    bank_group: int


def _data() -> dict:
    with open(os.path.join(_DATA, "merchants.json")) as handle:
        return json.load(handle)


def _merchants() -> tuple:
    return tuple(Merchant(m["npc"], m["name"], m["zone"], m["template"], m["template_from"], tuple(m["spot"]),
                          tuple(m["bank"]), m["min_expansion"], m["max_expansion"], m["bank_spawn2"], m["bank_group"])
                 for m in _data()["merchants"])


MERCHANTS = _merchants()
SKIPPED = _data()["skipped"]
ALREADY = _data()["already"]


def _record(m: Merchant) -> dict:
    return next(r for r in _data()["merchants"] if r["npc"] == m.npc)


def bank_spot(m: Merchant) -> tuple:
    """The bank NPC's spot as .81 has it (x, y, z): the merchant's own spawn must stand beside it."""
    return tuple(_record(m)["bank_xyz"])


def bank_era(m: Merchant) -> tuple:
    record = _record(m)
    return record["bank_min_expansion"], record["bank_max_expansion"]


def state_sql(parcelbank: str | None = None, parcels: str | None = None) -> str:
    """'untouched' (parcelbank never set), 'on' or 'off' for this run: a switch value asked for ("0"/"1"), else the
    stored one."""
    if parcelbank not in (None, "0", "1") or parcels not in (None, "0", "1"):
        raise ValueError("switch values are 0 or 1")
    pb, pc = parcelbank or "parcelbank", parcels or "parcels"
    return (f"SELECT /* parcelbank-state */ CASE WHEN {pb} IS NULL THEN 'untouched' WHEN {pb} = 1 AND "
            f"COALESCE({pc}, 1) = 1 THEN 'on' ELSE 'off' END FROM parallax_server WHERE id = 1;\n")


def _q(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "''") + "'"


def _value(v) -> str:
    if v is None:
        return "NULL"
    return _q(v) if isinstance(v, str) else repr(v)


def _group(m: Merchant) -> str:
    return f"parallax_parcelbank_{m.name}"


def npc_row(m: Merchant) -> dict:
    data = _data()
    row = dict(zip(data["columns"], data["templates"][str(m.template)]))
    row.update(id=m.npc, name=m.name, loottable_id=0, npc_spells_id=0, npc_spells_effects_id=0, is_parcel_merchant=1)
    row["class"] = 41
    row["merchant_id"] = MERCHANT_LIST              # our list, sellable at every era (vanilla's are era-trimmed on .81)
    row["lastname"] = TITLE                         # every parcel merchant's title (coordinator 2026-12-04)
    if m.template_from == "81":
        row.update(isquest=0)
    return row


OWNED = "parallax_parcelbank_owned"
OURS = ", ".join(str(m.npc) for m in MERCHANTS)
_HAND_EDIT = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'npc_types' "
              "AND h.k1 = t.id AND h.column_name = 'is_parcel_merchant')")
# managed columns: written on every ON unless that (table, key, column) has an active Dais hand edit
NPC_COLUMNS = ("class", "is_parcel_merchant", "merchant_id", "lastname")
SPAWN2_SPOT = ("x", "y", "z", "heading")
SPAWN2_FROM_BANK = ("_condition", "cond_value", "min_expansion", "max_expansion", "content_flags",
                    "content_flags_disabled")
ENTRY_FROM_BANK = ("condition_value_filter", "min_time", "max_time", "min_expansion", "max_expansion", "content_flags",
                   "content_flags_disabled")
ENTRY_FIXED = {"chance": 100}
# spawngroup gates (a limit, despawning, roaming box): none
GROUP_FIXED = {"spawn_limit": 0, "despawn": 0, "wp_spawns": 0, "dist": 0, "max_x": 0, "min_x": 0, "max_y": 0, "min_y": 0}
# every list row: offered to everyone at every era (the engine filters merchantlist by era and content flags)
LIST_ROW = {"faction_required": -1100, "level_required": 0, "min_status": 0, "max_status": 255, "alt_currency_cost": 0,
            "classes_required": 65535, "probability": 100, "bucket_name": "", "bucket_value": "",
            "bucket_comparison": 0, "min_expansion": -1, "max_expansion": -1, "content_flags": None,
            "content_flags_disabled": None}
BANK_MOVE = 5           # a bank spawn moved further than this (any axis) from .81's refuses ON


def _edited(table: str, k1: str, column: str, k2: str | None = None) -> str:
    key = f"h.k1 = {k1}" + (f" AND h.k2 = {k2}" if k2 else "")
    return (f"EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = '{table}' AND {key} "
            f"AND h.column_name = '{column}')")


def _owned(table: str, k1: str, k2: str, ident: str) -> str:
    return (f"EXISTS (SELECT 1 FROM {OWNED} o WHERE BINARY o.table_name = '{table}' AND o.k1 = {k1} AND o.k2 = {k2} "
            f"AND BINARY o.ident = BINARY {ident})")


def expected_receipts() -> tuple:
    """Every receipt the ledger may hold, exactly (table, k1, k2, ident)."""
    out = []
    for m in MERCHANTS:
        out += [("npc_types", m.npc, 0, m.name), ("spawngroup", m.npc, 0, _group(m)), ("spawnentry", m.npc, m.npc, ""),
                ("spawn2", m.npc, m.npc, m.zone)]
    out += [("merchantlist", MERCHANT_LIST, slot, "") for slot in range(1, len(GEMS) + 1)]
    return tuple(out)


def _receipts_in(receipts: tuple | None = None) -> str:
    """Exact tuples, compared as binary whatever the ledger's column types (an older VARCHAR ledger included)."""
    return ("(BINARY o.table_name, o.k1, o.k2, BINARY o.ident) IN (" +
            ", ".join(f"('{t}', {k1}, {k2}, BINARY {_q(i)})"
                      for t, k1, k2, i in (expected_receipts() if receipts is None else receipts)) + ")")


def _anchor_missing(m: Merchant) -> str:
    """The bank's spawn as .81 has it: the same spawn2/group/zone, version 0, within BANK_MOVE, an eligible bank NPC
    (exact name, class 40) with a chance, alone in its spawngroup (a dedicated group, as all 19 are on .81/.71/.73)."""
    bank_npc, bank_name = m.bank[0], m.bank[1]
    x, y, z = bank_spot(m)
    return (f"(SELECT COUNT(*) = 0 FROM spawn2 a JOIN spawnentry e ON e.spawngroupID = a.spawngroupID "
            f"AND e.npcID = {bank_npc} AND e.chance > 0 JOIN npc_types b ON b.id = e.npcID AND BINARY b.name = "
            f"{_q(bank_name)} AND b.class = 40 WHERE a.id = {m.bank_spawn2} AND a.spawngroupID = {m.bank_group} "
            f"AND BINARY a.zone = {_q(m.zone)} AND a.version = 0 AND ABS(a.x - {x}) <= {BANK_MOVE} "
            f"AND ABS(a.y - {y}) <= {BANK_MOVE} AND ABS(a.z - {z}) <= {BANK_MOVE} "
            f"AND (SELECT COUNT(*) FROM spawnentry d WHERE d.spawngroupID = {m.bank_group}) = 1)")


def conflicts_expr(state: str) -> str:
    """Rows at this step's keys that its ledger does not hold (a foreign identity, or a foreign row pointing at ours),
    a ledger row outside its keys; ON: a group name the unique key would refuse, a bank anchor gone or changed, the
    Quartermaster missing or renamed; OFF: an owned row with an active hand edit, a recorded original whose NPC is gone
    or renamed (OFF inserts nothing, so a same-name group elsewhere does not concern it)."""
    parts = [
        f"(SELECT COUNT(*) FROM npc_types t WHERE (t.id IN ({OURS}) OR t.merchant_id = {MERCHANT_LIST}) AND NOT "
        f"{_owned('npc_types', 't.id', '0', 't.name')})",
        f"(SELECT COUNT(*) FROM spawngroup t WHERE t.id IN ({OURS}) AND NOT {_owned('spawngroup', 't.id', '0', 't.name')})",
        f"(SELECT COUNT(*) FROM spawn2 t WHERE (t.id IN ({OURS}) OR t.spawngroupID IN ({OURS})) AND NOT "
        f"{_owned('spawn2', 't.id', 't.spawngroupID', 't.zone')})",
        f"(SELECT COUNT(*) FROM spawnentry t WHERE (t.spawngroupID IN ({OURS}) OR t.npcID IN ({OURS})) AND NOT "
        f"{_owned('spawnentry', 't.spawngroupID', 't.npcID', chr(39) * 2)})",
        f"(SELECT COUNT(*) FROM merchantlist t WHERE t.merchantid = {MERCHANT_LIST} AND NOT "
        f"{_owned('merchantlist', str(MERCHANT_LIST), 't.slot', chr(39) * 2)})",
        f"(SELECT COUNT(*) FROM {OWNED} o WHERE NOT {_receipts_in()})",
        f"(SELECT COUNT(*) FROM {ORIGINALS} o WHERE o.npc_id <> {CSHOME_NPC} OR BINARY o.name <> BINARY "
        f"{_q(CSHOME_NAME)} OR o.original NOT IN (0, 1))",
        f"(SELECT COUNT(*) FROM {TITLES} o WHERE NOT {_titled_in('o.npc_id', 'o.name')})",
    ]
    if state == "on":
        # a group name the unique key would refuse (compared in the column's own collation, as the key does)
        parts.append("(SELECT COUNT(*) FROM spawngroup t WHERE " +
                     " OR ".join(f"(t.name = {_q(_group(m))} AND t.id <> {m.npc})" for m in MERCHANTS) + ")")
        parts += [_anchor_missing(m) for m in MERCHANTS]
        parts.append(f"(SELECT COUNT(*) = 0 FROM npc_types q WHERE q.id = {CSHOME_NPC} AND BINARY q.name = BINARY "
                     f"{_q(CSHOME_NAME)})")
    elif state == "off":
        parts.append(f"(SELECT COUNT(*) FROM parallax_hand_edit_active h JOIN {OWNED} o ON h.table_name = o.table_name "
                     f"AND h.k1 = o.k1 AND (o.table_name NOT IN ('spawnentry', 'merchantlist') OR h.k2 = o.k2))")
        parts.append(f"(SELECT COUNT(*) FROM {ORIGINALS} o WHERE NOT EXISTS (SELECT 1 FROM npc_types q WHERE "
                     f"q.id = o.npc_id AND BINARY q.name = BINARY o.name))")
    else:
        raise ValueError(f"state must be on or off, not {state!r}")
    return "(" + " + ".join(parts) + ")"


def conflicts_sql(state: str) -> str:
    return f"SELECT /* parcelbank-conflicts */ {conflicts_expr(state)};\n"


def _guard(state: str) -> str:
    """First statement of each stream: with any conflict the subquery returns two rows, MariaDB raises error 1242,
    the client stops, and era.sh's transaction (switch write included) rolls back before any change."""
    e = conflicts_expr(state)
    return (f"SELECT /* parcelbank-guard */ (SELECT 1 FROM DUAL WHERE {e} > 0 UNION ALL SELECT 2 FROM DUAL "
            f"WHERE {e} > 0) INTO @parcelbank_guard;\n")


def _own(table: str, select: str) -> str:
    return f"INSERT IGNORE INTO {OWNED} (table_name, k1, k2, ident) SELECT '{table}', {select};\n"


def _merchant_on(m: Merchant) -> str:
    columns = _data()["columns"]
    row = npc_row(m)
    x, y, z, heading = m.spot
    bank_npc = m.bank[0]
    out = [
        f"INSERT INTO npc_types ({', '.join(f'`{c}`' for c in columns)}) SELECT "
        f"{', '.join(_value(row[c]) for c in columns)} FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM npc_types x WHERE "
        f"x.id = {m.npc});\n",
        _own("npc_types", f"t.id, 0, t.name FROM npc_types t WHERE t.id = {m.npc} AND BINARY t.name = {_q(m.name)}"),
        f"INSERT INTO spawngroup (id, name, {', '.join(GROUP_FIXED)}) SELECT {m.npc}, {_q(_group(m))}, "
        f"{', '.join(_value(v) for v in GROUP_FIXED.values())} FROM DUAL WHERE NOT EXISTS "
        f"(SELECT 1 FROM spawngroup x WHERE x.id = {m.npc});\n",
        _own("spawngroup", f"t.id, 0, t.name FROM spawngroup t WHERE t.id = {m.npc} AND BINARY t.name = "
                              f"{_q(_group(m))}"),
        f"INSERT INTO spawnentry (spawngroupID, npcID, chance, {', '.join(ENTRY_FROM_BANK)}) SELECT {m.npc}, {m.npc}, "
        f"100, {', '.join('e.' + c for c in ENTRY_FROM_BANK)} FROM (SELECT * FROM spawnentry e WHERE e.spawngroupID = "
        f"{m.bank_group} AND e.npcID = {bank_npc}) e WHERE NOT EXISTS (SELECT 1 FROM spawnentry x WHERE "
        f"x.spawngroupID = {m.npc} AND x.npcID = {m.npc});\n",
        _own("spawnentry", f"t.spawngroupID, t.npcID, '' FROM spawnentry t WHERE t.spawngroupID = {m.npc} AND "
                              f"t.npcID = {m.npc}"),
        f"INSERT INTO spawn2 (id, spawngroupID, zone, version, x, y, z, heading, respawntime, "
        f"{', '.join(SPAWN2_FROM_BANK)}) SELECT {m.npc}, {m.npc}, {_q(m.zone)}, 0, {x}, {y}, {z}, {heading}, 640, "
        f"{', '.join('a.' + c for c in SPAWN2_FROM_BANK)} FROM (SELECT * FROM spawn2 a WHERE a.id = {m.bank_spawn2} "
        f"AND a.spawngroupID = {m.bank_group}) a WHERE NOT EXISTS (SELECT 1 FROM spawn2 x WHERE x.id = {m.npc});\n",
        _own("spawn2", f"t.id, t.spawngroupID, t.zone FROM spawn2 t WHERE t.id = {m.npc} AND t.spawngroupID = "
                          f"{m.npc} AND BINARY t.zone = {_q(m.zone)}"),
    ]
    own = f"JOIN {OWNED} o ON o.table_name = 'npc_types' AND o.k1 = t.id AND o.k2 = 0 AND BINARY o.ident = BINARY t.name"
    for c in NPC_COLUMNS:
        out.append(f"UPDATE npc_types t {own} SET t.`{c}` = {_value(row[c])} WHERE t.id = {m.npc} AND NOT "
                   f"{_edited('npc_types', 't.id', c)};\n")
    own = (f"JOIN {OWNED} o ON o.table_name = 'spawn2' AND o.k1 = t.id AND o.k2 = t.spawngroupID AND "
           f"BINARY o.ident = BINARY t.zone")
    for c, v in zip(SPAWN2_SPOT, m.spot):
        out.append(f"UPDATE spawn2 t {own} SET t.`{c}` = {v} WHERE t.id = {m.npc} AND NOT {_edited('spawn2', 't.id', c)};\n")
    for c in SPAWN2_FROM_BANK:
        out.append(f"UPDATE spawn2 t {own} JOIN spawn2 a ON a.id = {m.bank_spawn2} AND a.spawngroupID = {m.bank_group} "
                   f"SET t.`{c}` = a.`{c}` WHERE t.id = {m.npc} AND NOT {_edited('spawn2', 't.id', c)};\n")
    own = (f"JOIN {OWNED} o ON o.table_name = 'spawngroup' AND o.k1 = t.id AND o.k2 = 0 AND "
           f"BINARY o.ident = BINARY t.name")
    for c, v in GROUP_FIXED.items():
        out.append(f"UPDATE spawngroup t {own} SET t.`{c}` = {_value(v)} WHERE t.id = {m.npc} AND NOT "
                   f"{_edited('spawngroup', 't.id', c)};\n")
    own = (f"JOIN {OWNED} o ON o.table_name = 'spawnentry' AND o.k1 = t.spawngroupID AND o.k2 = t.npcID")
    for c, v in ENTRY_FIXED.items():
        out.append(f"UPDATE spawnentry t {own} SET t.`{c}` = {_value(v)} WHERE t.spawngroupID = {m.npc} AND "
                   f"t.npcID = {m.npc} AND NOT {_edited('spawnentry', 't.spawngroupID', c, 't.npcID')};\n")
    for c in ENTRY_FROM_BANK:
        out.append(f"UPDATE spawnentry t {own} JOIN spawnentry e ON e.spawngroupID = {m.bank_group} AND e.npcID = "
                   f"{bank_npc} SET t.`{c}` = e.`{c}` WHERE t.spawngroupID = {m.npc} AND t.npcID = {m.npc} AND NOT "
                   f"{_edited('spawnentry', 't.spawngroupID', c, 't.npcID')};\n")
    return "".join(out)


def _list_on() -> str:
    out = []
    own = f"JOIN {OWNED} o ON o.table_name = 'merchantlist' AND o.k1 = t.merchantid AND o.k2 = t.slot"
    for slot, item in enumerate(GEMS, 1):
        out.append(f"INSERT INTO merchantlist (merchantid, slot, item, {', '.join(LIST_ROW)}) SELECT {MERCHANT_LIST}, "
                   f"{slot}, {item}, {', '.join(_value(v) for v in LIST_ROW.values())} FROM DUAL WHERE NOT EXISTS "
                   f"(SELECT 1 FROM merchantlist x WHERE x.merchantid = {MERCHANT_LIST} AND x.slot = {slot});\n")
        out.append(_own("merchantlist", f"t.merchantid, t.slot, '' FROM merchantlist t WHERE t.merchantid = "
                                           f"{MERCHANT_LIST} AND t.slot = {slot}"))
        for c, v in [("item", item)] + list(LIST_ROW.items()):
            out.append(f"UPDATE merchantlist t {own} SET t.`{c}` = {_value(v)} WHERE t.merchantid = {MERCHANT_LIST} "
                       f"AND t.slot = {slot} AND NOT {_edited('merchantlist', 't.merchantid', c, 't.slot')};\n")
    return "".join(out)


def _cshome_on() -> str:
    where = f"t.id = {CSHOME_NPC} AND BINARY t.name = BINARY {_q(CSHOME_NAME)}"
    return (f"INSERT IGNORE INTO {ORIGINALS} (npc_id, name, original) SELECT t.id, t.name, t.is_parcel_merchant "
            f"FROM npc_types t WHERE {where} AND {_HAND_EDIT};\n"
            f"UPDATE npc_types t JOIN {ORIGINALS} o ON o.npc_id = t.id AND BINARY o.name = BINARY t.name "
            f"SET t.is_parcel_merchant = 1 WHERE {where} AND {_HAND_EDIT};\n")


def _titled_in(npc: str, name: str) -> str:
    """(id, exact name) in the titled list."""
    return (f"({npc}, BINARY {name}) IN (" + ", ".join(f"({i}, BINARY {_q(n)})" for i, n in TITLED) + ")")


_TITLE_EDITED = _edited("npc_types", "t.id", "lastname")


def _titles_on() -> str:
    """Record each original first (once: a rerun keeps the first), then title what was recorded; a hand-edited title
    is neither recorded nor written."""
    return (f"INSERT IGNORE INTO {TITLES} (npc_id, name, original) SELECT t.id, t.name, t.lastname FROM npc_types t "
            f"WHERE {_titled_in('t.id', 't.name')} AND NOT {_TITLE_EDITED};\n"
            f"UPDATE npc_types t JOIN {TITLES} o ON o.npc_id = t.id AND BINARY o.name = BINARY t.name "
            f"SET t.lastname = {_q(TITLE)} WHERE NOT {_TITLE_EDITED};\n")


def _titles_off() -> str:
    """Each recorded original back where the title is still ours (a hand edit, or any other change since, is kept);
    a titled NPC gone since has nothing to put back."""
    return (f"UPDATE npc_types t JOIN {TITLES} o ON o.npc_id = t.id AND BINARY o.name = BINARY t.name "
            f"SET t.lastname = o.original WHERE BINARY t.lastname = BINARY {_q(TITLE)} AND NOT {_TITLE_EDITED};\n"
            f"DELETE FROM {TITLES};\n")


def _cshome_off() -> str:
    return (f"UPDATE npc_types t JOIN {ORIGINALS} o ON o.npc_id = t.id AND BINARY o.name = BINARY t.name "
            f"SET t.is_parcel_merchant = o.original WHERE t.id = {CSHOME_NPC} AND BINARY t.name = {_q(CSHOME_NAME)} "
            f"AND o.original IN (0, 1) AND {_HAND_EDIT};\n"
            f"DELETE FROM {ORIGINALS};\n")


def on_sql() -> str:
    """DML only (the ledger tables are in remote/era_schema.sql): era.sh runs it in one transaction."""
    return _guard("on") + "".join(_merchant_on(m) for m in MERCHANTS) + _list_on() + _cshome_on() + _titles_on()


def off_sql() -> str:
    """The undo: only rows the ledger holds as exact receipts, matched by key and identity, and only inside this
    step's own ids and list (the receipts are not trusted alone); then the Quartermaster's original. A receipt whose
    row is gone is dropped (ON would have re-made the row: missing rows behind receipts are repairable by ON)."""
    receipts = _receipts_in()
    return (_guard("off") +
            f"DELETE t FROM spawn2 t JOIN {OWNED} o ON o.table_name = 'spawn2' AND o.k1 = t.id AND "
            f"o.k2 = t.spawngroupID AND BINARY o.ident = BINARY t.zone WHERE t.id IN ({OURS}) AND {receipts};\n"
            f"DELETE t FROM spawnentry t JOIN {OWNED} o ON o.table_name = 'spawnentry' AND o.k1 = t.spawngroupID AND "
            f"o.k2 = t.npcID WHERE t.spawngroupID IN ({OURS}) AND {receipts};\n"
            f"DELETE t FROM spawngroup t JOIN {OWNED} o ON o.table_name = 'spawngroup' AND o.k1 = t.id AND o.k2 = 0 AND "
            f"BINARY o.ident = BINARY t.name WHERE t.id IN ({OURS}) AND {receipts};\n"
            f"DELETE t FROM merchantlist t JOIN {OWNED} o ON o.table_name = 'merchantlist' AND o.k1 = t.merchantid AND "
            f"o.k2 = t.slot WHERE t.merchantid = {MERCHANT_LIST} AND {receipts};\n"
            f"DELETE t FROM npc_types t JOIN {OWNED} o ON o.table_name = 'npc_types' AND o.k1 = t.id AND o.k2 = 0 AND "
            f"BINARY o.ident = BINARY t.name WHERE t.id IN ({OURS}) AND {receipts};\n"
            f"DELETE o FROM {OWNED} o WHERE {receipts};\n" + _cshome_off() + _titles_off())


def _or_edited(test: str, table: str, k1: str, column: str, k2: str | None = None) -> str:
    return f"({test} OR {_edited(table, k1, column, k2)})"


def _merchant_problems(m: Merchant) -> list:
    row = npc_row(m)
    x, y, z, heading = m.spot
    bank_npc = m.bank[0]
    npc = " AND ".join([f"t.id = {m.npc}", f"BINARY t.name = {_q(m.name)}"] +
                       [_or_edited(f"t.`{c}` = {_value(row[c])}", "npc_types", "t.id", c) for c in NPC_COLUMNS])
    spot = [_or_edited(f"ABS(t.`{c}` - {v}) < 0.01", "spawn2", "t.id", c) for c, v in zip(SPAWN2_SPOT, m.spot)]
    era = [_or_edited(f"t.`{c}` <=> a.`{c}`", "spawn2", "t.id", c) for c in SPAWN2_FROM_BANK]
    entry = [_or_edited(f"t.`{c}` <=> e.`{c}`", "spawnentry", "t.spawngroupID", c, "t.npcID") for c in ENTRY_FROM_BANK]
    entry += [_or_edited(f"t.`{c}` <=> {_value(v)}", "spawnentry", "t.spawngroupID", c, "t.npcID")
              for c, v in ENTRY_FIXED.items()]
    group = [_or_edited(f"t.`{c}` <=> {_value(v)}", "spawngroup", "t.id", c) for c, v in GROUP_FIXED.items()]
    mine = _receipts_in(tuple(r for r in expected_receipts() if r[1] == m.npc))
    return [
        f"(SELECT COUNT(*) = 0 FROM npc_types t WHERE {npc})",
        # the list behind the merchant (whatever its id) must sell something that exists
        f"(SELECT COUNT(*) = 0 FROM npc_types t JOIN merchantlist ml ON ml.merchantid = t.merchant_id JOIN items i "
        f"ON i.id = ml.item WHERE t.id = {m.npc})",
        f"(SELECT COUNT(*) = 0 FROM spawngroup t WHERE t.id = {m.npc} AND BINARY t.name = {_q(_group(m))} AND "
        f"{' AND '.join(group)})",
        f"(SELECT COUNT(*) <> 1 FROM spawnentry t WHERE t.spawngroupID = {m.npc})",
        f"(SELECT COUNT(*) = 0 FROM spawnentry t JOIN spawnentry e ON e.spawngroupID = {m.bank_group} AND e.npcID = "
        f"{bank_npc} WHERE t.spawngroupID = {m.npc} AND t.npcID = {m.npc} AND {' AND '.join(entry)})",
        f"(SELECT COUNT(*) <> 1 FROM spawn2 t WHERE t.spawngroupID = {m.npc})",
        f"(SELECT COUNT(*) = 0 FROM spawn2 t JOIN spawn2 a ON a.id = {m.bank_spawn2} AND a.spawngroupID = "
        f"{m.bank_group} AND a.version = 0 WHERE t.id = {m.npc} AND t.spawngroupID = {m.npc} AND BINARY t.zone = "
        f"{_q(m.zone)} AND t.version = 0 AND {' AND '.join(spot + era)})",
        f"(SELECT COUNT(*) <> 4 FROM {OWNED} o WHERE {mine})",
        # the bank it stands by is still the bank this step was built for (as ON's refusal checks it)
        _anchor_missing(m),
    ]


def check_sql(state: str) -> str:
    """One count (must be 0), exact both ways; a hand-edited (table, key, column) is the hand edit's.
    on: each merchant's npc (identity, class, flag, list), a usable list, its group, its one spawnentry and one spawn2
    (spot, zone, version 0, era fields and filters equal to its bank's live spawn), its ledger rows, its bank anchor
    (as ON's refusal checks it); the shared list
    slot by slot; the Quartermaster present and flagged; every titled NPC titled "Parcels" with its original recorded.
    off: nothing at this step's keys, no row pointing at them, no ledger, recorded original or recorded title left."""
    if state == "on":
        parts = [p for m in MERCHANTS for p in _merchant_problems(m)]
        parts.append(f"(SELECT COUNT(*) <> {len(GEMS)} FROM merchantlist t WHERE t.merchantid = {MERCHANT_LIST})")
        parts.append(f"(SELECT COUNT(*) <> {len(GEMS)} FROM {OWNED} o WHERE o.table_name = 'merchantlist' AND "
                     f"o.k1 = {MERCHANT_LIST})")
        for slot, item in enumerate(GEMS, 1):
            ok = " AND ".join(_or_edited(f"t.`{c}` <=> {_value(v)}", "merchantlist", "t.merchantid", c, "t.slot")
                              for c, v in [("item", item)] + list(LIST_ROW.items()))
            parts.append(f"(SELECT COUNT(*) = 0 FROM merchantlist t JOIN items i ON i.id = t.item WHERE "
                         f"t.merchantid = {MERCHANT_LIST} AND t.slot = {slot} AND {ok})")
        parts.append(f"(SELECT COUNT(*) FROM {OWNED} o WHERE NOT {_receipts_in()})")
        qm = _or_edited("t.is_parcel_merchant = 1", "npc_types", "t.id", "is_parcel_merchant")
        parts.append(f"(SELECT COUNT(*) = 0 FROM npc_types t WHERE t.id = {CSHOME_NPC} AND BINARY t.name = "
                     f"{_q(CSHOME_NAME)} AND {qm})")
        # each titled NPC present (by id and exact name): titled, with its original recorded, unless hand-edited
        parts.append(f"(SELECT COUNT(*) FROM npc_types t WHERE {_titled_in('t.id', 't.name')} AND NOT {_TITLE_EDITED} "
                     f"AND (NOT (BINARY t.lastname <=> BINARY {_q(TITLE)}) OR NOT EXISTS (SELECT 1 FROM {TITLES} o "
                     f"WHERE o.npc_id = t.id AND BINARY o.name = BINARY t.name)))")
    elif state == "off":
        parts = [
            f"(SELECT COUNT(*) FROM npc_types t WHERE t.id IN ({OURS}) OR t.merchant_id = {MERCHANT_LIST})",
            f"(SELECT COUNT(*) FROM spawngroup t WHERE t.id IN ({OURS}))",
            f"(SELECT COUNT(*) FROM spawn2 t WHERE t.id IN ({OURS}) OR t.spawngroupID IN ({OURS}))",
            f"(SELECT COUNT(*) FROM spawnentry t WHERE t.spawngroupID IN ({OURS}) OR t.npcID IN ({OURS}))",
            f"(SELECT COUNT(*) FROM merchantlist t WHERE t.merchantid = {MERCHANT_LIST})",
            f"(SELECT COUNT(*) FROM {OWNED})",
            f"(SELECT COUNT(*) FROM {ORIGINALS})",
            f"(SELECT COUNT(*) FROM {TITLES})",
        ]
    else:
        raise ValueError(f"state must be on or off, not {state!r}")
    return "SELECT /* parcelbank-check */ " + " + ".join(parts) + ";\n"


def main(argv: list | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"on-sql": on_sql, "off-sql": off_sql, "state-sql": state_sql}
    if len(args) == 3 and args[0] == "state-sql" and all(a in ("0", "1", "-") for a in args[1:]):
        sys.stdout.write(state_sql(*(None if a == "-" else a for a in args[1:])))
        return 0
    if len(args) == 1 and args[0] in commands:
        sys.stdout.write(commands[args[0]]())
        return 0
    if len(args) == 2 and args[0] in ("check-sql", "conflicts-sql") and args[1] in ("on", "off"):
        sys.stdout.write((check_sql if args[0] == "check-sql" else conflicts_sql)(args[1]))
        return 0
    print("usage: python3 -m parallax_eqemu.eradata.parcelbank on-sql | off-sql | state-sql [0|1|- 0|1|-] | "
          "check-sql on|off | "
          "conflicts-sql on|off",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
