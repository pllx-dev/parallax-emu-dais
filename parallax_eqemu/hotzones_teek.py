"""Player-visible hot zones from the Dais read projection."""


def bulletin(read):
    effective = read["effective"]
    zones = []
    if read["enabled"]:
        if (effective["observation_source"] != "engine_probe"
                or effective["state"] not in ("active", "inactive_era", "applying")):
            return None
        active = set(effective["zone_ids"])
        zones = sorted((row["zone_id"], row["long_name"]) for row in read["eligible_zones"]
                       if row["zone_id"] in active)
    return {"zones": zones, "bonus_percent": effective["bonus_percent"],
            "next_change_at_utc": read["next_change_at_utc"]}


def change(previous, current):
    if previous is None or current is None:
        return None
    if previous == [zone_id for zone_id, _ in current["zones"]]:
        return None
    names = ", ".join(name for _, name in current["zones"]) or "none"
    return f"Hot zones changed: {names}. Ask Franklin Teek in the Plane of Knowledge."


SCHEMA = """
CREATE TABLE IF NOT EXISTS parallax_hotzones_bulletin (
 id TINYINT PRIMARY KEY, payload JSON NULL, last_ids JSON NULL, observed_until BIGINT NOT NULL DEFAULT 0
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_hotzones_announcements (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, message TEXT NOT NULL, expires BIGINT NOT NULL
) ENGINE=InnoDB;
"""

# The unmodified PEQ identity is 202449 -> 110202 -> 148687. Only the expansion gate changes.
SPOT = "s.id=148687 AND s.spawngroupID=110202 AND s.zone='poknowledge' AND s.version=0"
CHECK = """SELECT JSON_ARRAY(ps.hotzones,
 (SELECT COUNT(*) FROM spawn2 s JOIN spawnentry e ON e.spawngroupID=s.spawngroupID
  JOIN npc_types n ON n.id=e.npcID WHERE s.zone='poknowledge' AND n.name='Franklin_Teek'),
 (SELECT COUNT(*) FROM spawn2 s JOIN spawnentry e ON e.spawngroupID=s.spawngroupID
  JOIN npc_types n ON n.id=e.npcID WHERE """ + SPOT + """ AND n.id=202449 AND n.name='Franklin_Teek'
  AND s.x=1252 AND s.y=-346 AND s.z=-125 AND s.heading=182 AND s.min_expansion=-1 AND s.max_expansion=-1)) AS result
 FROM parallax_server ps WHERE ps.id=1"""


def spawn_ok(sql):
    rows = sql.execute(CHECK)
    return len(rows) == 1 and rows[0] in ([0, 0, 0], [1, 1, 1])


def reconcile_spawn(sql):
    if spawn_ok(sql):
        return
    safe = """NOT EXISTS (SELECT 1 FROM npc_types WHERE id=202449 AND name<>'Franklin_Teek')
      AND NOT EXISTS (SELECT 1 FROM spawngroup WHERE id=110202 AND name<>'poknowledge110202')
      AND NOT EXISTS (SELECT 1 FROM spawnentry WHERE spawngroupID=110202 AND npcID<>202449)
      AND NOT EXISTS (SELECT 1 FROM spawn2 s WHERE s.id=148687 AND NOT (""" + SPOT + "))"
    active = " FROM parallax_server WHERE id=1 AND hotzones=1"
    statements = [
        ("INSERT INTO hotzones_assert SELECT " + safe, ()),
        ("INSERT IGNORE INTO npc_types (id,name,lastname,level,race,class,bodytype,hp,texture,size,findable) "
         "SELECT 202449,'Franklin_Teek','Hot Zones',80,1,1,1,7200,12,6,1" + active, ()),
        ("INSERT IGNORE INTO spawngroup (id,name) SELECT 110202,'poknowledge110202'" + active, ()),
        ("INSERT IGNORE INTO spawnentry (spawngroupID,npcID,chance) SELECT 110202,202449,100" + active, ()),
        ("DELETE s FROM spawn2 s WHERE " + SPOT, ()),
        ("INSERT INTO spawn2 (id,spawngroupID,zone,version,x,y,z,heading,respawntime,min_expansion,max_expansion) "
         "SELECT 148687,110202,'poknowledge',0,1252,-346,-125,182,640,-1,-1" + active, ()),
    ]
    # Check the effective count inside the same transaction so an unrelated duplicate rolls back.
    statements.append(("INSERT INTO hotzones_assert SELECT result IN (JSON_ARRAY(0,0,0),JSON_ARRAY(1,1,1)) "
                       "FROM (" + CHECK + ") checked", ()))
    sql.transaction(statements)


def publish(sql, read, now):
    import json
    from parallax_eqemu.hotzones_engine import _instant
    current = bulletin(read)
    if current is not None:
        current["era"] = read["era"]
    prior = sql.execute("SELECT JSON_OBJECT('ids',JSON_EXTRACT(last_ids,'$')) FROM parallax_hotzones_bulletin WHERE id=1")
    previous = prior[0]["ids"] if prior else None
    message = change(previous, current)
    ids = [number for number, _ in current["zones"]] if current is not None else previous
    observed = read["effective"].get("observed_at_utc")
    expires = int(_instant(observed).timestamp()) + 180 if observed else 0
    statements = [
        ("INSERT INTO parallax_hotzones_bulletin (id,payload,last_ids,observed_until) VALUES (1,?,?,?) "
         "ON DUPLICATE KEY UPDATE payload=VALUES(payload),last_ids=VALUES(last_ids),observed_until=VALUES(observed_until)",
         (json.dumps(current) if current is not None else None, json.dumps(ids) if ids is not None else None, expires)),
        ("DELETE FROM parallax_hotzones_announcements WHERE expires<=?", (int(now.timestamp()),)),
    ]
    if message:
        statements.append(("INSERT INTO parallax_hotzones_announcements (message,expires) VALUES (?,?)",
                           (message, int(now.timestamp()) + 60)))
    sql.transaction(statements)


FILES = {
    "quests/poknowledge/Franklin_Teek.lua": "Franklin_Teek.lua",
    "quests/global/encounters/parallax_teek_events.lua": "teek_events.lua",
    "lua_modules/parallax_teek.lua": "teek_info.lua",
}


def quests(server):
    from pathlib import Path
    import hashlib
    from parallax_eqemu.hotzones_observer import ASSETS, _atomic_write, _path, _read
    server = Path(server).resolve()
    for name, asset in FILES.items():
        path = _path(server, name)
        current = _read(path)
        wanted = (ASSETS / asset).read_bytes()
        if current == wanted:
            continue
        if current and (asset != "Franklin_Teek.lua" or hashlib.sha256(current).hexdigest() !=
                        "cf3de0a7f4853c4a0b87e4fbbbed76f195557bb01950b516b1737a4a4f44b803"):
            raise ValueError(f"unrecognized hot-zone quest at {path}")
        path.parent.mkdir(exist_ok=True, parents=True)
        _atomic_write(path, wanted, 0o644)

    init = _path(server, "quests/global/script_init.lua")
    block = b"\n-- Franklin Teek (Parallax hot zones)\nif eq.get_zone_id() > 0 then eq.load_encounter('parallax_teek_events') end\n"
    existing = _read(init)
    if block not in existing:
        _atomic_write(init, existing + block, 0o644)


if __name__ == "__main__":
    import argparse
    from parallax_eqemu.hotzones_db import SQL
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("apply", "verify"))
    parser.add_argument("--database", required=True)
    parser.add_argument("--server", required=True)
    args = parser.parse_args()
    sql = SQL(args.database)
    if args.action == "apply":
        sql.raw(SCHEMA)
        quests(args.server)
        reconcile_spawn(sql)
    else:
        raise SystemExit(0 if spawn_ok(sql) else 1)
