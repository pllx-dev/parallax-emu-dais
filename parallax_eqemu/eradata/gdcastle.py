"""Owner 25 Nov: Great Divide's PoM copy OFF by default; ToV is unchanged.

Original expansion gates are recorded before each era apply and restored first
on the next run. The operator's on/off setting is independent of the era.
"""
import sys

_TARGET = "d.zone = 'greatdivide' AND d.name = 'MINIPOM200' AND d.dest_zone = 'mischiefplane'"
_HAND = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'doors' AND h.k1 = d.id "
         "AND h.column_name IN ('min_expansion', 'max_expansion'))")
_POINT = "p.id = 619 AND p.zone = 'greatdivide' AND p.version = 0 AND p.target_zone_id = 126"
_POINT_HAND = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'zone_points' "
               "AND h.k1 = p.id AND h.column_name IN ('min_expansion', 'max_expansion'))")
_STATE = "COALESCE((SELECT gd_pom_castle FROM parallax_server WHERE id = 1), 0)"
_GATE = f"IF({_STATE} = 1, -1, 99)"


def state_sql(state: str) -> str:
    if state not in ('on', 'off'):
        raise ValueError('GD_POM_CASTLE must be on or off')
    return f"UPDATE parallax_server SET gd_pom_castle = {1 if state == 'on' else 0} WHERE id = 1;\n"


def restore_sql() -> str:
    return ("UPDATE doors d JOIN parallax_gdcastle_originals o ON o.door_id = d.id "
            "SET d.min_expansion = o.min_expansion, d.max_expansion = o.max_expansion "
            f"WHERE {_HAND};\nDELETE FROM parallax_gdcastle_originals;\n"
            "UPDATE zone_points p JOIN parallax_gdcastle_point_originals o ON o.point_id = p.id "
            "SET p.min_expansion = o.min_expansion, p.max_expansion = o.max_expansion "
            f"WHERE {_POINT} AND {_POINT_HAND};\nDELETE FROM parallax_gdcastle_point_originals;\n")


def apply_sql() -> str:
    return ("INSERT IGNORE INTO parallax_gdcastle_originals (door_id, min_expansion, max_expansion) "
            f"SELECT d.id, d.min_expansion, d.max_expansion FROM doors d WHERE {_TARGET} AND {_HAND};\n"
            f"UPDATE doors d SET d.min_expansion = {_GATE}, d.max_expansion = {_GATE} "
            f"WHERE {_TARGET} AND {_HAND};\n"
            "INSERT IGNORE INTO parallax_gdcastle_point_originals (point_id, min_expansion, max_expansion) "
            f"SELECT p.id, p.min_expansion, p.max_expansion FROM zone_points p WHERE {_POINT} AND {_POINT_HAND};\n"
            f"UPDATE zone_points p SET p.min_expansion = {_GATE}, p.max_expansion = {_GATE} "
            f"WHERE {_POINT} AND {_POINT_HAND};\n")


def check_sql() -> str:
    return (f"SELECT /* gdcastle-check */ (SELECT NOT EXISTS (SELECT 1 FROM doors d WHERE d.id = 8047 AND {_TARGET})) + "
            f"(SELECT COUNT(*) FROM doors d WHERE {_TARGET} AND {_HAND} AND "
            f"(NOT (d.min_expansion <=> {_GATE} AND d.max_expansion <=> {_GATE}) OR "
            "NOT EXISTS (SELECT 1 FROM parallax_gdcastle_originals o WHERE o.door_id = d.id))) + "
            f"(SELECT NOT EXISTS (SELECT 1 FROM zone_points p WHERE {_POINT})) + "
            f"(SELECT COUNT(*) FROM zone_points p WHERE {_POINT} AND {_POINT_HAND} AND "
            f"(NOT (p.min_expansion <=> {_GATE} AND p.max_expansion <=> {_GATE}) OR "
            "NOT EXISTS (SELECT 1 FROM parallax_gdcastle_point_originals o WHERE o.point_id = p.id)));\n")


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    commands = {'restore-sql': restore_sql, 'apply-sql': apply_sql, 'check-sql': check_sql}
    if len(args) == 1 and args[0] in commands:
        sys.stdout.write(commands[args[0]]())
        return 0
    if len(args) == 2 and args[0] == 'state-sql':
        try:
            sys.stdout.write(state_sql(args[1]))
        except ValueError as error:
            print(error, file=sys.stderr)
            return 2
        return 0
    print('usage: gdcastle restore-sql|apply-sql|check-sql|state-sql on|off', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
