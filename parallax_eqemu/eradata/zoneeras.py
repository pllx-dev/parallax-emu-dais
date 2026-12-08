"""Zone era corrections (owner 2026-10-12): the template's zone table has some zones in the wrong expansion
(Nedaria's Landing says classic; it is LDoN). content/era/zone-eras.csv lists the corrections. The analysis dates
zones with them, and the pack sets zone.expansion on the server, keeping the template's values so a later pack
that drops a correction puts the zone back.
"""

import csv
import os
import re
import sys
from dataclasses import dataclass

ZONE_ERAS_CSV = "zone-eras.csv"
MAX_ERA = 30


@dataclass(frozen=True)
class ZoneEra:
    zone: str
    era: int
    note: str


def read(path: str) -> dict[str, ZoneEra]:
    """zone -> correction; a missing file means none. Raises ValueError on a bad or repeated row."""
    if not os.path.exists(path):
        return {}
    found: dict[str, ZoneEra] = {}
    with open(path, newline="") as handle:
        for line, row in enumerate(csv.DictReader(handle), 2):
            zone, value = (row.get("zone") or "").strip(), (row.get("era") or "").strip()
            if not re.fullmatch(r"[a-z0-9_]+", zone):
                raise ValueError(f"{path} line {line}: bad zone {zone!r}")
            if not (value.isascii() and value.isdigit() and int(value) <= MAX_ERA):
                raise ValueError(f"{path} line {line}: era must be 0-{MAX_ERA}, not {value!r}")
            if zone in found:
                raise ValueError(f"{path} line {line}: zone {zone} twice")
            found[zone] = ZoneEra(zone, int(value), (row.get("note") or "").strip())
    return found


def apply(zone_eras: dict[str, int], corrections: dict[str, ZoneEra]) -> dict[str, int]:
    return {**zone_eras, **{zone: fix.era for zone, fix in corrections.items() if zone in zone_eras}}


def sql(corrections: dict[str, ZoneEra], originals: list[tuple[str, int, int]]) -> str:
    """Pack SQL: put back the previous pack's originals, record the template's values (originals: short_name,
    version, expansion of every corrected zone row), then set the corrected eras."""
    lines = ["UPDATE zone z JOIN parallax_zone_originals o ON o.short_name = z.short_name AND o.version = z.version "
             "SET z.expansion = o.expansion;",
             "DELETE FROM parallax_zone_originals;"]
    if originals:
        values = ", ".join(f"('{zone}', {int(version)}, {int(expansion)})" for zone, version, expansion in originals)
        lines.append(f"INSERT INTO parallax_zone_originals (short_name, version, expansion) VALUES {values};")
    lines += [f"UPDATE zone SET expansion = {fix.era} WHERE short_name = '{fix.zone}';"
              for fix in sorted(corrections.values(), key=lambda fix: fix.zone)]
    return "\n".join(lines) + "\n"


def check_sql(corrections: dict[str, ZoneEra]) -> str:
    """One count: zone rows whose expansion is not the owner's correction (0 when there are none)."""
    if not corrections:
        return "SELECT 0"
    wrong = " OR ".join(f"(short_name = '{fix.zone}' AND expansion <> {fix.era})" for fix in corrections.values())
    return f"SELECT COUNT(*) FROM zone WHERE {wrong}"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2 or args[0] != "check-sql":
        print("usage: python3 -m parallax_eqemu.eradata.zoneeras check-sql PACK_DIR", file=sys.stderr)
        return 2
    sys.stdout.write(check_sql(read(os.path.join(args[1], ZONE_ERAS_CSV))) + ";\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
