"""Target of Target for every character (owner 2026-11-23; player UI / quality of life switch, default on).

The RoF2 client shows the Target of Target window to a character who has the group leadership ability Health of
Target's Target (character_leadership_abilities slot 14, rank 1: common/eq_constants.h:1075, zone/aa.h:42; the zone
loads it into the player profile, zone/zonedb.cpp:658, which the RoF2 encoder sends, common/patches/rof2.cpp:3121; the
zone always sends the target's target, zone/client_packet.cpp:15090). ToB clients get every leadership ability from
Character:ToBLeadershipAlwaysOn already. Leadership is an LDoN-era feature (owner).

On: rule Character:GrantHoTTOnCreate true (new characters get the row at creation, common/database.cpp:548) and every
existing character without it gets it. The switch records what it grants in parallax_hott_grants, recorded before the
grant, so a character who bought HoTT is never recorded; characters made while the rule is on (id above
parallax_server.hott_since, the highest id when the switch came on) got it from the rule and are recorded too.
Off: rule false, and only the recorded grants are removed.
Every era run applies the stored state again, so a leadership reset (#resetaa leadership / ResetLeadershipAA deletes
the character's rows, zone/aa.cpp:546) is put back at the next run; an AA respend (ResetAA) does not touch leadership.
The era run writes with the server stopped, so no zone holds a stale profile.
"""

import sys

RULE = "Character:GrantHoTTOnCreate"
SLOT = 14
GRANTS = "parallax_hott_grants"


def _rule(value: str) -> str:
    return (f"INSERT IGNORE INTO rule_values (ruleset_id, rule_name, rule_value, notes) VALUES (1, '{RULE}', "
            f"'{value}', 'Grant Health of Target''s Target leadership AA on character creation');\n"
            f"UPDATE rule_values SET rule_value = '{value}' WHERE ruleset_id = 1 AND rule_name = '{RULE}';\n")


def _record_rule_made() -> str:
    """Characters made while the rule was on (above the watermark) and holding HoTT: the switch's grants."""
    return (f"INSERT IGNORE INTO {GRANTS} (id) SELECT l.id FROM character_leadership_abilities l JOIN parallax_server s "
            f"ON s.id = 1 WHERE l.slot = {SLOT} AND s.hott_since IS NOT NULL AND l.id > s.hott_since;\n")


def on_sql() -> str:
    return (_rule("true")
            + _record_rule_made()
            + "UPDATE parallax_server SET hott_since = COALESCE(hott_since, (SELECT COALESCE(MAX(id), 0) FROM "
              "character_data)) WHERE id = 1;\n"
            + f"INSERT IGNORE INTO {GRANTS} (id) SELECT c.id FROM character_data c WHERE NOT EXISTS "
              f"(SELECT 1 FROM character_leadership_abilities l WHERE l.id = c.id AND l.slot = {SLOT});\n"
            + f"INSERT IGNORE INTO character_leadership_abilities (id, slot, `rank`) SELECT g.id, {SLOT}, 1 FROM "
              f"{GRANTS} g JOIN character_data c ON c.id = g.id;\n")


def off_sql() -> str:
    return (_rule("false")
            + _record_rule_made()
            + f"DELETE l FROM character_leadership_abilities l JOIN {GRANTS} g ON g.id = l.id WHERE l.slot = {SLOT};\n"
            + f"DELETE FROM {GRANTS};\n"
            + "UPDATE parallax_server SET hott_since = NULL WHERE id = 1;\n")


def check_sql(state: str) -> str:
    """One count (must be 0) for the stored state."""
    if state == "on":
        return (f"SELECT /* hott-check */ (SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = "
                f"'{RULE}' AND rule_value <> 'true') + (SELECT COUNT(*) FROM character_data c WHERE NOT EXISTS "
                f"(SELECT 1 FROM character_leadership_abilities l WHERE l.id = c.id AND l.slot = {SLOT}));\n")
    if state == "off":
        return (f"SELECT /* hott-check */ (SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = "
                f"'{RULE}' AND rule_value <> 'false') + (SELECT COUNT(*) FROM {GRANTS});\n")
    raise ValueError(f"state must be on or off, not {state!r}")


def main(argv: list | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    commands = {"on-sql": on_sql, "off-sql": off_sql}
    if args and args[0] in commands and len(args) == 1:
        sys.stdout.write(commands[args[0]]())
        return 0
    if len(args) == 2 and args[0] == "check-sql" and args[1] in ("on", "off"):
        sys.stdout.write(check_sql(args[1]))
        return 0
    print("usage: python3 -m parallax_eqemu.eradata.hott on-sql | off-sql | check-sql on|off", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
