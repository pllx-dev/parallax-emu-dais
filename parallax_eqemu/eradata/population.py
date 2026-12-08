"""Location-matched NPC population check (Kithicor 2026-11-25; coordinator correction 2026-11-26; tests/test_population.py).
Compare the spawn rows in a zone with the reference (TAKP
decides; Quarm and the p2002/somw lineage are compared, not followed).

- live(row, enabled, era): a row spawns only if every flag in content_flags is enabled, none in content_flags_disabled
  is (TAKP's 131 Kithicor any-time rows carry content_flags_disabled = OldPlane_Hate_Sky, which is on), and the era is
  inside min_expansion..max_expansion (-1 = no bound; 99 is our hide value; Quarm uses fractions such as 0.3);
- spots within SAME_SPOT units (x, y, z) are one spot; a spot's shape is the sorted conditions of its live rows;
- a live reference row with no live row of ours of the same condition within COUNTERPART units is missing; a matched
  pair's groups are compared by (name, chance), names without a leading '#', '_' as a space, case-insensitive (npc ids
  differ between databases).
"""

import math

SAME_SPOT = 2.0
COUNTERPART = 12.0
OPTIONAL = ("_condition", "content_flags", "content_flags_disabled", "min_expansion", "max_expansion", "version")


def _flags(text) -> set:
    return {f.strip() for f in (text or "").split(",") if f.strip()}


def live(row: dict, enabled: set, era: float) -> bool:
    if not _flags(row.get("content_flags")) <= set(enabled):
        return False
    if _flags(row.get("content_flags_disabled")) & set(enabled):
        return False
    low, high = float(row.get("min_expansion", -1)), float(row.get("max_expansion", -1))
    return (low == -1 or low <= era) and (high == -1 or era <= high)


def _at(row: dict) -> tuple:
    return float(row["x"]), float(row["y"]), float(row["z"])


def _name(name: str) -> str:
    return name.lstrip("#").replace("_", " ").strip().lower()


def _group(row: dict) -> list:
    return sorted((_name(n), int(c)) for n, c in row["members"])


def counts(rows: list, enabled: set, era: float) -> dict:
    out = {"live": {}, "off": 0}
    for r in rows:
        if live(r, enabled, era):
            out["live"][int(r["condition"])] = out["live"].get(int(r["condition"]), 0) + 1
        else:
            out["off"] += 1
    return out


def _shapes(rows: list) -> dict:
    spots = []
    for r in rows:
        for spot in spots:
            if math.dist(_at(r), spot["at"]) <= SAME_SPOT:
                spot["conditions"].append(int(r["condition"]))
                break
        else:
            spots.append({"at": _at(r), "conditions": [int(r["condition"])]})
    shapes = {}
    for spot in spots:
        key = tuple(sorted(spot["conditions"]))
        shapes[key] = shapes.get(key, 0) + 1
    return shapes


def compare(ours: list, ours_enabled: set, reference: list, reference_enabled: set, era: float) -> dict:
    mine = [r for r in ours if live(r, ours_enabled, era)]
    theirs = [r for r in reference if live(r, reference_enabled, era)]
    missing, differences = [], []
    for r in theirs:
        near = [o for o in mine if math.dist(_at(r), _at(o)) <= COUNTERPART]
        same = sorted((o for o in near if int(o["condition"]) == int(r["condition"])),
                      key=lambda o: math.dist(_at(r), _at(o)))
        if not same:
            missing.append({"at": _at(r), "condition": int(r["condition"]), "members": r["members"],
                            "ours_nearby": sorted(int(o["condition"]) for o in near)})
        elif _group(same[0]) != _group(r):
            differences.append({"at": _at(r), "condition": int(r["condition"]), "reference": _group(r),
                                "ours": _group(same[0])})
    return {"counts": {"ours": counts(ours, ours_enabled, era), "reference": counts(reference, reference_enabled, era)},
            "spot_shapes": {"ours": _shapes(mine), "reference": _shapes(theirs)},
            "missing": missing, "group_differences": differences}


def rows_sql(zone: str, columns: set) -> str:
    """One zone's spawn rows with their members, from a database that may lack some spawn2 columns (TAKP and Quarm have
    no version; some have no content flags): a missing column reads as empty."""
    def col(name, default):
        return f"s.{name}" if name in columns else default
    where = f"s.zone = '{zone.replace(chr(39), '')}'" + (" AND s.version = 0" if "version" in columns else "")
    return ("SELECT s.id, s.x, s.y, s.z, " + col("_condition", "0") + ", IFNULL(" + col("content_flags", "NULL") +
            ", ''), IFNULL(" + col("content_flags_disabled", "NULL") + ", ''), " + col("min_expansion", "-1") + ", " +
            col("max_expansion", "-1") + ", (SELECT GROUP_CONCAT(CONCAT(n.name, ':', e.chance) SEPARATOR ';') FROM "
            "spawnentry e JOIN npc_types n ON n.id = e.npcID WHERE e.spawngroupID = s.spawngroupID) FROM spawn2 s WHERE "
            + where + ";\n")


def parse_rows(text: str) -> list:
    out = []
    for line in text.splitlines():
        f = line.split("\t")
        members = [tuple(m.rsplit(":", 1)) for m in (f[9] if f[9] != "NULL" else "").split(";") if m]
        out.append({"id": int(f[0]), "x": f[1], "y": f[2], "z": f[3], "condition": int(f[4]), "content_flags": f[5],
                    "content_flags_disabled": f[6], "min_expansion": f[7], "max_expansion": f[8], "members": members})
    return out
