"""Era lock (owner 2026-11-19, via the coordinator: Crescent Reach and anything past LDoN stay closed at era 6, gated
like vanilla). An always-on every-run piece of remote/era.sh, run by every era run:

- restore_sql() before the pack: each gated door gets back the values it had before this piece first wrote it
  (parallax_eralock_originals), and the record is cleared;
- apply_sql() after the pack: the originals are recorded again and the gate written, unless a Dais hand edit of the
  row is active (a hand edit wins);
- check_sql(): one count, the gated doors that are not at their gate (verify_era.sh).

The audit of 2026-11-19 (inbox writer-frostfell-crescent-bst-20261119.md) found every later zone refused by the zone
gate (zone.expansion, bypass 0); the PoK Crescent Reach stone was the one row off vanilla (ours 0/0, vanilla 12/99).
Zone lines into later zones stay as vanilla has them (coordinator 2026-11-19).
"""

import sys

# (zone, door name, destination zone, min_expansion, max_expansion)
DOOR_GATES = (("poknowledge", "OBJ_PORT_CRESCENT", "crescent", 12, 99),)


def _where(zone: str, name: str, dest: str) -> str:
    # constants of DOOR_GATES only (letters, digits, underscores), checked here
    for word in (zone, name, dest):
        if not word.replace("_", "").isalnum():
            raise ValueError(f"bad name {word!r}")
    return f"d.zone = '{zone}' AND d.name = '{name}' AND d.dest_zone = '{dest}'"


_HAND_EDIT = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'doors' AND h.k1 = d.id "
              "AND h.column_name IN ('min_expansion', 'max_expansion'))")


def restore_sql() -> str:
    return ("UPDATE doors d JOIN parallax_eralock_originals o ON o.door_id = d.id "
            "SET d.min_expansion = o.min_expansion, d.max_expansion = o.max_expansion "
            f"WHERE {_HAND_EDIT};\n"
            "DELETE FROM parallax_eralock_originals;\n")


def apply_sql() -> str:
    lines = []
    for zone, name, dest, low, high in DOOR_GATES:
        where = _where(zone, name, dest)
        lines.append("INSERT IGNORE INTO parallax_eralock_originals (door_id, min_expansion, max_expansion) "
                     f"SELECT d.id, d.min_expansion, d.max_expansion FROM doors d WHERE {where} AND {_HAND_EDIT};")
        lines.append(f"UPDATE doors d SET d.min_expansion = {int(low)}, d.max_expansion = {int(high)} "
                     f"WHERE {where} AND {_HAND_EDIT};")
    return "\n".join(lines) + "\n"


def check_sql() -> str:
    parts = [f"(SELECT COUNT(*) FROM doors d WHERE {_where(zone, name, dest)} AND NOT (d.min_expansion = {int(low)} "
             f"AND d.max_expansion = {int(high)}) AND {_HAND_EDIT})" for zone, name, dest, low, high in DOOR_GATES]
    return "SELECT /* eralock-check */ " + " + ".join(parts) + ";\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"restore-sql": restore_sql, "apply-sql": apply_sql, "check-sql": check_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.eralock restore-sql | apply-sql | check-sql", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
