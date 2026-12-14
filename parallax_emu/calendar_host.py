"""Fixed local adapters for the public Dais calendar."""

import hashlib
import json
import os
import pwd
import re
import sqlite3
import subprocess
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from parallax_emu import calendar as cal
from parallax_emu import pins, switchctl
from parallax_eqemu import sqlbind
from parallax_eqemu.eradata import events, events_quests, handedits
from parallax_eqemu.hotzones_command import scheduler_zone
from parallax_eqemu.hotzones_db import SQL, Repository
from parallax_eqemu.hotzones_local import PowerLease

SERVER = Path(pins.SERVER_DIR)
PACKAGE = Path(pins.REMOTE_PACKAGE_DIR)
ROOT = Path("/opt/parallax-calendar")


def check_assets():
    try:
        data = events.load()
        cal.require(
            all(data[e.name] for e in events.DEFAULT_CALENDAR) and events_quests.frostfell_files(),
            "Repair missing event rows or quest assets.",
        )
        return cal.digest(data)
    except (OSError, ValueError, KeyError, TypeError):
        raise cal.Refused(
            "Repair the pinned era pack. Standard holiday assets are missing or invalid."
        ) from None


def check_quests(quests, enabled):
    # Both signed v8 quest archives predate the extra PoK goblin dialogue.
    legacy = "281b97be3cb3988f067d115e9ae552c9f8283d2395f699d2d45adab96a56db2f"
    for name, content in events_quests.frostfell_files().items():
        path = quests / name
        if not enabled and not path.exists() and path.parent.is_dir():
            continue
        cal.require(path.is_file(), "Repair missing Frostfell quest files.")
        data = path.read_bytes()
        cal.require(
            data == content.encode()
            or name == events_quests.MODULE_REL
            and hashlib.sha256(data).hexdigest() == legacy,
            "Check modified Frostfell quests.",
        )
    for name, (patch, patched) in events_quests.PATCHES.items():
        path = quests / name
        cal.require(path.is_file(), "Repair missing Halloween quest files.")
        text = path.read_text()
        cal.require(patched(text) or not enabled and patch(text), "Check modified Halloween quests.")


def save_sql(values):
    cal.validate(values)
    statements = []
    for event in events.DEFAULT_CALENDAR:
        row = values["events." + event.name]
        statements.append(
            (
                """INSERT INTO parallax_events(name,flag,mode,start_md,end_md) VALUES(?,?,?,?,?)
            ON DUPLICATE KEY UPDATE mode=VALUES(mode),start_md=VALUES(start_md),end_md=VALUES(end_md)""",
                (event.name, event.flag, row["mode"], row["start"], row["end"]),
            )
        )
    return "\n".join(sqlbind.bind(sql, params) for sql, params in statements)


class Host:
    def __init__(self):
        account = pwd.getpwnam("eqemu")
        self.power = PowerLease(SERVER / "pllx-power.lock", account.pw_uid, account.pw_gid)
        config = json.loads((SERVER / "eqemu_config.json").read_text())["server"]
        self.db = SQL(config["database"]["db"])
        self.world = cal.digest([self.db.database, config["world"]["shortname"]])

    def admin(self, actor):
        user = Repository(self.db).admin_user(actor)
        return user is not None and user["is_admin"] == 1 and user["deleted_at"] is None

    @staticmethod
    def players():
        return switchctl._players()

    def snapshot(self):
        rows = self.db.execute("""SELECT JSON_ARRAY(edition,era,time_zone,dais_buttons,
            IF(EXISTS(SELECT 1 FROM parallax_steps_on WHERE step='events') AND
            NOT EXISTS(SELECT 1 FROM parallax_steps_off WHERE step='events'),1,0))
            FROM parallax_server WHERE id=1""")
        cal.require(len(rows) == 1 and rows[0][0] in pins.EDITION_TEMPLATES, "Public install required.")
        edition, era, zone, buttons, enabled = rows[0]
        zone = scheduler_zone(zone)
        day = datetime.now(ZoneInfo(zone)).strftime("%m-%d")
        values = cal.defaults()
        values["events"] = bool(enabled)
        flags = {}
        edited = handedits.edited("content_flags", ("id",), "enabled", "f")
        for event in events.DEFAULT_CALENDAR:
            key = "events." + event.name
            rows = self.db.execute(
                f"""SELECT JSON_ARRAY(f.enabled,IF({edited},1,0),e.flag,e.start_md,e.end_md,e.mode)
                FROM content_flags f LEFT JOIN parallax_events e ON e.name=? WHERE f.flag_name=?""",
                (event.name, event.flag),
            )
            cal.require(len(rows) == 1, "Repair missing or duplicate standard content flags.")
            on, manual, flag, start, end, mode = rows[0]
            cal.require(flag == event.flag or flag is None and not enabled, "Repair calendar flag ownership.")
            if flag is not None:
                values[key] = dict(mode=mode, start=start, end=end)
            flags[key] = dict(enabled=bool(on), edited=bool(manual))
        snap = dict(
            world=self.world,
            era=era,
            zone=zone,
            buttons=buttons == 1,
            flags=flags,
            values=cal.validate(values),
        )
        snap["revision"] = cal.digest([snap, edition, cal.registry(), check_assets()])
        return dict(snap, day=day)

    def check_install(self, snap):
        enabled = snap["values"]["events"]
        check_quests(SERVER / "quests", enabled)
        if enabled:
            cal.require(
                self.db.raw(events.check_sql(events.load(), rows_only=True)) == [[0]],
                "Repair missing standard event rows before editing the calendar.",
            )

    def check_undo(self):
        # The existing generator checks inventory, banks, corpses and augments.
        result = subprocess.run(
            self.db.command, input=events.held_sql(), capture_output=True, text=True, check=True
        )
        cal.require(not result.stdout.strip(), "Holiday items are still held. Keep the step enabled.")

    def save(self, values):
        self.db.raw("START TRANSACTION;\n" + save_sql(values) + "\nCOMMIT;")

    @staticmethod
    def changes(snap):
        return [
            key[7:]
            for key, flag in snap["flags"].items()
            if not flag["edited"] and cal.active(snap["values"][key], snap["day"]) != flag["enabled"]
        ]

    def apply(self, snap):
        # The calendar day is fixed for the entire guarded flags/log transaction.
        source = sqlbind.bind("SET @calendar_day=?", (snap["day"],))
        self.db.raw(source + "\nSTART TRANSACTION;\n" + events.flags_sql(day="@calendar_day") + "COMMIT;")
        if self.changes(self.snapshot()):
            raise RuntimeError("Flag verification failed")

    @staticmethod
    def console(command):
        return subprocess.run(
            [
                "bash",
                "-c",
                '(sleep 1; printf "%s\\r\\n" "$1"; sleep 2) | timeout 6 nc 127.0.0.1 9000',
                "calendar",
                command,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        ).stdout

    def reload_zones(self, changes):
        zones = set()
        for name in changes:
            event = next(e for e in events.DEFAULT_CALENDAR if e.name == name)
            for (zone,) in self.db.execute(
                "SELECT DISTINCT JSON_ARRAY(zone) FROM spawn2 WHERE FIND_IN_SET(?,content_flags)",
                (event.flag,),
            ):
                cal.require(re.fullmatch(r"[a-zA-Z0-9_]{1,32}", zone), "Invalid event zone.")
                zones.add(zone)
        return sorted(zones)

    def api(self, method, command):
        response = self.console(command)
        payload, _ = json.JSONDecoder().raw_decode(response[response.index("{"):])
        cal.require(isinstance(payload, dict) and payload.get("method") == method and "error" not in payload,
                    "Invalid console acknowledgement.")
        return payload.get("data")

    def reload(self, zones):
        data = self.api("reload", "api reload 6")
        cal.require(isinstance(data, dict) and data.get("message") == "Reloading [Content Flags] globally",
                    "Flag reload not acknowledged.")
        if not zones:
            return
        rows = self.api("get_zone_list", "api get_zone_list")
        cal.require(isinstance(rows, list) and all(isinstance(row, dict) and
                    isinstance(row.get("zone_name"), str) for row in rows), "Invalid running zone list.")
        running = {row["zone_name"] for row in rows}
        for name in zones:
            cal.require(re.fullmatch(r"[a-zA-Z0-9_]{1,32}", name), "Invalid event zone.")
            if name in running and f"Reloading Zone [{name}]" not in self.console("reloadzonequests " + name):
                raise RuntimeError("Zone reload not acknowledged")

    def script(self, name, **env):
        fd = self.power.fd
        result = subprocess.run(
            [
                "bash",
                "-c",
                'exec 9<&"$1" || exit 1; exec bash "$2"',
                "calendar",
                str(fd),
                str(PACKAGE / "remote" / name),
            ],
            pass_fds=(fd,),
            capture_output=True,
            text=True,
            env={**os.environ, **env},
            check=True,
        )
        return result.stdout

    def backup(self):
        output = self.script("backup.sh", CALENDAR_BACKUP="1")
        paths = [line[11:] for line in output.splitlines() if line.startswith("BACKUP_DIR=")]
        cal.require(len(paths) == 1 and Path(paths[0]).is_absolute(), "Verified backup required.")
        return paths[0]

    def restart(self, values, era):
        try:
            self.script(
                "era.sh",
                CALENDAR_VALUES=json.dumps(values),
                CALENDAR_STEP="on" if values["events"] else "off",
                ERA=str(era),
                FORCE="0",
            )
        except subprocess.CalledProcessError as error:
            if error.returncode in (2, 3) and "CALENDAR_ENTER_STOP" not in (error.stdout or "").splitlines():
                raise cal.BeforeMutation("Era preflight refused the change. Refresh the calendar.") from None
            raise
        self.script("verify_era.sh")
        snap = self.snapshot()
        cal.require(snap["values"] == values, "Calendar verification failed.")
        self.check_install(snap)

    def restore(self, path):
        count = self.players()
        stopped = (
            count is None
            and subprocess.run(
                ["pgrep", "-u", "eqemu", "-x", "world|zone"], capture_output=True, check=False
            ).returncode
            == 1
        )
        cal.require(count == 0 or stopped, "Recovery pending. Check server history before restarting.")
        self.script("restore.sh", BACKUP_DIR=path, CALENDAR_BACKUP="1")
        self.script("verify_era.sh")


def unique(pairs):
    cal.require(len(dict(pairs)) == len(pairs), "Repeated calendar field.")
    return dict(pairs)


def dispatch(argv):
    cal.require(
        os.geteuid() == 0 and len(argv) in (3, 5) and argv[0] == "--calendar" and argv[-1] == "--json",
        "Invalid calendar command.",
    )
    action = argv[1]
    if action in ("read", "tick"):
        cal.require(len(argv) == 3, "Unexpected argument.")
    else:
        cal.require(
            action in ("preview", "confirm")
            and len(argv) == 5
            and argv[2] == "--who"
            and re.fullmatch("dais-user-[1-9][0-9]{0,9}", argv[3]),
            "Administrator required.",
        )
        actor = int(argv[3][10:])
        raw = sys.stdin.buffer.read(4097)
        cal.require(len(raw) <= 4096, "Calendar request too large.")
        body = json.loads(raw, object_pairs_hook=unique)
    host = Host()
    store = cal.Store(ROOT)
    calendar = cal.Calendar(store, host)
    try:
        with host.power if action in ("confirm", "tick") else nullcontext():
            if action == "read":
                return calendar.read()
            if action == "tick":
                return calendar.tick()
            if action == "preview":
                return calendar.preview(actor, body)
            cal.require(
                type(body) is dict
                and set(body) == {"token"}
                and type(body["token"]) is str
                and re.fullmatch("[a-f0-9]{32}", body["token"]),
                "Invalid preview token.",
            )
            return calendar.confirm(actor, body["token"])
    finally:
        store.db.close()


def main(argv):
    try:
        reply = dispatch(argv)
    except cal.Refused as error:
        print(json.dumps(dict(result="refused", message=str(error))))
        return 2
    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        TypeError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ):
        print(
            json.dumps(
                dict(result="failed", message="Read the calendar and check its pending work before retrying.")
            )
        )
        return 1
    print(json.dumps(reply))
    return 0
