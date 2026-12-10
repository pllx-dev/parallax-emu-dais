#!/usr/bin/env python3
"""parallax-unitd: the small part of systemd the Parallax steps use, for the game container (no systemd in Docker).

The steps (remote/*.sh, parallax_eqemu) and the Dais drive their units with `systemctl`. Inside the game container
this file is both:
  - the supervisor (`parallax_unitd.py serve`, run by tini as PID 1's child): it reads the unit files the steps
    write to /etc/systemd/system, starts the enabled ones at boot, runs timers, restarts on failure, and stops
    everything (the game first) on SIGTERM;
  - `systemctl` (installed over the real one with dpkg-divert): a client that sends its argv to the supervisor on a
    unix socket and prints the reply.
Policy, from the polkit rule remote/systemd/50-eqemu-game.rules: root may do anything; the eqemu user may start,
stop and restart eqemu-game.service and nothing else; anyone may read (is-active, is-enabled, show, list-units).
External units: mariadb.service is the db container (active while its socket answers a ping); polkit.service is a
no-op. Supported unit keys: Description, User, Group, WorkingDirectory, Environment, EnvironmentFile, ExecStartPre,
ExecStart, Type (simple, oneshot), RemainAfterExit, Restart (no, on-failure, always), RestartSec, TimeoutStopSec,
KillMode (always the whole process group); timers: OnCalendar (daily *-*-* HH:MM:SS), OnBootSec, OnUnitActiveSec,
Unit. Anything else is ignored, as systemd ignores unknown keys with a warning.
"""
import json
import os
import pwd
import re
import shlex
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

SOCKET = "/run/parallax-unitd.sock"
UNIT_DIR = "/etc/systemd/system"
STATE_DIR = "/etc/systemd/system/.parallax-unitd"
GAME_UNIT = "eqemu-game.service"
EQEMU_VERBS = {"start", "stop", "restart"}
# Security review 2026-12-04 (codex-scan): the unit files the steps write, and nothing else, are loaded; the eqemu
# user (the Dais) may read the status of three units and drive the game unit; other non-root callers get nothing.
APPROVED_UNITS = frozenset({"dais.service", "eqemu-game.service", "spire.service", "eqemu-login.service",
                            "parallax-events.service", "parallax-events.timer",
                            "parallax-hotzones.service", "parallax-hotzones.timer"})
UNPRIVILEGED_READ_VERBS = {"is-active", "is-enabled", "is-failed", "show"}
# The container settings dais.service gets from compose (installer-network-portal 2026-12-10); nothing else passes.
DAIS_PASSTHROUGH = ("DAIS_ADMIN_BIND", "DAIS_PORTAL_PORT", "DAIS_PORTAL_SELF_SIGNED", "DAIS_PORTAL_CERT",
                    "DAIS_PORTAL_KEY")
UNPRIVILEGED_UNITS = frozenset({GAME_UNIT, "dais.service", "mariadb.service"})
STATUS_PROPERTIES = frozenset({"Id", "LoadState", "ActiveState", "SubState", "MainPID", "UnitFileState"})
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9@_.:-]{0,120}\.(service|timer)")
MAX_ARGS, MAX_ARG = 32, 256
MAX_REQUEST, MAX_CLIENTS, READ_TIMEOUT = 64 * 1024, 8, 5.0
ACCESS_DENIED = 4
NOT_ACTIVE = 3


def log(message: str) -> None:
    print(f"[unitd] {message}", flush=True)


# --- unit files ---------------------------------------------------------------------------------------------------

def parse_unit(text: str) -> dict:
    """{section: {key: [values in order]}}; comments (# ;) and blank lines dropped; trailing \\ joins lines."""
    sections, current = {}, None
    lines = text.replace("\\\n", " ").splitlines()
    for raw in lines:
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1], {})
            continue
        if current is None or "=" not in line:
            continue
        key, value = line.split("=", 1)
        current.setdefault(key.strip(), []).append(value.strip())
    return sections


def exec_argv(line: str) -> tuple[str, list[str]]:
    """ExecStart value -> (prefix, argv); prefix '-' means a failure is ignored."""
    prefix = ""
    while line and line[0] in "-@+!:":
        prefix += line[0]
        line = line[1:]
    return prefix, shlex.split(line)


def unit_name(name: str) -> str:
    """systemctl's name with .service added when no suffix; raises ValueError for anything that is not a plain
    unit name (a path, a separator, control characters, too long)."""
    full = name if re.search(r"\.(service|timer)$", name) else name + ".service"
    if not NAME.fullmatch(full) or ".." in full:
        raise ValueError(f"Invalid unit name {name[:60]!r}")
    return full


def sudo_policy_present(root: str = "/") -> list[str]:
    """Any sudo policy file in the container (security re-review 2026-12-04: none may exist; every root-needing
    install step ran at image build). The paths found."""
    found = []
    sudoers = os.path.join(root, "etc", "sudoers")
    if os.path.lexists(sudoers):
        found.append(sudoers)
    directory = os.path.join(root, "etc", "sudoers.d")
    if os.path.isdir(directory):
        found += sorted(os.path.join(directory, name) for name in os.listdir(directory))
    return found


def next_calendar(spec: str, now: datetime) -> datetime:
    """The next time a daily `*-*-* HH:MM[:SS]` calendar fires after now (the only form the steps write)."""
    match = re.fullmatch(r"\*-\*-\*\s+(\d{1,2}):(\d{2})(?::(\d{2}))?", spec.strip())
    if not match:
        raise ValueError(f"OnCalendar={spec!r}: only daily '*-*-* HH:MM:SS' is supported")
    hour, minute, second = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
    candidate = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
    return candidate if candidate > now else candidate + timedelta(days=1)


def parse_seconds(value: str) -> float:
    total, found = 0.0, False
    for number, suffix in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|min|s|m|h)?", value):
        found = True
        total += float(number) * {"ms": 0.001, "s": 1, "": 1, "min": 60, "m": 60, "h": 3600}[suffix]
    if not found:
        raise ValueError(f"not a time span: {value!r}")
    return total


def systemd_time(when: float | None) -> str:
    return "n/a" if not when else datetime.fromtimestamp(when).strftime("%a %Y-%m-%d %H:%M:%S")


def group_alive(pgid: int) -> bool:
    """A live (not zombie) process in process group pgid. systemd waits for a unit's cgroup to empty; this waits
    for its process group, which is what start_new_session gives each unit."""
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat") as handle:
                fields = handle.read().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if fields[0] != "Z" and int(fields[2]) == pgid:
            return True
    return False


def wait_group_gone(pgid: int, seconds: float) -> bool:
    end = time.time() + seconds
    while group_alive(pgid):
        if time.time() >= end:
            return False
        time.sleep(0.05)
    return True


class Unit:
    def __init__(self, name: str, sections: dict):
        self.name = name
        self.sections = sections
        self.process: subprocess.Popen | None = None
        self.state = "inactive"
        self.wanted = False            # should be running (start called and not stopped)
        self.restart_at: float | None = None
        self.last_trigger: float | None = None
        self.next_elapse: float | None = None
        self.last_active: float | None = None

    def get(self, section: str, key: str, default: str = "") -> str:
        values = self.sections.get(section, {}).get(key)
        return values[-1] if values else default

    def all(self, section: str, key: str) -> list[str]:
        return self.sections.get(section, {}).get(key, [])

    @property
    def kind(self) -> str:
        return self.name.rsplit(".", 1)[-1]

    def description(self) -> str:
        return self.get("Unit", "Description", self.name)


class Manager:
    """Units by name, their processes and enablement; call(uid, argv) is one systemctl invocation."""

    def __init__(self, unit_dir: str = UNIT_DIR, state_dir: str = STATE_DIR, *, eqemu_uid: int | None = None,
                 switch_user: bool = True, external: dict | None = None, root_uids: tuple = (0,),
                 approved: frozenset | None = APPROVED_UNITS):
        self.unit_dir, self.state_dir = unit_dir, state_dir
        self.eqemu_uid = eqemu_uid
        self.switch_user = switch_user
        self.external = external if external is not None else {}
        self.root_uids = set(root_uids) | {0}
        self.approved = approved
        self.paths: dict[str, str] = {}
        self.units: dict[str, Unit] = {}
        self.lock = threading.RLock()
        self.started_order: list[str] = []
        self.boot_time = time.time()
        os.makedirs(state_dir, exist_ok=True)
        self.reload()

    # -- state ------------------------------------------------------------------------------------------------------
    def _enabled_path(self) -> str:
        return os.path.join(self.state_dir, "enabled.json")

    def enabled(self) -> set:
        try:
            with open(self._enabled_path()) as handle:
                return set(json.load(handle))
        except (OSError, ValueError):
            return set()

    def _save_enabled(self, names: set) -> None:
        temporary = self._enabled_path() + ".new"
        with open(temporary, "w") as handle:
            json.dump(sorted(names), handle)
        os.replace(temporary, self._enabled_path())

    def reload(self) -> None:
        with self.lock:
            found, paths = {}, {}
            for entry in sorted(os.listdir(self.unit_dir)) if os.path.isdir(self.unit_dir) else []:
                path = os.path.join(self.unit_dir, entry)
                if not NAME.fullmatch(entry) or os.path.islink(path) or not os.path.isfile(path):
                    continue
                if self.approved is not None and entry not in self.approved:
                    log(f"ignoring {entry}: not an approved unit")
                    continue
                with open(path) as handle:
                    sections = parse_unit(handle.read())
                dropins = path + ".d"
                if os.path.isdir(dropins) and not os.path.islink(dropins):
                    for conf in sorted(os.listdir(dropins)):
                        extra = os.path.join(dropins, conf)
                        if conf.endswith(".conf") and not os.path.islink(extra) and os.path.isfile(extra):
                            with open(extra) as handle:
                                for section, keys in parse_unit(handle.read()).items():
                                    for key, values in keys.items():
                                        sections.setdefault(section, {}).setdefault(key, []).extend(values)
                found[entry], paths[entry] = sections, path
            self.paths = paths
            for name, sections in found.items():
                if name in self.units:
                    self.units[name].sections = sections
                else:
                    self.units[name] = Unit(name, sections)
            for name in list(self.units):
                if name not in found and not self._running(self.units[name]):
                    del self.units[name]

    def loaded(self, name: str) -> bool:
        return name in self.external or name in self.units

    # -- processes --------------------------------------------------------------------------------------------------
    def _running(self, unit: Unit) -> bool:
        return unit.process is not None and unit.process.poll() is None

    def _environment(self, unit: Unit) -> dict:
        env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"}
        if os.environ.get("TZ"):
            env["TZ"] = os.environ["TZ"]          # the container's zone (compose TZ); a drop-in may override it
        if unit.name == "dais.service":
            # compose's Dais settings (portal port, admin bind, portal certificate); a named list, never a secret
            env.update({key: os.environ[key] for key in DAIS_PASSTHROUGH if os.environ.get(key)})
        user = unit.get("Service", "User")
        if user:
            try:
                entry = pwd.getpwnam(user)
                env.update(HOME=entry.pw_dir, USER=user, LOGNAME=user, SHELL=entry.pw_shell or "/bin/sh")
            except KeyError:
                pass
        for path in unit.all("Service", "EnvironmentFile"):
            optional = path.startswith("-")
            path = path.lstrip("-")
            try:
                with open(path) as handle:
                    for line in handle:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            key, value = line.split("=", 1)
                            env[key.strip()] = value.strip().strip('"')
            except OSError:
                if not optional:
                    raise
        for value in unit.all("Service", "Environment"):
            for pair in shlex.split(value):
                if "=" in pair:
                    key, item = pair.split("=", 1)
                    env[key] = item
        return env

    def _spawn(self, unit: Unit, argv: list[str]) -> subprocess.Popen:
        user = unit.get("Service", "User")
        preexec = None
        if user and self.switch_user:
            entry = pwd.getpwnam(user)
            group = unit.get("Service", "Group")
            gid = __import__("grp").getgrnam(group).gr_gid if group else entry.pw_gid

            def preexec():
                os.setgroups(os.getgrouplist(user, gid))
                os.setgid(gid)
                os.setuid(entry.pw_uid)
        cwd = unit.get("Service", "WorkingDirectory") or "/"
        return subprocess.Popen(argv, cwd=cwd.lstrip("-") or "/", env=self._environment(unit),
                                preexec_fn=preexec, start_new_session=True, stdin=subprocess.DEVNULL)

    def _run_pre(self, unit: Unit) -> bool:
        for line in unit.all("Service", "ExecStartPre"):
            prefix, argv = exec_argv(line)
            code = self._spawn(unit, argv).wait()
            if code and "-" not in prefix:
                log(f"{unit.name}: ExecStartPre exited {code}")
                return False
        return True

    def start_unit(self, name: str) -> int:
        """Start a unit; any failure is logged with its reason and gives 1 (never a silent exception)."""
        try:
            return self._start_unit(name)
        except Exception as error:        # an exception here once reached the client as a bare exit 1 (smoke 3)
            log(f"{name}: start failed: {error}")
            with self.lock:
                unit = self.units.get(name)
                if unit is not None:
                    unit.state, unit.wanted = "failed", False
            return 1

    def _start_unit(self, name: str) -> int:
        with self.lock:
            if name in self.external:
                return 0
            unit = self.units.get(name)
            if unit is None:
                return 5
            if unit.kind == "timer":
                return self._start_timer(unit)
            if self._running(unit):
                unit.wanted = True
                return 0
            unit.wanted = True
            unit.restart_at = None
            if not self._run_pre(unit):
                unit.state = "failed"
                return 1
            prefix, argv = exec_argv(unit.get("Service", "ExecStart"))
            unit.process = self._spawn(unit, argv)
            if name in self.started_order:
                self.started_order.remove(name)
            self.started_order.append(name)
            unit.last_active = time.time()
            if unit.get("Service", "Type", "simple") == "oneshot":
                code = unit.process.wait()
                unit.wanted = False
                remain = unit.get("Service", "RemainAfterExit", "no") in ("yes", "true", "1")
                unit.state = "failed" if code and "-" not in prefix else ("active" if remain else "inactive")
                return 0 if unit.state != "failed" else 1
            unit.state = "active"
            log(f"started {name} (pid {unit.process.pid})")
            return 0

    def stop_unit(self, name: str) -> int:
        with self.lock:
            if name in self.external:
                return 0
            unit = self.units.get(name)
            if unit is None:
                return 5
            unit.wanted = False
            unit.restart_at = None
            if unit.kind == "timer":
                unit.state, unit.next_elapse = "inactive", None
                return 0
            process = unit.process
        if process is not None and process.poll() is None:
            grace = parse_seconds(unit.get("Service", "TimeoutStopSec", "90s"))
            self._signal_group(process, signal.SIGTERM)
            try:
                process.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                log(f"{name}: still running after {grace:.0f} s; SIGKILL")
            self._signal_group(process, signal.SIGKILL)
            process.wait()
            if not wait_group_gone(process.pid, 10):
                log(f"{name}: members of process group {process.pid} still alive after SIGKILL")
            log(f"stopped {name}")
        with self.lock:
            unit.process = None
            unit.state = "inactive"
            if name in self.started_order:
                self.started_order.remove(name)
        return 0

    @staticmethod
    def _signal_group(process: subprocess.Popen, number: int) -> None:
        try:
            os.killpg(process.pid, number)
        except (ProcessLookupError, PermissionError):
            pass

    def _start_timer(self, unit: Unit) -> int:
        unit.state = "active"
        unit.wanted = True
        self._schedule(unit, time.time(), first=True)
        return 0

    def _target(self, timer: Unit) -> str:
        return timer.get("Timer", "Unit") or timer.name[:-len(".timer")] + ".service"

    def _schedule(self, timer: Unit, now: float, first: bool = False) -> None:
        calendar = timer.get("Timer", "OnCalendar")
        if calendar:
            timer.next_elapse = next_calendar(calendar, datetime.fromtimestamp(now)).timestamp()
            return
        if first and timer.get("Timer", "OnBootSec"):
            timer.next_elapse = max(now, self.boot_time + parse_seconds(timer.get("Timer", "OnBootSec")))
            return
        interval = timer.get("Timer", "OnUnitActiveSec")
        timer.next_elapse = now + parse_seconds(interval) if interval else None

    def tick(self, now: float | None = None) -> None:
        """Reap exits, restart what should restart, fire due timers. Called about once a second."""
        now = time.time() if now is None else now
        due = []
        with self.lock:
            for unit in list(self.units.values()):
                if unit.kind == "service" and unit.process is not None and unit.process.poll() is not None \
                        and unit.state == "active":
                    code = unit.process.returncode
                    policy = unit.get("Service", "Restart", "no")
                    unit.state = "failed" if code else "inactive"
                    log(f"{unit.name} exited {code}")
                    if unit.wanted and (policy == "always" or (policy == "on-failure" and code)):
                        unit.restart_at = now + parse_seconds(unit.get("Service", "RestartSec", "100ms"))
                    else:
                        unit.wanted = False
                if unit.restart_at is not None and now >= unit.restart_at:
                    unit.restart_at = None
                    due.append(unit.name)
                if unit.kind == "timer" and unit.state == "active" and unit.next_elapse and now >= unit.next_elapse:
                    unit.last_trigger = now
                    target = self.units.get(self._target(unit))
                    if target is not None and not self._running(target):
                        due.append(target.name)
                    self._schedule(unit, now)
        for name in due:
            self.start_unit(name)

    def boot(self) -> None:
        for name in sorted(self.enabled()):
            if self.loaded(name):
                self.start_unit(name)

    def shutdown(self) -> None:
        """Stop everything, the game unit first (players are saved before the Dais and the rest go)."""
        with self.lock:
            running = [name for name in reversed(self.started_order)]
            timers = [u.name for u in self.units.values() if u.kind == "timer" and u.state == "active"]
        for name in timers:
            self.stop_unit(name)
        if GAME_UNIT in running:
            running.remove(GAME_UNIT)
            running.insert(0, GAME_UNIT)
        for name in running:
            self.stop_unit(name)

    # -- systemctl --------------------------------------------------------------------------------------------------
    def active_state(self, name: str) -> str:
        if name in self.external:
            try:
                return "active" if self.external[name]() else "inactive"
            except Exception:   # a probe error is the same as down
                return "inactive"
        unit = self.units.get(name)
        if unit is None:
            return "inactive"
        if unit.kind == "service" and unit.state == "active" and not self._running(unit) \
                and unit.get("Service", "Type", "simple") != "oneshot":
            return "failed" if unit.process is not None and unit.process.returncode else "inactive"
        return unit.state

    def _property(self, name: str, key: str) -> str:
        unit = self.units.get(name)
        state = self.active_state(name)
        if key == "LoadState":
            return "loaded" if self.loaded(name) else "not-found"
        if key == "ActiveState":
            return state
        if key == "SubState":
            return {"active": "waiting" if name.endswith(".timer") else "running"}.get(state, "dead")
        if key == "UnitFileState":
            return "enabled" if name in self.enabled() else ("disabled" if self.loaded(name) else "")
        if unit is None:
            return ""
        if key == "MainPID":
            return str(unit.process.pid) if self._running(unit) else "0"
        if key in ("ExecStart", "ExecStartPre"):
            return " ; ".join(f"{{ path={exec_argv(v)[1][0]} ; argv[]={' '.join(exec_argv(v)[1])} }}"
                              for v in unit.all("Service", key))
        if key == "Environment":
            return " ".join(unit.all("Service", "Environment"))
        if key in ("User", "Group", "WorkingDirectory", "Type", "Restart"):
            return unit.get("Service", key)
        if key == "Description":
            return unit.description()
        if key == "NextElapseUSecRealtime":
            return systemd_time(unit.next_elapse) if unit.state == "active" else "n/a"
        if key == "LastTriggerUSec":
            return systemd_time(unit.last_trigger)
        return ""

    def _allowed(self, uid: int, verb: str, names: list[str], properties: list[str]) -> bool:
        if uid in self.root_uids:
            return True
        if uid != self.eqemu_uid:
            return False
        if verb in EQEMU_VERBS:
            return names == [GAME_UNIT]
        if verb not in UNPRIVILEGED_READ_VERBS or not names or not set(names) <= UNPRIVILEGED_UNITS:
            return False
        return verb != "show" or bool(properties) and set(properties) <= STATUS_PROPERTIES

    def call(self, uid: int, argv: list[str]) -> tuple[int, str, str]:
        """One systemctl run: (exit code, stdout, stderr). A failed start, stop, restart, enable or disable is
        logged with its reason, so the container's log says why (VPS smoke 3)."""
        code, out, err = self._call(uid, argv)
        words = [a for a in argv if not a.startswith("-")]
        if code and words and words[0] in ("start", "stop", "restart", "enable", "disable", "daemon-reload"):
            names = []
            for word in words[1:]:
                try:
                    names.append(unit_name(word))
                except ValueError:
                    names.append("(invalid name)")
            log(f"request {' '.join([words[0], *names])} (uid {uid}) -> {code}: {err.strip()[:300]}")
        return code, out, err

    def _call(self, uid: int, argv: list[str]) -> tuple[int, str, str]:
        if len(argv) > MAX_ARGS or any(len(a) > MAX_ARG or "\0" in a for a in argv):
            return 1, "", "systemctl: request too long\n"
        flags = [a for a in argv if a.startswith("-")]
        words = [a for a in argv if not a.startswith("-")]
        properties, skip = [], False
        for index, item in enumerate(argv):          # -p X takes the next word
            if skip:
                skip = False
                continue
            if item == "-p" and index + 1 < len(argv):
                properties += argv[index + 1].split(",")
                words.remove(argv[index + 1])
                skip = True
            elif item.startswith("--property="):
                properties += item.split("=", 1)[1].split(",")
        if not words:
            return 1, "", "systemctl: no verb\n"

        try:
            verb, names = words[0], [unit_name(n) for n in words[1:]]
        except ValueError as error:
            return 1, "", f"Failed: {error}\n"
        if not self._allowed(uid, verb, names, properties):
            return ACCESS_DENIED, "", f"Failed to {verb} {' '.join(names)}: Access denied\n"
        quiet = "--quiet" in flags or "-q" in flags
        now = "--now" in flags
        if verb == "daemon-reload":
            self.reload()
            return 0, "", ""
        if verb in ("start", "stop", "restart", "try-restart", "reload-or-restart"):
            missing = [n for n in names if not self.loaded(n)]
            if missing:
                return 5, "", f"Failed to {verb} {missing[0]}: Unit {missing[0]} not found.\n"
            code = 0
            for name in names:
                if verb != "start":
                    self.stop_unit(name)
                if verb != "stop":
                    code = code or self.start_unit(name)
            return (code, "", "" if not code else f"Job for {' '.join(names)} failed.\n")
        if verb in ("enable", "disable"):
            missing = [n for n in names if not self.loaded(n)]
            if missing:
                return 1, "", f"Failed to {verb} unit: Unit file {missing[0]} does not exist.\n"
            enabled = self.enabled()
            for name in names:
                if name in self.external:
                    continue
                (enabled.add if verb == "enable" else enabled.discard)(name)
            self._save_enabled(enabled)
            code = 0
            if now:
                for name in names:
                    code = code or (self.start_unit(name) if verb == "enable" else self.stop_unit(name))
            return code, "", ""
        if verb in ("is-active", "is-failed"):
            states = [self.active_state(n) for n in names]
            want = "active" if verb == "is-active" else "failed"
            code = 0 if any(s == want for s in states) else (NOT_ACTIVE if verb == "is-active" else 1)
            return code, "" if quiet else "".join(s + "\n" for s in states), ""
        if verb == "is-enabled":
            enabled = self.enabled()
            states = [("enabled" if n in enabled or n in self.external else
                       ("disabled" if self.loaded(n) else "not-found")) for n in names]
            return (0 if all(s == "enabled" for s in states) else 1), \
                "" if quiet else "".join(s + "\n" for s in states), ""
        if verb == "show":
            keys = properties or ["Id", "LoadState", "ActiveState", "SubState", "MainPID"]
            value_only = "--value" in flags
            out = []
            for name in names:
                for key in keys:
                    value = name if key == "Id" else self._property(name, key)
                    out.append(value if value_only else f"{key}={value}")
            return 0, "".join(line + "\n" for line in out), ""
        if verb == "status":
            out = [f"* {n} - {self._property(n, 'Description')}\n   Active: {self.active_state(n)}" for n in names]
            return (0 if all(self.active_state(n) == "active" for n in names) else NOT_ACTIVE), "\n".join(out) + "\n", ""
        if verb == "list-units":
            kinds = {f.split("=", 1)[1] for f in flags if f.startswith("--type=")}
            wanted = set()
            for flag in flags:
                if flag.startswith("--state="):
                    wanted |= set(flag.split("=", 1)[1].split(","))
            rows = []
            for name in sorted(set(self.units) | set(self.external)):
                kind = name.rsplit(".", 1)[-1]
                state = self.active_state(name)
                if kinds and kind not in kinds:
                    continue
                if wanted and state not in wanted:
                    continue
                if not wanted and "--all" not in flags and state != "active":
                    continue
                rows.append(f"{name} loaded {state} {self._property(name, 'SubState')} "
                            f"{self._property(name, 'Description') or name}")
            return 0, "".join(r + "\n" for r in rows), ""
        if verb == "cat":
            out = []
            for name in names:
                path = self.paths.get(name)
                if path is None or os.path.islink(path):
                    return 1, "", f"No files found for {name}.\n"
                with open(path) as handle:
                    out.append(f"# {path}\n{handle.read()}")
            return 0, "".join(out), ""
        return 1, "", f"systemctl (parallax-unitd): unknown verb {verb}\n"


# --- transport ----------------------------------------------------------------------------------------------------

def _peer_uid(connection: socket.socket) -> int:
    credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", credentials)[1]


class RequestError(Exception):
    pass


def _read_message(connection: socket.socket, limit: int | None = None, deadline: float | None = None) -> bytes:
    chunks, size = [], 0
    while True:
        if deadline is not None:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise RequestError("request timed out")
            connection.settimeout(remaining)
        try:
            chunk = connection.recv(65536)
        except socket.timeout:
            raise RequestError("request timed out") from None
        if not chunk:
            break
        size += len(chunk)
        if limit is not None and size > limit:
            raise RequestError("request too large")
        chunks.append(chunk)
    return b"".join(chunks)


class Server:
    def __init__(self, manager: Manager, path: str = SOCKET, read_timeout: float = READ_TIMEOUT):
        self.manager, self.path, self.read_timeout = manager, path, read_timeout
        self.slots = threading.BoundedSemaphore(MAX_CLIENTS)
        if os.path.exists(path):
            os.remove(path)
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.bind(path)
        os.chmod(path, 0o666)              # anyone may ask; the policy is checked per peer uid
        self.socket.listen(16)
        self.closed = False

    def _handle(self, connection: socket.socket) -> None:
        with connection:
            try:
                uid = _peer_uid(connection)
                argv = json.loads(_read_message(connection, MAX_REQUEST, time.time() + self.read_timeout).decode())
                if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
                    raise ValueError("argv must be a list of strings")
                code, out, err = self.manager.call(uid, argv)
            except Exception as error:      # one bad request never stops the supervisor
                log(f"request failed: {error}")
                code, out, err = 1, "", f"parallax-unitd: {error}\n"
            finally:
                self.slots.release()
            try:
                connection.settimeout(self.read_timeout)
                connection.sendall(json.dumps({"code": code, "stdout": out, "stderr": err}).encode())
            except OSError:
                pass

    def serve_forever(self) -> None:
        while not self.closed:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                return
            if not self.slots.acquire(blocking=False):
                with connection:
                    try:
                        connection.sendall(b'{"code": 1, "stdout": "", "stderr": "parallax-unitd: busy\\n"}')
                    except OSError:
                        pass
                continue
            threading.Thread(target=self._handle, args=(connection,), daemon=True).start()

    def close(self) -> None:
        self.closed = True
        try:
            self.socket.close()
        finally:
            if os.path.exists(self.path):
                os.remove(self.path)


def client(argv: list[str], path: str = SOCKET) -> tuple[int, str, str]:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.connect(path)
            connection.sendall(json.dumps(argv).encode())
            connection.shutdown(socket.SHUT_WR)
            reply = json.loads(_read_message(connection).decode())
    except (OSError, ValueError):
        return 1, "", "System has not been booted with systemd (parallax-unitd is not running).\n"
    return int(reply["code"]), reply["stdout"], reply["stderr"]


def mariadb_alive() -> bool:
    return subprocess.run(["mariadb-admin", "--connect-timeout=2", "ping"], capture_output=True).returncode == 0


def serve() -> int:
    try:
        eqemu_uid = pwd.getpwnam("eqemu").pw_uid
    except KeyError:
        eqemu_uid = None
    found = sudo_policy_present()
    if found:
        log(f"refusing to start: sudo policy present ({', '.join(found)}); this container must have none")
        return 1
    manager = Manager(eqemu_uid=eqemu_uid, external={"mariadb.service": mariadb_alive,
                                                     "polkit.service": lambda: True})
    server = Server(manager)
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log("ready")
    manager.boot()
    while not stopping.wait(1.0):
        manager.tick()
    log("stopping units (the game first)")
    manager.shutdown()
    server.close()
    return 0


def main(argv: list[str]) -> int:
    if argv[1:2] == ["check-policy"]:
        found = sudo_policy_present()
        print("sudo policy present: " + ", ".join(found) if found else "no sudo policy")
        return 1 if found else 0
    if os.path.basename(argv[0]) == "systemctl":
        code, out, err = client(argv[1:])
        sys.stdout.write(out)
        sys.stderr.write(err)
        return code
    if argv[1:2] == ["serve"]:
        return serve()
    print("usage: parallax_unitd.py serve | (as systemctl) <verb> [units]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
