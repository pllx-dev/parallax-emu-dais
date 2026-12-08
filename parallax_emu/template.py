"""Build and verify a server template's manifest.json."""

import argparse
import hashlib
import json
import os
import subprocess
import sys

from parallax_emu import carried_checksums as carried_rows

MANIFEST = "manifest.json"
SCHEMA = "schema.sql.zst"
# what an install from the template alone loads (format 2, PLAN v2 2026-12-04: no stock EQEmu installer underneath)
INSTALL_FILES = ("content.sql.zst", "layer-backup.tar.zst", "maps.tar.zst", "quests.tar.zst", SCHEMA)
# Bot, merc and login tables (world database:dump's --bot/--merc/--login categories) whose rows are content, not a
# player's: schema.sql.zst carries their rows with the categories' structure. Sources: common/database_schema.h
# GetBotTables/GetMercTables/GetLoginTables; content/system/notes/tables/{bots,mercs,login}.md (rows on vanilla .72).
REFERENCE_TABLES = (
    "bot_command_settings", "bot_create_combinations", "bot_spell_casting_chances", "bot_spells_entries",
    "login_server_list_types",
    "merc_armorinfo", "merc_inventory", "merc_merchant_entries", "merc_merchant_template_entries",
    "merc_merchant_templates", "merc_name_types", "merc_npc_types", "merc_spell_list_entries", "merc_spell_lists",
    "merc_stance_entries", "merc_stats", "merc_subtypes", "merc_templates", "merc_types", "merc_weaponinfo",
)


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(directory: str, *, name: str, source: str, schema_version: int,
                   eqemu_version: str, dais_version: str, build: str | None = None,
                   audit_layer: str | None = None, edition: str | None = None,
                   carried_checksums: dict | None = None) -> dict:
    """build: the sha256 of the server build the template needs (the ToB bundle); audit_layer: the layer it carries
    as recorded (a template taken from a live server, installers design 0ff17e4). Older templates name neither."""
    files = {}
    for entry in sorted(os.listdir(directory)):
        path = os.path.join(directory, entry)
        if entry == MANIFEST or not os.path.isfile(path):
            continue
        files[entry] = {"sha256": _sha256(path), "bytes": os.path.getsize(path)}
    manifest = {"name": name, "source": source, "schema_version": schema_version,
                "eqemu_version": eqemu_version, "dais_version": dais_version, "files": files}
    if SCHEMA in files:
        manifest["format"] = 2
    if edition:
        manifest["edition"] = edition
    if build:
        manifest["build"] = build
    if audit_layer:
        manifest["audit_layer"] = audit_layer
    if carried_checksums is not None:
        manifest["carried_checksums"] = carried_checksums
    return manifest


def edition(directory: str) -> str | None:
    """The edition a format 2 template names; None for an older one."""
    with open(os.path.join(directory, MANIFEST)) as handle:
        return json.load(handle).get("edition")


def requirements(directory: str) -> tuple[str | None, str | None]:
    """(build, audit_layer) the template's manifest names; None for each it does not."""
    with open(os.path.join(directory, MANIFEST)) as handle:
        manifest = json.load(handle)
    return manifest.get("build"), manifest.get("audit_layer")


def carried_pack(directory: str, pack_json: str) -> str:
    """The pack version a template already holds: a template taken from a live server (build-template --from-live)
    names the audit layer recorded there; when that is this pack's layer for an edition, the server it came from ran
    this pack, so its content is the pack's and the layer's. "" otherwise (the pack must be applied again)."""
    _, layer = requirements(directory)
    with open(pack_json) as handle:
        pack = json.load(handle)
    layers = {entry.get("layer") for entry in (pack.get("audit") or {}).values()}
    return pack["version"] if layer and layer in layers else ""


def verify(directory: str, manifest_sha256: str | None = None) -> list[str]:
    """Problems with the template in directory; manifest_sha256 pins manifest.json itself."""
    manifest_path = os.path.join(directory, MANIFEST)
    if not os.path.isfile(manifest_path):
        return [f"missing: {MANIFEST}"]
    if manifest_sha256 and _sha256(manifest_path) != manifest_sha256:
        return [f"checksum mismatch: {MANIFEST}"]
    with open(manifest_path) as handle:
        manifest = json.load(handle)
    problems = []
    for entry, expected in sorted(manifest["files"].items()):
        path = os.path.join(directory, entry)
        if not os.path.isfile(path):
            problems.append(f"missing: {entry}")
        elif _sha256(path) != expected["sha256"]:
            problems.append(f"checksum mismatch: {entry}")
    return problems


def installable(directory: str, manifest_sha256: str | None = None) -> list[str]:
    """Problems that keep an install from loading this template on its own: verify()'s, then format 2 with every
    install file, the build and the audit layer named. [] when it can be installed."""
    problems = verify(directory, manifest_sha256)
    if problems and problems[0] in (f"missing: {MANIFEST}", f"checksum mismatch: {MANIFEST}"):
        return problems
    with open(os.path.join(directory, MANIFEST)) as handle:
        manifest = json.load(handle)
    if manifest.get("format") != 2:
        problems.append(f"not a format 2 template (no {SCHEMA}): it needs a stock base under it")
    problems += [f"no {name}" for name in INSTALL_FILES if name not in manifest["files"] and name != SCHEMA]
    if not manifest.get("edition"):
        problems.append("no edition")
    if not manifest.get("build"):
        problems.append("no build")
    if not manifest.get("audit_layer"):
        problems.append("no audit layer")
    elif not carried_rows.valid(manifest.get("carried_checksums")):
        problems.append("missing or invalid carried checksums for the audit layer")
    return problems


def check_carried(directory: str, database: str) -> list[str]:
    with open(os.path.join(directory, MANIFEST)) as handle:
        manifest = json.load(handle)
    expected = manifest.get("carried_checksums")
    if not carried_rows.valid(expected):
        return ["missing or invalid carried checksums"]
    actual = carried_rows.collect(database, manifest["audit_layer"])
    return [f"carried checksum mismatch: {table}" for table in sorted(actual.keys() | expected.keys())
            if actual.get(table) != expected.get(table)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("verify")
    check.add_argument("directory")
    ready = commands.add_parser("installable", help="exit 1, with the problems, unless an install can load it alone")
    ready.add_argument("directory")
    ready.add_argument("--manifest-sha256")
    commands.add_parser("reference-tables", help="the bot, merc and login tables whose rows a template keeps")
    carried = commands.add_parser("carried-pack", help="print the pack version the template already holds, if any")
    carried.add_argument("directory")
    carried.add_argument("pack_json")
    compare = commands.add_parser("check-carried", help="check the installed layer tables against the template")
    compare.add_argument("directory")
    compare.add_argument("database")
    build = commands.add_parser("build")
    build.add_argument("--checksum-database", help="record the post-era rows of the source layer tables")
    build.add_argument("directory")
    for option in ("--name", "--source", "--eqemu-version", "--dais-version"):
        build.add_argument(option, required=True)
    build.add_argument("--build")
    build.add_argument("--audit-layer")
    build.add_argument("--edition")
    build.add_argument("--schema-version", type=int, required=True)
    args = parser.parse_args(argv)
    if args.command == "verify":
        problems = verify(args.directory)
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    if args.command == "installable":
        problems = installable(args.directory, args.manifest_sha256)
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    if args.command == "reference-tables":
        print("\n".join(REFERENCE_TABLES))
        return 0
    if args.command == "carried-pack":
        print(carried_pack(args.directory, args.pack_json))
        return 0
    try:
        if args.command == "check-carried":
            problems = check_carried(args.directory, args.database)
            for problem in problems:
                print(problem)
            return int(bool(problems))
        checksums = carried_rows.collect(args.checksum_database, args.audit_layer) if args.checksum_database else None
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"could not check carried tables: {error}", file=sys.stderr)
        return 1
    manifest = build_manifest(args.directory, name=args.name, source=args.source,
                              schema_version=args.schema_version, eqemu_version=args.eqemu_version,
                              dais_version=args.dais_version, build=args.build, audit_layer=args.audit_layer,
                              edition=args.edition, carried_checksums=checksums)
    with open(os.path.join(args.directory, MANIFEST), "w") as handle:
        json.dump(manifest, handle, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
