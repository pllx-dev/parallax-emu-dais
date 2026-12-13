"""Operator commands for working with Parallax release packages."""
import argparse
import subprocess
import sys
from parallax_emu import assets, install, switches as switch_rules
from parallax_emu.host import host_for
from parallax_emu.record import RecordUnreadable


def main(argv=None):
    parser = argparse.ArgumentParser(prog="parallax-emu")
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect-template", help="stage a verified edition template from a public release")
    collect.add_argument("edition", choices=("parallax-ldon", "classic-pop"))
    collect.add_argument("--release", required=True)
    collect.add_argument("--manifest-sha256", required=True)
    collect.add_argument("--directory", required=True)
    target = argparse.ArgumentParser(add_help=False)
    target.add_argument("--host", default="local")
    for name in ("verify", "status"):
        commands.add_parser(name, parents=[target])
    era = commands.add_parser("era", parents=[target])
    era.add_argument("era", nargs="?", type=int, choices=range(7))
    era.add_argument("--force", action="store_true")
    toggle = commands.add_parser("switch", parents=[target])
    toggle.add_argument("name", help="era content category or mercs_a, mercs_a.<switch>, parcelbank, throne, parcels, boats, banners, guildbank, personaltribute, hott, extras.gd_pom_castle")
    toggle.add_argument("state", choices=("on", "off"))
    toggle.add_argument("--force", action="store_true")
    zone = commands.add_parser("time-zone", parents=[target])
    zone.add_argument("action", choices=("status", "set", "apply", "undo"))
    zone.add_argument("zone", nargs="?")
    args = parser.parse_args(argv)
    try:
        if args.command == "collect-template":
            print(assets.collect_template(args.directory, args.edition, args.release, args.manifest_sha256))
            return 0
        host = host_for(args.host)
        if args.command == "verify":
            return install.verify(host)
        if args.command == "time-zone":
            if bool(args.zone) != (args.action == "set"):
                parser.error("only time-zone set takes a zone, and it requires one")
            return install.script(host, "time_zone.sh", {"MODE": args.action, "TIME_ZONE": args.zone or ""})
        record = install.server_record(host)
        if not record or record["edition"] not in install.pins.EDITION_TEMPLATES:
            raise ValueError("a recorded template edition is required")
        if args.command == "status" or args.command == "era" and args.era is None:
            print(f"{record['edition']}, era {record['era']}")
            return 0
        if args.command == "era":
            return install.run_era(host, args.era, args.force)
        if record["era"] is None:
            raise ValueError("set the era before changing switches")
        if args.name in ("extras.gd_pom_castle", "gd_pom_castle"):
            switches = {"GD_POM_CASTLE": args.state}
        elif args.name == "mercs_a":
            switches = {"MERCS_STEP": args.state}
        elif args.name.startswith("mercs_a."):
            name = args.name.partition(".")[2]
            if name not in ("root", "system", "hiring_pok", "autonomy", "cleric", "auto_roles", "enchanter", "shaman", "rogue"):
                raise ValueError("unknown Mercs switch")
            switches = {"MERCS_A": ("root" if name == "system" else name) + "=" + args.state}
        elif args.name in ("throne", "parcels", "parcelbank", "boats", "banners", "guildbank", "personaltribute", "hott"):
            switches = {args.name.upper(): args.state}
        else:
            setting = f"{args.name}={args.state}"
            switch_rules.parse_switch(setting)
            switches = {"SWITCHES": setting}
        return install.run_era(host, record["era"], args.force, switches)
    except (ValueError, OSError, subprocess.CalledProcessError, RecordUnreadable) as error:
        print(f"{args.command} failed: {error}", file=sys.stderr)
        return 1
