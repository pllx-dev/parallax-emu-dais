"""Client door splits (coordinator GO 2026-11-25, parity drift B; tests/test_doorsplit.py). A door the ToB client draws
at another height than RoF2 gets a ToB-only copy, and the original stops being sent to ToB. Always on, every era run,
like the lift timers (lifts.py):

- restore_sql() before the pack: each source door's client_version_mask back from parallax_doorsplit_originals, and
  the copies recorded in parallax_doorsplit_added removed;
- apply_sql() after it: the mask recorded and set, the copy added from the source row (or adopted: .81 has the first
  split by hand, so a row with the copy's id, zone, name and doorid is recorded as ours, and a source already at the
  split mask is recorded with vanilla's), unless a Dais hand edit of the mask is active;
- check_sql(): one count, a source door not at its mask or its copy missing (verify_era.sh).
"""

import json
import os
import sys

from parallax_eqemu import sqlsafe

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "doorsplit_data.json")
TOB_BIT = 128   # client_version_mask bit of the ToB client (the fallbacks work, ToB repo)
_HAND = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'doors' AND h.k1 = d.id "
         "AND h.column_name = 'client_version_mask')")


def load(path: str = DATA) -> list[dict]:
    with open(path) as handle:
        return json.load(handle)["splits"]


def _source(s: dict) -> str:
    return (f"d.id = {int(s['source'])} AND d.zone = {sqlsafe.literal(s['zone'])} AND d.name = "
            f"{sqlsafe.literal(s['name'])} AND d.doorid = {int(s['doorid'])}")


def restore_sql(splits: list | None = None) -> str:
    return ("UPDATE doors d JOIN parallax_doorsplit_originals o ON o.door_id = d.id SET d.client_version_mask = "
            f"o.client_version_mask WHERE {_HAND};\n"
            "DELETE FROM parallax_doorsplit_originals;\n"
            "DELETE d FROM doors d JOIN parallax_doorsplit_added a ON a.door_id = d.id;\n"
            "DELETE FROM parallax_doorsplit_added;\n")


def apply_sql(splits: list | None = None) -> str:
    lines = []
    for s in splits if splits is not None else load():
        mask, vanilla, copy = int(s["mask"]), int(s["vanilla_mask"]), s["copy"]
        cid, cdoor = int(copy["id"]), int(copy["doorid"])
        lines += [
            f"INSERT IGNORE INTO parallax_doorsplit_originals (door_id, client_version_mask) SELECT d.id, "
            f"IF(d.client_version_mask = {mask}, {vanilla}, d.client_version_mask) FROM doors d WHERE {_source(s)} "
            f"AND {_HAND};",
            f"UPDATE doors d SET d.client_version_mask = {mask} WHERE {_source(s)} AND {_HAND};",
            f"INSERT IGNORE INTO parallax_doorsplit_added (door_id) SELECT {cid} FROM doors d WHERE {_source(s)} AND "
            f"(NOT EXISTS (SELECT 1 FROM doors x WHERE x.id = {cid}) OR EXISTS (SELECT 1 FROM doors x WHERE "
            f"x.id = {cid} AND x.zone = d.zone AND x.name = d.name AND x.doorid = {cdoor}));",
            "DROP TEMPORARY TABLE IF EXISTS parallax_doorsplit_copy;",
            f"CREATE TEMPORARY TABLE parallax_doorsplit_copy SELECT d.* FROM doors d WHERE {_source(s)};",
            f"UPDATE parallax_doorsplit_copy SET id = {cid}, doorid = {cdoor}, pos_z = {float(copy['pos_z'])}, "
            f"client_version_mask = {int(copy['client_version_mask'])};",
            f"INSERT IGNORE INTO doors SELECT c.* FROM parallax_doorsplit_copy c JOIN parallax_doorsplit_added a ON "
            f"a.door_id = c.id WHERE NOT EXISTS (SELECT 1 FROM doors x WHERE x.id = {cid});",
            "DROP TEMPORARY TABLE parallax_doorsplit_copy;"]
    return "\n".join(lines) + "\n"


def check_sql(splits: list | None = None) -> str:
    parts = []
    for s in splits if splits is not None else load():
        copy = s["copy"]
        parts.append(f"(SELECT COUNT(*) FROM doors d WHERE {_source(s)} AND d.client_version_mask <> {int(s['mask'])} "
                     f"AND {_HAND})")
        parts.append(f"(SELECT COUNT(*) FROM doors d WHERE {_source(s)} AND NOT EXISTS (SELECT 1 FROM doors x WHERE "
                     f"x.id = {int(copy['id'])} AND x.doorid = {int(copy['doorid'])} AND x.client_version_mask = "
                     f"{int(copy['client_version_mask'])}))")
    return "SELECT /* doorsplit-check */ " + (" + ".join(parts) or "0") + ";\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"restore-sql": restore_sql, "apply-sql": apply_sql, "check-sql": check_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.doorsplit restore-sql | apply-sql | check-sql", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
