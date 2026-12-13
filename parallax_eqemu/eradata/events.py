"""Holiday events, each behind its own switch and on/off by date (owner 2026-11-14, Q5/Q6; plan
docs/superpowers/plans/2026-11-14-events-and-ornament-switches-plan.md section 1).

An era step plus the Dais calendar:
- The calendar `parallax_events` holds one row per event: content flag, window (MM-DD to MM-DD; it may wrap the year
  end) and mode (auto = inside the window, on, off). Defaults are inserted once; `events set` changes them (the Dais calls
  the same CLI), and later runs keep the changes.
- Each event's rows come from vanilla .72 (events_data/<event>.json, made by deploy/events_extract.py): spawn2 points
  that name the flag, their spawngroups, entries, NPCs, merchant lists, loot chains, grids, and the items ours lacks.
  Ours has the three flags but none of these rows. A row goes in once, under a key that was free, and is recorded in
  parallax_events_added; only undo takes it out again. The rows are always present: the content flag decides whether
  EQEmu loads them.
- `content_flags.enabled` follows the calendar (flags_sql). The value before the step first wrote it is kept in
  parallax_events_originals; every change is logged in parallax_events_log; a Dais hand edit of a flag wins.
- The Dais requests the guarded flag update daily. For events that changed,
  the helper repops through world's console (`api reload 6` = content flags everywhere, then `reloadzonequests <zone>`,
  which repops while HotReload:QuestsRepopWithReload is on).
"""

from datetime import date
import json
import os
import re
import sys
from dataclasses import dataclass

from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import handedits

DATA_DIR = os.path.join(os.path.dirname(__file__), "events_data")
STEP = "events"
MODES = ("auto", "on", "off")
KEYS = ("k1", "k2", "k3")


@dataclass(frozen=True)
class Event:
    name: str
    flag: str
    start: str      # MM-DD
    end: str        # MM-DD
    mode: str = "auto"


DEFAULT_CALENDAR = (Event("halloween", "peq_halloween", "10-15", "11-07"),
                    Event("frostfell", "frostfell", "12-01", "01-06"),
                    Event("anniversary", "eq_anniversary", "03-16", "04-15"))

# tables an event's rows may hold, parents first, with their key columns (deletes run in reverse)
ROW_KEYS = {"items": ("id",), "npc_types": ("id",), "loottable": ("id",),
            "loottable_entries": ("loottable_id", "lootdrop_id"), "lootdrop": ("id",),
            "lootdrop_entries": ("lootdrop_id", "item_id"), "merchantlist": ("merchantid", "slot"),
            "grid": ("zoneid", "id"), "grid_entries": ("gridid", "zoneid", "number"), "spawngroup": ("id",),
            "spawnentry": ("spawngroupID", "npcID"), "spawn2": ("id",),
            # Frostfell tasks (frostfell_tasks.py; 2026-11-20): ours, not vanilla's; added to the frostfell block
            "tasks": ("id",), "task_activities": ("taskid", "activityid")}

_MD = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")


@dataclass(frozen=True)
class Setting:
    """One event knob in parallax_event_settings (owner 2026-11-20): the event scripts read it when they run (no
    restart), `events-set --host H <event> name=value` writes it, the Dais shows `settings-json`. kind "int" takes
    low..high, kind "onoff" takes on|off."""
    default: str
    kind: str
    low: int = 0
    high: int = 0
    text: str = ""


SETTINGS = {
    ("frostfell", "goblin_drop_pct"): Setting("25", "int", 0, 100,
                                              "Chance (percent) that a Frostfell goblin carries a stolen gift box"),
    ("frostfell", "daily_gift"): Setting("on", "onoff", text="Santug Claugg hands out one gift box per character a day"),
}


def _setting_value(event: str, name: str, value: str) -> str:
    setting = SETTINGS.get((event, name))
    if setting is None:
        known = ", ".join(n for e, n in SETTINGS if e == event) or "none"
        raise ValueError(f"unknown setting {name!r} for {event} (known: {known})")
    if setting.kind == "onoff":
        if value not in ("on", "off"):
            raise ValueError(f"{name} takes on|off, not {value!r}")
        return value
    if not re.fullmatch(r"-?[0-9]+", value) or not setting.low <= int(value) <= setting.high:
        raise ValueError(f"{name} takes a whole number {setting.low}..{setting.high}, not {value!r}")
    return str(int(value))


def settings_defaults_sql() -> str:
    """The defaults, added once; a value set since is kept (INSERT IGNORE)."""
    return "".join(f"INSERT IGNORE INTO parallax_event_settings (event, name, value) VALUES ('{event}', '{name}', "
                   f"'{setting.default}');\n" for (event, name), setting in SETTINGS.items())


def settings_json() -> str:
    return json.dumps([{"event": event, "name": name, "default": s.default, "kind": s.kind, "low": s.low,
                        "high": s.high, "text": s.text} for (event, name), s in SETTINGS.items()], indent=1) + "\n"


def valid_day(value):
    if not isinstance(value, str) or not _MD.fullmatch(value):
        return False
    try:
        date.fromisoformat('2000-' + value)
        return True
    except ValueError:
        return False


def in_window(today: str, start: str, end: str) -> bool:
    """MM-DD strings; a window whose start is after its end wraps the year end."""
    return start <= today <= end if start <= end else (today >= start or today <= end)


def window_sql(alias: str = "e", day=None) -> str:
    from parallax_eqemu.timezone import calendar_day_sql
    if day not in (None, '@calendar_day'):
        raise ValueError('invalid calendar clock')
    today = day or calendar_day_sql(os.environ.get("PARALLAX_TIME_ZONE") or None)
    return (f"(({alias}.start_md <= {alias}.end_md AND {today} BETWEEN {alias}.start_md AND {alias}.end_md) OR "
            f"({alias}.start_md > {alias}.end_md AND ({today} >= {alias}.start_md OR {today} <= {alias}.end_md)))")


def state_sql(alias: str = "e", day=None) -> str:
    """1 when the event should be on now."""
    return f"IF({alias}.mode = 'on' OR ({alias}.mode = 'auto' AND {window_sql(alias, day)}), 1, 0)"


def load(directory: str = DATA_DIR) -> dict:
    """event name -> {table: {"columns": [...], "rows": [[...]]}}."""
    data = {}
    for event in DEFAULT_CALENDAR[:3]:
        with open(os.path.join(directory, f"{event.name}.json")) as handle:
            block = json.load(handle)
        if block.get("flag") != event.flag or block.get("event") != event.name:
            raise ValueError(f"{event.name}.json: flag {block.get('flag')!r} is not {event.flag!r}")
        if not set(block["tables"]) <= set(ROW_KEYS):
            raise ValueError(f"{event.name}.json: unknown table(s) {sorted(set(block['tables']) - set(ROW_KEYS))}")
        data[event.name] = block["tables"]
    from parallax_eqemu.eradata import frostfell_spawns, frostfell_tasks   # ours (owner GO 2026-11-20)
    data["frostfell"].update(frostfell_tasks.tables())
    extra_path = os.path.join(directory, "frostfell_extra.json")
    more = frostfell_spawns.load(extra_path) if os.path.exists(extra_path) else {}
    for table, extra in more.items():                                    # more goblins, a classic-Freeport Santug
        mine = data["frostfell"][table]
        if extra["columns"] != mine["columns"]:
            raise ValueError(f"frostfell_extra.json: {table} columns differ from frostfell.json")
        mine["rows"] = mine["rows"] + extra["rows"]
    return data


def _calendar_sql(calendar=DEFAULT_CALENDAR[:3]) -> list[str]:
    values = ", ".join(f"('{e.name}', '{e.flag}', '{e.start}', '{e.end}', '{e.mode}')" for e in calendar)
    return [f"INSERT IGNORE INTO parallax_events (name, flag, start_md, end_md, mode) VALUES {values};"]


def _key(table: str, columns: list, row: list) -> list[int]:
    return [int(row[columns.index(column)]) for column in ROW_KEYS[table]]


def _padded(key: list[int]) -> str:
    return ", ".join(str(v) for v in key + [0] * (len(KEYS) - len(key)))


def _free(table: str, key: list[int]) -> str:
    return " AND ".join(f"x.`{column}` = {v}" for column, v in zip(ROW_KEYS[table], key))


def _rows_sql(tables: dict, added_table="parallax_events_added") -> list[str]:
    """Each row: recorded by key while the key is free, then inserted if recorded (so a rerun or a row of ours with
    the same key is never touched)."""
    lines = []
    for table in ROW_KEYS:
        if table not in tables:
            continue
        columns = tables[table]["columns"]
        names = ", ".join(f"`{column}`" for column in columns)
        for row in tables[table]["rows"]:
            key = _key(table, columns, row)
            recorded = " AND ".join(f"a.{k} = {v}" for k, v in zip(KEYS, _padded(key).split(", ")))
            lines.append(f"INSERT IGNORE INTO {added_table} (table_name, {', '.join(KEYS)}) SELECT '{table}', "
                         f"{_padded(key)} FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM {table} x WHERE "
                         f"{_free(table, key)});")
            lines.append(f"INSERT IGNORE INTO {table} ({names}) SELECT {', '.join(sqlsafe.value(v) for v in row)} "
                         f"FROM DUAL WHERE EXISTS (SELECT 1 FROM {added_table} a WHERE a.table_name = "
                         f"'{table}' AND {recorded});")
    return lines


_FLAG_GUARD = handedits.guard("content_flags", ("id",), "enabled", "f")


def calendar_scope_sql(alias="e") -> str:
    pairs = ", ".join(f"('{e.name}', '{e.flag}')" for e in DEFAULT_CALENDAR)
    return (f"({alias}.name,{alias}.flag) IN ({pairs}) AND "
            "EXISTS(SELECT 1 FROM parallax_steps_on own WHERE own.step='events') AND "
            "NOT EXISTS(SELECT 1 FROM parallax_steps_off off WHERE off.step='events')")


def flags_sql(day=None) -> str:
    """content_flags.enabled from the calendar: the value before the step is kept once; each change is logged."""
    return "\n".join([
        "INSERT IGNORE INTO parallax_events_originals (flag_name, original) SELECT f.flag_name, f.enabled "
        f"FROM content_flags f JOIN parallax_events e ON e.flag = f.flag_name WHERE {calendar_scope_sql()};",
        f"INSERT INTO parallax_events_log (at, name, flag, enabled, why) SELECT NOW(), e.name, e.flag, {state_sql(day=day)}, "
        f"CONCAT(e.mode, ' ', e.start_md, '..', e.end_md) FROM parallax_events e JOIN content_flags f ON "
        f"f.flag_name = e.flag WHERE f.enabled <> {state_sql(day=day)} AND {calendar_scope_sql()}{_FLAG_GUARD};",
        f"UPDATE content_flags f JOIN parallax_events e ON e.flag = f.flag_name SET f.enabled = {state_sql(day=day)} "
        f"WHERE f.enabled <> {state_sql(day=day)} AND {calendar_scope_sql()}{_FLAG_GUARD};",
    ]) + "\n"


CHUNK = 500


def _keys_sql(data: dict, keys_table="parallax_events_keys") -> list[str]:
    """The data's keys, reloaded every run, for check_sql (one join per table, not one term per row)."""
    keys = []
    for tables in data.values():
        for table in ROW_KEYS:
            if table in tables:
                columns = tables[table]["columns"]
                keys += [(table, _padded(_key(table, columns, row))) for row in tables[table]["rows"]]
    lines = [f"DELETE FROM {keys_table};"]
    for start in range(0, len(keys), CHUNK):
        values = ", ".join(f"('{table}', {key})" for table, key in keys[start:start + CHUNK])
        lines.append(f"INSERT IGNORE INTO {keys_table} (table_name, k1, k2, k3) VALUES {values};")
    return lines


def apply_sql(data: dict) -> str:
    from parallax_eqemu.eradata import frostfell_spawns
    lines = _calendar_sql() + _keys_sql(data)
    for name in data:
        lines += _rows_sql(data[name])
    hidden = frostfell_spawns.hidden_sql() if "frostfell" in data else ""       # the PoK goblins (owner 2026-11-29)
    return "\n".join(lines) + "\n" + hidden + settings_defaults_sql() + flags_sql()


def restore_sql() -> str:
    """Nothing to put back before the pack each run: the rows stay (added once), the flags are the calendar's."""
    return ""


def check_sql(data: dict, *, rows_only=False) -> str:
    """One count of problems (must be 0): the key list not loaded, a vanilla row whose key is not in ours, or a flag
    that is not the calendar's (a hand-edited flag is in place by definition)."""
    total = sum(len(tables[t]["rows"]) for tables in data.values() for t in tables if t in ROW_KEYS)
    parts = [f"((SELECT COUNT(*) FROM parallax_events_keys) <> {total})"]
    for table, columns in ROW_KEYS.items():
        match = " AND ".join(f"x.`{column}` = k.{key}" for column, key in zip(columns, KEYS))
        parts.append(f"(SELECT COUNT(*) FROM parallax_events_keys k WHERE k.table_name = '{table}' AND NOT EXISTS "
                     f"(SELECT 1 FROM {table} x WHERE {match}))")
    if rows_only:
        return "SELECT JSON_ARRAY(" + " + ".join(parts) + ");"
    edited = handedits.edited("content_flags", ("id",), "enabled", "f")
    parts.append(f"(SELECT COUNT(*) FROM parallax_events e LEFT JOIN content_flags f ON f.flag_name = e.flag "
                 f"WHERE e.name IN ('halloween', 'frostfell', 'anniversary') AND (f.id IS NULL OR (f.enabled <> {state_sql()} AND NOT {edited})))")
    return "SELECT /* events-check */ " + " + ".join(parts) + ";\n"


def status_sql() -> str:
    """Read-only: name, flag, mode, window, enabled now, should be on."""
    return ("SELECT /* events-status */ e.name, e.flag, e.mode, CONCAT(e.start_md, '..', e.end_md), COALESCE(f.enabled, 'missing'), "
            f"{state_sql()} FROM parallax_events e LEFT JOIN content_flags f ON f.flag_name = e.flag WHERE {calendar_scope_sql()} ORDER BY e.name;\n")


def tick_sql() -> str:
    """The timer's run: the flags, then the zones whose spawns name a flag that changed in this run (one per line)."""
    return ("SET @events_tick = NOW();\n" + flags_sql()
            + "SELECT DISTINCT s.zone FROM spawn2 s JOIN parallax_events_log l ON l.at >= @events_tick AND "
              "FIND_IN_SET(l.flag, s.content_flags) ORDER BY s.zone;\n")


def held_sql(added_table="parallax_events_added") -> str:
    """(item, where, owner id, count) for every item this step added that a character, shared bank or corpse holds
    (also as an augment); undo refuses while any row comes back (spec B's and the tradeskills step's holders)."""
    from parallax_eqemu.eradata import tradeskills
    parts = []
    for table, alias, owner, augments in tradeskills._HOLDERS:
        slots = ", ".join([f"{alias}.item_id"] + [f"{alias}.{column}" for column in augments])
        parts.append(f"SELECT r.k1, '{table}', {alias}.{owner}, COUNT(*) FROM {added_table} r "
                     f"JOIN {table} {alias} ON r.k1 IN ({slots}) WHERE r.table_name = 'items' "
                     f"GROUP BY r.k1, {alias}.{owner}")
    return "SELECT /* events-held */ * FROM (" + " UNION ALL ".join(parts) + ") held;\n"


def _undo_rows_sql(added_table="parallax_events_added") -> list[str]:
    """Remove only one ledger's rows, preserving the existing hand-edit guard."""
    lines = []
    for table in reversed(list(ROW_KEYS)):
        keys = ROW_KEYS[table]
        on = " AND ".join(f"a.{k} = t.`{column}`" for k, column in zip(KEYS, keys))
        edit = " AND ".join(f"h.{k} = t.`{column}`" for k, column in zip(KEYS, keys))
        lines.append(f"DELETE t FROM {table} t JOIN {added_table} a ON a.table_name = '{table}' AND {on} "
                     f"WHERE NOT EXISTS (SELECT 1 FROM {handedits.ACTIVE} h WHERE h.table_name = '{table}' "
                     f"AND {edit});")
    return lines


def undo_sql() -> str:
    lines = _undo_rows_sql()
    flags = ", ".join(sqlsafe.value(e.flag) for e in DEFAULT_CALENDAR[:3])
    lines += [f"UPDATE content_flags f JOIN parallax_events_originals o ON o.flag_name = f.flag_name "
              f"SET f.enabled = o.original WHERE f.flag_name IN ({flags}){_FLAG_GUARD};",
              f"DELETE FROM parallax_events_originals WHERE flag_name IN ({flags});",
              "DELETE FROM parallax_events_added;",
              "DELETE FROM parallax_events_keys;",
              f"INSERT IGNORE INTO parallax_steps_off (step) VALUES ('{STEP}');"]
    return "\n".join(lines) + "\n"


def set_sql(spec: str) -> str:
    """`<event> mode=auto|on|off from=MM-DD to=MM-DD` (calendar) and/or `name=value` for the event's settings
    (SETTINGS, checked here) -> one UPDATE of the calendar and/or one upsert per setting."""
    words = spec.split()
    names = {e.name for e in DEFAULT_CALENDAR}
    if not words or words[0] not in names:
        raise ValueError(f"first word must be an event ({', '.join(sorted(names))})")
    event, sets, knobs = words[0], [], []
    for word in words[1:]:
        field, _, value = word.partition("=")
        if field == "mode" and value in MODES:
            sets.append(f"mode = '{value}'")
        elif field in ("from", "to") and valid_day(value):
            sets.append(f"{'start_md' if field == 'from' else 'end_md'} = '{value}'")
        elif field in ("mode", "from", "to"):
            raise ValueError(f"bad setting {word!r} (mode=auto|on|off, from=MM-DD, to=MM-DD)")
        elif re.fullmatch(r"[a-z_]+", field) and value:
            knobs.append(f"INSERT INTO parallax_event_settings (event, name, value) VALUES ('{event}', '{field}', "
                         f"'{_setting_value(event, field, value)}') ON DUPLICATE KEY UPDATE value = VALUES(value);")
        else:
            raise ValueError(f"bad setting {word!r}")
    if not sets and not knobs:
        raise ValueError("nothing to set")
    calendar = [f"UPDATE parallax_events SET {', '.join(sets)} WHERE name = '{event}';"] if sets else []
    return "\n".join(calendar + knobs) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else DATA_DIR
        commands = {"restore-sql": restore_sql, "undo-sql": undo_sql, "status-sql": status_sql,
                    "held-sql": held_sql, "tick-sql": tick_sql, "flags-sql": flags_sql,
                    "apply-sql": lambda: apply_sql(load(directory)),
                    "check-sql": lambda: check_sql(load(directory)),
                    "settings-json": settings_json, "settings-defaults-sql": settings_defaults_sql,
                    "set-sql": lambda: set_sql(" ".join(w for w in rest if w != "--dir" and w != directory))}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.events restore-sql | apply-sql | check-sql | undo-sql | "
                  "status-sql | held-sql | tick-sql | flags-sql | set-sql <event> [mode=..] [from=MM-DD] [to=MM-DD] "
                  "[--dir D]", file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"events {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
