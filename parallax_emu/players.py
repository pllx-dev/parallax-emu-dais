"""Players online, from the world console's `api get_client_list` reply (lib.sh players_online_now reads it on the
box). Standard library only."""
import json


def _world_entries(console_output: str) -> list[dict] | None:
    """The entries of a world console `api get_client_list` reply; None when unreadable."""
    start, end = console_output.find("{"), console_output.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        reply = json.loads(console_output[start:end + 1])
    except ValueError:
        return None
    return [entry for entry in (reply.get("data") or []) if isinstance(entry, dict)]


def count_clients(console_output: str) -> int | None:
    """Players online in a world console `api get_client_list` reply: entries with a character.
    An entry without one (server or character select, or a world session that never closed: world keeps an entry until
    about 3.5 minutes pass with no keep-alive, world/cliententry.cpp:284) is not a player; see no_character_note().
    None when unreadable."""
    entries = _world_entries(console_output)
    return None if entries is None else sum(1 for entry in entries if entry.get("name"))


def no_character_note(console_output: str) -> str:
    """'N world entries without a character: accounts' (the sessions an era run drops), or ''."""
    entries = _world_entries(console_output) or []
    names = sorted(str(entry.get("account_name") or entry.get("account_id") or "?")
                   for entry in entries if not entry.get("name"))
    if not names:
        return ""
    return f"{len(names)} world {'entry' if len(names) == 1 else 'entries'} without a character: {', '.join(names)}"
