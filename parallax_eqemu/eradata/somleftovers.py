"""Owner-approved Gozer deletion plus the separate legacy Shuttle hide policy.

Full typed row snapshots restore before the pack, deletion reapplies after import on
all enabled era runs, and undo restores the exact pre-delete state. Shared groups
and referenced dependency rows stay intact. See somleftovers_delete and quests.
"""

import json
import os
import sys

from parallax_eqemu.eradata import somleftovers_delete as deletion

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "somleftovers_data", "hide.json")
STEP = "somleftovers"
HIDDEN = 99
_HAND = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'spawn2' AND h.k1 = s.id "
         "AND h.column_name = 'min_expansion')")


def load_data(path: str = DATA) -> dict:
    with open(path) as handle:
        return json.load(handle)


def load(path: str = DATA) -> list[int]:
    return [int(e["npc_id"]) for e in load_data(path)["hide"]]


def _ids(ids) -> str:
    return ", ".join(str(int(i)) for i in ids)


def _listed(ids) -> str:
    """spawn points whose group holds a listed NPC and only listed NPCs"""
    return (f"EXISTS (SELECT 1 FROM spawnentry e WHERE e.spawngroupID = s.spawngroupID AND e.npcID IN ({_ids(ids)})) "
            f"AND NOT EXISTS (SELECT 1 FROM spawnentry x WHERE x.spawngroupID = s.spawngroupID AND x.npcID NOT IN "
            f"({_ids(ids)}))")


def restore_sql() -> str:
    # Gozer's pre-delete hidden state and its legacy metadata restore exactly.
    # Only the separate hide policy is unhidden before the pack/undo.
    not_gozer = "NOT EXISTS (SELECT 1 FROM spawnentry e JOIN npc_types n ON n.id=e.npcID WHERE e.spawngroupID=s.spawngroupID AND n.name IN (?,?))"
    old = deletion._bound("UPDATE spawn2 s JOIN parallax_somleftovers_originals o ON o.spawn2_id=s.id "
                          f"SET s.min_expansion = o.min_expansion WHERE s.min_expansion = {HIDDEN} AND {_HAND} AND {not_gozer};", deletion.NAMES)
    old += deletion._bound("DELETE o FROM parallax_somleftovers_originals o WHERE NOT EXISTS (SELECT 1 FROM spawn2 s JOIN spawnentry e ON e.spawngroupID=s.spawngroupID JOIN npc_types n ON n.id=e.npcID WHERE s.id=o.spawn2_id AND n.name IN (?,?));", deletion.NAMES)
    return deletion.restore_sql() + old + "\n"


def apply_sql(ids: list | None = None) -> str:
    ids = ids if ids is not None else load()
    return ("INSERT IGNORE INTO parallax_somleftovers_originals (spawn2_id, min_expansion) SELECT s.id, s.min_expansion "
            f"FROM spawn2 s WHERE {_listed(ids)} AND {_HAND};\n"
            f"UPDATE spawn2 s JOIN parallax_somleftovers_originals o ON o.spawn2_id = s.id SET s.min_expansion = "
            f"{HIDDEN} WHERE {_HAND};\n") + deletion.apply_sql()


def check_sql(ids: list | None = None) -> str:
    ids = ids if ids is not None else load()
    hidden = (f"(SELECT COUNT(DISTINCT s.id) FROM spawn2 s WHERE {_listed(ids)} AND "
              f"s.min_expansion <> {HIDDEN} AND {_HAND})")
    return deletion._bound(f"SELECT /* somleftovers-check */ {hidden} + {deletion.check_part()};", deletion.NAMES) + "\n"


def shared_sql(ids: list | None = None) -> str:
    """spawn points of a listed NPC left visible because their group also holds an unlisted NPC (reported, not hidden)"""
    if ids is None:
        return deletion.shared_sql()
    return (f"SELECT /* somleftovers-shared */ COUNT(DISTINCT s.id) FROM spawn2 s WHERE EXISTS (SELECT 1 FROM spawnentry "
            f"e WHERE e.spawngroupID = s.spawngroupID AND e.npcID IN ({_ids(ids)})) AND EXISTS (SELECT 1 FROM "
            f"spawnentry x WHERE x.spawngroupID = s.spawngroupID AND x.npcID NOT IN ({_ids(ids)}));\n")


def undo_sql() -> str:
    return restore_sql() + f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"precheck-sql": deletion.precheck_sql, "restore-sql": restore_sql, "apply-sql": apply_sql, "check-sql": check_sql, "shared-sql": shared_sql,
                "undo-sql": undo_sql,
                "status-sql": lambda: "SELECT COUNT(*) AS deleted_npc_rows FROM parallax_somleftovers_saved_npc_types;\n",
                "held-sql": lambda: "SELECT 1 WHERE 0;\n"}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.somleftovers restore-sql | apply-sql | check-sql | shared-sql "
              "| undo-sql", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
