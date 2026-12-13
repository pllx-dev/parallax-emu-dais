"""Shared login uses a host answer snapshot on Docker and the world config on native installs."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import subprocess
import time

from parallax_emu import pins as settings
from parallax_eqemu import server_config
from parallax_eqemu.hotzones_local import PowerLease
from parallax_eqemu.eradata.login_setting import address

KEY = "login.shared"


def connected(host):
    if not host:
        return False
    result = subprocess.run(["ss", "-Htnp", "state", "established", "dport", "=", ":5998"],
                            capture_output=True, text=True, check=True)
    peers = {f"{host}:5998", f"[::ffff:{host}]:5998"}
    return any(peers.intersection(line.split()) and '"world"' in line for line in result.stdout.splitlines())


def snapshot(path):
    if path.is_symlink():
        raise ValueError("Unsupported server configuration path.")
    raw = path.read_bytes()
    world = json.loads(raw)["server"]["world"]
    if "loginserver" in world or world["loginserver1"]["host"] != "127.0.0.1":
        raise ValueError("Local login needs repair.")
    effective = ""
    if "loginserver2" in world:
        entry = world["loginserver2"]
        effective = address(entry["host"] + ":yes")
        if entry != server_config.shared_login_entry(effective):
            raise ValueError("A custom second login entry cannot be overwritten.")
    identity = [world[k] for k in ("longname", "shortname", "address")]
    host = os.environ.get("PARALLAX_LOGIN_SNAPSHOT")
    saved = effective
    if host is not None:
        data = json.loads(host)
        if data["identity"] != identity:
            raise ValueError("World name or advertised address differs from installer answers.")
        saved = address(data["value"])
    elif Path("/.dockerenv").exists():
        raise ValueError("The Docker broker needs an update.")
    return dict(saved=saved, registered=bool(saved), effective=effective, connected=connected(effective),
                world=identity[0], short_name=identity[1], advertised=identity[2], restart=True,
                setting=KEY), hashlib.sha256(raw + (host or "").encode()).hexdigest()


def policy():
    try:
        return snapshot(Path(settings.SERVER_DIR) / "eqemu_config.json")[0]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return None


def lease():
    user = pwd.getpwnam(settings.SERVER_USER)
    return PowerLease(Path(settings.SERVER_DIR) / "pllx-power.lock", user.pw_uid, user.pw_gid)


def backup():
    script = Path(settings.REMOTE_PACKAGE_DIR) / "remote/backup.sh"
    done = subprocess.run(["bash", str(script)], capture_output=True, text=True, check=True)
    if not any(line.startswith("BACKUP_DIR=/") for line in done.stdout.splitlines()):
        raise ValueError("Backup could not be verified.")


def game(start):
    # Only these two fixed shell fragments ever run. No submitted value goes into shell text.
    action = "launcher_start; wait_for_zone_count 1 300" if start else "launcher_stop"
    subprocess.run(["bash", "-euc", 'source "$1"; ' + action, "login",
                    str(Path(settings.REMOTE_PACKAGE_DIR) / "remote/lib.sh")], capture_output=True, check=True)


def verify(host):
    for _ in range(20):
        if connected("127.0.0.1") and (not host or connected(host)):
            return
        time.sleep(1)
    raise RuntimeError("World login connection failed.")


def apply(path, target, status):
    previous = server_config.shared_login_entry(status["effective"]) if status["effective"] else None
    written = False
    try:
        game(False)
        # The launcher writes its own state during stop. Preserve it.
        config = json.loads(path.read_bytes())
        world = config["server"]["world"]
        if (world.get("loginserver2") != previous or world["loginserver1"]["host"] != "127.0.0.1"
                or (world["longname"], world["shortname"], world["address"]) !=
                (status["world"], status["short_name"], status["advertised"])):
            raise ValueError("Login configuration changed during shutdown.")
        if target:
            config = server_config.add_shared_login(config, target)
        else:
            world.pop("loginserver2", None)
        server_config._write_atomically(path, config)
        written = True
        game(True)
        verify(target)
        return "ok", "Game restarted. Local login is connected." + (" Shared login is connected." if target else "")
    except (ValueError, KeyError, RuntimeError, OSError, subprocess.SubprocessError):
        try:
            if not written:
                game(True)
                return "failed", "Login settings changed or the game could not stop. Check the server."
            game(False)
            config = json.loads(path.read_bytes())
            world = config["server"]["world"]
            if world.get("loginserver2") == (server_config.shared_login_entry(target) if target else None):
                world.pop("loginserver2", None)
                if previous:
                    world["loginserver2"] = previous
                server_config._write_atomically(path, config)
            game(True)
            verify(status["effective"])
            return "failed", "The new connection failed. Previous login settings restored."
        except (ValueError, KeyError, RuntimeError, OSError, subprocess.SubprocessError):
            return "failed", "Recovery failed. Check the game and restore the verified backup."


def change(args, finish, refused):
    from parallax_emu import switchctl as ctl
    subject = "setting:" + KEY
    path = Path(settings.SERVER_DIR) / "eqemu_config.json"
    try:
        target = address(args.value)
        problem = ctl._button_problem("server-switch")
        if problem:
            return refused(subject, args.value, problem)
        status, digest = snapshot(path)
        if target == status["saved"] == status["effective"]:
            raise ValueError("Shared login is already set to this value.")
        if any(current and target and current != target for current in (status["saved"], status["effective"])):
            raise ValueError("Another shared login is configured. Disable it first.")
        if target:
            advertised = ipaddress.IPv4Address(status["advertised"])
            if advertised.is_loopback or advertised.is_unspecified or not status["world"] or not status["short_name"]:
                raise ValueError("Set a reachable world address and both world names before enabling shared login.")
        token = ctl.confirm_token(subject, args.value, digest + ":" + (args.who or ""))
        message = f"Set shared login to {target or 'off'} for {status['world']}. Local login stays on. The game restarts."
        entry = dict(id=subject, state=args.value, dry_run=args.dry_run, restart=True, children=[],
                     would_run=message, message=message, result="dry-run")
        if args.dry_run:
            return finish(dict(entry, confirm=token), 0)
        if args.confirm != token:
            raise ValueError("Preview again. The login settings may have changed.")
        with lease():
            backup()
            if ctl._players() != 0 or not ctl._buttons_on() or snapshot(path)[1] != digest:
                raise ValueError("Server state changed. Preview again with nobody online.")
            result, message = apply(path, target, status)
        return finish(dict(entry, result=result, message=message), 0 if result == "ok" else 1)
    except ValueError as error:
        return refused(subject, args.value, str(error) if type(error) is ValueError else "Check configuration and power lock.")
    except (OSError, KeyError, TypeError, subprocess.SubprocessError):
        return refused(subject, args.value, "Unable to verify configuration, backup or login state.")
