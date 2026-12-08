"""Era data: compare SoM-W with PEQ, TAKP and p2002, and build the era pack."""

from collections.abc import Callable

from parallax_eqemu import sqlsafe

Query = Callable[[str], list[tuple]]


def as_int(value) -> int | None:
    if value is None or value in ("NULL", "\\N", ""):
        return None
    return int(float(value))


def literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (bytes, bytearray)):
        return f"UNHEX('{bytes(value).hex()}')"
    if isinstance(value, (int, float)):
        return repr(value) if isinstance(value, float) else str(value)
    return sqlsafe.literal(str(value))
