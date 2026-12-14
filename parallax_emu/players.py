"""Players online, from the world console's `api get_client_list` reply (lib.sh players_online_now reads it on the
box). Standard library only."""
import json
from pathlib import Path


# Frozen package digests. New engines return [] and must never inherit this exception.
LEGACY_NULL_ROSTERS = frozenset({









    "9886996ab1ec10b7fdb3f3edf50f40e6cfc5ec4792b3db411b872b8c171fb638",





})


def read_build(server_dir) -> str:
    if not server_dir:
        return ""
    try:
        return (Path(server_dir) / "PARALLAX_BUILD").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""


def _world_entries(console_output: str, build: str = "") -> list[dict] | None:
    """The entries of a world console `api get_client_list` reply; None when unreadable."""
    start, end = console_output.find("{"), console_output.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        reply = json.loads(console_output[start:end + 1])
    except ValueError:
        return None
    return client_entries(reply, build)


def client_entries(reply: object, build: str = "") -> list[dict] | None:
    """Accept explicit null only from engines known to emit it for an empty list."""
    if not isinstance(reply, dict) or reply.get("method") != "get_client_list" or "error" in reply:
        return None
    if "data" in reply and reply["data"] is None and build in LEGACY_NULL_ROSTERS:
        return []
    entries = reply.get("data")
    if not isinstance(entries, list):
        return None
    if any(not isinstance(row, dict) or not isinstance(row.get("name"), str) for row in entries):
        return None
    return entries


def count_clients(console_output: str, build: str = "") -> int | None:
    """Players online in a world console `api get_client_list` reply: entries with a character.
    An entry without one (server or character select, or a world session that never closed: world keeps an entry until
    about 3.5 minutes pass with no keep-alive, world/cliententry.cpp:284) is not a player; see no_character_note().
    None when unreadable."""
    entries = _world_entries(console_output, build)
    return None if entries is None else sum(1 for entry in entries if entry.get("name"))


def no_character_note(console_output: str) -> str:
    """'N world entries without a character: accounts' (the sessions an era run drops), or ''."""
    entries = _world_entries(console_output) or []
    names = sorted(str(entry.get("account_name") or entry.get("account_id") or "?")
                   for entry in entries if not entry.get("name"))
    if not names:
        return ""
    return f"{len(names)} world {'entry' if len(names) == 1 else 'entries'} without a character: {', '.join(names)}"
