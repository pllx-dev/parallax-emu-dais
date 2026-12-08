"""Travel spells pointed back at classic zones, the Throne of Heroes target, and race/class combos per era."""

from dataclasses import dataclass

from parallax_eqemu import era
from parallax_eqemu.eradata import Query, as_int


@dataclass(frozen=True)
class SpellTarget:
    spell_id: int
    name: str
    old_zone: str
    zone: str | None
    x: float
    y: float
    z: float
    heading: float
    source: str


@dataclass(frozen=True)
class Combo:
    allocation_id: int
    race: int
    klass: int
    deity: int
    start_zone: int
    expansions_req: int
    min_era: int


def _number(value) -> float:
    number = float(value or 0)
    return int(number) if number.is_integer() else number


def spell_targets(query: Query, somw="somw.", takp="takp.", quarm="quarm.", p2002="p2002.",
                  zone_eras: dict[str, int] | None = None) -> list[SpellTarget]:
    """Spells pointed at a rebuilt or later zone, retargeted from TAKP, else Quarm, else p2002. zone_eras: the owner's
    corrections to the template's zone eras (zoneeras), which decide both what is late and what is a destination."""
    corrected = zone_eras or {}
    zone_rows = query(f"SELECT short_name, expansion, bypass_expansion_check FROM {somw}zone WHERE version = 0")
    # Zone names compare case-blind, as MySQL does: spells_new spells some with a capital (Natimbi, Barindu).
    late = {row[0].lower() for row in zone_rows
            if corrected.get(row[0], as_int(row[1])) > era.LAST_ERA or as_int(row[2]) == 1}
    good = {row[0].lower() for row in zone_rows} - late - set(era.BYPASS_ZONES)
    bad = [row for row in query(f"SELECT id, name, teleport_zone FROM {somw}spells_new WHERE teleport_zone <> '' "
                                f"ORDER BY id") if row[2].lower() in late]
    references = []
    for source, prefix in (("takp", takp), ("quarm", quarm), ("p2002", p2002)):
        rows = query(f"SELECT id, teleport_zone, effect_base_value1, effect_base_value2, effect_base_value3, "
                     f"effect_base_value4 FROM {prefix}spells_new WHERE teleport_zone <> ''")
        references.append((source, {as_int(row[0]): row[1:] for row in rows}))
    targets = []
    for spell_id, name, old_zone in bad:
        spell_id = as_int(spell_id)
        if spell_id in era.THRONE_SPELLS:
            continue
        found = SpellTarget(spell_id, name, old_zone, None, 0, 0, 0, 0, "none")
        for source, table in references:
            row = table.get(spell_id)
            if row and row[0].lower() in good:
                found = SpellTarget(spell_id, name, old_zone, row[0], *(_number(v) for v in row[1:5]), source)
                break
        targets.append(found)
    return targets


def kept(targets: list[SpellTarget], keep: set[int]) -> set[int]:
    """The spells left pointing at a later zone: those with no classic destination, plus any the owner kept."""
    return set(keep) | {target.spell_id for target in targets if target.source == "none"}


def throne_target(query: Query, somw="somw.") -> tuple:
    row = query(f"SELECT safe_x, safe_y, safe_z, safe_heading FROM {somw}zone "
                "WHERE short_name = 'poknowledge' AND version = 0")[0]
    return tuple(_number(v) for v in row)


def _teleport(zone: str, x, y, z, heading) -> str:
    return (f"UPDATE spells_new SET teleport_zone = {_zone(zone)}, effect_base_value1 = {x}, "
            f"effect_base_value2 = {y}, effect_base_value3 = {z}, effect_base_value4 = {heading}")


def _zone(zone: str) -> str:
    if not zone.replace("_", "").isalnum():
        raise ValueError(f"bad zone short name {zone!r}")
    return f"'{zone}'"


TELEPORT_FIELDS = ("teleport_zone", "effect_base_value1", "effect_base_value2", "effect_base_value3",
                   "effect_base_value4")


def teleport_originals(query: Query, spell_ids: set[int], somw="somw.") -> dict[int, tuple]:
    """The template's travel target of each given spell: spell -> (zone, x, y, z, heading)."""
    if not spell_ids:
        return {}
    listed = ", ".join(str(int(i)) for i in sorted(spell_ids))
    return {as_int(row[0]): (row[1], *(_number(v) for v in row[2:6])) for row in
            query(f"SELECT id, {', '.join(TELEPORT_FIELDS)} FROM {somw}spells_new WHERE id IN ({listed})")}


def moved_spells(targets: list[SpellTarget], keep: set[int]) -> set[int]:
    """Every spell the hardening moves: the Throne of Heroes spells and each retargeted one."""
    return {t.spell_id for t in targets if t.source != "none" and t.spell_id not in keep} | set(era.THRONE_SPELLS)


def hardening_sql(targets: list[SpellTarget], throne: tuple, keep: set[int], originals: dict | None = None) -> str:
    """Layer (a). originals: teleport_originals of moved_spells, the template's own targets (not the server's, which
    an earlier pack may already have moved)."""
    bypass = ", ".join(f"'{zone}'" for zone in era.BYPASS_ZONES)
    moved = [target for target in targets if target.source != "none" and target.spell_id not in keep]
    fields = TELEPORT_FIELDS
    originals = originals or {}
    lines = ["-- Era pack layer (a): the same for every era up to LDoN.",
             f"UPDATE zone SET bypass_expansion_check = 0 WHERE short_name IN ({bypass});",
             # The previous pack's moves go back first, so a spell this pack no longer moves keeps its own target.
             "UPDATE spells_new s JOIN parallax_teleport_originals o ON o.spell_id = s.id SET "
             + ", ".join(f"s.{field} = o.{field}" for field in fields) + ";",
             "DELETE FROM parallax_teleport_originals;"]
    if originals:
        values = ", ".join(f"({int(spell)}, {_zone(zone)}, {x}, {y}, {z}, {heading})"
                           for spell, (zone, x, y, z, heading) in sorted(originals.items()))
        lines.append(f"INSERT INTO parallax_teleport_originals (spell_id, {', '.join(fields)}) VALUES {values};")
    lines.append(_teleport("poknowledge", *throne)
                 + f" WHERE id IN ({', '.join(str(i) for i in era.THRONE_SPELLS)});")
    for target in moved:
        lines.append(_teleport(target.zone, target.x, target.y, target.z, target.heading)
                     + f" WHERE id = {target.spell_id};")
    return "\n".join(lines) + "\n"


def combos(query: Query, somw="somw.") -> list[Combo]:
    rows = query(f"SELECT allocation_id, race, class, deity, start_zone, expansions_req "
                 f"FROM {somw}char_create_combinations ORDER BY allocation_id")
    result = []
    for row in rows:
        values = [as_int(v) or 0 for v in row]
        result.append(Combo(*values, era.combo_min_era(values[1], values[2])))
    return result


def combos_sql(rows: list[Combo]) -> str:
    values = ", ".join(f"({c.allocation_id}, {c.race}, {c.klass}, {c.deity}, {c.start_zone}, {c.expansions_req}, "
                       f"{c.min_era})" for c in rows)
    return ("DELETE FROM parallax_era_combos;\n"
            "INSERT INTO parallax_era_combos (allocation_id, race, class, deity, start_zone, expansions_req, min_era) "
            f"VALUES {values};\n")


def apply_combo_changes(combos: list[Combo], rows: list[dict]) -> list[Combo]:
    """The template's combinations with project C's changes (content/era/combo-changes.csv, owner 2026-10-15).
    A combination is matched on race, class, deity and start zone; allocation_id only labels an added row."""
    def key(race, klass, deity, start_zone):
        return (int(race), int(klass), int(deity), int(start_zone))
    gone = {key(r["race"], r["class"], r["deity"], r["start_zone"]) for r in rows if r["action"] == "remove"}
    out = [c for c in combos if key(c.race, c.klass, c.deity, c.start_zone) not in gone]
    have = {key(c.race, c.klass, c.deity, c.start_zone) for c in out}
    for r in rows:
        if r["action"] == "add" and key(r["race"], r["class"], r["deity"], r["start_zone"]) not in have:
            race, klass = int(r["race"]), int(r["class"])
            out.append(Combo(int(r["allocation_id"]), race, klass, int(r["deity"]), int(r["start_zone"]),
                             int(r["expansions_req"]), era.combo_min_era(race, klass)))
    return sorted(out, key=lambda c: (c.allocation_id, c.race, c.klass, c.deity, c.start_zone))
