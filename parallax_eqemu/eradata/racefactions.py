"""Vanilla racial faction mods for Froglok (r330) and Drakkin (r522) (owner, 2026-11-14: spec B plan Q4, fixed now
and on its own, not with spec B).

Ours has none of vanilla .72's 475 Froglok rows and 1 of its 474 Drakkin rows, so a froglok (playable on .71 today)
gets no racial faction. This every-run era step adds them in two halves, like npcflags: restore_sql() before the pack
files deletes each row it added that still holds the value it wrote, and apply_sql() last reloads the vanilla
reference and adds the rows ours lacks, matched by faction id + name (a faction whose name differs is skipped and
named in report_sql()). A row of ours (same faction and race) is never replaced or changed. The step does not follow
the era: a racial mod only matters to a character of that race, and the race switches decide who exists.

Each added row's id is kept in parallax_race_faction_added (only undo forgets it), so every run puts the row back
under the same id and a rerun leaves faction_list_mod identical. New ids are numbered from the table's highest id in
(race, faction) order, not by auto-increment, so an undo, allow and era run gives the same ids again. A row with an active Dais hand edit of `mod` is not
deleted by the restore and keeps its value; once the edit is undone, the next run puts vanilla's value back.

Data (read-only from .72 peq, 2026-11-14): racefactions_data/vanilla-race-mods.csv = every faction_list_mod row of
r330 and r522, with faction_list.name (faction_id, faction_name, mod_name, mod).
"""

import csv
import os
import sys
from dataclasses import dataclass

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import handedits

DATA_DIR = os.path.join(os.path.dirname(__file__), "racefactions_data")
STEP = "racefactions"
RACES = {"r330": "Froglok", "r522": "Drakkin"}
CHUNK = 1000
_WHERE = handedits.where("faction_list_mod", ("id",), "mod", "m")
_NAME = "f.id = r.faction_id AND CAST(f.name AS BINARY) = r.faction_name"
_MISSING = "NOT EXISTS (SELECT 1 FROM faction_list_mod m WHERE m.faction_id = r.faction_id AND m.mod_name = r.mod_name)"
_MISSING_A = _MISSING.replace("r.", "a.")


@dataclass(frozen=True)
class Data:
    mods: tuple     # (faction_id, faction_name, mod_name, mod) of vanilla .72


def load(directory: str = DATA_DIR) -> Data:
    mods, seen = [], set()
    with open(os.path.join(directory, "vanilla-race-mods.csv"), newline="") as handle:
        for row in csv.DictReader(handle):
            mod = (int(row["faction_id"]), row["faction_name"], row["mod_name"], int(row["mod"]))
            if mod[2] not in RACES or not mod[1] or (mod[0], mod[2]) in seen:
                raise ValueError(f"vanilla-race-mods.csv: bad or repeated row {mod}")
            seen.add((mod[0], mod[2]))
            mods.append(mod)
    return Data(tuple(mods))


def restore_sql() -> str:
    """Delete each added row without an active hand edit of `mod`; ids stay recorded."""
    return ("DELETE m FROM faction_list_mod m JOIN parallax_race_faction_added a ON a.id = m.id "
            f"AND a.faction_id = m.faction_id AND a.mod_name = m.mod_name{_WHERE};\n")


def _reference_sql(data: Data) -> list[str]:
    lines = ["DELETE FROM parallax_race_faction_vanilla;"]
    for start in range(0, len(data.mods), CHUNK):
        values = ", ".join(f"({faction}, {sqlsafe.value(name)}, '{race}', {mod})"
                           for faction, name, race, mod in data.mods[start:start + CHUNK])
        lines.append("INSERT INTO parallax_race_faction_vanilla (faction_id, faction_name, mod_name, value) "
                     f"VALUES {values};")
    return lines


def apply_sql(data: Data) -> str:
    return "\n".join(_reference_sql(data) + [
        # rows added on an earlier run keep their id and take vanilla's value of now
        "UPDATE parallax_race_faction_added a JOIN parallax_race_faction_vanilla r ON r.faction_id = a.faction_id "
        f"AND r.mod_name = a.mod_name SET a.value = r.value WHERE {_MISSING_A};",
        # vanilla rows ours lacks and has not recorded yet: recorded, then numbered from the highest id in a fixed
        # order, so the same rows get the same ids after an undo (no auto-increment)
        "INSERT IGNORE INTO parallax_race_faction_added (faction_id, mod_name, value) SELECT r.faction_id, r.mod_name, "
        f"r.value FROM parallax_race_faction_vanilla r JOIN faction_list f ON {_NAME} WHERE {_MISSING};",
        "SET @racefactions_base = (SELECT GREATEST(COALESCE((SELECT MAX(id) FROM faction_list_mod), 0), "
        "COALESCE((SELECT MAX(id) FROM parallax_race_faction_added), 0)));",
        "SET @racefactions_n = 0;",
        "UPDATE parallax_race_faction_added SET id = @racefactions_base + (@racefactions_n := @racefactions_n + 1) "
        "WHERE id IS NULL ORDER BY mod_name, faction_id;",
        # every recorded row ours lacks goes in under its id (a faction renamed since is skipped)
        "INSERT IGNORE INTO faction_list_mod (id, faction_id, `mod`, mod_name) SELECT a.id, a.faction_id, a.value, "
        f"a.mod_name FROM parallax_race_faction_added a JOIN parallax_race_faction_vanilla r ON r.faction_id = "
        f"a.faction_id AND r.mod_name = a.mod_name JOIN faction_list f ON {_NAME} WHERE {_MISSING_A} "
        "ORDER BY a.id;",
    ]) + "\n"


def check_sql(data: Data) -> str:
    """One count of problems (must be 0): the reference not loaded, or a vanilla row (faction id + name present in
    ours) with no row of its faction and race in faction_list_mod."""
    return (f"SELECT /* racefactions-check */ ((SELECT COUNT(*) FROM parallax_race_faction_vanilla) <> {len(data.mods)})"
            f" + (SELECT COUNT(*) FROM parallax_race_faction_vanilla r JOIN faction_list f ON {_NAME} "
            f"WHERE {_MISSING});\n")


def counts_sql() -> str:
    """Read-only: rows this step added and holds, per race (mod_name, count)."""
    return ("SELECT a.mod_name, COUNT(*) FROM parallax_race_faction_added a JOIN faction_list_mod m ON m.id = a.id "
            "GROUP BY a.mod_name ORDER BY a.mod_name;\n")


def report_sql() -> str:
    """Read-only: vanilla rows not added because the faction is missing in ours or has another name
    (faction_id, vanilla name, ours or 'missing', mod_name)."""
    return ("SELECT /* racefactions-report */ r.faction_id, r.faction_name, COALESCE(f.name, 'missing'), r.mod_name "
            "FROM parallax_race_faction_vanilla r LEFT JOIN faction_list f ON f.id = r.faction_id "
            "WHERE f.id IS NULL OR CAST(f.name AS BINARY) <> r.faction_name ORDER BY r.mod_name, r.faction_id;\n")


def undo_sql() -> str:
    """Delete every row this step added (unless hand-edited), forget them, mark the step off."""
    return restore_sql() + "\n".join([
        "DELETE FROM parallax_race_faction_added;",
        "DELETE FROM parallax_race_faction_vanilla;",
        f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');",
    ]) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql, "counts-sql": counts_sql,
                    "report-sql": report_sql, "apply-sql": lambda: apply_sql(load(directory)),
                    "check-sql": lambda: check_sql(load(directory))}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.racefactions restore-sql | apply-sql | check-sql | "
                  "undo-sql | counts-sql | report-sql  [--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"racefactions {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
