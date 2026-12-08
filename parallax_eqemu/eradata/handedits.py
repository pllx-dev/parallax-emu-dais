"""The Dais's hand edits win over the era pack (docs/superpowers/specs/2026-11-11-hand-edits-shape.md): every pack
UPDATE of an era-owned column carries guard(), so it never writes a (table, key, column) with an active edit."""

import re

KEYS = ("k1", "k2", "k3", "k4", "k5")
ERA_COLUMNS = ("min_expansion", "max_expansion", "enabled")
ACTIVE = "parallax_hand_edit_active"


def _same_key(table: str, columns: tuple[str, ...], alias: str) -> str:
    parts = [f"h.table_name = '{table}'"]
    for index, key in enumerate(KEYS):
        parts.append(f"h.{key} = {alias}.{columns[index]}" if index < len(columns) else f"h.{key} = 0")
    return " AND ".join(parts)


def guard(table: str, columns: tuple[str, ...], column: str, alias: str = "t", prefix: str = "") -> str:
    """' AND NOT EXISTS (...)': true when the row alias.<columns> has no active hand edit of column."""
    return (f" AND NOT EXISTS (SELECT 1 FROM {prefix}{ACTIVE} h WHERE {_same_key(table, columns, alias)} "
            f"AND h.column_name = '{column}')")


def edited(table: str, columns: tuple[str, ...], column: str, alias: str = "t", prefix: str = "") -> str:
    """'EXISTS (...)': the opposite of guard(), for the checks (an edited row is in place by definition)."""
    return (f"EXISTS (SELECT 1 FROM {prefix}{ACTIVE} h WHERE {_same_key(table, columns, alias)} "
            f"AND h.column_name = '{column}')")


def where(table: str, columns: tuple[str, ...], column: str, alias: str = "t", prefix: str = "") -> str:
    """' WHERE NOT EXISTS (...)': guard() for an UPDATE that has no WHERE of its own."""
    return " WHERE" + guard(table, columns, column, alias, prefix)[len(" AND"):]


_WRITES = re.compile(r"\bSET\b.*?\b(?:\w+\.)?(" + "|".join(ERA_COLUMNS) + r")\s*=", re.S)


def unguarded_updates(sql: str) -> list[str]:
    """Each UPDATE statement in sql that writes an era-owned column without the hand-edit guard."""
    statements = [part.strip() for part in sql.split(";")]
    return [s for s in statements if s.upper().startswith("UPDATE") and _WRITES.search(s)
            and f"NOT EXISTS (SELECT 1 FROM {ACTIVE} h" not in s.replace("FROM somw.", "FROM ")]
