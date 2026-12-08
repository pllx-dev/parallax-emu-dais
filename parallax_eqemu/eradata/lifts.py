"""Lift close timers (owner .81 2026-11-20: the Kelethin lift turns back halfway at its 5 s close timer). An always-on
every-run piece of remote/era.sh, like the era lock (eralock.py):

- restore_sql() before the pack: each lift gets back the close_timer_ms it had before (parallax_lift_originals);
- apply_sql() after it: originals recorded again, the timer set, unless a Dais hand edit of the row is active;
- check_sql(): one count, lifts not at their timer (verify_era.sh).

Only the real lifts (LIFT_NAMES, opentype 59). The other opentype-59 doors (torches, signs, rocks, cannonballs, twisting
pieces) are left alone. No speed column exists, so the timer is travel / SPEED + DWELL:
- travel = door_param (the lift's travel distance: Kelethin FAYLEVATOR 2.2 + 68 ~ 70, the height of its upper
  platforms), or PAIR_TRAVEL for lifts whose param is 1 (FELE2: z 8.9 / 77.5 pairs, ~69);
- SPEED = 7 units/s, from the owner's test (halfway down Kelethin's ~70 in 5 s);
- clamped to FLOOR..CEILING (65 s: the column is smallint unsigned).
Kelethin gets ~20 s, as the owner guessed.
Lifts listed in parallax_lifts (elevators.py, ToB's lifts build) are left out, with their call buttons.
"""

import math
import sys

from parallax_eqemu.eradata import elevators

LIFT_NAMES = ("FAYLEVATOR", "FELE2", "CMLIFT101", "EMELVTOR301", "MISTLIFT", "PALIFT101", "POKELEVATOR500")
SPEED, DWELL, PAIR_TRAVEL = 7.0, 10.0, 70
FLOOR, CEILING = 15000, 65000            # doors.close_timer_ms is smallint unsigned (max 65535)
_HAND_EDIT = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'doors' AND h.k1 = d.id "
              "AND h.column_name = 'close_timer_ms')")
# a lift listed (enabled) in parallax_lifts, and its call buttons, belong to the engine's real elevators
# (elevators.py, opt-in): left alone here, so the restore half gives them their original timer back
_WHERE = ("d.opentype = 59 AND d.name IN (" + ", ".join(f"'{n}'" for n in LIFT_NAMES) + ") AND NOT "
          + elevators.LISTED)


def timer_ms(travel: float) -> int:
    return int(min(CEILING, max(FLOOR, math.ceil(travel / SPEED + DWELL) * 1000)))


def _timer_expr() -> str:
    travel = f"CASE WHEN d.door_param > 1 THEN d.door_param ELSE {PAIR_TRAVEL} END"
    return f"LEAST({CEILING}, GREATEST({FLOOR}, CEIL(({travel}) / {SPEED} + {DWELL}) * 1000))"


def restore_sql() -> str:
    return ("UPDATE doors d JOIN parallax_lift_originals o ON o.door_id = d.id SET d.close_timer_ms = o.close_timer_ms "
            f"WHERE {_HAND_EDIT};\nDELETE FROM parallax_lift_originals;\n")


def apply_sql() -> str:
    return (f"INSERT IGNORE INTO parallax_lift_originals (door_id, close_timer_ms) SELECT d.id, d.close_timer_ms "
            f"FROM doors d WHERE {_WHERE} AND {_HAND_EDIT};\n"
            f"UPDATE doors d SET d.close_timer_ms = {_timer_expr()} WHERE {_WHERE} AND {_HAND_EDIT};\n")


def check_sql() -> str:
    return (f"SELECT /* lifts-check */ COUNT(*) FROM doors d WHERE {_WHERE} AND d.close_timer_ms <> {_timer_expr()} "
            f"AND {_HAND_EDIT};\n")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"restore-sql": restore_sql, "apply-sql": apply_sql, "check-sql": check_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.lifts restore-sql | apply-sql | check-sql", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
