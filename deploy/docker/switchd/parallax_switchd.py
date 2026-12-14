#!/usr/bin/env python3
"""parallax-switchd: the host side of the Dais's two-click switch path in the Docker profile (coordinator 2026-12-13,
D1). The native Dais calls `sudo -n /opt/parallax-eqemu/bin/parallax-switch`; the game container has no sudo, so this
small host service stands in for that one sudo rule and nothing else.

    Dais (eqemu, in the game container) --unix socket--> parallax-switchd (host) --docker exec--> parallax-switch (root)

What it is and is not:
  - One request per connection: a JSON line {"argv": [...], "stdin": "..."} (64 KB at most). The argv must match the
    helper's own grammar exactly (flags, values and the shapes the Dais sends); it is rebuilt from the parsed values,
    so nothing the client sent beyond the grammar reaches `docker exec`. No shell, no other container, no other
    program, no environment from the client, no --force.
  - The peer must be uid 1000 (the container's eqemu user) AND its process must be in the game container's cgroup.
  - Changes (--confirm, --hotzones confirm) run one at a time. Reads and previews may overlap (at most 4), so the page
    still answers during an era run. A second change while one runs is refused as busy.
  - Every request is audited here (time, peer, the validated argv without stdin, exit, seconds). The helper then writes
    its own parallax_switch_log row with --who.
  - The helper still enforces everything: dais_buttons, nobody online, backup, the power lock, the confirm token.
The service runs as an unprivileged user in the docker group under a tight systemd sandbox
(parallax-switchd.service); a docker-group process is root-equivalent, which is why the program is this small.
"""
import json
import os
import fcntl
import hashlib
import ipaddress
from pathlib import Path
import tempfile
import re
import socket
import struct
import subprocess
import sys
import threading
import time

SOCKET = os.environ.get("PARALLAX_SWITCHD_SOCKET", "/srv/parallax/switch/switch.sock")
AUDIT = os.environ.get("PARALLAX_SWITCHD_AUDIT", "/srv/parallax/switchd/audit.log")
CONTAINER = "parallax-game"
DB_CONTAINER = "parallax-db"
GUARD_INTERVAL = 5.0       # the db-network guard: probe every 5 s,
GUARD_FAILS = 3            # act after 3 failed probes in a row (15 s),
GUARD_COOLDOWN = 60.0      # not more than once a minute,
GUARD_PER_HOUR = 3         # nor more than 3 times an hour (a restart that does not cure it is not repeated forever)
_TCP_PROBE = "exec 3<>/dev/tcp/127.0.0.1/3306"
DOCKER = "/usr/bin/docker"
HELPER = "/opt/parallax-eqemu/bin/parallax-switch"
EQEMU_UID = 1000
EQEMU_GID = 1000
MAX_REQUEST = 64 * 1024
MAX_STDIN = 16 * 1024
MAX_OUTPUT = 1 << 20
READ_TIMEOUT = 5.0
READ_RUN_TIMEOUT = 120.0
CHANGE_RUN_TIMEOUT = 45 * 60.0     # the Dais's own era-run cap
MAX_READS = 4

_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_SETTING = re.compile(r"[a-z0-9_]{1,40}\.[a-z0-9_]{1,40}")
_VALUE = re.compile(r"[A-Za-z0-9_.:+-]{1,32}")
_TOKEN = re.compile(r"[0-9a-f]{16}")
_WHO = re.compile(r"[A-Za-z0-9_.@:-]{1,48}")
_ZONES = re.compile(r"|[0-9]{1,6}(,[0-9]{1,6}){0,255}")
_PERCENT = re.compile(r"[0-9]{1,3}")


class Refused(ValueError):
    """A request outside the grammar; the message is safe to show the client."""


def _flags(argv: list, valued: set, bare: set) -> dict:
    found: dict = {}
    i = 0
    while i < len(argv):
        flag = argv[i]
        if not isinstance(flag, str) or flag in found:
            raise Refused("bad or repeated flag")
        if flag in bare:
            found[flag] = True
            i += 1
        elif flag in valued:
            if i + 1 >= len(argv) or not isinstance(argv[i + 1], str):
                raise Refused(f"{flag} needs a value")
            found[flag] = argv[i + 1]
            i += 2
        else:
            raise Refused("flag not allowed")
    return found


def _match(pattern, value, what):
    if not pattern.fullmatch(value):
        raise Refused(f"bad {what}")
    return value


def validate(argv, stdin: str = "") -> tuple[list[str], bool, str]:
    """(the helper argv rebuilt from validated values, is_change, the stdin to pass). Raises Refused."""
    if not isinstance(argv, list) or not 1 <= len(argv) <= 24 or not all(isinstance(a, str) and len(a) <= 600 for a in argv):
        raise Refused("bad request")
    if not isinstance(stdin, str):
        raise Refused("bad request")
    head = argv[0]
    if head == "--calendar":
        if argv in (["--calendar", "tick", "--json"], ["--calendar", "read", "--json"]) and not stdin:
            return argv, argv[1] == "tick", ""
        if (len(argv) == 5 and argv[1] in ("preview", "confirm") and argv[2] == "--who"
                and re.fullmatch("dais-user-[1-9][0-9]{0,9}", argv[3]) and argv[4] == "--json"
                and 0 < len(stdin.encode()) <= 4096):
            return argv, argv[1] == "confirm", stdin
        raise Refused("invalid calendar request")
    if head == "--hotzones":
        return _hotzones(argv, stdin)
    if stdin:
        raise Refused("this request takes no stdin")
    if head in ("--policy", "--list-settings"):
        f = _flags(argv[1:], set(), {"--json"})
        return [head] + (["--json"] if f.get("--json") else []), False, ""
    if head in ("--id", "--setting"):
        f = _flags(argv, {"--id", "--state", "--setting", "--value", "--confirm", "--who"}, {"--dry-run", "--json"})
        if head == "--id":
            if set(f) - {"--id", "--state", "--confirm", "--dry-run", "--json", "--who"} or "--state" not in f:
                raise Refused("--id takes --state")
            out = ["--id", _match(_ID, f["--id"], "id"), "--state", f["--state"]]
            if f["--state"] not in ("on", "off"):
                raise Refused("bad state")
        else:
            if set(f) - {"--setting", "--value", "--confirm", "--dry-run", "--json", "--who"} or "--value" not in f:
                raise Refused("--setting takes --value")
            out = ["--setting", _match(_SETTING, f["--setting"], "setting"), "--value", _match(_VALUE, f["--value"], "value")]
        if ("--dry-run" in f) == ("--confirm" in f):
            raise Refused("send --dry-run or --confirm")
        change = "--confirm" in f
        out += ["--confirm", _match(_TOKEN, f["--confirm"], "token")] if change else ["--dry-run"]
        if f.get("--json"):
            out.append("--json")
        if "--who" in f:
            out += ["--who", _match(_WHO, f["--who"], "who")]
        return out, change, ""
    raise Refused("request not allowed")


def _hotzones(argv, stdin):
    if len(argv) < 2 or argv[1] not in ("read", "preview", "confirm"):
        raise Refused("hotzones takes read, preview or confirm")
    action = argv[1]
    f = _flags(argv[2:], {"--enabled", "--zones", "--bonus-percent", "--confirm"}, {"--json"})
    if action == "read":
        if set(f) - {"--json"} or stdin:
            raise Refused("hotzones read takes only --json")
        return ["--hotzones", "read"] + (["--json"] if f.get("--json") else []), False, ""
    need = {"--enabled", "--zones", "--bonus-percent"} | ({"--confirm"} if action == "confirm" else set())
    if set(f) - {"--json"} != need:
        raise Refused(f"hotzones {action} takes {', '.join(sorted(need))}")
    if f["--enabled"] not in ("on", "off"):
        raise Refused("bad enabled")
    out = ["--hotzones", action, "--enabled", f["--enabled"], "--zones", _match(_ZONES, f["--zones"], "zones"),
           "--bonus-percent", _match(_PERCENT, f["--bonus-percent"], "bonus")]
    if action == "confirm":
        out += ["--confirm", _match(_TOKEN, f["--confirm"], "token")]
    if len(stdin) > MAX_STDIN:
        raise Refused("stdin too large")
    return out + (["--json"] if f.get("--json") else []), action == "confirm", stdin


ANSWERS = Path("/run/parallax-switchd/answers.env")
LOCK = Path("/run/parallax-bootstrap.lock")
SHARED = "PARALLAX_SHARED_LOGIN"
REGISTERED = SHARED + "_REGISTERED"
IDENTITY = ("PARALLAX_SERVER_NAME", "PARALLAX_SHORT_NAME", "PARALLAX_ADVERTISE_ADDRESS")


TAILNET = ipaddress.IPv4Network((100 << 24 | 64 << 16, 10))   # the tailnet range, 100.64/10


def login_target(value):
    if value == "off:no":
        return ""
    host, _, registration = value.partition(":")
    ip = ipaddress.IPv4Address(host)
    special = ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved
    if registration != "yes" or not ((ip.is_private and not special) or ip in TAILNET):
        raise Refused("Invalid login or registration.")
    return host


def login_answers(raw):
    fields, keep = {}, []
    for line in raw.decode().splitlines(keepends=True):
        key, sep, value = line.rstrip("\r\n").partition("=")
        if key.strip() in (*IDENTITY, SHARED, REGISTERED):
            if key in fields or not sep or key != key.strip() or not value or value != value.strip():
                raise Refused("Ambiguous installer answers.")
            fields[key] = value
        if key not in (SHARED, REGISTERED):
            keep.append(line)
    value = fields.get(SHARED, "off") + ":" + fields.get(REGISTERED, "no")
    if SHARED in fields or REGISTERED in fields:
        if not login_target(value):
            raise Refused("Incomplete saved registration.")
    snapshot = dict(identity=[fields[key] for key in IDENTITY], value=value, digest=hashlib.sha256(raw).hexdigest())
    return json.dumps(snapshot, separators=(",", ":")), "".join(keep)


def login_error(message, code=2):
    return {"exit": code, "stdout": json.dumps({"result": "refused" if code == 2 else "failed",
                                               "message": message, "restart": True})}


def docker_argv(helper_args: list[str], with_stdin: bool) -> list[str]:
    """The one command this service runs. SUDO_USER keeps the helper's audit account as native installs have it."""
    return [DOCKER, "exec", *(["-i"] if with_stdin else []), "-u", "root", "-e", "SUDO_USER=eqemu", CONTAINER, HELPER,
            *helper_args]


def _container_id() -> str | None:
    done = subprocess.run([DOCKER, "inspect", "--format", "{{.Id}}", CONTAINER], capture_output=True, text=True,
                          timeout=10, check=False)
    ident = done.stdout.strip()
    return ident if done.returncode == 0 and re.fullmatch(r"[0-9a-f]{64}", ident) else None


def peer_ok(uid: int, pid: int, container_id: str | None, cgroup_text: str | None = None) -> bool:
    """Peer is the container's eqemu user, in the game container's cgroup (a host process with uid 1000 is refused)."""
    if uid != EQEMU_UID or not container_id:
        return False
    if cgroup_text is None:
        try:
            with open(f"/proc/{pid}/cgroup") as handle:
                cgroup_text = handle.read()
        except OSError:
            return False
    return container_id in cgroup_text


def dais_peer(pid, cid):
    # SO_PEERCRED gives the host pid. Compare its container pid with the
    # supervisor's live service leader, never a name supplied by the process.
    try:
        status = Path(f"/proc/{pid}/status")
        before = status.read_text().split("NSpid:", 1)[1].splitlines()[0].split()
        if len(before) != 2 or before[0] != str(pid) or int(before[1]) <= 1:
            return False
        leader = subprocess.check_output([DOCKER, "exec", cid, "systemctl", "show",
                                          "--property=MainPID", "--value", "dais.service"],
                                         text=True, timeout=5)
        return leader.strip() == before[1] and peer_ok(EQEMU_UID, pid, cid)
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        return False


class Broker:
    def __init__(self, run=subprocess.run, container=_container_id, audit=None, clock=time.monotonic):
        self.run, self.container, self.clock = run, container, clock
        self.change_lock = threading.Lock()
        self.reads = threading.BoundedSemaphore(MAX_READS)
        self.audit_path = AUDIT if audit is None else audit
        self.audit_lock = threading.Lock()

    def log(self, **entry) -> None:
        entry["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        line = json.dumps(entry, sort_keys=True)
        print(f"[switchd] {line}", flush=True)
        if self.audit_path:
            with self.audit_lock, open(self.audit_path, "a") as handle:
                handle.write(line + "\n")

    def handle(self, raw: bytes, uid: int, pid: int, cgroup_text: str | None = None) -> dict:
        """One request to one reply: {"exit": code, "stdout": text} or {"exit": 126, "error": reason}."""
        started = self.clock()
        cid = None
        try:
            cid = self.container()
        except (OSError, subprocess.SubprocessError):
            cid = None
        if not peer_ok(uid, pid, cid, cgroup_text):
            self.log(event="refused", reason="peer", uid=uid)
            return {"exit": 126, "error": "not allowed"}
        try:
            request = json.loads(raw)
            if not isinstance(request, dict) or set(request) - {"argv", "stdin"}:
                raise Refused("bad request")
            args, change, stdin = validate(request.get("argv"), request.get("stdin", ""))
            if args[0] == "--setting" and args[1] != "login.shared" and "--who" in args and not dais_peer(pid, cid):
                raise Refused("Authenticated Dais service required")
        except (ValueError, UnicodeDecodeError) as error:
            self.log(event="refused", reason=str(error) if isinstance(error, Refused) else "unreadable", uid=uid)
            return {"exit": 126, "error": str(error) if isinstance(error, Refused) else "bad request"}
        if change:
            if not self.change_lock.acquire(blocking=False):
                self.log(event="busy", argv=args, uid=uid)
                return {"exit": 75, "error": "another change is running"}
            timeout = CHANGE_RUN_TIMEOUT
        else:
            if not self.reads.acquire(blocking=False):
                return {"exit": 75, "error": "busy"}
            timeout = READ_RUN_TIMEOUT
        try:
            self.log(event="run", argv=args, change=change, uid=uid)
            if args[:2] == ["--setting", "login.shared"]:
                reply = self._login(args, timeout)
            else:
                snapshot = None
                if args[0] == "--policy":
                    try:
                        snapshot, _ = login_answers(ANSWERS.read_bytes())
                    except (ValueError, KeyError, OSError):
                        pass  # No card on older installs. Other buttons still work.
                reply = self._exec(args, stdin, timeout, snapshot)
        finally:
            (self.change_lock if change else self.reads).release()
        self.log(event="done", argv=args, change=change, exit=reply["exit"], seconds=round(self.clock() - started, 1))
        return reply

    def _login(self, args, timeout):
        try:
            if "--json" not in args:
                raise Refused("Shared login requires structured confirmation.")
            target = login_target(args[3])
            with LOCK.open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if ANSWERS.is_symlink():
                    raise Refused("Unsupported installer answers path.")
                raw = ANSWERS.read_bytes()
                snapshot, body = login_answers(raw)
                saved = login_target(json.loads(snapshot)["value"])
                if saved and target and saved != target:
                    raise Refused("Disable the saved shared login before changing its address.")
                if "--dry-run" in args:
                    return self._exec(args, "", timeout, snapshot)
                if target:
                    if body and not body.endswith("\n"):
                        body += "\n"
                    body += f"{SHARED}={target}\n{REGISTERED}=yes\n"
                with tempfile.NamedTemporaryFile(dir=ANSWERS.parent, delete=False) as pending:
                    path = Path(pending.name)
                try:
                    with path.open("wb") as handle:
                        handle.write(body.encode())
                        handle.flush()
                        os.fsync(handle.fileno())
                    reply = self._exec(args, "", timeout, snapshot)
                    if reply["exit"]:
                        return reply
                    try:
                        result = json.loads(reply["stdout"])
                        if (result["result"] != "ok" or result["id"] != "setting:login.shared"
                                or result["restart"] is not True or ANSWERS.read_bytes() != raw):
                            raise ValueError
                        os.replace(path, ANSWERS)
                    except (KeyError, TypeError, ValueError, OSError):
                        return login_error("Check the game and installer answers. The change could not be reconciled.", 1)
                    return reply
                finally:
                    path.unlink(missing_ok=True)
        except (ValueError, OSError, KeyError):
            return login_error("Installer answers are busy, invalid or conflicting. Check settings and preview again.")

    def _exec(self, args, stdin, timeout, snapshot=None) -> dict:
        try:
            command = docker_argv(args, bool(stdin))
            if args[0] == "--setting" and args[1] != "login.shared" and "--who" in args:
                index = command.index(CONTAINER)
                command[index:index] = ["-e", "PARALLAX_DAIS_PEER=verified"]
            if snapshot:
                index = command.index(CONTAINER)
                command[index:index] = ["-e", "PARALLAX_LOGIN_SNAPSHOT=" + snapshot]
            done = self.run(command, input=stdin.encode() if stdin else None, capture_output=True,
                            timeout=timeout, check=False, env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})
        except subprocess.TimeoutExpired:
            return {"exit": 124, "error": "timed out"}
        except OSError:
            return {"exit": 126, "error": "docker unavailable"}
        out = done.stdout[:MAX_OUTPUT]
        if len(done.stdout) > MAX_OUTPUT:
            return {"exit": 126, "error": "output too large"}
        return {"exit": done.returncode, "stdout": out.decode("utf-8", "replace")}


def _peer(connection: socket.socket) -> tuple[int, int]:
    pid, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    return uid, pid


def _read_line(connection: socket.socket) -> bytes:
    connection.settimeout(READ_TIMEOUT)
    data = b""
    while b"\n" not in data:
        chunk = connection.recv(4096)
        if not chunk:
            break
        data += chunk
        if len(data) > MAX_REQUEST:
            raise ValueError("request too large")
    return data.split(b"\n", 1)[0]


def serve_connection(broker: Broker, connection: socket.socket) -> None:
    with connection:
        try:
            uid, pid = _peer(connection)
            raw = _read_line(connection)
            reply = broker.handle(raw, uid, pid)
        except (OSError, ValueError):
            reply = {"exit": 126, "error": "bad request"}
        try:
            connection.settimeout(30)
            connection.sendall(json.dumps(reply).encode() + b"\n")
        except OSError:
            pass


def _running(name: str, run=subprocess.run) -> bool:
    done = run([DOCKER, "inspect", "--format", "{{.State.Running}}", name], capture_output=True, text=True,
               timeout=10, check=False)
    return done.returncode == 0 and done.stdout.strip() == "true"


def _tcp_ok(name: str, run=subprocess.run) -> bool:
    try:
        return run([DOCKER, "exec", name, "bash", "-c", _TCP_PROBE], capture_output=True, timeout=10,
                   check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class NetGuard:
    """The game container joins the db container's network namespace (compose `network_mode: service:db`). When the db
    restarts (an OOM kill, a crash, an upgrade) it gets a new namespace and the game keeps the old one: the database socket
    volume still answers, so every healthcheck passes, but 127.0.0.1:3306 is refused for the world, zones and the Dais.
    This restarts the game container (never the db, never a stopped game) when the db answers on TCP inside its own
    namespace, the game's does not, and that has held for GUARD_FAILS probes. The only commands: docker inspect/exec/restart
    on the two fixed container names."""

    def __init__(self, run=subprocess.run, clock=time.monotonic, log=lambda **_: None):
        self.run, self.clock, self.log = run, clock, log
        self.fails, self.restarted = 0, []

    def step(self) -> str:
        if not (_running(DB_CONTAINER, self.run) and _running(CONTAINER, self.run)):
            self.fails = 0
            return "idle"
        if _tcp_ok(DB_CONTAINER, self.run) and not _tcp_ok(CONTAINER, self.run):
            self.fails += 1
        else:
            self.fails = 0
            return "ok"
        if self.fails < GUARD_FAILS:
            return "suspect"
        now = self.clock()
        self.restarted = [t for t in self.restarted if now - t < 3600.0]
        if self.restarted and now - self.restarted[-1] < GUARD_COOLDOWN:
            return "cooling"
        if len(self.restarted) >= GUARD_PER_HOUR:
            if self.fails == GUARD_FAILS:
                self.log(event="netguard-gave-up", reason="restarts did not cure it; restart the game container by hand")
            self.fails = GUARD_FAILS + 1
            return "capped"
        self.restarted.append(now)
        self.fails = 0
        self.log(event="netguard-restart", reason="the game container lost the database network namespace")
        done = self.run([DOCKER, "restart", CONTAINER], capture_output=True, timeout=180, check=False)
        self.log(event="netguard-restarted", exit=done.returncode)
        return "restarted"

    def loop(self) -> None:
        while True:
            try:
                self.step()
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                self.log(event="netguard-error", error=type(error).__name__)
            time.sleep(GUARD_INTERVAL)


def serve(path: str = SOCKET) -> None:
    broker = Broker()
    threading.Thread(target=NetGuard(log=broker.log).loop, daemon=True).start()
    if os.path.exists(path):
        os.unlink(path)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o007)                      # the socket: owner and group only (the group is the container's gid)
    try:
        listener.bind(path)
    finally:
        os.umask(old)
    listener.listen(16)
    broker.log(event="listening", socket=path)
    while True:
        connection, _ = listener.accept()
        threading.Thread(target=serve_connection, args=(broker, connection), daemon=True).start()


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"] or not sys.argv[1:]:
        serve()
    else:
        print("usage: parallax_switchd.py serve", file=sys.stderr)
        sys.exit(2)
