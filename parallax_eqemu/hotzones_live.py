"""Install and manage the local manual hot-zone runner."""
import json
import os
import pwd
import re
import secrets
import subprocess
import sys
from pathlib import Path

from parallax_eqemu import hotzones_config as binding
from parallax_eqemu import hotzones_install


def console_port(server_dir):
 # The console (world.telnet) is distinct from the zone-server link (world.tcp).
 telnet=json.loads((Path(server_dir)/'eqemu_config.json').read_text())['server']['world'].get('telnet',{})
 raw=telnet.get('port','9001')
 if ((telnet.get('enabled') is not True and telnet.get('enabled')!='true')
     or telnet.get('ip','127.0.0.1') not in ('127.0.0.1','0.0.0.0')
     or type(raw) not in (str,int) or re.fullmatch('[0-9]+',str(raw)) is None
     or not 1<=int(raw)<=65535):
  raise ValueError('native IPv4 world console is disabled or misconfigured')
 return int(raw)

CONFIG = Path("/etc/parallax-eqemu/hotzones.json")
SYSTEMD = Path("/etc/systemd/system")
STATE_DIR = "/var/lib/parallax-eqemu/hotzones"
SERVER_DIR = "/home/eqemu/server"
PACKAGE_DIR = "/opt/parallax-eqemu"
TIMER = "parallax-hotzones.timer"


def _run(*command) -> str:
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def dais_info(unit: str = "dais.service") -> dict:
    # Both systemd and the container supervisor use this installed service file.
    shown = (SYSTEMD / unit).read_text()
    path = re.search(r"^ExecStart=(/\S+) http:serve ", shown, re.M)
    port = re.search(r"--port[ =](\d+)", shown)
    user = re.search(r"^User=(\S+)$", shown, re.M)
    if not (path and port and user):
        raise ValueError(f"cannot read the Dais service {unit}")
    return {"unit": unit, "executable": path.group(1), "port": int(port.group(1)), "uid": pwd.getpwnam(user.group(1)).pw_uid}


def build_config(server_dir: str, package_dir: str, dais: dict, existing: dict | None) -> dict:
    server = Path(server_dir)
    database = json.loads((server / "eqemu_config.json").read_text())["server"]["database"]["db"]
    info = server.stat()
    return binding.validate({
        "format": 1, "install_id": existing["install_id"] if existing else secrets.token_hex(16),
        "server_dir": str(server), "package_dir": package_dir, "state_dir": STATE_DIR,
        "game_database": database, "auth_database": database,
        "dais_unit": dais["unit"], "dais_executable": dais["executable"], "dais_port": dais["port"],
        "dais_uid": dais["uid"], "server_uid": info.st_uid, "server_gid": info.st_gid,
        "world_executable": str(server / "bin/world"), "zone_executable": str(server / "bin/zone"),
        "world_port": console_port(server), "write_capability": bool(existing and existing["write_capability"])})


def _existing() -> dict | None:
    return binding.load(CONFIG) if CONFIG.exists() else None


def _config() -> dict:
    return build_config(SERVER_DIR, PACKAGE_DIR, dais_info(), _existing())


def _repository(config: dict):
    from parallax_eqemu.hotzones_db import SQL, Repository
    return Repository(SQL(config["game_database"]))


def _prepare_dirs() -> None:
    CONFIG.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    Path(STATE_DIR).parent.mkdir(mode=0o700, parents=True, exist_ok=True)


def status() -> dict:
    existing = _existing()
    if existing is None:
        return {"installed": False}
    return {"installed": hotzones_install.verify(CONFIG, existing, SYSTEMD), "capability": existing["write_capability"],
            "install_id": existing["install_id"], "desired": _repository(existing).desired()}


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    action = args[0] if args else ""
    if action == "switch" and (len(args) != 2 or args[1] not in ("on", "off")):
        print("usage: hotzones_live switch on|off", file=sys.stderr)
        return 2
    if action not in ("status", "install", "undo", "switch"):
        print("usage: python3 -m parallax_eqemu.hotzones_live status|install|undo|switch on|off", file=sys.stderr)
        return 2
    try:
        if action == "status":
            print(json.dumps(status(), sort_keys=True, default=str))
            return 0
        if action == "install":
            _prepare_dirs()
            config = _config()
            hotzones_install.install(CONFIG, config, SYSTEMD, _repository(config))
            _run("systemctl", "daemon-reload")
            _run("systemctl", "enable", "--now", TIMER)
            print(f"hot zones installed (capability {'on' if config['write_capability'] else 'off'}); timer {TIMER} on")
            return 0
        if action == "undo":
            config = _existing()
            if config is None:
                print("hot zones are not installed; nothing to undo")
                return 0
            _run("systemctl", "disable", "--now", TIMER)
            hotzones_install.undo(CONFIG, config, SYSTEMD, _repository(config))
            _run("systemctl", "daemon-reload")
            print("hot zones undone (schema and saved choices kept)")
            return 0
        config = _existing()
        if config is None:
            raise ValueError("hot zones are not installed")
        new = hotzones_install.switch(CONFIG, SYSTEMD, _repository(config), args[1] == "on")
        print(f"hot zones capability {'on' if new['write_capability'] else 'off'}")
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"hot zones {action} refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
