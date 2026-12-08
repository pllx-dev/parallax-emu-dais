"""Real elevators (owner GO 2026-11-21; ToB's engine branch `lifts`, 1641e462d on 605c74722, pinned as
vendor-eqemu-tob-1641e462d). A lift listed in parallax_lifts stays where it was sent (no close timer); its call buttons
are found by the engine (opentype-59 doors whose triggerdoor is the lift), so only the lift doors need rows. With no table or no row a door behaves as before.

Standard build (owner ruling 2026-11-22: elevators are core zone function, not an operator choice; no switch, no
registry node): every era run writes the rows on a server whose engine is a lifts build (engine_has_lifts: the build in
SERVER_DIR/PARALLAX_BUILD). Elsewhere (.71/.73 on 6deec7a57, the proof build) the rows are left out, since a listed lift
leaves lifts.py and only the lifts engine keeps it from turning back at its short close timer. `elevators undo` is an
engineering rollback (parallax_steps_off), `elevators allow` clears it. With the rows, the step owns them, written
before the lifts apply half, and lifts.py leaves a listed, enabled lift and its buttons alone, so they keep their
original close_timer_ms (FELE2 buttons: 5 s, their press animation). Undone or without the engine, the rows are removed
and lifts.py covers the lifts again.

ROWS are ToB's proposal (2026-11-21): Kelethin's three lifts have call buttons and no safety net; the others return home
after 60 s away with nobody aboard (PoK 120 s). The owner's rides may change them.
"""

import os
import sys

STEP = "elevators"
# ToB builds whose engine reads parallax_lifts, besides the pinned one (every pin since 1641e462d is one)
LIFTS_BUILDS = ("eaf967ca115150cb2f55ed34d8da88491c2299f4fe6b26c047d42e1fb8b2dce5",    # 24cdc1b57
                "cca4414ef5a8b653b6ff7dd0d95dc8edef3e4aafe9b4549f6455520a79ec1225",    # 420ada262
                "3c3e8073edb7fca2ee08cf49739fd606514369fd401887a4af75e82a84359cb2",    # 1641e462d real elevators
                "3a04cfe7e8bc489b652bfc43529426c39de00a3a4ef9a926405042b7115b8654",    # 400103f09 boat routes
                "70b5548d60271a0d3448c9b2b805b748dde5872fbaa178aa20981deba2897c3c",    # 64fc4653f boat riders
                "4203d348b75d578312f34f17ba4dd02ff42aadd2a46ce294566523bffd7907ae",    # b421c2956 lift reach fix
                "c6b563dfb7473c546e0456915b1d7e2423d1592e4e7043ccf0ae243a79192adb",    # b5fc1794b lift rest pose
                "65874d04931f7ef110c80390ffd1d1ba1c7d7fa77db4eb8e47138ce0090b7f77",    # 4f5a93e89 lift call buttons
                "8141c4bd5bb2c1d22858b3c176c1adbf87ba03ae284a8d6b0a37a85cae76a9aa",    # b623cda69 lifts reload
                "67dbbbd1cd1bf66afe11c2040174faf2f357698adfcb883dd5554134328bfff2",    # 11f35d0e0 lifts rest_floor
                "6b14ef4738877cd33e78a63e076944e3fa434656888ba84a1b6b67ebe840c6cc",    # 1641bc605 Merchant's Perk, boats riders
                "89d0043309bd9c89e8e00009c491db316b1fc62006f0ced48ea2d9798de4fce4",    # 9e5f777ce #gearup
                "786032bf43950cbe1d96e4fc38fa6e91c040947c1f7c27c2f99dcbd2aa7c1a0c",    # 57ae49ab3 never beside a two-hander (.71/.73)
                "2d851b63016546ff4602e0a6014987f7196293ac9abfc4b7e59197ef2615c318",    # 736a5d4be guild banners v1
                "4f24bf646aa04a2b23a37b3f43b3b1a756af2bfaf39a13c8295963c80a416641",    # 2b5f746d1 nothing beside a two-hander
                "3dc8dc84710f7abc5a5ff9bfc77728d26f648ef9dc11c5b0fb74ac1273e7630d",    # 254bbffaa guild banners v2
                "8fd72605d20ba08e8a010ccaa7e2cd5a68e730d3090db4ee6eccf354e11e5f7b",    # c8049d3bf PoK Find rows
                "34afa716a1a5903d5df99bb3b758db008aea7796db8ec43c1bd1ee4b687f3b83",    # 04d90db1c guild bank anywhere + Find NPCs
                "b2bb4ef79deb32474d32e636f6c62f68bb8e4f0c28ba5dfe3248b3b8ea23d671")    # 62f7a6216 Find NPC partial routes and any-guild doors
COLUMNS = ("zone", "version", "lift_doorid", "travel_ms", "dwell_ms", "return_home_ms", "rest_floor")
# (zone, version, lift_doorid, travel_ms, dwell_ms, return_home_ms); travel_ms 0 = ceil(door_param / 7 u/s) + 1 s
ROWS = (
    # Kelethin (coordinator 2026-11-22, ToB): travel = the client's animation time in the owner's .81 logs, 1 s dwell
    # Mistmoore door 3 (ToB tob-lifts3, coordinator 2026-11-22): 2 s travel (the client animation), 1 s dwell
    ("gfaydark", 0, 69, 9000, 1000, 0), ("gfaydark", 0, 77, 13000, 1000, 0), ("gfaydark", 0, 80, 10000, 1000, 0),
    # the others (ToB 2026-11-22): estimates at the Kelethin client speed (~7.5 u/s), rounded up to the second, 1 s
    # dwell, until the owner's next pass measures them (2026-11-23 trims: paineel, citymist 9.5 s; PoK 45 s); PoK, Echo, Paineel have call buttons (4f5a93e89), no safety net
    ("citymist", 0, 70, 9500, 1000, 60000), ("citymist", 1, 70, 9500, 1000, 60000),
    ("echo", 0, 7, 5000, 1000, 60000), ("mistmoore", 0, 3, 2000, 1000, 60000),
    ("paineel", 0, 25, 9500, 1000, 60000), ("PoKnowledge", 0, 38, 45000, 1000, 120000),   # PoK measured (owner .81 pass: client <= 46 s)
)
# rest_floor (ToB lifts-heal, coordinator GO 2026-11-23): where a lift starts at zone boot and where the safety net sends
# it. 'home' unless listed: Kelethin's FAYLEVATORs rest at the top, where the client settles them whatever the spawn says.
REST_AWAY = (("gfaydark", 0, 69), ("gfaydark", 0, 77), ("gfaydark", 0, 80))


def _rest(zone: str, version: int, door: int) -> str:
    return "away" if (zone, version, door) in REST_AWAY else "home"


# a door that belongs to a listed, enabled lift: the lift itself or one of its call buttons (lifts.py reads this)
LISTED = ("EXISTS (SELECT 1 FROM parallax_lifts l WHERE l.enabled = 1 AND LOWER(l.zone) = LOWER(d.zone) "
          "AND l.version = d.version AND (l.lift_doorid = d.doorid OR (d.triggerdoor > 0 "
          "AND l.lift_doorid = d.triggerdoor)))")


def _keys() -> str:
    return ", ".join(f"('{zone}', {version}, {door})" for zone, version, door, *_ in ROWS)


def apply_sql() -> str:
    values = ", ".join(f"('{zone}', {version}, {door}, {travel}, {dwell}, {home}, '{_rest(zone, version, door)}', 1)"
                       for zone, version, door, travel, dwell, home in ROWS)
    return (f"INSERT INTO parallax_lifts ({', '.join(COLUMNS)}, enabled) VALUES {values} "
            "ON DUPLICATE KEY UPDATE travel_ms = VALUES(travel_ms), dwell_ms = VALUES(dwell_ms), "
            "return_home_ms = VALUES(return_home_ms), rest_floor = VALUES(rest_floor), enabled = VALUES(enabled);\n")


def off_sql() -> str:
    return f"DELETE FROM parallax_lifts WHERE (zone, version, lift_doorid) IN ({_keys()});\n"


def undo_sql() -> str:
    """Rows out, then the close timers back at once (lifts.py again covers every lift), step marked off."""
    from parallax_eqemu.eradata import lifts
    return (off_sql() + lifts.restore_sql() + lifts.apply_sql()
            + f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');\n")


def check_sql() -> str:
    """One count (must be 0): a row missing, disabled or not as ROWS says, or a listed lift's door still on a timer."""
    rows = " OR ".join(f"(LOWER(zone) = LOWER('{zone}') AND version = {version} AND lift_doorid = {door} "
                       f"AND travel_ms = {travel} AND dwell_ms = {dwell} AND return_home_ms = {home} "
                       f"AND rest_floor = '{_rest(zone, version, door)}' AND enabled = 1)"
                       for zone, version, door, travel, dwell, home in ROWS)
    return (f"SELECT /* elevators-check */ ({len(ROWS)} - (SELECT COUNT(*) FROM parallax_lifts WHERE {rows})) + "
            f"(SELECT COUNT(*) FROM doors d JOIN parallax_lift_originals o ON o.door_id = d.id WHERE {LISTED});\n")


def engine_has_lifts(build: str) -> bool:
    from parallax_emu import pins
    return bool(build) and (build == pins.TOB_SHA256 or build in LIFTS_BUILDS)


def engine(server_dir: str) -> str:
    """yes when the server's engine is a lifts build (LIFTS_ENGINE=yes: a data-side proof on the proof build)."""
    if os.environ.get("LIFTS_ENGINE") == "yes":
        return "yes"
    try:
        with open(os.path.join(server_dir, "PARALLAX_BUILD")) as handle:
            build = handle.read().strip()
    except OSError:
        build = ""
    return "yes" if engine_has_lifts(build) else "no"


def status_sql() -> str:
    return ("SELECT /* elevators-status */ zone, version, lift_doorid, travel_ms, dwell_ms, return_home_ms, enabled "
            "FROM parallax_lifts ORDER BY zone, version, lift_doorid;\n")


def held_sql() -> str:
    """The step adds no items: nothing can be held."""
    return "SELECT /* elevators-held */ 1 FROM DUAL WHERE 0;\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] == ["engine"]:
        server_dir = args[args.index("--server-dir") + 1] if "--server-dir" in args else "/home/eqemu/server"
        print(engine(server_dir))
        return 0
    commands = {"apply-sql": apply_sql, "off-sql": off_sql, "undo-sql": undo_sql, "check-sql": check_sql,
                "status-sql": status_sql, "held-sql": held_sql}
    if not args or args[0] not in commands:
        print("usage: python3 -m parallax_eqemu.eradata.elevators " + " | ".join(commands) + " | engine --server-dir D", file=sys.stderr)
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
