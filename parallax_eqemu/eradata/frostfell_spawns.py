"""More Frostfell goblins (owner GO 2026-11-20). Vanilla has one goblin beside each city's Santug. Ours adds:
- 3 more goblins around each open city's goblin (CITIES);
- 4 in each city's newbie/outdoor zone (OUTDOOR);
- 4 in PoK;
- classic Freeport: vanilla's Freeport Santug and goblin stand in freeportwest, the later revamp zone that is closed at
  our eras. So a Santug + 4 goblins go to West Freeport (freportw), plus goblins in East/West Commons.

Placement: deploy/frostfell_spawns_extract.py reads .81 (read-only) and puts each new spawn 5 units off an existing spawn
point of the same zone (known ground). The rows (spawngroup, spawnentry, spawn2; flag frostfell; ids FIRST_ID+) are in
events_data/frostfell_extra.json. events.load() adds them to the frostfell block, so the events step adds, checks and
undoes them, and the 25% box knob covers them (same goblin NPC and script).
"""

import json
import os

DATA = os.path.join(os.path.dirname(__file__), "events_data", "frostfell_extra.json")
FIRST_ID = 3210001
GOBLIN_NPC, SANTUG_NPC = 202406, 202405          # vanilla's PoK goblin and Santug rows (the events step adds them)
RESPAWN = 300
CITIES = ("qeynos2", "rivervale", "erudnext", "halas", "neriaka", "oggok", "grobb", "gfaydark", "akanon",
          "kaladima", "felwithea", "paineel", "cabeast", "sharvahl", "rathemtn")
OUTDOOR = ("qeytoqrg", "misty", "tox", "everfrost", "nektulos", "feerrott", "innothule", "steamfont", "butcher",
           "fieldofbone", "shadeweaver", "lfaydark", "ecommons", "commons")
FREEPORT = "freportw"
OPEN_ZONES = set(CITIES) | set(OUTDOOR) | {"poknowledge", FREEPORT}


# Owner GO 2026-11-29: PoK has no combat (cancombat 0, like vanilla), so its goblins could never be killed for the box.
# Our four extra PoK goblins are hidden (min_expansion 99), kept in the data so the events step's undo still owns
# them; vanilla's PoK goblin stays as a hail helper (events_quests.py), like live's.
HIDDEN = (3210102, 3210103, 3210104, 3210105)


def load(path: str = DATA) -> dict:
    with open(path) as handle:
        tables = json.load(handle)["tables"]
    columns = tables["spawn2"]["columns"]
    for row in tables["spawn2"]["rows"]:
        if row[columns.index("id")] in HIDDEN:
            row[columns.index("min_expansion")] = 99
    return tables


def hidden_sql() -> str:
    """A server that already has them: hide only the rows the events step added (its ledger)."""
    return ("UPDATE spawn2 x JOIN parallax_events_added a ON a.table_name = 'spawn2' AND a.k1 = x.id SET "
            f"x.min_expansion = 99 WHERE x.id IN ({', '.join(map(str, HIDDEN))});\n")
