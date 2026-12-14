"""Install a staged release on a prepared host and run the server's operator scripts."""
import json
import shutil
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

from parallax_emu import checkout, pins, sql, template
from parallax_emu.record import server_record

ROOT = Path(__file__).resolve().parents[1]
PKG = pins.REMOTE_PACKAGE_DIR
CACHE = Path.home() / ".cache/parallax-eqemu"
PACK_NAME = re.compile(r"era-pack-v[0-9]+\.tar\.zst")


def script(host, name, env=None, secrets=()):
    done = host.run_script(str(ROOT / "remote" / name), env=env, check=False)
    for output in (done.stdout, done.stderr):
        for secret in filter(None, secrets):
            output = output.replace(secret, "[redacted]")
        print(output, end="")
    return done.returncode


def seed(host, args, db_password, panel_password, *, source, files, manifest_sha, bundle, build, era=None):
    destination = f"{PKG}/template"
    host.run(f"rm -rf {destination} && mkdir -p {destination}")
    for name in files:
        host.put(str(Path(source) / name), f"{destination}/{name}")
    short = getattr(args, "short_name", "") or re.sub(r"[^a-z0-9]+", "-", args.name.lower()).strip("-")
    code = script(host, "template_install.sh", {
        "EDITION": args.edition, "GUILD_HALL_DEFAULT": "on" if era is not None and era >= 4 else "off", "TEMPLATE": destination, "CHECK_BEFORE_ERA": "1",
        "MANIFEST_SHA256": manifest_sha, "BUNDLE": bundle, "BUNDLE_SHA": build, "DAIS_SHA256": pins.DAIS_SHA256,
        "SERVER_LONG_NAME": args.name, "SERVER_SHORT_NAME": short, "SERVER_ADDRESS": args.ip,
        "SHARED_LOGIN": args.shared_login or "", "DB_PASSWORD": db_password,
    }, secrets=(db_password, panel_password))
    if code:
        print(f"template_install.sh exit {code}; " +
              ("refused, nothing changed" if code == 2 else "left for inspection"))
    return code


def verify(host):
    record = server_record(host)
    if not record:
        print("Missing installed server record")
        return 1
    if record["edition"] != "vanilla" and record["edition"] not in pins.EDITION_TEMPLATES:
        print("Unrecognized installed edition")
        return 1
    scripts = ["verify_base.sh"]
    if record["edition"] in pins.EDITION_TEMPLATES:
        scripts.extend(["verify_pop.sh", "verify_era.sh"])
    codes = [script(host, name) for name in scripts]
    return int(any(codes))


def unpack_data(archive, destination):
    """Extract only the pack's regular data files into a fresh local directory."""
    files = []
    with subprocess.Popen(["zstd", "-dc", "--", archive], stdout=subprocess.PIPE) as decompress:
        try:
            with tarfile.open(fileobj=decompress.stdout, mode="r|") as tar:
                for member in tar:
                    path = Path(member.name)
                    if path.is_absolute() or ".." in path.parts:
                        raise ValueError("invalid path in era pack")
                    if member.isdir():
                        continue
                    parts = path.parts
                    allowed = (parts[:2] in (("content", "era"), ("content", "quests")) or
                               len(parts) >= 4 and parts[:2] == ("parallax_eqemu", "eradata")
                               and parts[2].endswith("_data"))
                    if not member.isreg() or not allowed or path.suffix not in {
                        ".csv", ".gz", ".json", ".lua", ".md", ".org", ".pl", ".sha256", ".sql", ".tar", ".txt"
                    }:
                        raise ValueError(f"unexpected era-pack member {path}")
                    target = destination / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as out, tar.extractfile(member) as source:
                        shutil.copyfileobj(source, out)
                    files.append(str(path))
        finally:
            decompress.stdout.close()
        if decompress.wait():
            raise ValueError("invalid compressed era pack")
    if "content/era/pack.json" not in files or "content/era/switch-defaults.json" not in files:
        raise ValueError("era pack lacks pack.json or switch defaults")
    return files


def install_on_host(host, args, db_password, panel_password, *, where):
    release, digest = pins.EDITION_TEMPLATES[args.edition]
    source = CACHE / release
    problems = template.installable(str(source), digest)
    if problems:
        raise ValueError("; ".join(problems))
    manifest = json.loads((source / template.MANIFEST).read_text())
    if manifest["edition"] != args.edition or manifest["build"] not in (pins.TOB_SHA256, *pins.TEMPLATE_BUILDS):
        raise ValueError("the edition or engine differs from the staged template")
    packs = [name for name in manifest["files"] if PACK_NAME.fullmatch(name)]
    if len(packs) != 1:
        raise ValueError("the public template must pin one era-pack-vN.tar.zst asset")
    include, exclude = checkout.rules((ROOT / "deploy/public/files.txt").read_text())
    runtime = [p for p in checkout.tracked_files(str(ROOT), ("parallax_emu", "parallax_eqemu", "remote", "bin/parallax-hotzones", "bin/parallax-switch"))
               if checkout.selected(p, include, exclude)]
    with tempfile.TemporaryDirectory() as work:
        data = unpack_data(source / packs[0], Path(work))
        pack = json.loads((Path(work) / "content/era/pack.json").read_text())
        layer = pack.get("audit", {}).get(args.edition, {}).get("layer")
        if not layer or layer != manifest["audit_layer"] or packs[0] != f"{pack.get('version')}.tar.zst":
            raise ValueError("the staged era pack does not contain the template layer")
        host.run(f"mkdir -p {PKG}/artifacts")
        host.send_files(str(ROOT), runtime, PKG)
        host.send_files(work, data, PKG)
    host.put(str(CACHE / pins.DAIS_RELEASE / pins.DAIS_ASSET), f"{PKG}/artifacts/dais")
    for name, path in pins.FEATURE_SQL.items():
        host.put(str(CACHE / f"eqemu-{pins.EQEMU_RELEASE}" / "repo" / path), f"{PKG}/artifacts/{name}")
    code = seed(host, args, db_password, panel_password, source=source,
                files=[template.MANIFEST, *sorted(manifest["files"])], manifest_sha=digest,
                bundle=args.bundle, build=manifest["build"], era=args.era)
    if code:
        return code
    code = script(host, "features.sh", {"MODE": args.features})
    if code:
        return code
    # The template's installed switches, including Throne, already hold the edition defaults.
    code = script(host, "era.sh", {"ERA": str(args.era), "FORCE": "1"})
    if code:
        return code
    result = host.run_input(
        f'mysql -BN "$(jq -r .server.database.db {pins.SERVER_DIR}/eqemu_config.json)"',
        sql.prepared("SELECT COUNT(*) FROM parallax_audit_layer WHERE layer = ?", [layer]))
    if result.returncode or result.stdout.strip() != "1":
        print("The installed database does not record the template layer")
        return 1
    if args.time_zone:
        for mode in ("set", "apply"):
            code = script(host, "time_zone.sh", {"MODE": mode, "TIME_ZONE": args.time_zone})
            if code:
                return code
    return verify(host)


def run_era(host, era, force, switches=None):
    if not force:
        online = host.run(f". {PKG}/remote/lib.sh && players_online_now", check=False)
        if online.returncode or online.stdout.strip() != "0":
            print("Era change requires zero players online")
            return 2
    code = script(host, "backup.sh")
    if code:
        return code
    env = {"ERA": str(era), "FORCE": "1" if force else "0", **(switches or {})}
    return script(host, "era.sh", env) or verify(host)
