"""Bounded integer rules, read from the installed registry and reloaded in place."""
import json
from pathlib import Path
import pwd
import re
import subprocess

from parallax_eqemu.rule_capabilities import ENGINE_SWITCHES
from parallax_eqemu.hotzones_db import DatabaseUnavailable, Repository, SQL
from parallax_eqemu.hotzones_local import PowerLease, WorldAPI, WorldListener
from parallax_eqemu.dais_identity import dais_parent as trusted

SERVER = Path("/home/eqemu/server")
REGISTRY = Path(__file__).parent / "eradata/switches.json"
UNAVAILABLE = (DatabaseUnavailable, ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError)


def registry():
    result = {}
    for row in json.loads(REGISTRY.read_text())["numbers"]:
        key = row["id"]
        if (not re.fullmatch(r"[a-z0-9_]{1,40}\.[a-z0-9_]{1,40}", key) or key in result
                or not re.fullmatch(r"[A-Za-z0-9_]+:[A-Za-z0-9_]+", row["rule"])
                or row["kind"] != "bounded-number" or row["impact"] != "rules-reload"
                or row["era"] is not None or not row["unit"] or not row["capability"]
                or not all(type(row[k]) is int for k in ("min", "max", "default"))
                or not 0 <= row["min"] <= row["default"] <= row["max"] <= 2**31-1):
            raise ValueError("Invalid numeric rule definition.")
        result[key] = row
    return result


def integer(row, text):
    if isinstance(text, str) and re.fullmatch(r"0|[1-9][0-9]{0,9}", text):
        value = int(text)
        if row["min"] <= value <= row["max"]:
            return value
    raise ValueError("Choose a whole number within the displayed range.")


def database():
    name = json.loads((SERVER / "eqemu_config.json").read_text())["server"]["database"]["db"]
    return SQL(name)


def build():
    return (SERVER / "PARALLAX_BUILD").read_text().strip()


def lease():
    user = pwd.getpwnam("eqemu")
    return PowerLease(SERVER / "pllx-power.lock", user.pw_uid, user.pw_gid)


def world():
    listener = WorldListener(SERVER, SERVER / "bin/world", pwd.getpwnam("eqemu").pw_uid, 9000)
    return WorldAPI(9000, listener, server_dir=SERVER)


def stored(db, rule):
    rows = db.execute("SELECT JSON_ARRAY(rule_value) FROM rule_values WHERE ruleset_id=1 AND rule_name=?", (rule,))
    if not rows:
        return None
    if len(rows) != 1 or not re.fullmatch(r"-?(0|[1-9][0-9]{0,17})", str(rows[0][0])):
        raise ValueError("Unreadable rule value.")
    return int(rows[0][0])


def snapshot(db, row):
    saved = stored(db, row["rule"])
    effective = row["default"] if saved is None else max(row["min"], min(saved, row["max"]))
    return {k: v for k, v in row.items() if k not in ("rule", "capability")} | dict(
        saved=saved, effective=effective, observed=saved)


def read(db, engine):
    supported = ENGINE_SWITCHES.get(engine, ())
    return [snapshot(db, row) for row in registry().values() if row["capability"] in supported]


def policy():
    try:
        return read(database(), build())
    except UNAVAILABLE:
        # Older installs or an unreadable rule must never expose a write action.
        return []


def write(db, rule, previous, value):
    if previous is None:
        db.execute("INSERT INTO rule_values(ruleset_id,rule_name,rule_value) VALUES(1,?,?)", (rule, str(value)))
    else:
        db.execute("UPDATE rule_values SET rule_value=? WHERE ruleset_id=1 AND rule_name=? AND BINARY rule_value=?",
                   (str(value), rule, str(previous)))
    if stored(db, rule) != value:
        raise ValueError("The rule changed during confirmation.")


def change(args, finish, refused, players, buttons, token):
    subject = "setting:" + args.setting
    entry = dict(id=subject, state=args.value, dry_run=args.dry_run, children=[], restart=False, would_run="")
    writing = False
    try:
        row = registry()[args.setting]
        value = integer(row, args.value)
        if not trusted() or not re.fullmatch(r"dais-user-[1-9][0-9]{0,9}", args.who or ""):
            return refused(subject, args.value, "A local Dais administrator is required.")
        with lease():
            engine = build()
            if row["capability"] not in ENGINE_SWITCHES.get(engine, ()):
                return refused(subject, args.value, "This engine does not support that rule.")
            db = database()
            user = Repository(db).admin_user(int(args.who[10:]))
            if not user or user["is_admin"] != 1 or user["deleted_at"] is not None or not buttons():
                return refused(subject, args.value, "Check administrator access and Dais buttons.")
            before = snapshot(db, row)
            revision = json.dumps([engine, db.database, args.who, row, before], sort_keys=True)
            expected = token(subject, args.value, revision)
            if not args.dry_run and args.confirm != expected:
                return refused(subject, args.value, "The rule or preview changed. Preview again.")
            if players() != 0:
                return refused(subject, args.value, "A known zero player count is required.")
            message = (f"{row['label']} from {before['effective']} to {value} {row['unit']}. "
                       "Reload rules in all zones without a restart.")
            entry["would_run"] = message
            if args.dry_run:
                return finish(dict(entry, result="dry-run", message=message, confirm=expected), 0)
            writing = True
            write(db, row["rule"], before["saved"], value)
            if not world().reload_rules():
                return finish(dict(entry, result="failed", message="Saved in the database. Rules reload was not "
                                   "acknowledged. Preview and confirm the same value to retry."), 1)
            return finish(dict(entry, result="ok",
                               message=f"{row['label']} saved at {value} {row['unit']}. Rules reload queued."), 0)
    except UNAVAILABLE:
        if writing:
            return finish(dict(entry, result="failed", message="Could not verify the write or reload. "
                               "Refresh the rule and preview again."), 1)
        return refused(subject, args.value, "Rule unavailable. Check the value, server and power lock.")
