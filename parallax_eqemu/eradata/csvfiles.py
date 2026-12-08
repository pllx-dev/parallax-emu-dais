"""Atomic file writes and plain CSV reading/writing, shared by the pack and the category files."""

import csv
import os
import tempfile


def atomic_write(path: str, write) -> None:
    """Write through a temp file in the same directory, then rename it over path."""
    directory = os.path.dirname(path) or "."
    descriptor, temp = tempfile.mkstemp(dir=directory, prefix=f".{os.path.basename(path)}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", newline="") as handle:
            write(handle)
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.remove(temp)
        raise


def write_csv(path: str, columns, rows: list[dict]) -> None:
    def write(handle):
        writer = csv.DictWriter(handle, fieldnames=list(columns))
        writer.writeheader()
        writer.writerows(rows)

    atomic_write(path, write)


def read_csv(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))
