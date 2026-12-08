"""Coverage guard: every table is walked or excluded with a reason, and every table the engine loads is walked."""

import json
import os

REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COVERAGE = os.path.join(REPO_DIR, "content", "era", "coverage.json")
ENGINE_LOADS = os.path.join(REPO_DIR, "content", "era", "engine_loads.json")
CHAINS = ("spawns", "loot", "merchants", "factions", "npc_spells", "paths", "doors", "zone_points", "ground",
          "forage", "fishing", "traps", "objects", "recipes", "zone_settings", "shared")
PLAYER_PREFIXES = {
    "character_": "player data", "account": "account data", "guild": "player data", "mail": "player data",
    "trader": "player data", "buyer": "player data", "inventory": "player data", "player_": "player data",
    "qs_": "QueryServ logs", "login_": "login server data", "eventlog": "logs", "hackers": "logs",
    "bot_": "bot data (player-owned)", "merc_": "merc data (kept, not compared)",
    "parallax_": "parallax-eqemu bookkeeping",
}


def load_coverage(path: str = COVERAGE) -> dict:
    with open(path) as handle:
        data = json.load(handle)
    for table, entry in data["tables"].items():
        status = entry.get("status")
        if status == "walked":
            if entry.get("chain") not in CHAINS:
                raise ValueError(f"coverage.json: {table} has unknown chain {entry.get('chain')!r}")
        elif status == "excluded":
            reason = entry.get("reason")
            if not (isinstance(reason, str) and reason.strip()):
                raise ValueError(f"coverage.json: {table} is excluded without a reason")
        else:
            raise ValueError(f"coverage.json: {table} is not classified ({status!r})")
    return data


def load_engine(path: str = ENGINE_LOADS) -> dict:
    with open(path) as handle:
        return json.load(handle)


def seed(tables) -> dict:
    result = {}
    for table in sorted(tables):
        reason = next((why for prefix, why in PLAYER_PREFIXES.items() if table.startswith(prefix)), None)
        result[table] = {"status": "excluded", "reason": reason} if reason else {"status": "unclassified"}
    return {"tables": result}


def unlisted(classification: dict, tables) -> list[str]:
    known = set(classification["tables"])
    lines = [f"{t}: in the schema but not classified in coverage.json" for t in sorted(set(tables) - known)]
    lines += [f"{t}: classified in coverage.json but no longer in the schema" for t in sorted(known - set(tables))]
    return lines


def engine_gaps(classification: dict, engine: dict) -> list[str]:
    tables = classification["tables"]
    return [f"{t}: loaded by the engine ({where}) but not walked" for t, where in sorted(engine["tables"].items())
            if tables.get(t, {}).get("status") != "walked"]


def walked(classification: dict) -> dict[str, list[str]]:
    chains: dict[str, list[str]] = {}
    for table, entry in classification["tables"].items():
        if entry["status"] == "walked":
            chains.setdefault(entry["chain"], []).append(table)
    return chains


def coverage_line(classification: dict, booted: int, failed: int) -> str:
    entries = classification["tables"].values()
    walked_count = sum(1 for e in entries if e["status"] == "walked")
    excluded = sum(1 for e in entries if e["status"] == "excluded")
    zones = f"{booted} zones booted clean" if not failed else f"{booted} zones booted, {failed} zones with boot problems"
    return f"{walked_count} tables walked, {excluded} excluded, engine loads all covered, {zones}"
