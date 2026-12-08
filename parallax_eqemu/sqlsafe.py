"""SQL literals for user-supplied strings, safe by construction."""


def literal(value: str) -> str:
    return f"UNHEX('{value.encode('utf-8').hex()}')"


def value(item) -> str:
    """A column value as SQL: NULL, a bare number, or a hex literal for text."""
    if item is None:
        return "NULL"
    if isinstance(item, bool):
        return str(int(item))
    if isinstance(item, (int, float)):
        return repr(item)
    return literal(str(item))
