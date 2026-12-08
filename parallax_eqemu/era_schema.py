"""remote/era_schema.sql for a vanilla server: without the copies it makes LIKE a game table.

A copy made LIKE a vanilla table keeps the vanilla shape after a template replaces that table (VPS smoke 6: the
saved npc_types shape guard failed after a convert). So a vanilla server (record.sh EDITION=vanilla, at the base
install) gets no copies and nothing that touches one. They are made when a Parallax edition is applied (record.sh
with the edition, profile_pop.sh after the template, era.sh), against the tables they copy then (coordinator,
2026-12-05). The filter is line by line: every statement on a copy is one line (tests/test_record_vanilla.py).
"""
import argparse
import re
import sys

COPY = re.compile(r"^\s*CREATE TABLE IF NOT EXISTS (\w+) LIKE \w+\s*;\s*$", re.I | re.M)


def copies(text: str) -> list[str]:
    """The tables era_schema.sql creates LIKE another table, in order."""
    return COPY.findall(text)


def vanilla(text: str) -> str:
    """text without the copies' lines and every line that names a copy."""
    names = copies(text)
    if not names:
        return text
    touches = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b")
    return "".join(line for line in text.splitlines(keepends=True) if not touches.search(line))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=("vanilla",))
    parser.add_argument("schema")
    args = parser.parse_args(argv)
    with open(args.schema) as handle:
        sys.stdout.write(vanilla(handle.read()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
