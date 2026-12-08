#!/usr/bin/env python3
"""parallax-docker: the Docker profile's one entry point (docs/specs/2026-12-04-docker-profile-design.md).

Run as root on the Docker host, from a checkout of parallax-eqemu at the pinned commit:
    deploy/docker/parallax-docker <command>
Exit codes: 0 ok; 2 refused, nothing changed; 1 failed; 3 not implemented yet (the W3 backup hooks).

render, ports and secrets need python3 only (no Docker), so the bootstrap can check its answers before apt runs.
State lives in PARALLAX_HOME (default /srv/parallax): answers.env (the bootstrap's, non-secret), secrets/ (0700,
files 0600, made here and never overwritten), artifacts/<release>/<asset> (the pinned release files, staged by
something with release access), compose.env (rendered here).
"""
import argparse
import datetime
import hashlib
import ipaddress
import os
import re
import shlex
import secrets
import shutil
import socket
import subprocess
import sys
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from parallax_emu import assets, checkout, cli, install as installer, pins as settings, record as server_state  # noqa: E402

from parallax_emu.host import DockerHost

PROJECT = "parallax"
GAME_CONTAINER = "parallax-game"
DB_CONTAINER = "parallax-db"
COMPOSE_FILE = os.path.join(HERE, "compose.yml")
BASE_IMAGE = ("ubuntu:noble-20261120.1@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391")
SECRETS = ("db_password", "dais_admin_password")
DOWN_ORDER = ("game", "db")
FIRSTRUN_MARKER = "/home/eqemu/.parallax-firstrun"
HOST_CHECKOUT = "/opt/parallax/profile"   # the stable root-owned checkout the bridge unit runs (parallax-docker.service)
LAUNCHER_RESUME = "launcher.resume"       # in PARALLAX_HOME: the game was running when stop_game stopped it
GAME_VOLUMES = ("parallax_db", "parallax_dbsock", "parallax_home", "parallax_opt", "parallax_units")
DAIS_PUBLISH = ("tcp", "3000")
GAME_PUBLISHES = (("udp", "5998"), ("udp", "5999"), ("udp", "9000"), ("udp", "7778"), ("udp", "7000-7400"))
TAILNET = ipaddress.ip_network("100.64.0.0/10")
# Fourth review (2026-12-04): the first run does not make the Dais admin (spire:init takes the password in argv), so
# its setup page is open to whoever reaches TCP 3000 first. The Dais publishes
# on loopback only (manage it through an SSH tunnel); the game may use the tailnet address.
DAIS_BIND_FORCED_LOOPBACK = True
NOT_IMPLEMENTED = 3

# EQEmu's own files the installer fetches with `gh api` (cli._fetch_eqemu_file), at the release the ToB build
# reports (23.10.3-dev -> 23.10.3). Staged into the cache so no gh is needed on the host. Taken 2026-12-04.
EQEMU_VERSION = "23.10.3"
EQEMU_FILES = {
    "common/database/database_update_manifest.cpp": "742608346a82ec60f0aef8583441a1a6c790b18f5bd49e0af1cf3340d122d6f3",
    "utils/sql/bot_tables_bootstrap.sql": "811e5bb0eb87954771b9d11cba313f03f0a15793f19a6f5be059557013a1c0e7",
    "utils/sql/merc_tables_bootstrap.sql": "18106ea9cb70bd933a2e3ac57dac015c5c140b3c95a219e604bb7cb2bc04efd1",
    "utils/sql/git/optional/2020_07_20_tool_gearup_armor_sets.sql":
        "b9024b3e6d2d432b766ba0ef26e3bb44fcc3b9b642ebf7cdf4e5a4b000ebb2f0",
}

# Security review finding 4: the Perl modules base_install.sh builds (settings.PERL_MODULES), as exact CPAN tarballs
# in install order (each one's configure/build/runtime prerequisites first; the rest are core in perl 5.32), checked
# and installed offline as the server user. Hashes from metacpan, DBD-mysql's taken from the download, 2026-12-04.
CPAN_DISTS = [
    ("Devel-CheckLib-1.16.tar.gz", "M/MA/MATTN/Devel-CheckLib-1.16.tar.gz",
     "869d38c258e646dcef676609f0dd7ca90f085f56cf6fd7001b019a5d5b831fca"),
    ("DBI-1.656.tgz", "H/HM/HMBRAND/DBI-1.656.tgz", "ab5f2b9aef00951ed4598723d6131a00b03e68193478dd5e5f211015520a6ef0"),
    ("DBD-mysql-4.050.tar.gz", "D/DV/DVEEDEN/DBD-mysql-4.050.tar.gz",
     "4f48541ff15a0a7405f76adc10f81627c33996fbf56c95c26c094444c0928d78"),
    ("JSON-4.11.tar.gz", "I/IS/ISHIGAKI/JSON-4.11.tar.gz",
     "713bdbe724dbb915ed50265ffe47e079a511980cb2427aa19076788bb64c3182"),
    ("Module-Build-0.4234.tar.gz", "L/LE/LEONT/Module-Build-0.4234.tar.gz",
     "66aeac6127418be5e471ead3744648c766bd01482825c5b66652675f2bc86a8f"),
    ("Path-Class-0.37.tar.gz", "K/KW/KWILLIAMS/Path-Class-0.37.tar.gz",
     "654781948602386f2cb2e4473a739f17dc6953d92aabc2498a4ca2561bc248ce"),
    ("Module-Refresh-0.18.tar.gz", "B/BP/BPS/Module-Refresh-0.18.tar.gz",
     "e094daa909afdf6489a9e2b32733f685a2c1cb5cc8876061075486109b0def59"),
    ("Net-Telnet-3.05.tar.gz", "J/JR/JROGERS/Net-Telnet-3.05.tar.gz",
     "677f68ba2cd2a824fae323fa82e183bf7e3d03c3c499c91d923bd6283796a743"),
    ("Switch-2.17.tar.gz", "C/CH/CHORNY/Switch-2.17.tar.gz",
     "31354975140fe6235ac130a109496491ad33dd42f9c62189e23f49f75f936d75"),
]

Artifact = namedtuple("Artifact", "release asset sha256")

DEFAULTS = {
    "PARALLAX_SERVER_NAME": "Parallax",
    "PARALLAX_SHORT_NAME": "",                 # default: the first hostname label
    "PARALLAX_EDITION": "parallax-ldon",
    "PARALLAX_ERA": "6",
    "PARALLAX_TZ": "UTC",
    "PARALLAX_BIND_IP": "127.0.0.1",          # the game ports (private: loopback or the tailnet address)
    "PARALLAX_DAIS_BIND_IP": "127.0.0.1",     # the Dais; forced to loopback while it has no admin (review 4)
    "PARALLAX_PUBLIC_GAME": "off",
    "PARALLAX_GAME_BIND_IP": "",
    "PARALLAX_ADVERTISE_ADDRESS": "",          # default: the bind IP (or the game bind IP when public, if specific)
    "PARALLAX_SHARED_LOGIN": "",               # optional second login server
    "PARALLAX_SHARED_LOGIN_REGISTERED": "no",  # yes once parallax-eqemu login-preregister wrote this world's row
    "PARALLAX_MEM_DB": "1536m",
    "PARALLAX_MEM_GAME": "5g",
}


# --- small parsers ------------------------------------------------------------------------------------------------

def parse_bytes(value: str) -> int:
    match = re.fullmatch(r"(\d+)([kmg]?)b?", value.strip().lower())
    if not match:
        raise ValueError(f"not a size: {value!r}")
    return int(match.group(1)) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[match.group(2)]


def parse_seconds(value) -> float:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(s|m)?", str(value).strip())
    if not match:
        raise ValueError(f"not a duration: {value!r}")
    return float(match.group(1)) * (60 if match.group(2) == "m" else 1)


def parse_env(text: str) -> dict:
    """KEY=VALUE lines (no quoting, no expansion); raises on anything else."""
    values = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Z][A-Z0-9_]*)=(.*)", line)
        if not match:
            raise ValueError(f"line {number}: not KEY=VALUE")
        values[match.group(1)] = match.group(2).strip()
    return values


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- answers ------------------------------------------------------------------------------------------------------

def resolve_answers(given: dict) -> dict:
    """The answers with defaults filled in; unknown keys are kept, so answer_problems can name them."""
    answers = dict(DEFAULTS)
    answers.update({k: v for k, v in given.items() if v != "" or k not in DEFAULTS})
    if not answers["PARALLAX_SHORT_NAME"]:
        answers["PARALLAX_SHORT_NAME"] = socket.gethostname().split(".")[0].lower()
    if not answers["PARALLAX_ADVERTISE_ADDRESS"]:
        game = answers["PARALLAX_GAME_BIND_IP"]
        public = answers["PARALLAX_PUBLIC_GAME"] == "on" and game and game not in ("0.0.0.0", "::")
        answers["PARALLAX_ADVERTISE_ADDRESS"] = game if public else answers["PARALLAX_BIND_IP"]
    return answers


def _ip(value: str):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def answer_problems(answers: dict) -> list[str]:
    problems = [f"unknown answer {key}" for key in sorted(answers) if key not in DEFAULTS]
    bind = _ip(answers["PARALLAX_BIND_IP"])
    if bind is None or not (bind.is_loopback or bind in TAILNET):
        problems.append(f"PARALLAX_BIND_IP must be 127.0.0.1 or a tailnet address (100.64.0.0/10), "
                        f"not {answers['PARALLAX_BIND_IP']!r}")
    dais = _ip(answers["PARALLAX_DAIS_BIND_IP"])
    if dais is None or not (dais.is_loopback or (not DAIS_BIND_FORCED_LOOPBACK and dais in TAILNET)):
        problems.append("PARALLAX_DAIS_BIND_IP must be 127.0.0.1 while the Dais has no admin, "
                        f"got {answers['PARALLAX_DAIS_BIND_IP']!r}")
    if answers["PARALLAX_PUBLIC_GAME"] not in ("on", "off"):
        problems.append("PARALLAX_PUBLIC_GAME must be on or off")
    elif answers["PARALLAX_PUBLIC_GAME"] == "on" and _ip(answers["PARALLAX_GAME_BIND_IP"]) is None:
        problems.append("PARALLAX_PUBLIC_GAME=on needs PARALLAX_GAME_BIND_IP (0.0.0.0 or the public address)")
    if _ip(answers["PARALLAX_ADVERTISE_ADDRESS"]) is None:
        problems.append("PARALLAX_ADVERTISE_ADDRESS must be an IP address")
    if answers["PARALLAX_EDITION"] not in settings.EDITION_TEMPLATES:
        problems.append(f"PARALLAX_EDITION must be one of {', '.join(sorted(settings.EDITION_TEMPLATES))}")
    shared = answers["PARALLAX_SHARED_LOGIN"]
    if shared and not (_ip(shared) is not None and _ip(shared).version == 4 and not _ip(shared).is_loopback
                       and (_ip(shared).is_private or _ip(shared) in TAILNET)):
        problems.append(f"PARALLAX_SHARED_LOGIN must be empty or a private or tailnet IPv4 address, not {shared!r}")
    if answers["PARALLAX_SHARED_LOGIN_REGISTERED"] not in ("yes", "no"):
        problems.append("PARALLAX_SHARED_LOGIN_REGISTERED must be yes or no")
    if not re.fullmatch(r"[0-6]", answers["PARALLAX_ERA"]):
        problems.append("PARALLAX_ERA must be 0-6")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", answers["PARALLAX_SHORT_NAME"]):
        problems.append("PARALLAX_SHORT_NAME must be lower-case letters, digits and dashes")
    if not re.fullmatch(r"[A-Za-z0-9 '._-]{1,60}", answers["PARALLAX_SERVER_NAME"]):
        problems.append("PARALLAX_SERVER_NAME must be 1-60 letters, digits, spaces or ' . _ -")
    if not re.fullmatch(r"[A-Za-z_]+(/[A-Za-z0-9_+-]+)*", answers["PARALLAX_TZ"]):
        problems.append("PARALLAX_TZ must be a zone name like UTC or America/New_York")
    for key in ("PARALLAX_MEM_DB", "PARALLAX_MEM_GAME"):
        try:
            parse_bytes(answers[key])
        except ValueError:
            problems.append(f"{key} must be a size like 1536m or 5g")
    return problems


def publishes(answers: dict) -> list[tuple[str, str, str]]:
    """(proto, port or range, bind ip) for every publish; the same list compose.yml publishes."""
    bind = answers["PARALLAX_BIND_IP"]
    game = answers["PARALLAX_GAME_BIND_IP"] if answers["PARALLAX_PUBLIC_GAME"] == "on" else bind
    return [(*DAIS_PUBLISH, answers["PARALLAX_DAIS_BIND_IP"])] + [(proto, port, game) for proto, port in GAME_PUBLISHES]


def ports_lines(answers: dict) -> list[str]:
    return sorted(f"{proto} {port} {ip}" for proto, port, ip in publishes(answers))


# --- provenance ---------------------------------------------------------------------------------------------------

def build_args() -> dict:
    return {"TOB_RELEASE": settings.TOB_RELEASE, "TOB_ASSET": settings.TOB_ASSET, "TOB_SHA256": settings.TOB_SHA256,
            "UBUNTU_SNAPSHOT": settings.UBUNTU_SNAPSHOT}


def image_tag(commit: str) -> str:
    return commit[:12]


def source_commit() -> str:
    done = subprocess.run(["git", "-c", f"safe.directory={REPO}", "-C", REPO, "rev-parse", "HEAD"],
                          capture_output=True, text=True)
    if done.returncode:
        raise ValueError("deploy/docker must run from a git checkout of parallax-eqemu (the image tag is its commit)")
    return done.stdout.strip()


def pinned_artifacts(edition: str) -> list[Artifact]:
    template_release, manifest_sha256 = settings.EDITION_TEMPLATES[edition]
    found = [
        Artifact(settings.TOB_RELEASE, settings.TOB_ASSET, settings.TOB_SHA256),
        Artifact(settings.DAIS_RELEASE, settings.DAIS_ASSET, settings.DAIS_SHA256),
        Artifact(settings.PERL_RELEASE, settings.PERL_ASSET, settings.PERL_SHA256),
        Artifact(template_release, "manifest.json", manifest_sha256),
    ]
    found += [Artifact(f"eqemu-v{EQEMU_VERSION}", f"repo/{path}", sha) for path, sha in EQEMU_FILES.items()]
    found += [Artifact("cpan", name, sha) for name, _, sha in CPAN_DISTS]
    return found


def template_entries(artifacts_dir: str, edition: str) -> list[Artifact]:
    """The files a staged template's manifest (artifacts_dir/<release>/manifest.json) lists, once the manifest itself
    matches its pin; [] otherwise (the manifest's own entry reports it)."""
    import json
    release, manifest_sha256 = settings.EDITION_TEMPLATES[edition]
    path = os.path.join(artifacts_dir, release, "manifest.json")
    if not os.path.isfile(path) or sha256_file(path) != manifest_sha256:
        return []
    with open(path) as handle:
        files = json.load(handle)["files"]
    return [Artifact(release, name, entry["sha256"]) for name, entry in sorted(files.items())]


def artifact_problems(home: str, edition: str) -> list[str]:
    problems = []
    artifacts_dir = os.path.join(home, "artifacts")
    for entry in pinned_artifacts(edition) + template_entries(artifacts_dir, edition):
        path = os.path.join(artifacts_dir, entry.release, entry.asset)
        if not os.path.isfile(path):
            problems.append(f"FAIL artifact missing: {entry.release}/{entry.asset}")
        elif sha256_file(path) != entry.sha256:
            problems.append(f"FAIL artifact sha256 mismatch: {entry.release}/{entry.asset}")
    return problems


def stage_cache(home: str, edition: str, cache: str = "~/.cache/parallax-eqemu") -> list[str]:
    """Copy the checked artifacts into the installer's cache layout (<cache>/<release>/<asset>), where
    artifacts.fetch_verified, cli._template_dir and cli._fetch_eqemu_file find them without gh. Raises on any
    missing or wrong file, before copying anything."""
    problems = artifact_problems(home, edition)
    if problems:
        raise ValueError("; ".join(problems))
    cache = os.path.expanduser(cache)
    staged = []
    for entry in pinned_artifacts(edition) + template_entries(os.path.join(home, "artifacts"), edition):
        target = os.path.join(cache, entry.release, entry.asset)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if not (os.path.isfile(target) and sha256_file(target) == entry.sha256):
            shutil.copyfile(os.path.join(home, "artifacts", entry.release, entry.asset), target)
        staged.append(target)
    return staged


def collect(directory: str, edition: str) -> list[str]:
    """Stage the edition template and dependencies from verified public release assets."""
    template_release, digest = settings.EDITION_TEMPLATES[edition]
    folder = assets.collect_template(directory, edition, template_release, digest)
    written = [str(folder / "manifest.json")]
    for member in template_entries(directory, edition):
        written.append(str(folder / member.asset))
    for entry in pinned_artifacts(edition):
        if entry.release == template_release:
            continue
        # Release assets have flat names. The on-host cache keeps the upstream feature SQL paths.
        path = assets.fetch_verified(directory, entry.release, os.path.basename(entry.asset), entry.sha256)
        target = os.path.join(directory, entry.release, entry.asset)
        if os.path.abspath(path) != os.path.abspath(target):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(path, target)
        written.append(target)
    return written


# --- secrets ------------------------------------------------------------------------------------------------------

def secrets_dir(home: str) -> str:
    return os.path.join(home, "secrets")


def ensure_secrets(home: str) -> list[str]:
    """Create any missing secret (0600 in a 0700 dir); never touch one that exists. The names made."""
    directory = secrets_dir(home)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    made = []
    for name in SECRETS:
        path = os.path.join(directory, name)
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(descriptor, "w") as handle:
            handle.write(secrets.token_urlsafe(32) + "\n")
        made.append(name)
    return made


def read_secret(home: str, name: str) -> str:
    with open(os.path.join(secrets_dir(home), name)) as handle:
        return handle.read().strip()


def secret_problems(home: str) -> tuple[list[str], bool]:
    """(problems, all present). A missing file is not a problem; a loose one is."""
    directory = secrets_dir(home)
    if not os.path.isdir(directory):
        return [], False
    problems, present = [], True
    if os.stat(directory).st_mode & 0o077:
        problems.append(f"FAIL {directory} must be 0700")
    for name in SECRETS:
        path = os.path.join(directory, name)
        if not os.path.exists(path):
            present = False
            continue
        info = os.stat(path)
        if info.st_mode & 0o077:
            problems.append(f"FAIL secret {name} must be 0600")
        if info.st_uid != os.getuid():
            problems.append(f"FAIL secret {name} must belong to the user running parallax-docker")
    return problems, present


# --- render -------------------------------------------------------------------------------------------------------

def render_env(answers: dict, home: str, commit: str | None = None) -> str:
    """compose.env: what compose.yml interpolates. Never a secret."""
    game = answers["PARALLAX_GAME_BIND_IP"] if answers["PARALLAX_PUBLIC_GAME"] == "on" else answers["PARALLAX_BIND_IP"]
    values = {
        "PARALLAX_HOME": home,
        "PARALLAX_TAG": image_tag(commit or source_commit()),
        "PARALLAX_DAIS_BIND": answers["PARALLAX_DAIS_BIND_IP"],
        "PARALLAX_GAME_BIND": game,
        "PARALLAX_TZ": answers["PARALLAX_TZ"],
        "PARALLAX_MEM_DB": answers["PARALLAX_MEM_DB"],
        "PARALLAX_MEM_GAME": answers["PARALLAX_MEM_GAME"],
        "PARALLAX_TOB_RELEASE": settings.TOB_RELEASE,
        "PARALLAX_TOB_ASSET": settings.TOB_ASSET,
        "PARALLAX_TOB_SHA256": settings.TOB_SHA256,
        "PARALLAX_UBUNTU_SNAPSHOT": settings.UBUNTU_SNAPSHOT,
    }
    return "# rendered by parallax-docker render; do not edit\n" + "".join(f"{k}={v}\n" for k, v in values.items())


def load_answers(home: str) -> dict:
    path = os.path.join(home, "answers.env")
    if not os.path.isfile(path):
        return {}
    with open(path) as handle:
        return parse_env(handle.read())


def render(home: str, check: bool = False, artifacts: bool = False) -> tuple[int, list[str]]:
    lines = []
    try:
        answers = resolve_answers(load_answers(home))
    except ValueError as error:
        return 2, [f"FAIL answers.env: {error}"]
    problems = answer_problems(answers)
    lines += [f"FAIL {problem}" for problem in problems]
    found, present = secret_problems(home)
    lines += found
    lines.append("secrets: present" if present else "secrets: missing (up/secrets will create)")
    if artifacts:
        missing = artifact_problems(home, answers["PARALLAX_EDITION"])
        lines += missing or ["artifacts: all pinned files present and checked"]
    failed = any(line.startswith("FAIL") for line in lines)
    if failed:
        return 2, lines
    try:
        text = render_env(answers, home)
    except ValueError as error:
        return 2, lines + [f"FAIL {error}"]
    lines += [f"publish {line}" for line in ports_lines(answers)]
    if not check:
        path = os.path.join(home, "compose.env")
        temporary = path + ".new"
        with open(temporary, "w") as handle:
            handle.write(text)
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
        lines.append(f"wrote {path}")
    return 0, lines


# --- Docker -------------------------------------------------------------------------------------------------------

BASE_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root",
            "LANG": "C.UTF-8"}
TOB_BUNDLE = f"/opt/parallax-tob/{settings.TOB_ASSET}"     # the pinned ToB build in the image (Dockerfile.game)
SERVICE_TARGETS = {"db"}                                     # the only service that may publish (it owns the netns)
SECURE = ["no-new-privileges:true"]
DAIS_ADMIN_KNOWN_ITEM = ("the Dais has no admin yet: `dais spire:init` takes the password only as an argument, so "
                         "the first run skips it. Use the web setup page through an SSH tunnel "
                         "and connect the tunnel to the service "
                         "setup page through an SSH tunnel to 127.0.0.1:3000.")


def scrub_environment() -> list[str]:
    """Security review finding 1 and 4: nothing inherited may steer Docker, compose or the installer (DOCKER_HOST,
    COMPOSE_*, a PARALLAX_* bind, PARALLAX_TEMPLATE_DIR). Everything but PARALLAX_HOME goes; the names removed."""
    removed = [key for key in os.environ
               if key.startswith(("DOCKER_", "COMPOSE_", "BUILDKIT_")) or
               (key.startswith("PARALLAX_") and key != "PARALLAX_HOME")]
    for key in removed:
        del os.environ[key]
    return removed


def run(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    """Every docker call: a fixed environment unless the caller gives the (controlled) compose one."""
    kwargs.setdefault("env", dict(BASE_ENV))
    return subprocess.run(argv, **kwargs)


def compose(home: str, *argv: str) -> list[str]:
    return ["docker", "compose", "--project-name", PROJECT, "--env-file", os.path.join(home, "compose.env"),
            "-f", COMPOSE_FILE, *argv]


def compose_env(home: str) -> dict:
    """The only environment compose ever sees: the fixed base and compose.env's values (so a shell variable can't
    outrank the env file). Nothing inherited."""
    with open(os.path.join(home, "compose.env")) as handle:
        values = parse_env(handle.read())
    env = dict(BASE_ENV)
    env.update(values)
    return env


def run_compose(home: str, *argv: str, **kwargs) -> subprocess.CompletedProcess:
    return run(compose(home, *argv), env=compose_env(home), **kwargs)


def effective_model(home: str) -> dict:
    """compose's own resolved model (`compose config --format json`): nothing is created."""
    import json
    done = run_compose(home, "config", "--format", "json", capture_output=True, text=True)
    if done.returncode:
        raise ValueError(f"compose config failed: {(done.stderr or '').strip()[-500:]}")
    return json.loads(done.stdout)


def _expand(published: str) -> list[int]:
    low, _, high = str(published).partition("-")
    return list(range(int(low), int(high or low) + 1))


def effective_publishes(model: dict) -> list[tuple[str, str, str]]:
    """(proto, port, host ip) for every host port of every service, one entry per port. A publish with no address
    is every address (0.0.0.0). Host networking publishes everything, so it is refused."""
    found = set()
    for name, service in (model.get("services") or {}).items():
        if service.get("network_mode") == "host":
            raise ValueError(f"service {name} uses host networking")
        for port in service.get("ports") or []:
            if not isinstance(port, dict) or not port.get("published"):
                raise ValueError(f"service {name}: publish {port!r} has no host port")
            ip = port.get("host_ip") or "0.0.0.0"
            for number in _expand(port["published"]):
                found.add((port.get("protocol") or "tcp", str(number), ip))
    return sorted(found)


def _expand_plan(plan: list[tuple[str, str, str]]) -> set:
    return {(proto, str(number), ip) for proto, ports, ip in plan for number in _expand(ports)}


def binding_problems(plan: list[tuple[str, str, str]], effective: list[tuple[str, str, str]]) -> list[str]:
    wanted, actual = _expand_plan(plan), set(effective)
    problems = [f"FAIL unexpected publish {p} {n} on {ip}" for p, n, ip in sorted(actual - wanted)]
    problems += [f"FAIL missing publish {p} {n} on {ip}" for p, n, ip in sorted(wanted - actual)]
    return problems[:40] + ([f"... and {len(problems) - 40} more"] if len(problems) > 40 else [])


def effective_lines(effective: list[tuple[str, str, str]]) -> list[str]:
    """The ports format (proto port-or-range ip), consecutive ports collapsed."""
    groups = {}
    for proto, number, ip in effective:
        groups.setdefault((proto, ip), []).append(int(number))
    lines = []
    for (proto, ip), numbers in groups.items():
        numbers.sort()
        start = previous = numbers[0]
        for number in numbers[1:] + [None]:
            if number is not None and number == previous + 1:
                previous = number
                continue
            lines.append(f"{proto} {start if start == previous else f'{start}-{previous}'} {ip}")
            if number is not None:
                start = previous = number
    return sorted(lines)


def model_problems(model: dict) -> list[str]:
    """The model's own lock-down (re-review 2026-12-04 follow-ups): publishes only on db, each host port to the same
    container port, none twice; exactly no-new-privileges on every service; no privileged service, host namespaces,
    added capabilities, devices or non-volume mounts; volumes on the local driver with no driver options."""
    problems = []
    seen = {}
    for name, service in (model.get("services") or {}).items():
        if service.get("privileged"):
            problems.append(f"FAIL service {name} is privileged")
        for key in ("pid", "ipc", "cap_add", "devices", "userns_mode"):
            if service.get(key):
                problems.append(f"FAIL service {name} sets {key}")
        for volume in service.get("volumes") or []:
            if isinstance(volume, dict) and volume.get("type") != "volume":
                problems.append(f"FAIL service {name} mounts {volume.get('type')} {volume.get('source')}")
        if (service.get("security_opt") or []) != SECURE:
            problems.append(f"FAIL service {name} security_opt is {service.get('security_opt')}, not {SECURE}")
        for port in service.get("ports") or []:
            if name not in SERVICE_TARGETS:
                problems.append(f"FAIL service {name} publishes a port (only db may)")
            published = _expand(port.get("published") or "0")
            try:
                first = int(str(port.get("target")).split("-")[0])
            except ValueError:
                first = None
            if first is None or [first + offset for offset in range(len(published))] != published:
                problems.append(f"FAIL publish {port.get('published')} maps to container port {port.get('target')}")
            for number in published:
                key = (port.get("protocol") or "tcp", number, port.get("host_ip") or "0.0.0.0")
                seen[key] = seen.get(key, 0) + 1
    problems += [f"FAIL publish {p} {n} on {ip} appears {count} times" for (p, n, ip), count in sorted(seen.items())
                 if count > 1]
    for name, volume in (model.get("volumes") or {}).items():
        volume = volume or {}
        if volume.get("driver", "local") != "local" or volume.get("driver_opts") or volume.get("external"):
            problems.append(f"FAIL volume {name} is not a plain local volume")
    return problems


def dais_problems(model: dict) -> list[str]:
    """The Dais's TCP 3000 published on loopback only, whatever the answers say (review 4, while it has no admin)."""
    problems = []
    for proto, number, ip in effective_publishes(model):
        if (proto, number) == DAIS_PUBLISH:
            address = _ip(ip.strip("[]"))
            if DAIS_BIND_FORCED_LOOPBACK and (address is None or not address.is_loopback):
                problems.append(f"FAIL the Dais (tcp 3000) is published on {ip}; it must stay on loopback while it "
                                "has no admin")
    return problems


def check_model(home: str) -> list[str]:
    """Everything compose would start, checked against the plan before anything starts; [] when it may start."""
    answers = resolve_answers(load_answers(home))
    try:
        model = effective_model(home)
        effective = effective_publishes(model)
    except ValueError as error:
        return [f"FAIL {error}"]
    return binding_problems(publishes(answers), effective) + model_problems(model) + dais_problems(model)


def up(home: str) -> tuple[int, list[str]]:
    code, lines = render(home)
    if code:
        return code, lines
    ensure_secrets(home)
    try:
        build_context(home, resolve_answers(load_answers(home))["PARALLAX_EDITION"])   # compose builds what's missing
    except (ValueError, OSError) as error:
        return 2, lines + [f"FAIL build context: {error}"]
    problems = check_model(home)
    if problems:
        return 2, lines + problems + ["refused: compose's model differs from the plan; nothing started"]
    done = run_compose(home, "up", "-d", "--wait")
    lines.append(f"up: exit {done.returncode}")
    if done.returncode == 0:
        lines += resume_game(home)
        try:
            lines += prune_images(image_tag(source_commit()))
        except (OSError, ValueError) as error:
            lines.append(f"prune skipped: {error}")
    return done.returncode, lines


IMAGE_REPOS = ("parallax/game", "parallax/db")


def _created(repo: str, tag: str, docker) -> datetime.datetime | None:
    done = docker(["docker", "image", "inspect", "--format", "{{.Created}}", f"{repo}:{tag}"],
                  capture_output=True, text=True)
    if done.returncode:
        return None
    text = done.stdout.strip()
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z", text)
    if not match:
        return None
    return datetime.datetime.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)


def prune_images(current: str, docker=run, now: datetime.datetime | None = None) -> list[str]:
    """After a successful up (VPS run 8: every run left a 7 GB game image and its build cache): per repository, every
    tag but the current and the previous one (the newest other) is removed, never forced, so an image a container
    uses stays; then build cache older than the current game image. Nothing when the current image is not found."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    lines = []
    if _created("parallax/game", current, docker) is None:
        return [f"prune: parallax/game:{current} not found; nothing removed"]
    for repo in IMAGE_REPOS:
        listed = docker(["docker", "image", "ls", "--format", "{{.Tag}}", repo], capture_output=True, text=True)
        tags = [t for t in (listed.stdout or "").split() if t != "<none>"] if listed.returncode == 0 else []
        others = []
        for tag in tags:
            if tag != current:
                created = _created(repo, tag, docker)
                others.append((created or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc), tag))
        others.sort(reverse=True)
        for _, tag in others[1:]:
            done = docker(["docker", "image", "rm", f"{repo}:{tag}"], capture_output=True, text=True)
            lines.append(f"prune: removed {repo}:{tag}" if done.returncode == 0 else
                         f"prune: kept {repo}:{tag} ({(done.stderr or '').strip()[-200:]})")
    created = _created("parallax/game", current, docker)
    age = int((now - created).total_seconds())
    if age > 0:
        done = docker(["docker", "builder", "prune", "-f", "--filter", f"until={age}s"], capture_output=True, text=True)
        lines.append(f"prune: build cache older than the current build: exit {done.returncode}")
    return lines


def clear_resume(home: str) -> None:
    try:
        os.remove(os.path.join(home, LAUNCHER_RESUME))
    except FileNotFoundError:
        pass


def _firstrun_complete(home: str) -> bool:
    edition = resolve_answers(load_answers(home))["PARALLAX_EDITION"]
    return firstrun_state(_record(_host()), True, edition) == "complete"


def resume_game(home: str) -> list[str]:
    """After a service stop (stop_game recorded that the game was running), give the game back to the Dais's
    watchdog: spire.launcher_start=true, which the Dais stop contract had set false (VPS smoke 4)."""
    marker = os.path.join(home, LAUNCHER_RESUME)
    if not os.path.exists(marker):
        return []
    if not _firstrun_complete(home):
        # the game the record names is gone (reset-firstrun) or never finished; firstrun starts it (VPS smoke 7)
        clear_resume(home)
        return ["game not resumed: the first run is not finished (firstrun starts the game); record dropped"]
    done = run(["docker", "exec", "-i", "-u", "root", GAME_CONTAINER, "bash", "-c",
                f". {settings.REMOTE_PACKAGE_DIR}/remote/lib.sh && set_launcher_start true"],
               capture_output=True, text=True)
    if done.returncode:
        tail = " | ".join((done.stderr or done.stdout or "").strip().splitlines()[-3:])
        return [f"FAIL game not resumed: set_launcher_start exit {done.returncode}: {tail} "
                "(the record stays for the next up)"]
    os.remove(marker)
    return ["game resumed: the Dais's watchdog starts it within about 10 s"]


def build_context(home: str, edition: str) -> str:
    """PARALLAX_HOME/build-context for the game image's builder stage: the git-tracked remote/ files, the checked
    Perl artifact under the name host_setup.sh reads, and the CPAN tarballs with ORDER and SHA256SUMS. Rebuilt from
    nothing each time; never a secret or an answer. No installer (PLAN v2, 2026-12-04)."""
    problems = artifact_problems(home, edition)
    if problems:
        raise ValueError("; ".join(problems))
    context = os.path.join(home, "build-context")
    shutil.rmtree(context, ignore_errors=True)
    for path in checkout.tracked_files(REPO, ("remote",)):
        target = os.path.join(context, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(os.path.join(REPO, path), target)
    artifacts_dir = os.path.join(home, "artifacts")
    os.makedirs(os.path.join(context, "artifacts"), exist_ok=True)
    shutil.copyfile(os.path.join(artifacts_dir, settings.PERL_RELEASE, settings.PERL_ASSET),
                    os.path.join(context, "artifacts", "eqemu-perl.tar.gz"))
    os.makedirs(os.path.join(context, "cpan"))
    for name, _, _ in CPAN_DISTS:
        shutil.copyfile(os.path.join(artifacts_dir, "cpan", name), os.path.join(context, "cpan", name))
    with open(os.path.join(context, "cpan", "ORDER"), "w") as handle:
        handle.write("".join(f"{name}\n" for name, _, _ in CPAN_DISTS))
    with open(os.path.join(context, "cpan", "SHA256SUMS"), "w") as handle:
        handle.write("".join(f"{sha}  {name}\n" for name, _, sha in CPAN_DISTS))
    # Fixed modes whatever the caller's umask (bootstrap runs us under 077; VPS smoke 1 failed on it): the builder's
    # eqemu-run steps read these root-owned files through the "other" bits. Directories 0755, files 0644,
    # executables 0755; nothing group- or other-writable.
    for directory, _, files in os.walk(context):
        os.chmod(directory, 0o755)
        for name in files:
            path = os.path.join(directory, name)
            os.chmod(path, 0o755 if os.stat(path).st_mode & 0o100 else 0o644)
    return context


def privilege_problems() -> list[str]:
    """The running game container as the re-review requires before any first-run step: no-new-privileges, and no
    sudo policy inside."""
    problems = []
    done = run(["docker", "inspect", "--format", "{{json .HostConfig.SecurityOpt}}", GAME_CONTAINER],
               capture_output=True, text=True)
    if done.returncode or "no-new-privileges:true" not in done.stdout or "no-new-privileges:false" in done.stdout:
        problems.append(f"FAIL {GAME_CONTAINER} is not running with no-new-privileges ({done.stdout.strip()})")
    # Fail closed: only unitd's own explicit "no sudo policy" answer counts as clean (re-review 2026-12-04).
    inside = run(["docker", "exec", GAME_CONTAINER, "python3", "/usr/local/lib/parallax/parallax_unitd.py",
                  "check-policy"], capture_output=True, text=True)
    if inside.returncode == 1:
        problems.append(f"FAIL {GAME_CONTAINER} holds a sudoers file ({(inside.stdout or '').strip()})")
    elif inside.returncode != 0 or (inside.stdout or "").strip() != "no sudo policy":
        problems.append(f"FAIL could not read {GAME_CONTAINER}'s sudo policy state (exit {inside.returncode})")
    return problems


def leak_sources(home: str, tag: str) -> tuple[dict, list[str]]:
    """Texts that must not hold a secret: compose.env, the smoke logs, the images' history and config, the
    containers' config and logs, and the installer's and the server's logs inside. Read here; no value is ever in a
    command line. A source that could not be read is reported, never searched as if it were empty."""
    sources, failures = {}, []
    for name in sorted(os.listdir(home)) if os.path.isdir(home) else []:
        if name == "compose.env" or (name.startswith("smoke-") and name.endswith(".log")) or name == "bootstrap.log":
            with open(os.path.join(home, name), errors="replace") as handle:
                sources[name] = handle.read()
    commands = {f"image {i} history": ["docker", "history", "--no-trunc", f"parallax/{i}:{tag}"] for i in ("db", "game")}
    commands.update({f"image {i} config": ["docker", "image", "inspect", f"parallax/{i}:{tag}"] for i in ("db", "game")})
    for container in (DB_CONTAINER, GAME_CONTAINER):
        commands[f"{container} config"] = ["docker", "inspect", container]
        commands[f"docker logs {container}"] = ["docker", "logs", container]
    commands["game logs inside"] = ["docker", "exec", GAME_CONTAINER, "sh", "-c",
                                    "cat /home/eqemu/eqemu-installer.log 2>/dev/null; "
                                    "find /home/eqemu/server/logs -type f -exec cat {} + 2>/dev/null; true"]
    for name, argv in commands.items():
        done = run(argv, capture_output=True, text=True, errors="replace")
        if done.returncode:
            failures.append(f"FAIL could not read {name} (exit {done.returncode})")
            continue
        sources[name] = (done.stdout or "") + (done.stderr or "")
    return sources, failures


def leak_problems(home: str, sources: dict) -> list[str]:
    problems = []
    for secret in SECRETS:
        value = read_secret(home, secret)
        for name, text in sources.items():
            if value and value in text:
                problems.append(f"FAIL secret {secret} appears in {name}")
    return problems


def _record(host) -> dict | None:
    try:
        return server_state.server_record(host)
    except server_state.RecordUnreadable:
        return None


def _marker(host) -> bool:
    return host.run(f"test -e {FIRSTRUN_MARKER}", check=False).returncode == 0


def firstrun_state(record: dict | None, marker: bool, edition: str) -> str:
    """complete only when the answers' edition is recorded: record.sh writes 'vanilla' after the base install and
    before convert, so a failed convert leaves a record that is not a finished first run (VPS smoke 4)."""
    if record and record.get("edition") == edition:
        return "complete"
    return "partial" if marker or record else "empty"


def firstrun(host, home: str, install=None) -> tuple[int, list[str]]:
    """The install inside the running game container (cli.install_on_host: template_install.sh from the edition
    template against the db container, then features, the era run, verify; PLAN v2 2026-12-04); idempotent by the
    record, and a partial run continues. host_setup.sh already ran at image build, so the container is checked to be
    locked down first and stays so."""
    problems = privilege_problems()
    if problems:
        return 2, problems + ["firstrun refused: the serving container is not locked down; nothing changed"]
    edition = resolve_answers(load_answers(home))["PARALLAX_EDITION"]
    state = firstrun_state(_record(host), _marker(host), edition)
    if state == "complete" and host.run(f"test -f {FIRSTRUN_MARKER}.pending", check=False).returncode == 0:
        state = "partial"
    if state == "complete":
        return 0, ["firstrun: already done (parallax_server has its row); nothing to do"]
    notes = []
    if state == "partial":
        # template_install.sh carries on after its seed and never loads the database twice; a seed that was cut off
        # it reports (exit 4) with the recovery to run by hand. Nothing is deleted here (codex-boot's contract).
        notes.append("firstrun: continuing an earlier first run that stopped part way (nothing deleted)")
    answers = resolve_answers(load_answers(home))
    problems = answer_problems(answers)
    if problems:
        return 2, [f"FAIL {problem}" for problem in problems]
    if answers["PARALLAX_SHARED_LOGIN"] and answers["PARALLAX_SHARED_LOGIN_REGISTERED"] != "yes":
        # A world the login server has no row for is auto-registered at server id 0 for its first connection
        # (login.preregister_sql), so its row is written first, from a machine that reaches the login server.
        return 2, [
            f"firstrun refused: this world is not yet registered on the shared login server "
            f"{answers['PARALLAX_SHARED_LOGIN']}; nothing changed.",
            "On the workstation: parallax-eqemu login-preregister --login "
            f"{answers['PARALLAX_SHARED_LOGIN']} --name {shlex.quote(answers['PARALLAX_SERVER_NAME'])} "
            f"--short-name {answers['PARALLAX_SHORT_NAME']}",
            "then set PARALLAX_SHARED_LOGIN_REGISTERED=yes in the answers and run firstrun again."]
    if install is None:
        install = installer.install_on_host
    stage_cache(home, answers["PARALLAX_EDITION"])
    args = argparse.Namespace(
        name=answers["PARALLAX_SERVER_NAME"], short_name=answers["PARALLAX_SHORT_NAME"],
        edition=answers["PARALLAX_EDITION"], era=int(answers["PARALLAX_ERA"]), throne=None,
        ip=answers["PARALLAX_ADVERTISE_ADDRESS"], shared_login=answers["PARALLAX_SHARED_LOGIN"], features="classic", panel="dais", gm="",
        time_zone=None, template=None,  # Compose sets TZ in both containers.
        host_setup=False, bundle=TOB_BUNDLE, dais_admin=False)
    host.run(f"touch {FIRSTRUN_MARKER}.pending")
    host.run(f"touch {FIRSTRUN_MARKER}")
    code = install(host, args, read_secret(home, "db_password"), read_secret(home, "dais_admin_password"),
                   where=GAME_CONTAINER)
    after = privilege_problems()
    if after:
        return 1, after + [f"firstrun: install exit {code}, but the container is no longer locked down"]
    if code == 0:
        host.run(f"rm -f {FIRSTRUN_MARKER}.pending")
    if code == 4:
        notes.append("firstrun: the database seed was interrupted earlier; follow the recovery above, or "
                     "parallax-docker reset-firstrun --yes to start from empty volumes")
    return code, notes + [f"firstrun: install_on_host exit {code}", f"NOTE {DAIS_ADMIN_KNOWN_ITEM}"]


def cli_step(argv: list[str]) -> int:
    """An installer command (era, switches, verify ...) run host-side against the game container over docker exec
    as root, as firstrun does (coordinator 2026-12-04: no in-container mutation broker). The host is always the
    container; naming another refuses."""
    if not argv or any(a == "--host" or a.startswith("--host=") for a in argv):
        print("parallax-docker cli COMMAND [ARGS]: the host is always the game container; do not pass --host")
        return 2
    return cli.main([*argv, "--host", f"docker:{GAME_CONTAINER}"])


def stop_game(home: str) -> int:
    """The game only (backup B5, coordinator OK 2026-12-04): the Dais stop contract inside, then compose stop game;
    MariaDB keeps running."""
    if run(["docker", "inspect", "-f", "{{.State.Running}}", GAME_CONTAINER], capture_output=True,
           text=True).stdout.strip() == "true":
        if run(["docker", "exec", GAME_CONTAINER, "test", "-e", "/home/eqemu/server/dais"]).returncode == 0:
            # A service stop, not an operator's Stop: remember that the game was meant to run, so up resumes it
            # (the stop contract below saves launcher_start=false; VPS smoke 4).
            wanted = run(["docker", "exec", GAME_CONTAINER, "bash", "-c",
                          "jq -r .spire.launcher_start /home/eqemu/server/eqemu_config.json"],
                         capture_output=True, text=True)
            if wanted.returncode == 0 and wanted.stdout.strip() == "true":
                path = os.path.join(home, LAUNCHER_RESUME)
                descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(descriptor, "w") as handle:
                    handle.write("true\n")
            run(["docker", "exec", "-i", GAME_CONTAINER, "bash", "-c",
                 f". {settings.REMOTE_PACKAGE_DIR}/remote/lib.sh && launcher_stop"])
    return run_compose(home, "stop", "game").returncode


def reset_firstrun(host, home: str, yes: bool, docker=run) -> tuple[int, list[str]]:
    if not yes:
        return 2, ["reset-firstrun deletes the game and db volumes; run it again with --yes"]
    edition = resolve_answers(load_answers(home))["PARALLAX_EDITION"]
    if firstrun_state(_record(host), True, edition) == "complete":
        return 2, [f"refused: this server finished its first run ({edition} is recorded); nothing deleted"]
    if not os.path.isfile(os.path.join(home, "compose.env")):
        code, lines = render(home)
        if code:
            return code, lines
    lines = []
    for argv in (compose(home, "down"), ["docker", "volume", "rm", *GAME_VOLUMES]):
        done = docker(argv, env=compose_env(home)) if argv[1] == "compose" else docker(argv)
        lines.append(f"{' '.join(argv[:3])} ... exit {done.returncode}")
    clear_resume(home)      # the game it names is deleted with the volumes (VPS smoke 7)
    return 0, lines + ["reset: run parallax-docker up, then firstrun"]


def _host():
    return DockerHost(f"docker:{GAME_CONTAINER}")


def verify(home: str) -> int:
    zone = resolve_answers(load_answers(home))["PARALLAX_TZ"]
    code = installer.verify(_host())
    for container in (GAME_CONTAINER, DB_CONTAINER):
        check = 'test "$TZ" = "$1" && test -f "/usr/share/zoneinfo/$1" && date "+%Z %z"'
        done = run(["docker", "exec", container, "sh", "-c", check, "check-tz", zone],
                   capture_output=True, text=True)
        if done.returncode:
            print(f"FAIL {container} does not have the configured time zone {zone}")
            code = 1
        else:
            print(f"PASS {container} uses {zone} ({done.stdout.strip()})")
    return code


def down(home: str) -> int:
    """The game first (the Dais's stop contract inside, then the container), then the database."""
    code = stop_game(home)
    return code or run_compose(home, "stop", "db").returncode


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="parallax-docker", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    rendered = commands.add_parser("render", help="check the answers, secrets and ports; write compose.env")
    rendered.add_argument("--check", action="store_true", help="write nothing")
    rendered.add_argument("--artifacts", action="store_true", help="also check the staged release files")
    ports = commands.add_parser("ports", help="one line per publish: proto port bind (no Docker needed)")
    ports.add_argument("--effective", action="store_true",
                       help="from compose's own model (needs Docker, creates nothing); exit 2 if it differs")
    commands.add_parser("config", help="compose's model checked against the plan (needs Docker, creates nothing)")
    builder = commands.add_parser("build", help="build the images only, nothing starts (a build-only check)")
    builder.add_argument("service", nargs="?", choices=("game", "db"), help="just this image")
    commands.add_parser("leakcheck", help="no secret value in images, container config, logs or compose.env")
    commands.add_parser("secrets", help="create missing secret files (never overwrites)")
    commands.add_parser("up", help="render, secrets, build if needed, start db then game, wait for healthy")
    commands.add_parser("firstrun", help="the install steps inside the game container (skipped once done)")
    commands.add_parser("verify", help="verify_base/pop/era inside; 0 only on 0 FAIL")
    commands.add_parser("down", help="stop the game (Dais stop contract), then the database; volumes kept")
    commands.add_parser("stop-game", help="stop the game only (Dais stop contract); MariaDB keeps running")
    step = commands.add_parser("cli", help="an installer command against the game container, e.g. cli era 6")
    step.add_argument("rest", nargs=argparse.REMAINDER)
    commands.add_parser("status", help="compose ps")
    reset = commands.add_parser("reset-firstrun", help="after a partial first run only: delete game and db volumes")
    reset.add_argument("--yes", action="store_true")
    purge = commands.add_parser("purge", help="uninstall including volumes")
    purge.add_argument("--yes-delete-volumes", action="store_true")
    gather = commands.add_parser("collect", help="on a machine with release access: the pinned files into DIR")
    gather.add_argument("directory")
    gather.add_argument("--edition", default=DEFAULTS["PARALLAX_EDITION"], choices=sorted(settings.EDITION_TEMPLATES))
    commands.add_parser("backup", help="W3 (not implemented)")
    restore = commands.add_parser("restore", help="W3 (not implemented)")
    restore.add_argument("directory")
    args = parser.parse_args(argv)
    scrub_environment()
    home = os.environ.get("PARALLAX_HOME", "/srv/parallax")

    if args.command in ("backup", "restore"):
        print(f"{args.command}: not implemented yet (Alpha W3, the backup module); nothing done")
        return NOT_IMPLEMENTED
    if args.command == "collect":
        try:
            written = collect(args.directory, args.edition)
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            print(f"collect failed: {error}")
            return 1
        print(f"collected {len(written)} checked files into {args.directory}")
        return 0
    if args.command == "render":
        code, lines = render(home, check=args.check, artifacts=args.artifacts)
        print("\n".join(lines))
        return code
    if args.command == "ports":
        try:
            answers = resolve_answers(load_answers(home))
        except ValueError as error:
            print(f"answers.env: {error}")
            return 2
        problems = answer_problems(answers)
        if problems:
            print("\n".join(problems))
            return 2
        if not args.effective:
            print("\n".join(ports_lines(answers)))
            return 0
        code, lines = render(home)
        if code:
            print("\n".join(lines))
            return code
        try:
            effective = effective_publishes(effective_model(home))
        except ValueError as error:
            print(f"FAIL {error}", file=sys.stderr)
            return 2
        print("\n".join(effective_lines(effective)))
        problems = binding_problems(publishes(answers), effective)
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 2
        return 0
    if args.command == "config":
        code, lines = render(home)
        problems = lines if code else check_model(home)
        print("\n".join(problems) or "compose model matches the plan")
        return 2 if code or problems else 0
    if args.command == "build":
        code, lines = render(home)
        if code:
            print("\n".join(lines))
            return code
        try:
            build_context(home, resolve_answers(load_answers(home))["PARALLAX_EDITION"])
        except (ValueError, OSError) as error:
            print(f"build refused: {error}")
            return 2
        return run_compose(home, "build", "--pull", *([args.service] if args.service else [])).returncode
    if args.command == "leakcheck":
        tag = image_tag(source_commit())
        sources, failures = leak_sources(home, tag)
        problems = failures + leak_problems(home, sources)
        print("\n".join(problems) or "no secret value found in images, container config, logs or compose.env")
        return 1 if problems else 0
    if args.command == "secrets":
        made = ensure_secrets(home)
        print(f"secrets: made {', '.join(made)}" if made else "secrets: all present; none changed")
        return 0
    if args.command == "up":
        code, lines = up(home)
        print("\n".join(lines))
        return code
    if args.command == "firstrun":
        try:
            code, lines = firstrun(_host(), home)
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            print(f"firstrun failed: {error}", file=sys.stderr)
            return 1
        print("\n".join(lines))
        return code
    if args.command == "verify":
        return verify(home)
    if args.command == "down":
        return down(home)
    if args.command == "cli":
        return cli_step(args.rest)
    if args.command == "stop-game":
        return stop_game(home)
    if args.command == "status":
        return run_compose(home, "ps").returncode
    if args.command == "reset-firstrun":
        code, lines = reset_firstrun(_host(), home, args.yes)
        print("\n".join(lines))
        return code
    if args.command == "purge":
        if not args.yes_delete_volumes:
            print("purge deletes every Parallax volume (the database, the server, backups); "
                  "add --yes-delete-volumes. Without it, use down: volumes stay.")
            return 2
        code = down(home)
        code = code or run_compose(home, "down", "--volumes").returncode
        if code == 0:
            clear_resume(home)   # down recorded the game; the volumes are gone with it
        return code
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
