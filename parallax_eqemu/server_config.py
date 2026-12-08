"""Render eqemu_config.json for a vanilla base install and for the PoP profile."""

import argparse
import copy
import json
import os
import secrets
import sys
import tempfile

from parallax_emu import login, pins


def shared_login_entry(address: str) -> dict:
    return {"account": "", "password": "", "host": address, "port": "5998", "legacy": "0"}


def add_shared_login(config: dict, address: str) -> dict:
    """Add the shared login server as loginserver2, keeping the local loginserver1 (spec 2026-10-12)."""
    result = copy.deepcopy(config)
    world = result.setdefault("server", {}).setdefault("world", {})
    if "loginserver" in world:
        raise ValueError("config uses the singular 'loginserver' key; convert it to loginserver1 first")
    if "loginserver1" not in world:
        raise ValueError("config has no loginserver1 (its own login server); not changed")
    current = world.get("loginserver2")
    if current and current.get("host") != address:
        raise ValueError(f"loginserver2 already points at {current.get('host')}; not changed")
    world["loginserver2"] = shared_login_entry(address)
    return result


def render_base(config: dict, *, long_name: str, short_name: str, address: str,
                login_password: str, world_key: str, shared_login: str = "") -> dict:
    result = copy.deepcopy(config)
    server = result.setdefault("server", {})
    # The official installer leaves QueryServ pointed at a Docker host named "mariadb".
    server["qsdatabase"] = dict(server.get("database", {}))
    # The game client is told this address for chat and mail; empty or 127.0.0.1 breaks it on the LAN.
    server["ucs"] = {**server.get("ucs", {}), "host": address}
    server["ucs"].setdefault("port", "7778")
    world = server.setdefault("world", {})
    for name in ("loginserver", "loginserver2", "loginserver3"):
        world.pop(name, None)
    world["loginserver1"] = {"account": "", "password": login_password, "host": "127.0.0.1",
                             "port": "5998", "legacy": "0"}
    if shared_login:
        world["loginserver2"] = shared_login_entry(shared_login)
    world["telnet"] = {"ip": "127.0.0.1", "port": "9000", "enabled": "true"}
    world["tcp"] = {"ip": "127.0.0.1", "port": "9001"}
    world["longname"] = long_name
    world["shortname"] = short_name
    world["address"] = address
    world["localaddress"] = address
    world["key"] = world_key
    world["locked"] = False
    launcher = result.setdefault("web-admin", {}).setdefault("launcher", {})
    launcher.update({"runSharedMemory": True, "runLoginserver": True, "runQueryServ": True,
                     "runUcs": True, "isRunning": False})
    launcher.setdefault("minZoneProcesses", 5)
    result.setdefault("spire", {})["launcher_start"] = True
    return result


def fresh(skeleton: dict, *, db_password: str, database: str, user: str = "eqemu") -> dict:
    """A new server's config from remote/skeleton/eqemu_config.json (an install with no stock installer, PLAN v2
    2026-12-04): the game database and QueryServ's (the same) with the password. The names, address, world key and
    login password stay for render_base. user: the database user (a .74 rehearsal has its own). Refuses a skeleton that
    already holds a secret, a name or an address."""
    world = skeleton.get("server", {}).get("world", {})
    held = [name for name, value in (
        ("database password", skeleton.get("server", {}).get("database", {}).get("password")),
        ("qsdatabase password", skeleton.get("server", {}).get("qsdatabase", {}).get("password")),
        ("world key", world.get("key")), ("login password", (world.get("loginserver1") or {}).get("password")),
        ("longname", world.get("longname")), ("shortname", world.get("shortname")),
        ("address", world.get("address"))) if value]
    if held:
        raise ValueError(f"the skeleton already has: {', '.join(held)}")
    result = copy.deepcopy(skeleton)
    result["server"]["database"].update({"db": database, "username": user, "password": db_password})
    result["server"]["qsdatabase"] = dict(result["server"]["database"])
    return result


def render_pop(config: dict) -> dict:
    result = copy.deepcopy(config)
    launcher = result.setdefault("web-admin", {}).setdefault("launcher", {})
    zones = [zone for zone in launcher.get("staticZones", "").split(",") if zone and zone not in pins.NOT_ZONES]
    zones += [zone for zone in pins.POP_STATIC_ZONES if zone not in zones]
    launcher["staticZones"] = ",".join(zones)
    return result


def boat_zones(config: dict, state: str, sailing: list[str] | None = None) -> dict:
    """The boat-only zones (pins.BOAT_STATIC_ZONES) always on while the route ships sail, off the list otherwise
    (owner ruling 2026-11-22: an operator who does not want them running pays nothing). Order of the rest kept.
    pins.NOT_STATIC_ZONES (abysmal, natimbi) always leave the list.
    sailing: the zones an enabled route sails through (era.sh); only those of the list go on."""
    if state not in ("on", "off"):
        raise ValueError(f"state must be on or off, not {state!r}")
    result = copy.deepcopy(config)
    launcher = result.setdefault("web-admin", {}).setdefault("launcher", {})
    zones = [zone for zone in launcher.get("staticZones", "").split(",")
             if zone and zone not in pins.BOAT_STATIC_ZONES and zone not in pins.NOT_STATIC_ZONES]
    if state == "on":
        zones += [zone for zone in pins.BOAT_STATIC_ZONES if sailing is None or zone in sailing]
    launcher["staticZones"] = ",".join(zones)
    return result


VAULT_ZONE = "guildhall"


def vault_zone(config: dict, state: str) -> dict:
    """The guild vault (guildbank switch, owner 2026-12-01): guildhall always up like PoK while the switch is on, off
    the static list otherwise. Order of the rest kept."""
    if state not in ("on", "off"):
        raise ValueError(f"state must be on or off, not {state!r}")
    result = copy.deepcopy(config)
    launcher = result.setdefault("web-admin", {}).setdefault("launcher", {})
    zones = [zone for zone in launcher.get("staticZones", "").split(",") if zone and zone != VAULT_ZONE]
    if state == "on":
        zones.append(VAULT_ZONE)
    launcher["staticZones"] = ",".join(zones)
    return result


def _write_atomically(path: str, config: dict) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    stat = os.stat(path)
    with tempfile.NamedTemporaryFile("w", dir=directory, delete=False) as handle:
        json.dump(config, handle, indent=1)
        temporary = handle.name
    os.chown(temporary, stat.st_uid, stat.st_gid)
    os.chmod(temporary, stat.st_mode & 0o777)
    os.replace(temporary, path)


def _fresh_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if not args.skeleton:
        parser.error("fresh needs --skeleton")
    password = sys.stdin.read()
    if not password:
        print("no database password on stdin", file=sys.stderr)
        return 2
    with open(args.skeleton) as handle:
        skeleton = json.load(handle)
    try:
        config = fresh(skeleton, db_password=password, database=args.database, user=args.user)
    except ValueError as error:
        print(f"not written: {error}", file=sys.stderr)
        return 2
    if not login.write_new_private(args.file, config):
        print(f"{args.file} exists; not changed", file=sys.stderr)
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("base", "pop", "shared-login", "boat-zones", "vault-zone", "fresh"))
    parser.add_argument("--file", required=True)
    parser.add_argument("--long-name")
    parser.add_argument("--short-name")
    parser.add_argument("--address")
    parser.add_argument("--shared-login", default="")
    parser.add_argument("--state", choices=("on", "off"))
    parser.add_argument("--skeleton", help="fresh: the skeleton config (the database password on stdin)")
    parser.add_argument("--database", default="peq", help="fresh: the game database's name")
    parser.add_argument("--user", default="eqemu", help="fresh: the database user")
    parser.add_argument("--sailing", help="boat-zones: comma-separated zones an enabled route sails through")
    args = parser.parse_args(argv)
    if args.mode == "fresh":
        return _fresh_command(args, parser)
    with open(args.file) as handle:
        config = json.load(handle)
    if args.mode == "base":
        if not (args.long_name and args.short_name and args.address):
            parser.error("base needs --long-name, --short-name and --address")
        world = config.get("server", {}).get("world", {})
        login_password = (world.get("loginserver1") or {}).get("password") or secrets.token_hex(16)
        world_key = world.get("key")
        if not world_key or world_key == "somerandomlongstringofcharacters":
            world_key = secrets.token_hex(32)
        config = render_base(config, long_name=args.long_name, short_name=args.short_name,
                             address=args.address, login_password=login_password, world_key=world_key,
                             shared_login=args.shared_login)
    elif args.mode == "shared-login":
        if not args.address:
            parser.error("shared-login needs --address")
        try:
            config = add_shared_login(config, args.address)
        except ValueError as error:
            print(f"not changed: {error}", file=sys.stderr)
            return 3
    elif args.mode == "boat-zones":
        if not args.state:
            parser.error("boat-zones needs --state on|off")
        sailing = None if args.sailing is None else [zone for zone in args.sailing.lower().split(",") if zone]
        changed = boat_zones(config, args.state, sailing)
        if changed == config:
            return 0
        config = changed
    elif args.mode == "vault-zone":
        if not args.state:
            parser.error("vault-zone needs --state on|off")
        changed = vault_zone(config, args.state)
        if changed == config:
            return 0
        config = changed
    else:
        config = render_pop(config)
    _write_atomically(args.file, config)
    return 0


if __name__ == "__main__":
    sys.exit(main())
