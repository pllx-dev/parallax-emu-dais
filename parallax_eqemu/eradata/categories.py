"""Item categories (L1 addendum §3): rules suggest, the owner's entry wins and is never overwritten."""

import json
import os
import re

from parallax_emu.switches import CATEGORIES, STATES, check_switches, parse_switch
from parallax_eqemu.eradata.csvfiles import read_csv, write_csv   # not pack: pack imports this module

COLUMNS = ("kind", "id", "name", "category", "reason", "set_by")
FLAG_RULES = ("rule:somw-only", "rule:gmflag", "rule:legacy")   # their switch always applies
SETTLED_RULES = ("rule:web-none",)   # count as decided: the item never goes to review (owner 2026-10-11)
OWNER = "owner"
CLEAR = "none"     # an owner decision that removes the item's category; kept in categories.csv as an owner row
KINDS = ("item", "spell", "recipe")

DEFAULT_SWITCHES = {"custom": "on", "gm": "off", "unobtainable": "off", "era-neutral": "on", "legacy": "off",
                    "event": "off", "unconfirmed": "off", "translocator": "on"}   # content/era/switches.json holds the same

GM_NAME = tuple(re.compile(pattern) for pattern in (
    r"\bGM\b", r"\bGuide'?s?\b", r"^Test\b(?! of)", r"\bTest\s+Item\b", r"\bDebug\b", r"\bPlaceholder\b", r"^PH\b"))
EVENT_NAME = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"halloween", r"pumpkin", r"candy\s*cane", r"valentine", r"frostfell", r"gingerbread", r"snowball",
    r"anniversary", r"hallowed", r"turkey", r"easter", r"\bholiday\b"))

REASONS = {
    "rule:somw-only": "in SoM-W only",
    "rule:gmflag": "TAKP items.gmflag = -1",
    "rule:legacy": "Quarm items.legacy_item = 1",
    "rule:gm-name": "name looks like a GM or test item",
    "rule:event-flag": "Quarm content flag names an event",
    "rule:event-name": "name looks like a holiday or event item",
    "rule:era-neutral": "listed in era-neutral.csv",
    "rule:name-differs": "SoM-W name differs from TAKP and PEQ",
    "rule:no-evidence": "no evidence from any source",
    "rule:somw-gives": "our server gives it, but TAKP and Quarm do not confirm when",
    "rule:reference-zones": "our server gives it only in zones TAKP and Quarm have, and they do not",
    "rule:web-none": "no source on AllaClone, PQDI or EQResource either",
}


def _matches(patterns, name: str) -> bool:
    return any(pattern.search(name) for pattern in patterns)


def fired(items: dict[int, str], *, somw_only: set[int], gmflag: set[int], legacy: set[int],
          event_flagged: set[int], name_differs: set[int], era_neutral: set[int]) -> dict[int, list[tuple[str, str]]]:
    """item -> every (category, set_by rule) whose rule fires, in precedence order; items no rule fires on are
    left out. Never unobtainable (see merge)."""
    found = {}
    for item, name in items.items():
        name = name or ""
        checks = (("custom", "rule:somw-only", item in somw_only), ("gm", "rule:gmflag", item in gmflag),
                  ("legacy", "rule:legacy", item in legacy), ("gm", "rule:gm-name", _matches(GM_NAME, name)),
                  ("event", "rule:event-flag", item in event_flagged),
                  ("event", "rule:event-name", _matches(EVENT_NAME, name)),
                  ("era-neutral", "rule:era-neutral", item in era_neutral),
                  ("custom", "rule:name-differs", item in name_differs))
        hits = [(category, rule) for category, rule, hit in checks if hit]
        if hits:
            found[item] = hits
    return found


def suggest(items: dict[int, str], **sets) -> dict[int, tuple[str, str]]:
    """item -> (category, set_by rule); the first rule that fires wins (see fired)."""
    return {item: hits[0] for item, hits in fired(items, **sets).items()}


def _row(kind: str, item, name: str, category: str, reason: str, set_by: str) -> dict:
    return {"kind": kind, "id": str(item), "name": name, "category": category, "reason": reason, "set_by": set_by}


def merge(previous_rows: list[dict], suggested: dict[int, tuple[str, str]], decisions_owner: dict[int, str],
          undated: set[int], names: dict[int, str], given=frozenset(), reference_only=frozenset(),
          web_none=frozenset()) -> list[dict]:
    """categories.csv rows: owner review decisions, then the owner's earlier entries, then rule suggestions, then
    for undated items still without one: unobtainable when our server gives it only in reference zones
    (reference_only), else unconfirmed when it gives it at all (given), else unobtainable; settled unobtainable
    (rule:web-none) when, besides, no item site lists a source (web_none). A decision of `none` is kept as an
    owner row with category `none`, so no suggestion comes back on later runs."""
    rows: dict[tuple[str, str], dict] = {}
    for row in previous_rows:
        if row.get("set_by") == OWNER:
            rows[(row["kind"], row["id"])] = {column: row.get(column) or "" for column in COLUMNS}
    for item, category in decisions_owner.items():
        rows[("item", str(item))] = _row("item", item, names.get(item, ""), category, "review decision", OWNER)
    for item, (category, set_by) in suggested.items():
        key = ("item", str(item))
        if key not in rows:
            rows[key] = _row("item", item, names.get(item, ""), category, REASONS.get(set_by, ""), set_by)
    for item in undated:
        key = ("item", str(item))
        if key not in rows:
            if item in web_none and (item in reference_only or item not in given):
                rule, category = "rule:web-none", "unobtainable"
            elif item in reference_only:
                rule, category = "rule:reference-zones", "unobtainable"
            elif item in given:
                rule, category = "rule:somw-gives", "unconfirmed"
            else:
                rule, category = "rule:no-evidence", "unobtainable"
            rows[key] = _row("item", item, names.get(item, ""), category, REASONS[rule], rule)
    return sorted(rows.values(), key=lambda row: (row["kind"], int(row["id"]) if row["id"].isdigit() else 0,
                                                  row["id"]))


def for_decisions(rows: list[dict]) -> dict[int, tuple[str, str, bool]]:
    """item -> (category, reason, settled), the categories argument of evidence.decide_all; settled: the owner set
    it or a SETTLED_RULES rule did. An owner clear (`none`) gives the item no category."""
    found = {}
    for row in rows:
        if row["kind"] != "item" or row["category"] == CLEAR:
            continue
        owner_set = row["set_by"] == OWNER
        found[int(row["id"])] = (row["category"], OWNER if owner_set else (row.get("reason") or row["set_by"]),
                                 owner_set or row["set_by"] in SETTLED_RULES)
    return found


def applies(row: dict, dated: bool) -> bool:
    """True when the category's switch acts on the item: an owner entry or a flag rule always, a name or list
    suggestion only on an item no evidence dates; never an owner clear (`none`)."""
    if row["category"] == CLEAR:
        return False
    return row["set_by"] == OWNER or row["set_by"] in FLAG_RULES or not dated


def lookup(item_id) -> str:
    return f"https://www.pqdi.cc/item/{item_id}"


def check(rows: list[dict]) -> None:
    """Raise ValueError on a row with an unknown kind, a non-numeric id, an unknown category (`none` only from the
    owner), or a set_by not owner/rule:<name>."""
    for row in rows:
        where = f"{row['kind']} {row['id']}"
        if row["kind"] not in KINDS:
            raise ValueError(f"{where}: unknown kind {row['kind']!r} (use one of {', '.join(KINDS)})")
        if row["category"] == CLEAR and row["set_by"] != OWNER:
            raise ValueError(f"{where}: category {CLEAR!r} is an owner entry only")
        if not (row["id"].isascii() and row["id"].isdigit()):
            raise ValueError(f"{where}: id is not numeric")
        if row["category"] not in CATEGORIES + (CLEAR,):
            raise ValueError(f"{where}: unknown category {row['category']!r} (use one of {', '.join(CATEGORIES)})")
        if not (row["set_by"] == OWNER or row["set_by"].startswith("rule:")):
            raise ValueError(f"{where}: set_by {row['set_by']!r} is neither owner nor rule:<name>")


def read(path: str) -> list[dict]:
    """categories.csv rows (empty when the file is missing); raises ValueError on a bad row."""
    rows = [{column: (row.get(column) or "").strip() for column in COLUMNS} for row in read_csv(path)]
    check(rows)
    return rows


def write(path: str, rows: list[dict]) -> None:
    check(rows)
    write_csv(path, COLUMNS, rows)


def read_switches(path: str) -> dict[str, str]:
    """The default switch states in switches.json (DEFAULT_SWITCHES when the file is missing); raises ValueError
    on a bad file."""
    if not os.path.exists(path):
        return dict(DEFAULT_SWITCHES)
    with open(path) as handle:
        try:
            states = json.load(handle)
        except json.JSONDecodeError as error:
            raise ValueError(f"not JSON: {error}") from error
    check_switches(states)
    return states


def read_era_neutral(path: str) -> set[int]:
    """Item ids in the owner's era-neutral.csv (id,name); raises ValueError on an id that is not a number."""
    ids = set()
    for row in read_csv(path):
        value = (row.get("id") or "").strip()
        if not (value.isascii() and value.isdigit()):
            raise ValueError(f"id {value!r} is not numeric")
        ids.add(int(value))
    return ids
