"""Parse zone boot sweep output and zone logs into boot problems."""

import re

PROBLEMS = [
    ("mysql", re.compile(r"MySQL Error")),
    ("quest", re.compile(r"QuestErrors|Lua error|Perl error")),
    ("map", re.compile(r"[Mm]ap.*(not found|failed)")),
    ("nav", re.compile(r"[Nn]av.*(not found|failed)")),
    ("water", re.compile(r"[Ww]ater.*(not found|failed)")),
    ("grid", re.compile(r"grid.*(not found|missing|invalid)", re.IGNORECASE)),
    ("item", re.compile(r"[Ii]tem.*(not found|invalid|missing)")),
    ("spawn", re.compile(r"[Ss]pawn.*(fail|invalid|missing)")),
    ("error", re.compile(r"\[Error\]")),
]
LIMIT = 200
# The engine logs only the attempt when a map file is missing, then boots with no map, water or nav mesh.
MAP_ATTEMPT = re.compile(r"Attempting to load Map File \[([^\]]+)\]")
MAP_LOADED = re.compile(r"Loaded V\d+ Map File \[([^\]]+)\]")


def _unloaded_maps(text: str) -> list[tuple[str, str]]:
    loaded = set(MAP_LOADED.findall(text))
    return [("map", f"map file {path} was not loaded; the zone ran with no map, water or nav mesh")
            for path in dict.fromkeys(MAP_ATTEMPT.findall(text)) if path not in loaded]


def parse(text: str) -> list[tuple[str, str]]:
    seen, found = set(), []
    for line in text.splitlines():
        line = line.strip()
        if not line or line in seen:
            continue
        for kind, pattern in PROBLEMS:
            if pattern.search(line):
                seen.add(line)
                found.append((kind, line))
                break
        if len(found) >= LIMIT:
            break
    return (_unloaded_maps(text) + found)[:LIMIT]


def parse_sweep(stdout: str) -> list[tuple[str, str, str]]:
    results = []
    for line in stdout.splitlines():
        parts = line.split(" ", 3)
        if len(parts) == 4 and parts[0] == "SWEEP":
            results.append((parts[1], parts[2], parts[3]))
    return results
