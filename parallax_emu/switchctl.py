"""The Dais's switch helper for the public install path (`bin/parallax-switch`).

It is the public counterpart of the private helper and keeps its wire contract (frozen fixtures, step 1 of the Dais
two-click path, 2026-12-13): the Dais calls it as the server user through one narrow door (native: a sudo rule; Docker:
the host broker parallax-switchd) and it runs as root on the game host:

    parallax-switch --policy [--json]
    parallax-switch --id <registry id> --state on|off [--json] (--dry-run | --confirm TOKEN) [--who NAME]
    parallax-switch --hotzones read|preview|confirm ...        (handed to the hot zones command)

What it accepts is deliberately small: the switches the public CLI already changes (`parallax-emu switch`), each as one
era run at the recorded era through `install.run_era` (backup, era.sh, verify), and nothing else. Every other registry
row is reported with a plain reason. A change needs: dais_buttons = 1 (the installer sets it), the player count readable
and zero, a preview first (--dry-run gives a token over the subject, the state and what the server has now), then the
token back (--confirm). No --force. Every call is logged in parallax_switch_log.
Standard library plus the public package only."""
import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field

from parallax_emu import install, pins
from parallax_emu.host import LocalHost
from parallax_emu.players import count_clients
from parallax_eqemu import sqlsafe
from parallax_eqemu.eradata import switchreg

ENTRY = f"{pins.REMOTE_PACKAGE_DIR}/bin/parallax-switch"
SERVER_CONFIG = f"{pins.SERVER_DIR}/eqemu_config.json"
TOKEN = re.compile(r"[0-9a-f]{16}")
WHO = re.compile(r"[A-Za-z0-9_.@:-]{1,48}")
# The kinds the Dais may be offered; "event" stays listed because the Dais needs it before it shows any button.
BUTTON_KINDS = ("event", "guildbank-switch", "personaltribute-switch", "server-switch", "live-switch")
NAMED = {"qol.guildbank": "guildbank-switch", "qol.personaltribute": "personaltribute-switch"}
# registry column -> the era.sh switch name `parallax-emu switch` passes (parallax_emu/cli.py)
ERA_COLUMNS = {"throne": "THRONE", "parcels": "PARCELS", "parcelbank": "PARCELBANK", "boats": "BOATS",
               "banners": "BANNERS", "hott": "HOTT", "guildbank": "GUILDBANK", "personaltribute": "PERSONALTRIBUTE",
               "gd_pom_castle": "GD_POM_CASTLE"}
MERCS_COLUMNS = {"mercs_a": "root", "mercs_a_hiring_pok": "hiring_pok", "mercs_a_autonomy": "autonomy",
                 "mercs_a_cleric": "cleric", "mercs_a_auto_roles": "auto_roles", "mercs_a_enchanter": "enchanter",
                 "mercs_a_shaman": "shaman", "mercs_a_rogue": "rogue"}
NO_ACTION = "this switch has no installer action yet"


def registry() -> list[dict]:
    return switchreg.load()


def _descendants(nodes: list[dict], node_id: str) -> list[str]:
    found, frontier = [], [node_id]
    while frontier:
        parent = frontier.pop()
        kids = [n["id"] for n in nodes if n["parent"] == parent]
        found += kids
        frontier += kids
    return sorted(found)


def _column(source: str) -> str | None:
    kind, _, rest = source.partition(":")
    return rest.split(":")[0] if kind == "server" else None


@dataclass
class Plan:
    node_id: str
    state: str
    env: dict
    children: list = field(default_factory=list)
    source: str = ""

    def report(self, dry_run: bool, result: str | None = None, message: str = "") -> dict:
        would = "an era run at the recorded era with " + ", ".join(f"{k}={v}" for k, v in self.env.items())
        if not message:
            cascade = ("; the children keep their settings and are inactive while the parent is off: "
                       + ", ".join(self.children)) if self.children and self.state == "off" else ""
            message = would + cascade + "; the game restarts"
        return {"id": self.node_id, "state": self.state, "dry_run": dry_run, "children": self.children,
                "restart": True, "would_run": would, "result": result or ("dry-run" if dry_run else "ok"),
                "message": message}


def plan(nodes: list[dict], node_id: str, state: str) -> Plan:
    by_id = {n["id"]: n for n in nodes}
    if node_id not in by_id:
        raise ValueError(f"{node_id!r} is not in the registry")
    if state not in ("on", "off"):
        raise ValueError(f"state must be on or off, not {state!r}")
    node = by_id[node_id]
    if node["kind"] == "part":
        raise ValueError(f"{node_id} is a part: it follows its parent {node['parent']} and has no state of its own")
    if node["kind"] != "switch":
        raise ValueError(f"{node_id}: {NO_ACTION}")
    column = _column(node["state_source"])
    if column in ERA_COLUMNS:
        env = {ERA_COLUMNS[column]: state}
    elif column in MERCS_COLUMNS:
        name = MERCS_COLUMNS[column]
        env = {"MERCS_A": f"{name}={state}"}
    else:
        raise ValueError(f"{node_id}: {NO_ACTION}")
    return Plan(node_id, state, env, _descendants(nodes, node_id), node["state_source"])


def button_kind(found: Plan) -> str:
    return NAMED.get(found.node_id, "server-switch")


def dispatch_table(nodes: list[dict]) -> list[dict]:
    """Every registry switch with its dispatch status here (same shape as the private helper's table)."""
    table = []
    for node in nodes:
        row = {"id": node["id"], "label": node.get("label", ""), "status": "none", "kind": "", "restart": False, "reason": ""}
        if node["kind"] == "part":
            row.update(status="part", reason=f"follows its parent {node['parent']}")
        elif node["id"] == "events" or node["parent"] == "events":
            row.update(status="own-page", reason="changed on the Events calendar")
        elif _column(node["state_source"]) == "hotzones":
            row.update(status="own-page", reason="changed on the Hot zones page")
        else:
            try:
                found = plan(nodes, node["id"], "on")
            except ValueError as error:
                row["reason"] = NO_ACTION if NO_ACTION in str(error) else str(error).split(": ", 1)[-1]
            else:
                row.update(status="button", kind=button_kind(found), restart=True)
        table.append(row)
    return table


def button_switches() -> list[dict]:
    by_id = {n["id"]: n for n in registry()}
    return [{"id": r["id"], "kind": r["kind"], "restart": r["restart"], "source": by_id[r["id"]]["state_source"]}
            for r in dispatch_table(registry()) if r["status"] == "button"]


def unavailable_reasons() -> dict:
    return {r["id"]: r["reason"] for r in dispatch_table(registry()) if r["status"] in ("step2", "none") and r["reason"]}


def confirm_token(subject: str, state: str, now: str) -> str:
    return hashlib.sha256(f"{subject}\0{state}\0{now}".encode()).hexdigest()[:16]


def _query(sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", f"mysql -N --batch \"$(jq -r '.server.database.db' {SERVER_CONFIG})\""],
                          input=sql, capture_output=True, text=True, check=False)


def _buttons_on() -> bool:
    done = _query("SELECT dais_buttons FROM parallax_server WHERE id = 1;")
    return done.returncode == 0 and done.stdout.strip() == "1"


def _buttons_unreadable() -> str | None:
    done = _query("SELECT dais_buttons FROM parallax_server WHERE id = 1;")
    if done.returncode == 0:
        return None
    lines = (done.stderr or "").strip().splitlines()
    return ("the content-buttons setting could not be read" + (f" ({lines[-1][:160]})" if lines else "")
            + "; run the helper as the Dais does, through its sudo rule")


def _players() -> int | None:
    done = subprocess.run(["bash", "-c", "(sleep 1; printf 'api get_client_list\\r\\n'; sleep 2) | timeout 6 nc 127.0.0.1 9000"],
                          capture_output=True, text=True, check=False)
    return count_clients(done.stdout)


def _fingerprint(subject: str) -> str:
    try:
        node = next(n for n in registry() if n["id"] == subject)
    except StopIteration:
        return f"unreadable:{os.getpid()}"
    column = _column(node["state_source"])
    if not column or not re.fullmatch(r"[a-z_]{1,32}", column):
        return f"unreadable:{os.getpid()}"
    done = _query(f"SELECT {column} FROM parallax_server WHERE id = 1;")
    return done.stdout.strip() if done.returncode == 0 else f"unreadable:{os.getpid()}"


def _button_problem(kind: str) -> str | None:
    if kind not in BUTTON_KINDS:
        return "this switch has no Dais button yet"
    if not _buttons_on():
        return _buttons_unreadable() or ("Dais buttons need repair: the installer switched them off or never set them "
                                         "on for this server")
    players = _players()
    if players is None:
        return "the player count could not be read; nothing is changed without it"
    if players:
        return f"{players} player(s) online; content buttons work only with none"
    return None


def _log(entry: dict, who: str | None) -> None:
    """One parallax_switch_log row (best effort; a failed write is reported, the change's result stands)."""
    account = os.environ.get("SUDO_USER") or "root"
    who = f"{account}/{who}" if who else account
    sql = ("INSERT INTO parallax_switch_log (who,node_id,state,dry_run,result,message,at) VALUES ("
           + ",".join([sqlsafe.literal(who[:32]), sqlsafe.literal(entry["id"][:48]), sqlsafe.literal(str(entry["state"])[:8]),
                       str(int(entry["dry_run"])), sqlsafe.literal(entry["result"]), sqlsafe.literal(entry["message"][:500])])
           + ",UTC_TIMESTAMP());")
    done = _query(sql)
    if done.returncode:
        print("note: the switch log was not written; database error details withheld", file=sys.stderr)


def _execute(found: Plan) -> int:
    host = LocalHost()
    record = install.server_record(host)
    if not record or record.get("era") is None:
        print("refusing: the recorded era could not be read; nothing changed")
        return 2
    return install.run_era(host, record["era"], False, found.env)


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["--calendar"]:
        from parallax_emu.calendar_host import main as calendar_main
        return calendar_main(arguments)
    if "--hotzones" in arguments:
        at = arguments.index("--hotzones")
        if at + 1 >= len(arguments) or arguments[at + 1] not in ("read", "preview", "confirm"):
            print("hotzones accepts read, preview or confirm", file=sys.stderr)
            return 2
        from parallax_eqemu import hotzones_command
        return hotzones_command.main([arguments[at + 1], *arguments[:at], *arguments[at + 2:]])
    parser = argparse.ArgumentParser(prog="parallax-switch", description="toggle one registry switch on this host")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--id")
    what.add_argument("--setting", help="numeric rule or login.shared")
    what.add_argument("--policy", action="store_true")
    parser.add_argument("--state")
    parser.add_argument("--value")
    parser.add_argument("--who")
    parser.add_argument("--json", action="store_true")
    step = parser.add_mutually_exclusive_group()
    step.add_argument("--dry-run", action="store_true")
    step.add_argument("--confirm")
    args = parser.parse_args(argv if argv is not None else arguments)
    if args.confirm is not None and not TOKEN.fullmatch(args.confirm):
        parser.error("--confirm takes the 16-hex token a --dry-run gave")
    if args.who is not None and not WHO.fullmatch(args.who):
        parser.error("--who takes 1-48 of A-Z a-z 0-9 _ . @ : -")
    if args.policy:
        policy = {"buttons": _buttons_on(), "kinds": list(BUTTON_KINDS), "switches": button_switches(),
                  "unavailable": unavailable_reasons(), "players_online": _players(), "never_for": "gm",
                  "confirm": "dry-run token"}
        unreadable = None if policy["buttons"] else _buttons_unreadable()
        if unreadable:
            policy["message"] = unreadable
        elif not policy["buttons"]:
            policy["message"] = "Dais buttons need repair on this server: the installer has not switched them on."
        from parallax_eqemu import shared_login
        login = shared_login.policy()
        if login:
            policy["shared_login"] = login
        from parallax_eqemu.hotzones_command import capability_status
        policy["capabilities"] = {"hotzones_manual": capability_status(), "events_calendar": True}
        from parallax_eqemu import rule_settings
        numbers = rule_settings.policy()
        if numbers:
            policy["numbers"] = numbers
        print(json.dumps(policy) if args.json else
              f"content buttons {'on' if policy['buttons'] else 'UNREADABLE' if unreadable else 'off'}; kinds "
              f"{', '.join(policy['kinds'])}; players online {policy['players_online']}")
        return 0
    if not args.dry_run and args.confirm is None:
        parser.error("send --dry-run or --confirm")
    if args.setting is not None:
        if args.value is None or args.state is not None:
            parser.error("--setting takes --value")
    elif args.state is None or args.value is not None:
        parser.error("--id takes --state on|off")

    def finish(entry: dict, code: int, audit_state=None) -> int:
        _log(entry, args.who)
        print(json.dumps(entry) if args.json else entry["message"])
        return code

    def refused_for(node_id, state, message: str) -> int:
        return finish({"id": node_id, "state": state, "dry_run": args.dry_run, "children": [], "restart": False,
                       "would_run": "", "result": "refused", "message": message}, 2)

    def refused(message: str) -> int:
        return refused_for(args.id, args.state, message)

    if args.setting is not None:
        from parallax_eqemu import rule_settings
        if args.setting in rule_settings.registry():
            return rule_settings.change(args, finish, refused_for, _players, _buttons_on, confirm_token)
        if args.setting != "login.shared":
            return refused_for(f"setting:{args.setting}", args.value, "refusing: no such setting here; nothing changed")
        from parallax_eqemu import shared_login
        return shared_login.change(args, finish, refused_for)

    try:
        found = plan(registry(), args.id, args.state)
    except (ValueError, OSError, KeyError) as error:
        return refused(f"refusing: {error}; nothing changed")
    problem = _button_problem(button_kind(found))
    if problem:
        return refused(f"refusing: {problem}; nothing changed")
    token = confirm_token(args.id, args.state, _fingerprint(args.id))
    if args.dry_run:
        return finish({**found.report(dry_run=True), "confirm": token}, 0)
    if args.confirm != token:
        return refused("refusing: no matching preview (it changed since, or none was made); preview again; nothing changed")
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = _execute(found)
    result = "ok" if code == 0 else ("refused" if code == 2 else "failed")
    text = output.getvalue().strip()
    entry = found.report(dry_run=False, result=result, message=text.splitlines()[-1] if text else result)
    return finish(entry, 0 if code == 0 else (2 if code == 2 else 1))


if __name__ == "__main__":
    sys.exit(main())
