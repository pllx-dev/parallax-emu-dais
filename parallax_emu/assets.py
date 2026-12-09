"""Fetch verified installer release files over HTTPS into the staging cache."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.request import urlopen


from parallax_emu import pins


RELEASES = "https://github.com/pllx-dev/parallax-emu-dais/releases/download"


def fetch_verified(directory, release: str, asset: str, sha256: str) -> Path:
    for component in (release, asset):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", component):
            raise ValueError(f"invalid release component {component!r}")
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError(f"invalid sha256 for {release}/{asset}")
    target = Path(directory) / release / asset
    if target.is_file():
        with target.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() == sha256:
                return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            base = pins.DAIS_CHANNEL_URL if release == pins.DAIS_RELEASE else RELEASES
            with urlopen(f"{base}/{release}/{asset}", timeout=60) as response:
                shutil.copyfileobj(response, pending)
            pending.flush()
            with temporary.open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() != sha256:
                    raise ValueError(f"checksum mismatch for {release}/{asset}")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target


def collect_template(directory, edition: str, release: str, sha256: str) -> Path:
    """Verify the pinned manifest before using any asset name or digest from it."""
    from parallax_emu import template

    manifest_path = fetch_verified(directory, release, template.MANIFEST, sha256)
    with manifest_path.open() as handle:
        manifest = json.load(handle)
    if manifest.get("edition") != edition:
        raise ValueError(f"template edition differs from {edition}")
    files = manifest.get("files")
    if not isinstance(files, dict) or not set(template.INSTALL_FILES).issubset(files):
        raise ValueError("template manifest is missing required server files")
    for name, entry in files.items():
        if name == template.MANIFEST or not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
            raise ValueError(f"invalid template asset {name!r}")
        fetch_verified(directory, release, name, entry["sha256"])
    problems = template.installable(str(manifest_path.parent), sha256)
    if problems:
        raise ValueError(", ".join(problems))
    return manifest_path.parent
