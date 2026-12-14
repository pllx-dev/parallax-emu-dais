"""One bounded, revision-bound draft for the standard events calendar."""

import hashlib
import json
import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from parallax_eqemu.eradata import events, switchreg


class Refused(ValueError):
    """Safe operator-facing refusal."""


class BeforeMutation(Refused):
    """Era preflight refused the operation before stopping or writing."""


def require(ok, message):
    if not ok:
        raise Refused(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def defaults():
    return {
        "events": False,
        **{"events." + e.name: dict(mode=e.mode, start=e.start, end=e.end) for e in events.DEFAULT_CALENDAR},
    }


def registry():
    rows = {n["id"]: n for n in switchreg.load()}
    result = {}
    for key in defaults():
        node = rows[key]
        parent = key == "events"
        require(
            node["state_source"] == ("step:events" if parent else "event:" + key[7:])
            and node["parent"] == (None if parent else "events"),
            "Repair the events registry.",
        )
        result[key] = dict(
            label=node["label"],
            source=node["state_source"],
            choices=[False, True] if parent else list(events.MODES),
            window=None if parent else dict(start="MM-DD", end="MM-DD"),
        )
    return result


def validate(values):
    require(
        type(values) is dict and values.keys() == defaults().keys() and type(values["events"]) is bool,
        "Select the standard calendar only.",
    )
    for key, row in values.items():
        if key == "events":
            continue
        require(
            type(row) is dict and set(row) == {"mode", "start", "end"} and row["mode"] in events.MODES,
            "Choose auto, on or off.",
        )
        for value in (row["start"], row["end"]):
            require(events.valid_day(value), "Enter a real month and day in MM-DD format.")
    return values


def active(row, day):
    return row["mode"] == "on" or row["mode"] == "auto" and events.in_window(day, row["start"], row["end"])


def next_change(row, today):
    if row["mode"] != "auto":
        return None
    current = active(row, today.strftime("%m-%d"))
    # Eight years covers a skipped leap day at a century boundary.
    for year in range(today.year, today.year + 9):
        candidates = set()
        for key in ("start", "end"):
            md = row[key]
            try:
                day = date.fromisoformat(f"{year}-{md}")
            except ValueError:
                day = date(year, 3, 1) if key == "start" else date(year, 2, 28)
            candidates.add(day + timedelta(days=int(key == "end")))
        for day in sorted(candidates):
            if day > today and active(row, day.strftime("%m-%d")) != current:
                return day.isoformat()
    return None


def due_day(now, zone):
    local = now.astimezone(ZoneInfo(zone))
    return (local.date() - timedelta(days=int(local.hour < 3))).isoformat()


class Store:
    """Root-only persistent SQLite state outside the game database and its restores."""

    def __init__(self, root):
        root.mkdir(mode=0o700, exist_ok=True)
        info = root.lstat()
        require(
            root.is_dir()
            and not root.is_symlink()
            and info.st_uid == os.geteuid()
            and not info.st_mode & 0o077,
            "Calendar journal permissions need repair.",
        )
        self.db = sqlite3.connect(root / "calendar.db", timeout=3)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS state(world TEXT PRIMARY KEY, body TEXT);
            CREATE TABLE IF NOT EXISTS previews(actor INTEGER PRIMARY KEY, token TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS audit(at INTEGER, world TEXT, actor TEXT, phase TEXT, body TEXT);
        """)

    def issue(self, actor, body):
        token = secrets.token_hex(16)
        with self.db:
            self.db.execute("REPLACE INTO previews VALUES(?,?,?)", (actor, digest(token), json.dumps(body)))
        return token

    def consume(self, actor, token):
        with self.db:
            row = self.db.execute(
                "DELETE FROM previews WHERE actor=? AND token=? RETURNING body", (actor, digest(token))
            ).fetchone()
        require(row, "Preview expired or already used.")
        return json.loads(row[0])

    def load(self, world):
        row = self.db.execute("SELECT body FROM state WHERE world=?", (world,)).fetchone()
        return json.loads(row[0]) if row else {}

    def record(self, world, actor, phase, state):
        body = json.dumps(state)
        with self.db:
            self.db.execute("REPLACE INTO state VALUES(?,?)", (world, body))
            self.db.execute("INSERT INTO audit VALUES(unixepoch(),?,?,?,?)", (world, actor, phase, body))


class Calendar:
    def __init__(self, store, host, clock=lambda: datetime.now(timezone.utc)):
        self.store, self.host, self.clock = store, host, clock

    def read(self):
        snap = self.host.snapshot()
        state = self.store.load(snap["world"])
        self.host.check_install(snap)
        today = self.clock().astimezone(ZoneInfo(snap["zone"])).date()
        return dict(
            result="ok",
            registry=registry(),
            values=snap["values"],
            revision=snap["revision"],
            flags=snap["flags"],
            zone=snap["zone"],
            buttons=snap["buttons"],
            pending=state.get("pending", []),
            last=state.get("last"),
            phase=state.get("phase", "idle"),
            next={k: next_change(v, today) for k, v in snap["values"].items() if k != "events"},
        )

    def gate(self, actor, body):
        require(type(body) is dict and set(body) == {"values", "revision"}, "Invalid calendar draft.")
        values = validate(body["values"])
        snap = self.host.snapshot()
        require(
            snap["buttons"] and self.host.admin(actor), "Local administrator and enabled buttons required."
        )
        require(snap["revision"] == body["revision"], "The server changed. Refresh and preview again.")
        require(
            self.store.load(snap["world"]).get("phase") not in ("restart", "recovery"),
            "Inspect the previous calendar restart before editing.",
        )
        self.host.check_install(snap)
        require(self.host.players() == 0, "Known zero players required.")
        if snap["values"]["events"] and not values["events"]:
            self.host.check_undo()
        return snap

    def preview(self, actor, body):
        snap = self.gate(actor, body)
        expires = int(self.clock().timestamp()) + 300
        token = self.store.issue(actor, dict(body=body, expires=expires))
        restart = snap["values"]["events"] != body["values"]["events"]
        today = self.clock().astimezone(ZoneInfo(snap["zone"])).date()
        return dict(
            result="preview",
            token=token,
            expires=expires,
            restart=restart,
            before=snap["values"],
            after=body["values"],
            next={k: next_change(v, today) for k, v in body["values"].items() if k != "events"},
            message="Back up and restart once to change the events step."
            if restart
            else "Save the calendar and reload changed flags and affected running zones.",
        )

    def confirm(self, actor, token):
        draft = self.store.consume(actor, token)
        require(self.clock().timestamp() < draft["expires"], "Preview expired.")
        body = draft["body"]
        snap = self.gate(actor, body)
        values = body["values"]
        world = snap["world"]
        state = self.store.load(world)
        state.update(phase="saving", before=snap["values"], after=values)
        if values["events"] != snap["values"]["events"]:
            backup = self.host.backup()
            self.gate(actor, body)
            state.update(phase="restart", backup=backup)
            self.store.record(world, actor, "restart", state)
            try:
                self.host.restart(values, snap["era"])
            except BeforeMutation:
                state["phase"] = "refused"
                self.store.record(world, actor, "refused", state)
                raise
            except Exception:  # Roll back any exception after entering the mutation phase.
                state["phase"] = "recovery"
                self.store.record(world, actor, "recovery", state)
                self.host.restore(backup)
                state["phase"] = "restored"
                self.store.record(world, actor, "restored", state)
                raise Refused("Era change failed. The paired backup was restored.") from None
        else:
            self.store.record(world, actor, "saving", state)
            self.host.save(values)
        state.update(phase="queued", due=None)
        self.store.record(world, actor, "queued", state)
        if not values["events"]:
            state.update(phase="disabled")
            self.store.record(world, actor, "disabled", state)
            return dict(result="ok", message="Calendar saved. Events are off.")
        return self.tick(actor)

    def tick(self, actor="scheduler"):
        snap = self.host.snapshot()
        world = snap["world"]
        state = self.store.load(world)
        due = [due_day(self.clock(), snap["zone"]), snap["revision"]]
        if (
            not snap["values"]["events"]
            or state.get("phase") in ("restart", "recovery")
            or state.get("due") == due
            and state.get("phase") == "ok"
        ):
            return dict(result="idle")
        if not snap["buttons"] or self.host.players() != 0:
            if state.get("phase") != "waiting":
                state["phase"] = "waiting"
                self.store.record(world, actor, "waiting", state)
            return dict(result="pending", message="Waiting for enabled buttons and known zero players.")
        self.host.check_install(snap)
        changes = self.host.changes(snap)
        pending = sorted(set(state.get("pending", [])) | set(changes))
        # Keep the pre-write zone set even if spawns move before a retry.
        zones = sorted(set(state.get("pending_zones", [])) | set(self.host.reload_zones(pending)))
        state.update(phase="reload", pending=pending, pending_zones=zones)
        self.store.record(world, actor, "reload", state)
        if changes:
            self.host.apply(snap)
            due[1] = self.host.snapshot()["revision"]
        if pending:
            if self.host.players() != 0:
                return dict(result="pending", message="Flags saved. Reload waits for known zero players.")
            self.host.reload(zones)
        state.update(phase="ok", pending=[], pending_zones=[], last=self.clock().isoformat(), due=due)
        self.store.record(world, actor, "ok", state)
        return dict(result="ok", message="Calendar reconciled.")
