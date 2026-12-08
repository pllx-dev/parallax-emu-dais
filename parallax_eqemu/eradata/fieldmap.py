"""Field maps: how a reference schema (TAKP, Quarm) lines up with ours, table by table and column by column.

A table entry may also carry "joins": a reference column whose fact lives in another of our tables, keyed
"<our table>.<our column>" with the matching columns ("match"), fixed filters ("where") and the value a missing
row means ("absent"). Example: TAKP spawn2.enabled -> our spawn2_disabled.disabled at instance 0.
"""

import json
import math
import os
import re
from collections.abc import Callable

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import Query

REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIELDMAP_DIR = os.path.join(REPO_DIR, "content", "era", "fieldmap")
COMPARES = ("same", "lookup", "bitmask", "function")
NEEDED = "REASON NEEDED"
DECIMAL = re.compile(r"-?\d+")

# Class and race masks (TAKP common/classes.h:64, races.h RaceBitmask; EQEmu v23.10.3 classes.h:76, races.h:781).
MAC_ALL_CLASSES, ALL_CLASSES = 32767, 65535
MAC_ALL_RACES, ALL_RACES = 16383, 65535
# Special abilities: TAKP common/emu_constants.h:340 code -> EQEmu v23.10.3 emu_constants.h:528 code, or the
# Mac-only ability name when EQEmu has no such code.
MAC_SPECIAL_ABILITIES: dict[int, int | str] = {
    **{code: code for code in range(1, 7)}, 7: 8, 8: "DisallowEquip",
    **{code: code for code in range(9, 34)}, 34: "PermarootFlee",
    **{code: code for code in range(35, 42)}, 42: 45, 43: "AlwaysCallHelp", 44: "UseWarriorSkills",
    45: "AlwaysFleeLowCon", 46: "NoLoitering", 47: "BadFactionBlockHandin", 48: "PCDeathblowCorpse",
    49: "CorpseCamper", 50: "ReverseSlow", 51: "HasteImmunity", 52: "DisarmImmunity", 53: "RiposteImmunity"}
# Quarm common/emu_constants.h:358-413 is the TAKP list plus ProximityAggro2 = 54 (line 412).
QUARM_SPECIAL_ABILITIES: dict[int, int | str] = {**MAC_SPECIAL_ABILITIES, 54: "ProximityAggro2"}
# Possession slots: TAKP patches/mac_limits.h:71-100 (cursor 0, ear1 1 .. waist 20, ammo 21, general 22-29) ->
# EQEmu patches/rof2_limits.h:127-160 (charm 0, ear1 1 .. waist 20, power source 21, ammo 22, general 23-32, cursor 33).
MAC_INVENTORY_SLOTS = {-1: -1, 0: 33, **{slot: slot for slot in range(1, 21)}, 21: 22,
                       **{slot: slot + 1 for slot in range(22, 30)}}


def _mask(value, mac_all: int, all_bits: int) -> int:
    known = int(value) & mac_all
    return all_bits if known == mac_all else known


def _special_abilities(table: dict[int, int | str]) -> Callable[[str], str]:
    """EQEmu "code,value[,param..]^.." text in ascending code order; Mac-only abilities follow as "mac:Name,..."."""
    def convert(value) -> str:
        ours, mac_only = [], []
        for entry in filter(None, str(value).split("^")):
            code, *parameters = entry.split(",")
            if int(code) not in table:
                raise ValueError(f"special ability code {code} is not in the source's list")
            target = table[int(code)]
            if isinstance(target, int):
                ours.append((target, ",".join([str(target), *parameters])))
            else:
                mac_only.append((int(code), ",".join([f"mac:{target}", *parameters])))
        return "^".join(text for _, text in sorted(ours) + sorted(mac_only))
    return convert


def _mac_inventory_slot(value) -> int:
    slot = int(value)
    if slot not in MAC_INVENTORY_SLOTS:
        raise ValueError(f"Mac inventory slot {slot} has no RoF2 equivalent")
    return MAC_INVENTORY_SLOTS[slot]


def _ms_to_seconds(value):
    milliseconds = int(value)
    return milliseconds // 1000 if milliseconds % 1000 == 0 else milliseconds / 1000


def _enabled_to_disabled(value) -> int:
    """TAKP/Quarm spawn2.enabled as EQEmu's spawn2_disabled.disabled (v23.10.3 manifest.cpp:5017, entry 9241)."""
    enabled = int(value)
    if enabled not in (0, 1):
        raise ValueError(f"spawn2.enabled {enabled} is neither 0 nor 1")
    return 1 - enabled


def _quarm_expansion(value) -> int:
    return math.floor(float(value))


FUNCTIONS: dict[str, Callable] = {
    "mac_class_mask": lambda value: _mask(value, MAC_ALL_CLASSES, ALL_CLASSES),
    "mac_race_mask": lambda value: _mask(value, MAC_ALL_RACES, ALL_RACES),
    "mac_special_abilities": _special_abilities(MAC_SPECIAL_ABILITIES),
    "quarm_special_abilities": _special_abilities(QUARM_SPECIAL_ABILITIES),
    "seconds_to_ms": lambda value: int(value) * 1000,
    "ms_to_seconds": _ms_to_seconds,
    "mac_inventory_slot": _mac_inventory_slot,
    "single_to_list": lambda value: str(int(value)),
    "quarm_expansion": _quarm_expansion,
    "enabled_to_disabled": _enabled_to_disabled,
}


def _merge(base: dict, child: dict) -> dict:
    merged = json.loads(json.dumps(base))
    for table, entry in child.get("tables", {}).items():
        target = merged["tables"].setdefault(table, {"ours": table, "key": [], "fields": {}, "unmapped_theirs": {},
                                                     "unmapped_ours": {}})
        for part in ("fields", "joins", "unmapped_theirs", "unmapped_ours"):
            target.setdefault(part, {}).update(entry.get(part, {}))
        for part in ("ours", "key"):
            if part in entry:
                target[part] = entry[part]
    merged["schema"] = child["schema"]
    return merged


def _validate(fmap: dict) -> None:
    for table, entry in fmap["tables"].items():
        for column, field in {**entry.get("fields", {}), **entry.get("joins", {})}.items():
            kind = field.get("compare")
            if kind not in COMPARES:
                raise ValueError(f"{fmap['schema']}.{table}.{column}: unknown compare {kind!r}")
            if kind == "function" and field.get("function") not in FUNCTIONS:
                raise ValueError(f"{fmap['schema']}.{table}.{column}: unknown function {field.get('function')!r}")


def load_map(name: str, directory: str = FIELDMAP_DIR) -> dict:
    with open(os.path.join(directory, f"{name}.json")) as handle:
        data = json.load(handle)
    if data.get("inherits"):
        data = _merge(load_map(data["inherits"], directory), data)
    for entry in data["tables"].values():
        for part in ("fields", "joins", "unmapped_theirs", "unmapped_ours"):
            entry.setdefault(part, {})
    _validate(data)
    return data


def schema_of(query: Query, database: str) -> dict[str, dict[str, str]]:
    schema: dict[str, dict[str, str]] = {}
    for table, column, kind in query("SELECT table_name, column_name, data_type FROM information_schema.columns "
                                     f"WHERE table_schema = {sqlsafe.literal(database)} "
                                     "ORDER BY table_name, ordinal_position"):
        schema.setdefault(table, {})[column] = kind
    return schema


def draft(ours: dict, theirs: dict, tables: list[str]) -> dict:
    result = {"schema": "draft", "inherits": None, "tables": {}}
    for table in tables:
        mine, other = ours.get(table, {}), theirs.get(table, {})
        fields = {c: {"theirs": c, "compare": "same"} for c in mine if c in other and mine[c] == other[c]}
        result["tables"][table] = {
            "ours": table, "key": [], "fields": fields,
            "unmapped_theirs": {c: NEEDED for c in other if c not in fields},
            "unmapped_ours": {c: NEEDED for c in mine if c not in fields}}
    return result


def unexplained(fmap: dict, ours: dict, theirs: dict, tables: list[str]) -> list[str]:
    lines = []
    for table in tables:
        entry = fmap["tables"].get(table)
        if entry is None:
            lines.append(f"{table}: walked table missing from the {fmap['schema']} map")
            continue
        mapped_theirs = {f["theirs"] for f in entry["fields"].values()} | {j["theirs"] for j in entry["joins"].values()}
        mine, other = ours.get(entry["ours"], {}), theirs.get(table, {})
        for target, join in entry["joins"].items():
            joined_table, joined_column = target.split(".", 1)
            needed = [joined_column, *join["match"], *join.get("where", {})]
            if any(column not in ours.get(joined_table, {}) for column in needed):
                lines.append(f"{target}: joined column no longer exists in ours")
            if join["theirs"] not in other:
                lines.append(f"{table}.{join['theirs']}: joined column no longer exists in {fmap['schema']}")
        for column in other:
            if column not in mapped_theirs and column not in entry["unmapped_theirs"]:
                lines.append(f"{table}.{column}: their column neither mapped nor explained")
        for column in mine:
            if column not in entry["fields"] and column not in entry["unmapped_ours"]:
                lines.append(f"{entry['ours']}.{column}: our column neither mapped nor explained")
        for side, unmapped in (("their", entry["unmapped_theirs"]), ("our", entry["unmapped_ours"])):
            for column, reason in unmapped.items():
                if reason == NEEDED:
                    lines.append(f"{table}.{column}: {side} unmapped column needs a reason")
        for column, field in entry["fields"].items():
            if field["theirs"] not in other:
                lines.append(f"{table}.{field['theirs']}: mapped column no longer exists in {fmap['schema']}")
            if column not in mine:
                lines.append(f"{entry['ours']}.{column}: mapped column no longer exists in ours")
    return lines


def _apply(table: str, column: str, field: dict, value):
    kind = field["compare"]
    if kind == "same" or value is None:
        return value
    if kind == "lookup":
        key = str(value)
        if key not in field["values"]:
            raise ValueError(f"{table}.{column}: lookup has no entry for {value!r}")
        target = field["values"][key]
        return int(target) if DECIMAL.fullmatch(str(target)) else target
    if kind == "bitmask":
        number, result = int(value), 0
        mapped = {theirs: ours for theirs, ours in field["bits"]}
        for bit in range(number.bit_length()):
            if number >> bit & 1:
                if bit not in mapped:
                    raise ValueError(f"{table}.{column}: set bit {bit} has no entry in bits")
                result |= 1 << mapped[bit]
        return result
    return FUNCTIONS[field["function"]](value)


def translate(fmap: dict, table: str, row: dict) -> dict:
    entry = fmap["tables"][table]
    return {column: _apply(table, column, field, row.get(field["theirs"]))
            for column, field in {**entry["fields"], **entry["joins"]}.items()}


def select_sql(fmap: dict, table: str, prefix: str, where: str = "") -> tuple[str, list[str]]:
    entry = fmap["tables"][table]
    columns = list(dict.fromkeys(field["theirs"] for field in {**entry["fields"], **entry["joins"]}.values()))
    quoted = ", ".join(f"`{column}`" for column in columns)
    sql = f"SELECT {quoted} FROM {prefix}`{table}`"
    return (sql + f" WHERE {where}" if where else sql), columns
