"""Boats across zones, data side (owner GO 2026-11-21 via the coordinator; ToB proposal tob-boats-spike-ddl-20261121.md,
diagnosis tob-boats-diagnosis-20261121.md). ToB's engine runs each route as one ship across zones: world keeps the route
clock, the next zone spawns the same-named ship at its leg start and walks the leg's grid, riders are handed over.

This step owns parallax_boat_routes (one ship identity per route, legs in travel order) and retires the four ships' old
per-zone spawns (spawn_events/spawn_conditions driven) with min_expansion 99, their values kept in
parallax_boat_originals as the record. The engine loads spawn2 through the content filter, so a hidden row is never
loaded and no condition flip brings it back (ToB 2026-11-21).

Owner ruling 2026-11-22: the old copies are retired, not restored. The boats switch (parallax_server.boats, default off;
`bin/parallax-eqemu boats-switch --host H on|off`) sets every route's enabled: on, the route ships sail; off, no route
ships at all. Either way the old copies stay hidden, and so they do after the step is undone. In-zone-only ships (the
Timorous Island Shuttle, the Barrel Barge, the Iceclad Icebreaker, ...) are not in RETIRE and are never retired; the
Island Shuttle's look alone is set through SHIP_LOOK (fix B, vanilla's RoF2 size and runspeed), recorded and undoable.

Opt-in per server (`bin/parallax-eqemu boats --host H allow`), only with ToB's boats build. Every era run: restore half
before the pack (recorded values back, so the pack sees its own rows), then rows + retire while allowed; while not
allowed or undone, the rows go and every recorded copy is hidden again.

Legs come from the zones' own one-way (type 6) ship grids, as .81/.72 and TAKP/Quarm have them (read-only 2026-11-21):
a port grid is one visit (in from the sea edge, a long stop at the dock, out by another edge); an oot or erudsxing grid
crosses the zone with one stop on the way. Each leg starts at its grid's first point (heading from the zone's spawn row
for that grid) and exits at its grid's last point. dock_wait_ms is 0: the grids already carry the waits (first-point pause
and dock stop). Leg order follows the classic spawn_events schedule (which ship's condition comes on after which):
Stormbreaker butcher -> oot g61 -> freporte -> oot g60, SirensBane the other way round; Sea_King erudnext -> erudsxing
g5 (from x 2337, the Erudin side, +x = EQ west) -> qeynos -> erudsxing g7 (from x -2190), Golden_Maiden the other way
round (ToB caught g5/g7 swapped 2026-11-21; an owner ride confirms).
"""

import sys
from typing import NamedTuple

STEP = "boats"
HIDDEN = 99
# the boats switch, read at apply time (era.sh writes parallax_server.boats first when BOATS is given)
SWITCH = "COALESCE((SELECT boats FROM parallax_server WHERE id = 1), 0)"


class Leg(NamedTuple):
    route: str
    leg: int
    zone: str
    version: int
    npc_type_id: int
    grid_id: int
    start_x: float
    start_y: float
    start_z: float
    start_heading: float
    exit_x: float | None
    exit_y: float | None
    exit_radius: float = 50
    dock_wait_ms: int = 0
    leg_timeout_ms: int = 1800000       # ToB's engine ends a leg not done by then (the table's default)
    enabled: int = 1


# one visit per grid: (zone, grid, start x/y/z, start heading, exit x/y)
_BUTCHER = ("butcher", 11, 4591, 2090, -15, 0, 4611, 222)
_OOT_EAST = ("oot", 61, -10607, -2995, -20, -2, 8217, 1988)        # west (Butcherblock) -> east (Freeport)
_FREPORTE = ("freporte", 23, -1853, -748, -77, 0, -1973, 534)
_OOT_WEST = ("oot", 60, 10944, 1236, -20, 364, -8666, -4604)       # east (Freeport) -> west (Butcherblock)
_ERUDNEXT = ("erudnext", 22, -1606, -584, 0, -2, -728, 755)
_XING_TO_ERUDIN = ("erudsxing", 7, -2190, -464, -22, 128, 2553, -2818)  # Qeynos side -> Erudin side (+x), island stop
_QEYNOS = ("qeynos", 49, 775, 260, -22, 384, 693, -364)
_XING_TO_QEYNOS = ("erudsxing", 5, 2337, 418, -22, -2, -566, 418)        # Erudin side (+x) -> Qeynos side
_ROUTES = (("stormbreaker", 770, (_BUTCHER, _OOT_EAST, _FREPORTE, _OOT_WEST)),
           ("sirensbane", 771, (_FREPORTE, _OOT_WEST, _BUTCHER, _OOT_EAST)),
           ("sea_king", 772, (_ERUDNEXT, _XING_TO_QEYNOS, _QEYNOS, _XING_TO_ERUDIN)),
           ("golden_maiden", 773, (_QEYNOS, _XING_TO_ERUDIN, _ERUDNEXT, _XING_TO_QEYNOS)))
# Kunark (ToB tob-boats-kunark-legs-20261123, plotted on .74's maps by `zone boats:path` e67a597b0; coordinator GO
# 2026-11-23): each route is a port visit per zone (offshore pause 60 s, in to the dock, pause 160 s, out the same
# open-water line, pause 30 s; the shape of stormbreaker's butcher grid 11). Their grids are this step's own rows
# (KUNARK_GRIDS, ids GRID_LOW..GRID_HIGH, ToB's ids renumbered) and they sail only from era 1 (KUNARK_ERA).
# 96365 is the Maiden (84250's walkspeed is 0); npc_types.walkspeed is not read by the engine anyway: an NPC walks at
# runspeed * 40 * 100 / 265 * 0.025 (zone/mob.cpp:192-202), so 93176 (run 1.25) walks as Sea_King does.
GRID_LOW, GRID_HIGH = 3100001, 3100999
KUNARK_ERA = 1
_P = (60, 160, 30)        # first point, dock, last point


# the dock point's heading where vanilla has a stationary ship at that dock (.72, read-only 2026-11-28: #Maidens_Voyage
# spawn 1138 at timorous, Maidens_Voyage 14909 at firiona, both pathgrid 0 and both retired by this step): the route ship
# turns to it while docked, so its hull lies as vanilla's did (owner feedback 2026-11-27: at Timorous ours faced its
# travel, across the Island Shuttle's path). Every other point, and docks with no stationary vanilla ship, keep -1.
DOCK_HEADINGS = {3100003: 236.5, 3100004: 387.5}


def _visit(points, dock_index, dock_heading=-1):
    """grid_entries rows (number, x, y, z, heading, pause) for points; the dock point pauses 160 s."""
    last = len(points) - 1
    return tuple((n + 1, x, y, z, dock_heading if n == dock_index else -1,
                  _P[0] if n == 0 else _P[1] if n == dock_index else _P[2] if n == last else 0)
                 for n, (x, y, z) in enumerate(points))


def _there_and_back(out, z, dock_heading=-1):
    """offshore -> ... -> dock -> back the same way: out is offshore .. dock as (x, y)."""
    line = list(out) + list(reversed(out[:-1]))
    return _visit([(x, y, z) for x, y in line], len(out) - 1, dock_heading)


# grid id: (zone, zoneid, entries)
KUNARK_GRIDS = {
    3100001: ("butcher", 68, _there_and_back([(3842, -2400), (3882, -2240), (3162, 760), (3122, 840)], -12)),
    3100002: ("timorous", 96, _there_and_back([(-7262, 9785), (-7262, 3545)], -4)),
    3100003: ("timorous", 96, _there_and_back([(5302, -4070), (-2498, -4110)], -20, DOCK_HEADINGS[3100003])),
    3100004: ("firiona", 84, _there_and_back([(-4800, -4564), (1320, -4564)], -143, DOCK_HEADINGS[3100004])),
    3100005: ("timorous", 96, _there_and_back([(5355, 6072), (3555, 6072)], -8)),
    3100006: ("overthere", 93, _there_and_back([(-4700, 5150), (-3700, 5150), (1980, 4030), (2740, 3750)], -180)),
}
# one visit per grid, as above: (zone, grid, start x/y/z, start heading, exit x/y); start = exit = the sea edge
_KUNARK_ROUTES = (
    ("captains_skiff", 96364, (("butcher", 3100001, 3842, -2400, -12, 19.9, 3842, -2400),
                               ("timorous", 3100002, -7262, 9785, -4, 255.8, -7262, 9785))),
    ("maidens_voyage", 96365, (("timorous", 3100003, 5302, -4070, -20, 383.2, 5302, -4070),
                               ("firiona", 3100004, -4800, -4564, -143, 127.9, -4800, -4564))),
    ("bloated_belly", 93176, (("timorous", 3100005, 5355, 6072, -8, 383.6, 5355, 6072),
                              ("overthere", 3100006, -4700, 5150, -180, 127.9, -4700, 5150))))
KUNARK = tuple(route for route, _, _ in _KUNARK_ROUTES)
# legs that take longer than the default timeout: bloated_belly's overthere leg took 1,746 s of 1,800 in ToB's loop
# proof (tob-boats-kunark-loop-20261123; coordinator 2026-11-23)
LONG_LEGS = {("bloated_belly", 2): 2700000}
_DRAFT_LEGS = tuple(Leg(route, number, zone, 0, npc, grid, sx, sy, sz, heading, ex, ey,
                        leg_timeout_ms=LONG_LEGS.get((route, number), 1800000))
             for route, npc, visits in _ROUTES + _KUNARK_ROUTES
             for number, (zone, grid, sx, sy, sz, heading, ex, ey) in enumerate(visits, start=1))
# the old ship spawns each enabled route retires (ToB 2026-11-21, explicit ids; 21517 is the extra always-up SirensBane
# circling butcher grid 224)
RETIRE = {"stormbreaker": (368011, 368013, 368015), "sirensbane": (368010, 368014, 368016, 21517),
          "sea_king": (368020, 368022), "golden_maiden": (368025, 368027),
          # Kunark (coordinator 2026-11-23, the 8 ship spawns on .81/.71): Captains_Skiff butcher 1139/1140 and
          # timorous 356079, Maidens_Voyage firiona 1136/14909 and timorous 1138, Bloated_Belly overthere 1152/18059
          "captains_skiff": (1139, 1140, 356079), "maidens_voyage": (1136, 14909, 1138),
          "bloated_belly": (1152, 18059)}
COLUMNS = Leg._fields
_HAND_EDIT = ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'spawn2' AND h.k1 = t.id "
              "AND h.column_name = 'min_expansion')")


# The route ships' look on the RoF2/ToB client (owner bug 2026-11-26: on Siren's Bane the rider slid and sank into the
# deck): our ship rows are TAKP/Quarm's (the Mac client); vanilla PEQ's RoF2 rows sail at runspeed 1.25 with bodytype 11
# (SirensBane/Stormbreaker: ours 2.4, TAKP 3). Size stays 6: vanilla's ships are size 6 too. Recorded and undoable.
# Coordinator (b) 2026-11-27: runspeed 1.25 did not fix the sink/slide (owner ride 09:50, .81) and made the oot crossing
# ~41 min, over the 30-min leg timeout; SirensBane/Stormbreaker sail at their own 2.4 again, bodytype 11 stays.
SHIP_LOOK = {770: {"bodytype": 11}, 771: {"bodytype": 11},
             772: {"bodytype": 11}, 773: {"bodytype": 11}, 96365: {"bodytype": 11},
             # fix B (owner feedback 2026-11-27, the jerky Timorous skiff; writer-timorous-skiff-analysis-2355Z): the
             # in-zone Island_Shuttle is TAKP's Mac-client row on ours (size 6, runspeed 2.4); vanilla .72's RoF2 values
             96075: {"size": -1, "runspeed": 3}}
# every column ship_look ever set: the restore half puts any recorded one back, so a value an earlier SHIP_LOOK set
# (770/771 runspeed 1.25 on .81) returns to its original when SHIP_LOOK stops setting it
LOOK_COLUMNS = ("bodytype", "runspeed", "size")


# Leg timeouts from the ship's runspeed and the grid (owner bug 2026-11-27, .81): at runspeed 1.25 every oot leg needs
# ~41 min and hit the 30-min timeout, and a timed-out leg drops its riders in the water (world clears them,
# boat_routes_world.cpp:167; the zone depops the ship). A ship moves 8.47 units/s per point of runspeed (fit from
# .81's logs at 2.4: oot g60 23.5 min, g61 22.8 min; checked against ToB's overthere leg, 1,746 s at 1.25, and .81's
# 1.25 port legs). A leg's timeout is 1.5x its predicted time, in whole minutes, never under the default or LONG_LEGS.
SPEED_PER_RUNSPEED = 8.47
TIMEOUT_MARGIN = 1.5
DEFAULT_TIMEOUT_MS = 1800000
# the classic legs' grids (length in units, pauses in s), .81 grid_entries 2026-11-27 (PEQ's, the same on .71/.73)
CLASSIC_GRID_PATHS = {("butcher", 11): (3833, 250), ("oot", 61): (23418, 215), ("freporte", 23): (2290, 275),
                      ("oot", 60): (23176, 270), ("erudnext", 22): (1953, 225), ("erudsxing", 5): (2903, 500),
                      ("qeynos", 49): (1356, 260), ("erudsxing", 7): (6293, 170)}
# the ships' runspeed where SHIP_LOOK sets none (npc_types on .81/.71/.73, 2026-11-27)
BASE_RUNSPEED = {770: 2.4, 771: 2.4, 772: 1.25, 773: 1.25, 96364: 1.25, 96365: 10.0, 93176: 1.25}


def route_runspeed(route: str) -> float:
    npc = next(leg.npc_type_id for leg in _DRAFT_LEGS if leg.route == route)
    return float(SHIP_LOOK.get(npc, {}).get("runspeed", BASE_RUNSPEED[npc]))


def _grid_path(leg) -> tuple[float, int]:
    if leg.grid_id in KUNARK_GRIDS:
        points = KUNARK_GRIDS[leg.grid_id][2]
        length = sum(((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5 for a, b in zip(points, points[1:]))
        return length, sum(point[5] for point in points)
    return CLASSIC_GRID_PATHS[(leg.zone, leg.grid_id)]


def leg_seconds(leg, runspeed: float | None = None) -> float:
    """The leg's predicted time: its grid length at the ship's speed plus the grid's pauses."""
    length, pauses = _grid_path(leg)
    return length / (SPEED_PER_RUNSPEED * (runspeed or route_runspeed(leg.route))) + pauses


def leg_timeout(leg, runspeed: float | None = None) -> int:
    minutes = -(-TIMEOUT_MARGIN * leg_seconds(leg, runspeed) // 60)
    return int(max(DEFAULT_TIMEOUT_MS, LONG_LEGS.get((leg.route, leg.leg), 0), minutes * 60000))


LEGS = tuple(leg._replace(leg_timeout_ms=leg_timeout(leg)) for leg in _DRAFT_LEGS)

def _look_hand(column: str) -> str:
    return ("NOT EXISTS (SELECT 1 FROM parallax_hand_edit_active h WHERE h.table_name = 'npc_types' AND h.k1 = n.id "
            f"AND h.column_name = '{column}')")


def _look_apply() -> str:
    lines = []
    for npc, values in sorted(SHIP_LOOK.items()):
        for column, value in values.items():
            lines.append(f"INSERT IGNORE INTO parallax_boat_npc_originals (npc_id, column_name, value) SELECT {npc}, "
                         f"'{column}', n.{column} FROM npc_types n WHERE n.id = {npc} AND {_look_hand(column)};")
            lines.append(f"UPDATE npc_types n SET n.{column} = {value} WHERE n.id = {npc} AND {_look_hand(column)};")
    return "\n".join(lines) + "\n"


def _look_restore(forget: bool) -> str:
    lines = [f"UPDATE npc_types n JOIN parallax_boat_npc_originals o ON o.npc_id = n.id AND o.column_name = '{c}' "
             f"SET n.{c} = o.value WHERE {_look_hand(c)};" for c in LOOK_COLUMNS]
    if forget:
        lines.append("DELETE FROM parallax_boat_npc_originals;")
    else:
        # an original SHIP_LOOK no longer sets is done once it is back (a hand edit keeps it, and its value)
        kept = " OR ".join(f"(o.npc_id = {npc} AND o.column_name = '{c}')"
                           for npc, values in sorted(SHIP_LOOK.items()) for c in sorted(values))
        lines.append(f"DELETE o FROM parallax_boat_npc_originals o WHERE NOT ({kept}) AND NOT EXISTS (SELECT 1 FROM "
                     "parallax_hand_edit_active h WHERE h.table_name = 'npc_types' AND h.k1 = o.npc_id AND "
                     "h.column_name = o.column_name);")
    return "\n".join(lines) + "\n"


def _look_check() -> str:
    parts = []
    for npc, values in sorted(SHIP_LOOK.items()):
        wanted = " AND ".join(f"n.{c} = {v}" for c, v in values.items())
        hands = " AND ".join(_look_hand(c) for c in values)
        parts.append(f"(SELECT COUNT(*) FROM npc_types n WHERE n.id = {npc} AND NOT ({wanted}) AND {hands})")
    return " + ".join(parts)


def _value(value) -> str:
    if value is None:
        return "NULL"
    return f"'{value}'" if isinstance(value, str) else str(value)


def _retired(alias: str = "t") -> str:
    """The four routes' old ship spawns (owner ruling 2026-11-22: retired whatever the switch says)."""
    return f"{alias}.id IN ({', '.join(str(i) for ids in RETIRE.values() for i in ids)})"


def _enabled(route: str, era) -> str:
    """The switch; a Kunark route also needs the era (era: a number at apply time, or SQL for the recorded one)."""
    return f"({SWITCH} AND {era} >= {KUNARK_ERA})" if route in KUNARK else SWITCH


ERA_RECORDED = "COALESCE((SELECT era FROM parallax_server WHERE id = 1), 0)"


def _grids_sql() -> str:
    rows = ", ".join(f"({grid}, {zoneid}, 6, 1)" for grid, (_, zoneid, _) in KUNARK_GRIDS.items())
    entries = ", ".join(f"({grid}, {zoneid}, {n}, {x}, {y}, {z}, {h}, {pause}, 0)"
                        for grid, (_, zoneid, points) in KUNARK_GRIDS.items() for n, x, y, z, h, pause in points)
    return (_GRIDS_GONE + f"INSERT INTO grid (id, zoneid, type, type2) VALUES {rows};\n"
            "INSERT INTO grid_entries (gridid, zoneid, number, x, y, z, heading, pause, centerpoint) VALUES "
            f"{entries};\n")


_GRIDS_GONE = (f"DELETE FROM grid_entries WHERE gridid BETWEEN {GRID_LOW} AND {GRID_HIGH};\n"
               f"DELETE FROM grid WHERE id BETWEEN {GRID_LOW} AND {GRID_HIGH};\n")


_RETIRE_RECORDED = (f"UPDATE spawn2 t JOIN parallax_boat_originals o ON o.spawn2_id = t.id SET t.min_expansion = {HIDDEN} "
                    f"WHERE {_HAND_EDIT};\n")


def apply_sql(era: int) -> str:
    if not isinstance(era, int) or not 0 <= era <= 6:
        raise ValueError(f"era must be 0-6, not {era!r}")
    values = ", ".join("(" + ", ".join(_enabled(leg.route, era) if c == "enabled" else _value(v)
                                       for c, v in zip(COLUMNS, leg)) + ")" for leg in LEGS)
    updates = ", ".join(f"{c} = VALUES({c})" for c in COLUMNS if c not in ("route", "leg"))
    return (f"INSERT INTO parallax_boat_routes ({', '.join(COLUMNS)}) VALUES {values} ON DUPLICATE KEY UPDATE "
            f"{updates};\n"
            f"INSERT IGNORE INTO parallax_boat_originals (spawn2_id, min_expansion) SELECT t.id, t.min_expansion "
            f"FROM spawn2 t WHERE {_retired()} AND {_HAND_EDIT};\n"
            f"UPDATE spawn2 t SET t.min_expansion = {HIDDEN} WHERE {_retired()} AND {_HAND_EDIT};\n"
            + _grids_sql() + _look_apply())


def restore_sql() -> str:
    """Before the pack: the recorded values back, the record kept (the after half retires them again)."""
    return ("UPDATE spawn2 t JOIN parallax_boat_originals o ON o.spawn2_id = t.id SET t.min_expansion = o.min_expansion "
            f"WHERE {_HAND_EDIT};\n" + _look_restore(forget=False))


def off_sql() -> str:
    """Not allowed or undone: no route rows and no Kunark grids; every recorded old copy stays retired (owner ruling
    2026-11-22)."""
    routes = ", ".join(f"'{route}'" for route in RETIRE)
    return (f"DELETE FROM parallax_boat_routes WHERE route IN ({routes});\n" + _GRIDS_GONE + _RETIRE_RECORDED
            + _look_restore(forget=True))


def undo_sql() -> str:
    return off_sql() + f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n"


def _same(column: str, value, route: str = "") -> str:
    if column == "enabled":
        return f"enabled = {_enabled(route, ERA_RECORDED)}"
    if value is None:
        return f"{column} IS NULL"
    if column == "zone":
        return f"LOWER(zone) = LOWER('{value}')"
    if column.startswith(("start_", "exit_")):          # floats: within half a unit
        return f"ABS({column} - {value}) < 0.5"
    return f"{column} = {_value(value)}"


def check_sql() -> str:
    """One count (must be 0): a leg missing, not as LEGS says or not enabled as the switch says, an old copy not
    retired, a route with more than one ship, or a leg whose grid does not exist in its zone."""
    legs = " OR ".join("(" + " AND ".join(_same(c, v, leg.route) for c, v in zip(COLUMNS, leg)) + ")" for leg in LEGS)
    entries = sum(len(points) for _, _, points in KUNARK_GRIDS.values())
    return ("SELECT /* boats-check */ "
            f"({len(LEGS)} - (SELECT COUNT(*) FROM parallax_boat_routes WHERE {legs})) + "
            f"(SELECT COUNT(*) FROM spawn2 t WHERE {_retired()} AND t.min_expansion <> {HIDDEN} AND {_HAND_EDIT}) + "
            "(SELECT COUNT(*) FROM (SELECT route FROM parallax_boat_routes GROUP BY route "
            "HAVING COUNT(DISTINCT npc_type_id) > 1) m) + "
            "(SELECT COUNT(*) FROM parallax_boat_routes r WHERE NOT EXISTS (SELECT 1 FROM grid g JOIN zone z ON "
            "z.zoneidnumber = g.zoneid AND LOWER(z.short_name) = LOWER(r.zone) AND z.version = r.version "
            "WHERE g.id = r.grid_id)) + "
            f"ABS({entries} - (SELECT COUNT(*) FROM grid_entries WHERE gridid BETWEEN {GRID_LOW} AND {GRID_HIGH})) + "
            + "".join(f"(SELECT COUNT(*) FROM grid_entries WHERE gridid = {grid} AND number = {n} AND heading <> {h}) + "
                      for grid in sorted(DOCK_HEADINGS) for n, _, _, _, h, pause in KUNARK_GRIDS[grid][2] if pause == 160)
            + _look_check() + ";\n")


def status_sql() -> str:
    return ("SELECT /* boats-status */ route, leg, zone, version, npc_type_id, grid_id, enabled, "
            "(SELECT COUNT(*) FROM parallax_boat_originals) AS hidden_ships FROM parallax_boat_routes "
            "ORDER BY route, leg;\n")


def held_sql() -> str:
    """The step adds no items: nothing can be held."""
    return "SELECT /* boats-held */ 1 FROM DUAL WHERE 0;\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] == ["apply-sql"]:
        if len(args) != 3 or args[1] != "--era" or not args[2].isdigit():
            print("usage: python3 -m parallax_eqemu.eradata.boats apply-sql --era N", file=sys.stderr)
            return 2
        sys.stdout.write(apply_sql(int(args[2])))
        return 0
    commands = {"apply-sql": apply_sql, "restore-sql": restore_sql, "off-sql": off_sql, "undo-sql": undo_sql,
                "check-sql": check_sql, "status-sql": status_sql, "held-sql": held_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.boats " + " | ".join(commands), file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
