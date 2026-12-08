"""Eras of the items the revamps step imports from vanilla .72 (plan docs/superpowers/plans/2026-11-16-revamps-plan.md
section 2; owner 2026-11-15: era-accurate).

The items are dated by the era evidence (evidence.decide_all, run on ids ours lacks by deploy/revamps_extract.py
date). None is in TAKP or Quarm, so most answers come from PEQ (step 8). PEQ evidence counts version-0 spawns only
(zonewalk.Source), so an item that drops only in the instance versions has no source; its one route on our server
is the LDoN zone versions (zone rows 6/99), so it takes the LDoN era. A loot row whose item is dated past LDoN, or
not dated at all, gets a min_expansion gate so the leak check stays 0.
"""

import csv
import io
from dataclasses import dataclass

from parallax_eqemu import era
from parallax_eqemu.eradata.evidence import Decision

REVAMP_ERA = era.LAST_ERA           # the five zones' version-1 rows open at LDoN (min_expansion 6)
UNDATED_GATE = 99                   # proposal in the plan: undated items stay gated until dated
COLUMNS = ("item_id", "name", "era", "source", "review")


@dataclass(frozen=True)
class Dated:
    name: str
    era: int | None
    source: str
    review: bool


def item_era(decision: Decision, *, magelo_only: bool, name: str = "") -> Dated:
    """magelo_only: PEQ's only version-0 drops of the item are its MAGELO-GEN tables (generated from player
    sightings, not era data); the era stands but goes to the owner's review."""
    if decision.rule == "none":
        return Dated(name, REVAMP_ERA, "revamp route: drops only in the LDoN zone versions", False)
    source = decision.rule + (f": {decision.note}" if decision.note else "")
    review = decision.review or decision.era is None
    if magelo_only:
        source += "; PEQ dates it only from MAGELO-GEN drop tables"
        review = True
    return Dated(name, decision.era, source, review)


MAGELO = "MAGELO-GEN"


def magelo_only(kinds: dict | None, drop_tables: set[str]) -> bool:
    """kinds: the item's PEQ evidence (route -> era); drop_tables: names of the PEQ lootdrops that give it on a
    version-0 spawn. True when a drop is its only route and every such table is a MAGELO-GEN one."""
    return bool(kinds) and set(kinds) == {"drop"} and bool(drop_tables) and all(MAGELO in name for name in drop_tables)


def gate(value: int | None) -> int | None:
    """The min_expansion a loot row of an item of this era needs, None when it needs none."""
    if value is None:
        return UNDATED_GATE
    return value if value > era.LAST_ERA else None


def gate_rows(columns: list[str], rows: list[list], eras: dict[int, int | None]) -> list[list]:
    """Copies of lootdrop_entries rows, each row of an imported item (eras) gated by gate(); a row keeps a higher
    gate it already has. Items not in eras (ours has them) are left as they are."""
    item_at, min_at = columns.index("item_id"), columns.index("min_expansion")
    out = []
    for row in rows:
        row = list(row)
        item = row[item_at]
        if item in eras:
            needed = gate(eras[item])
            if needed is not None and needed > (row[min_at] if row[min_at] is not None else -1):
                row[min_at] = needed
        out.append(row)
    return out


def eras_of(dated: dict[int, Dated]) -> dict[int, int | None]:
    return {item: entry.era for item, entry in dated.items()}


def to_csv(dated: dict[int, Dated]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for item, entry in sorted(dated.items()):
        writer.writerow((item, entry.name, "" if entry.era is None else entry.era, entry.source,
                         1 if entry.review else 0))
    return out.getvalue()


def from_csv(text: str) -> dict[int, Dated]:
    return {int(row["item_id"]): Dated(row["name"], int(row["era"]) if row["era"] != "" else None, row["source"],
                                       row["review"] == "1")
            for row in csv.DictReader(io.StringIO(text))}
