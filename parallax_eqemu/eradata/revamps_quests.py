"""Revamps step quest files (plan docs/superpowers/plans/2026-11-16-revamps-plan.md section 4).

A zone loads `<zone>/v<instance version>/<npc>` first, then `<zone>/<npc>` (content/system/notes/files/quests.md:18-31),
so version 1 already runs ours' scripts: citymist/v1 and droga/v1 equal vanilla's, and the root files of nurga,
sirens and griegsend serve both versions as on vanilla. What breaks is a script that names, or is named by, an NPC id
the extractor moved (ours uses the id for another NPC): its version-1 copy gets the moved id. plan() finds them,
deploy/revamps_extract.py records them in revamps_data/quests.json with each source file's sha256.

apply() runs every era run: a target already written is left; a source whose text is not the recorded one is left
alone and reported. restore() runs only at undo and puts back exactly what the step wrote: an in-place patch goes back
to its kept original, a new file is removed, each only while it is still exactly the step's text.
"""

import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field

from parallax_eqemu.eradata import quests

VERSION_DIR = "v1"


@dataclass(frozen=True)
class Patch:
    source: str                     # quest path the server already has
    target: str                     # where the version-1 copy goes (== source: patched in place)
    sha256: str                     # the source text the patch expects
    ids: dict = field(default_factory=dict, hash=False)   # moved NPC id -> new id


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("latin1")).hexdigest()


def serves_v1(rel: str, files) -> bool:
    """A path version 1 runs: a file in <zone>/v1/, or a root file no <zone>/v1/ file of the same name shadows."""
    parts = rel.split("/")
    if len(parts) == 3:
        return parts[1] == VERSION_DIR
    return len(parts) == 2 and f"{parts[0]}/{VERSION_DIR}/{parts[1]}" not in files


def rewrite(text: str, ids: dict[int, int]) -> str:
    for old, new in ids.items():
        text = re.sub(rf"(?<!\d){old}(?!\d)", str(new), text)
    return text


def plan(files: dict[str, str], moved: dict[int, int]) -> list[Patch]:
    """files: quest path -> text (ours' scripts of the five zones); moved: NPC id -> its added id."""
    patches = []
    for rel in sorted(files):
        if not serves_v1(rel, files):
            continue
        text = files[rel]
        stem, suffix = os.path.splitext(os.path.basename(rel))
        named = moved.get(int(stem)) if stem.isdigit() else None
        found = {int(n) for n in re.findall(r"(?<!\d)\d+(?!\d)", text)} & set(moved)
        if named is None and not found:
            continue
        ids = {old: moved[old] for old in sorted(found | ({int(stem)} if named else set()))}
        zone = rel.split("/")[0]
        target = f"{zone}/{VERSION_DIR}/{named if named else stem}{suffix}"
        patches.append(Patch(rel, target, _sha(text), ids))
    return patches


def script_npcs(files: dict[str, str]) -> dict[int, set[str]]:
    """NPC id -> the version-1 scripts that spawn it (quests.spawn_calls)."""
    found: dict[int, set[str]] = {}
    for rel, text in files.items():
        if serves_v1(rel, files) and rel.endswith(quests.SUFFIXES):
            for npc in quests.spawn_calls(text, os.path.splitext(rel)[1], None):
                found.setdefault(npc, set()).add(rel)
    return found


def dump(patches: list[Patch]) -> list[dict]:
    return [{"source": p.source, "target": p.target, "sha256": p.sha256,
             "ids": {str(k): v for k, v in p.ids.items()}} for p in patches]


def load(path: str) -> list[Patch]:
    with open(path) as handle:
        return [Patch(e["source"], e["target"], e["sha256"], {int(k): v for k, v in e["ids"].items()})
                for e in json.load(handle)]


def _read(path: str) -> str:
    with open(path, encoding="latin1", newline="") as handle:
        return handle.read()


def _write(path: str, text: str, like: str) -> None:
    """Write with the mode and owner of like (the source file)."""
    stat = os.stat(like)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="latin1", newline="") as handle:
        handle.write(text)
    os.chmod(path, stat.st_mode & 0o7777)
    if os.geteuid() == 0:
        os.chown(path, stat.st_uid, stat.st_gid)
        os.chown(os.path.dirname(path), stat.st_uid, stat.st_gid)


def apply(quest_dir: str, backup: str, patches: list[Patch]) -> list[str]:
    report = []
    for patch in patches:
        source, target = os.path.join(quest_dir, patch.source), os.path.join(quest_dir, patch.target)
        kept = os.path.join(backup, patch.source + ".orig")
        if patch.source == patch.target and os.path.exists(kept):
            original = _read(kept)
            if os.path.exists(target) and _read(target) == rewrite(original, patch.ids):
                report.append(f"already patched {patch.target}")
                continue
        if not os.path.exists(source):
            report.append(f"missing: {patch.source}")
            continue
        text = _read(source)
        if patch.source != patch.target and os.path.exists(target) and _read(target) == rewrite(text, patch.ids):
            report.append(f"already patched {patch.target}")
            continue
        if _sha(text) != patch.sha256:
            report.append(f"not patched (unexpected content): {patch.source}")
            continue
        if patch.source == patch.target:
            os.makedirs(os.path.dirname(kept), exist_ok=True)
            with open(kept, "w", encoding="latin1", newline="") as handle:
                handle.write(text)
            report.append(f"patched {patch.target}")
        elif os.path.exists(target):
            report.append(f"not written (a different file is there): {patch.target}")
            continue
        else:
            report.append(f"wrote {patch.target}")
        _write(target, rewrite(text, patch.ids), source)
    return report


def restore(quest_dir: str, backup: str, patches: list[Patch]) -> list[str]:
    report = []
    for patch in patches:
        target = os.path.join(quest_dir, patch.target)
        if patch.source == patch.target:
            kept = os.path.join(backup, patch.source + ".orig")
            if not os.path.exists(kept):
                continue
            original = _read(kept)
            if os.path.exists(target) and _read(target) == rewrite(original, patch.ids):
                _write(target, original, target)
                os.remove(kept)
                report.append(f"restored {patch.target}")
            else:
                report.append(f"left alone (changed since the revamps step wrote it): {patch.target}")
            continue
        source = os.path.join(quest_dir, patch.source)
        if not os.path.exists(target):
            continue
        if os.path.exists(source) and _read(target) == rewrite(_read(source), patch.ids):
            os.remove(target)
            report.append(f"removed {patch.target}")
        else:
            report.append(f"left alone (changed since the revamps step wrote it): {patch.target}")
    return report


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    try:
        command = args[0]
        quest_dir = args[args.index("--quests") + 1]
        backup = args[args.index("--backup") + 1]
        data = args[args.index("--data") + 1]
        if command not in ("apply", "restore"):
            raise ValueError(command)
        patches = load(data)
    except (IndexError, ValueError, OSError, KeyError):
        print("usage: python3 -m parallax_eqemu.eradata.revamps_quests apply|restore --quests DIR --backup DIR "
              "--data quests.json", file=sys.stderr)
        return 2
    for line in (apply if command == "apply" else restore)(quest_dir, backup, patches):
        print(f"revamps quests: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
