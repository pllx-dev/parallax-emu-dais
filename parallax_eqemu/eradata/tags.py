"""Item tags (owner 2026-10-11): any number of labels per item for managing the list. Unlike the one category,
a tag never hides or shows anything at an era.

content/era/item-tags.csv: `tags` is rewritten on every analyse from the rules plus the owner's edits; `owner`
is the owner's own cell, never overwritten: tags to add, and `-tag` to remove one a rule gives.
"""

import re

from parallax_eqemu.eradata.csvfiles import read_csv, write_csv

COLUMNS = ("kind", "id", "name", "tags", "owner")
TAG = re.compile(r"^[a-z0-9][a-z0-9:_-]*$")
# Zones only GMs and Guides reach. Sunset Home stays active (owner 2026-10-11); its items are only tagged.
# cshome2 has Quarm spawn points but no zone row (.74, 2026-10-11); arttest is the developers' art test zone.
GM_ZONES = frozenset({"cshome", "cshome2", "arttest"})
ZONE_KINDS = frozenset({"drop", "merchant", "ground", "forage", "fishing"})   # evidence kinds a zone gives


def gm_zone_sightings(wheres: list[dict], found: list[dict]) -> tuple[dict[int, set[str]], set[int]]:
    """(item -> GM zones that give it, items given only there). wheres: whereabouts.find per database;
    found: evidence per source (item -> {kind: era}); a quest, recipe or spell there means given elsewhere."""
    zones: dict[int, set[str]] = {}
    elsewhere: set[int] = set()
    for where in wheres:
        for item, place in where.items():
            if place.zones & GM_ZONES:
                zones.setdefault(item, set()).update(place.zones & GM_ZONES)
            if place.zones - GM_ZONES:
                elsewhere.add(item)
    for evidence in found:
        elsewhere.update(item for item, kinds in evidence.items() if set(kinds) - ZONE_KINDS)
    return zones, set(zones) - elsewhere


def suggestions(fired: dict[int, list[tuple[str, str]]], gm_zones: dict[int, set[str]]
                ) -> dict[int, tuple[str, str]]:
    """item -> its category suggestion: the first rule that fires, except that an item a GM zone gives never
    takes gm, which would hide it and empty the zone's merchants (owner 2026-10-11: Sunset Home fully active);
    gm stays one of its tags."""
    out = {}
    for item, hits in fired.items():
        kept = [hit for hit in hits if not (item in gm_zones and hit[0] == "gm")]
        if kept:
            out[item] = kept[0]
    return out


def rule_tags(fired: dict[int, list[tuple[str, str]]], *, undated: set[int], gm_zones: dict[int, set[str]],
              gm_only: set[int], given: set[int] = frozenset()) -> dict[int, set[str]]:
    """item -> tags the rules give: every category a rule fires for (categories.fired), for an item no evidence
    dates unconfirmed when our server gives it (given) and unobtainable when not, gm-zone:<zone> for each GM zone giving it, and gm plus unobtainable when only GM zones do."""
    out: dict[int, set[str]] = {}
    for item, hits in fired.items():
        out.setdefault(item, set()).update(category for category, _ in hits)
    for item in undated:
        out.setdefault(item, set()).add("unconfirmed" if item in given else "unobtainable")
    for item, places in gm_zones.items():
        out.setdefault(item, set()).update(f"gm-zone:{zone}" for zone in places)
    for item in gm_only:
        out.setdefault(item, set()).update(("gm", "unobtainable"))
    return out


def parse(text: str) -> tuple[set[str], set[str]]:
    """The owner cell as (tags to add, tags to remove); words split on spaces, `+` optional, `-` removes."""
    adds, removes = set(), set()
    for word in text.split():
        target, tag = (removes, word[1:]) if word.startswith("-") else (adds, word.removeprefix("+"))
        if not TAG.match(tag):
            raise ValueError(f"bad tag {word!r} (lower-case letters, digits, ':', '_', '-'; no spaces or commas)")
        target.add(tag)
    return adds, removes


def _key(row: dict):
    return row["kind"], int(row["id"]) if row["id"].isdigit() else 0, row["id"]


def merge(previous_rows: list[dict], rules: dict[int, set[str]], names: dict[int, str]) -> list[dict]:
    """item-tags.csv rows: the rules' tags plus the owner's adds, less the owner's removes. A row stays while it
    has tags or an owner cell. names: our items; a rule never tags an id that is not one (a merchant slot or
    loot entry naming a missing item is cleanup-review.csv's business)."""
    owner = {(row["kind"], row["id"]): row for row in previous_rows if row.get("owner")}
    keys = {("item", str(item)) for item in rules if item in names} | set(owner)
    rows = []
    for kind, item_id in keys:
        previous = owner.get((kind, item_id), {})
        adds, removes = parse(previous.get("owner", ""))
        given = rules.get(int(item_id), set()) if kind == "item" and item_id.isdigit() else set()
        current = sorted((given | adds) - removes)
        if not current and not previous:
            continue
        name = names.get(int(item_id)) if item_id.isdigit() else None
        rows.append({"kind": kind, "id": item_id, "name": name or previous.get("name", ""),
                     "tags": " ".join(current), "owner": previous.get("owner", "")})
    return sorted(rows, key=_key)


def check(rows: list[dict]) -> None:
    """Raise ValueError on a row that is not an item, a non-numeric id or a bad tag in either cell."""
    for row in rows:
        where = f"{row['kind']} {row['id']}"
        if row["kind"] != "item":
            raise ValueError(f"{where}: only item rows take tags")
        if not (row["id"].isascii() and row["id"].isdigit()):
            raise ValueError(f"{where}: id is not numeric")
        try:
            parse(row["owner"])
            parse(row["tags"])
        except ValueError as error:
            raise ValueError(f"{where}: {error}") from None


def read(path: str) -> list[dict]:
    """item-tags.csv rows (empty when the file is missing); raises ValueError on a bad row."""
    rows = [{column: (row.get(column) or "").strip() for column in COLUMNS} for row in read_csv(path)]
    check(rows)
    return rows


def write(path: str, rows: list[dict]) -> None:
    check(rows)
    write_csv(path, COLUMNS, rows)


def by_item(rows: list[dict]) -> dict[int, str]:
    """item -> its tags cell, for the review list."""
    return {int(row["id"]): row["tags"] for row in rows if row["kind"] == "item" and row["tags"]}
