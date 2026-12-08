"""AA switches (owner 2026-11-23, after the AA era audit's fix 3): one Dais switch per AA, three sections.

- Later AAs (aa.later.*): abilities PEQ tags in era that live added later (audit item D). On: stock PEQ (buyable in
  era). Off: their in-era ranks are tagged OFF_EXPANSION (Gates of Discord, the first expansion above our eras 0-6),
  which the era rule hides at every era we run (zone/aa.cpp:1597-1600). The exact live expansion of each is not cited
  yet; any value above 6 behaves the same on eras 0-6. Extra-class grants (PEQ gives a class live did not): on = the
  class bit set (stock), off = cleared. Defaults: every one on (owner 2026-11-23: an AA's era is its own expansion
  label, what the client shows, not when live gave it to a class); each stays a switch so the owner can turn it
  off. The level cap still hides any rank above MaxLevel.
- Granted AAs (aa.grant.*): grant-only abilities (quests and milestones grant them); Throne of Heroes (511) is not
  here, it has its own switch (throne, parallax_server.throne), which the registry puts in this section. On (default): enabled as stock.
  Off: aa_ability.enabled 0; the zone loads only enabled abilities (zone/aa.cpp:1782), so a character's granted rank
  goes inert and comes back when switched on.
- Player UI / quality of life (qol.*): Mnemonic Retention (aa 347, extra spell gems; owner 2026-11-28, a QoL feature
  like stacks to 1,000). Its 4 ranks (effect 326 SpellSlotIncrease, +1 to +4 gems; Spells:RequireMnemonicRetention
  lets gem 9 + n cast at rank n, the server takes gems 0-11) are, stock, levels 55/75/80/80 at expansions 8/14/16/16.
  On (default): levels 55/57/59/61 at expansion 0, so UseCurrentExpansionAAOnly shows every rank at every era we run
  (zone/aa.cpp CanUseAlternateAdvancementRank hides only rank->expansion > CurrentExpansion, and expansion 0 skips the
  client-mask test); costs stay 3/6/6/6. Off: stock. Expansive Mind (aa 348, ranks 1072-1076, the item mana-regen
  cap) is not part of it and stays stock.
Every switch follows the era rule and MaxLevel (owner 2026-11-23). The engine sends a rank only when the era rule
passes (zone/aa.cpp:933 -> CanUseAlternateAdvancementRank, :1597), but checks level_req only at purchase (:1667), so a
level-70 rank in era is shown and never buyable. The level cap closes that: every era run, a rank whose level_req is
above Character:MaxLevel and whose expansion is in our eras (<= 6) is tagged OFF_EXPANSION, its expansion recorded in
parallax_aa_levelcap; the next run first puts every recorded value back (so a raised MaxLevel, or an AA switched on,
starts from stock) and then caps again after the switches. A rank above the cap stays hidden even with its switch on.

States live in parallax_aa_switches (name, state); no row = the default. Every era run applies them (remote/era.sh,
AA_SWITCHES="name=on|off ..." writes rows first). A changed value is only ever ours or stock: a retag writes only
where the rank holds the stock or the off value, so a hand edit stays.
"""

import re
import sys
from typing import NamedTuple

OFF_EXPANSION = 7
TABLE = "parallax_aa_switches"
CAP = "parallax_aa_levelcap"
MAX_LEVEL = ("(SELECT CAST(rule_value AS UNSIGNED) FROM rule_values WHERE ruleset_id = 1 AND rule_name = "
             "'Character:MaxLevel')")
SECTIONS = {"later": ("aa.later", "Later AAs"), "grant": ("aa.grant", "Granted AAs"),
            "qol": ("qol", "Player UI / quality of life")}
CLR, PAL, RNG, SHD, DRU, BRD, MAG, BST = 2, 4, 8, 16, 32, 128, 4096, 16384
CLASS_NAMES = {CLR: "cleric", PAL: "paladin", RNG: "ranger", SHD: "shadowknight", DRU: "druid", BRD: "bard",
               MAG: "magician", BST: "beastlord"}


class Retag(NamedTuple):
    key: str
    ability: int
    name: str
    stock: int          # the in-era ranks' stock expansion
    ranks: tuple


class ClassGrant(NamedTuple):
    key: str
    ability: int
    name: str
    bit: int


class Rank(NamedTuple):
    rank: int
    stock_level: int
    stock_expansion: int
    level: int          # the level while the switch is on


class Remap(NamedTuple):
    key: str
    ability: int
    name: str
    ranks: tuple        # Rank
    expansion: int      # every rank's expansion while the switch is on


class Switch(NamedTuple):
    key: str
    section: str
    label: str
    default: str
    kind: str           # retag | class | enable | qol (a Remap)
    data: object


RETAGS = (
    Retag("glyph_courage", 5000, "Glyph of Courage", 3, (7000,)),
    Retag("glyph_stored_life", 5002, "Glyph of Stored Life", 3, (7002,)),
    Retag("glyph_angry_thoughts", 5004, "Glyph of Angry Thoughts", 3, (7004,)),
    Retag("glyph_master", 7016, "Glyph of the Master", 3, (7016,)),
    Retag("glyph_genari_might", 7018, "Glyph of Genari Might", 3, (7018,)),
    Retag("glyph_cataclysm", 7019, "Glyph of the Cataclysm", 3, (7019,)),
    Retag("glyph_indeterminable_reward", 586, "Glyph of Indeterminable Reward", 3, (13788,)),
    Retag("glyph_lost_secrets", 7017, "Glyph of Lost Secrets", 3, (7017,)),
    Retag("glyph_frantic_infusion", 5003, "Glyph of Frantic Infusion", 3, (7003,)),
    Retag("origin", 331, "Origin", 0, (1000,)),
    Retag("foraging", 5005, "Foraging", 0, (7062,)),
    Retag("thiefs_intuition_rog", 568, "Thief's Intuition", 3, (1641,)),
    Retag("thiefs_intuition_brd", 569, "Thief's Intuition", 3, (1642,)),
    Retag("valiant_steed", 570, "Valiant Steed", 3, (1645,)),
    Retag("abyssal_steed", 571, "Abyssal Steed", 3, (1646,)),
    Retag("hunters_attack_power", 6002, "Hunter's Attack Power", 3, (
             6546, 6547, 6548, 6549, 6550, 6551, 6552, 6553, 6554, 6555, 6556, 6557, 6558, 6559, 6560, 6561, 6562,
             6563, 6564, 6565, 6566, 6567, 6568, 6569, 6570, 6571,)),
    Retag("mana_blast", 793, "Mana Blast", 4, (1639,)),
    Retag("furious_refrain", 918, "Furious Refrain", 3, (10627, 10628, 10629,)),
)
CLASS_GRANTS = (
    ClassGrant("quick_buff_clr", 48, "Quick Buff", CLR),
    ClassGrant("quick_buff_pal", 48, "Quick Buff", PAL),
    ClassGrant("quick_buff_rng", 48, "Quick Buff", RNG),
    ClassGrant("quick_buff_dru", 48, "Quick Buff", DRU),
    ClassGrant("quick_buff_bst", 48, "Quick Buff", BST),
    ClassGrant("spell_casting_reinforcement_shd", 21, "Spell Casting Reinforcement", SHD),
    ClassGrant("suspended_minion_shd", 176, "Suspended Minion", SHD),
    ClassGrant("entrap_dru", 219, "Entrap", DRU),
    ClassGrant("mental_clarity_brd", 224, "Mental Clarity", BRD),
    ClassGrant("quick_damage_mag", 44, "Quick Damage", MAG),
)
GRANTED = (
    (182, "Summon Personal Tribute Master"),
    (453, "Summon Permutation Peddler"),
    (471, "Gift of the Dark Reign"),
    (472, "Tenacity of the Dark Reign"),
    (473, "Embrace of the Dark Reign"),
    (474, "Power of the Dark Reign"),
    (475, "Fervor of the Dark Reign"),
    (476, "Gift of the Keepers"),
    (477, "Valor of the Keepers"),
    (478, "Embrace of the Keepers"),
    (479, "Power of the Keepers"),
    (480, "Sanctity of the Keepers"),
    (481, "Lesson of the Devoted"),
    (482, "Infusion of the Faithful"),
    (483, "Chaotic Jester"),
    (484, "Expedient Recovery"),
    (485, "Steadfast Servant"),
    (486, "Staunch Recovery"),
    (487, "Intensity of the Resolute"),
    (574, "Harmonic Dissonance"),
    (590, "Breath of Atathus"),
    (591, "Breath of Draton'ra"),
    (592, "Breath of Osh'vir"),
    (593, "Breath of Venesh"),
    (594, "Breath of Mysaphar"),
    (595, "Breath of Keikolin"),
    (600, "Blessing of the Devoted"),
    (704, "Hero's Barracks"),
    (1687, "Summon Tome of the Hero's Journey"),
    (2000, "Armor of Experience"),
    (3209, "Enchant Temporite"),
    (3210, "Mass Enchant Temporite"),
    (3218, "Enchant Cosgrite"),
    (3219, "Mass Enchant Cosgrite"),
    (8081, "Summon Resupply Agent"),
    (8130, "Summon Clockwork Banker"),
    (30050, "Unknown AA 30050"),
    (30100, "Unknown AA 30100"),
    (30150, "Unknown AA 30150"),
    (30175, "Unknown AA 30175"),
    (30180, "Unknown AA 30180"),
    (30185, "Unknown AA 30185"),
    (30190, "Unknown AA 30190"),
    (30195, "Unknown AA 30195"),
)
# Off by default (owner 2026-11-24, ToB veteran-AA report): the Tome summons an item that does nothing in the emulator,
# the Peddler's distillers are all out of era, personal tribute is Omens of War. Off = aa_ability.enabled 0: the zone
# loads only enabled abilities (ToB 11f35d0e0 zone/aa.cpp:1825) and the AA window and an owner's points list are built
# from those (:943, :1041), so off hides them from owners too. A server op can turn each back on. They are also out of
# the veteran-AA set of the veteran/Glyphs design.
GRANTED_OFF = (182, 453, 1687)
MNEMONIC = Remap("mnemonic_retention", 347, "Mnemonic Retention",
                 (Rank(1071, 55, 8, 55), Rank(4764, 75, 14, 57), Rank(7553, 80, 16, 59), Rank(7681, 80, 16, 61)), 0)


def switches() -> tuple:
    out = [Switch(r.key, "later", r.name + (" (rogue)" if r.key.endswith("_rog") else " (bard)"
                                            if r.key.endswith("_brd") else ""),
                  "on", "retag", r) for r in RETAGS]
    out += [Switch(c.key, "later", f"{c.name} for {CLASS_NAMES[c.bit]}s", "on", "class", c) for c in CLASS_GRANTS]
    out += [Switch(f"granted_{ability}", "grant", name, "off" if ability in GRANTED_OFF else "on", "enable", ability)
            for ability, name in GRANTED]
    out.append(Switch(MNEMONIC.key, "qol", "Mnemonic Retention (extra spell gems)", "on", "qol", MNEMONIC))
    return tuple(out)


SWITCHES = switches()
BY_KEY = {s.key: s for s in SWITCHES}


def node_id(switch: Switch) -> str:
    return f"{SECTIONS[switch.section][0]}.{switch.key}"


def parse(text: str) -> dict:
    """'name=on name2=off' (or newline separated) -> {name: state}; ValueError on an unknown name or state."""
    states = {}
    for item in text.split():
        name, _, state = item.partition("=")
        if name not in BY_KEY or state not in ("on", "off"):
            raise ValueError(f"bad AA switch {item!r} (name=on|off; names: python3 -m parallax_eqemu.eradata.aaswitch "
                             "names)")
        states[name] = state
    return states


def _state(states: dict, switch: Switch) -> str:
    return states.get(switch.key, switch.default)


def _ids(values) -> str:
    return ", ".join(str(v) for v in values)


def _writes(switch: Switch, state: str) -> list:
    """[(table, ids, column, wanted value, values a write may replace)] for a retag/enable/qol; class grants differ.
    A write replaces only our value or stock, so a hand edit stays."""
    if switch.kind == "retag":
        r = switch.data
        return [("aa_ranks", r.ranks, "expansion", r.stock if state == "on" else OFF_EXPANSION, (r.stock, OFF_EXPANSION))]
    if switch.kind == "qol":
        m, on = switch.data, state == "on"
        out = []
        for r in m.ranks:
            out.append(("aa_ranks", (r.rank,), "level_req", r.level if on else r.stock_level, (r.stock_level, r.level)))
            out.append(("aa_ranks", (r.rank,), "expansion", m.expansion if on else r.stock_expansion,
                        (r.stock_expansion, m.expansion)))
        return out
    return [("aa_ability", (switch.data,), "enabled", 1 if state == "on" else 0, (0, 1))]


def write_sql(states: dict) -> str:
    """Store named states (the switch rows); the era run then applies all."""
    if not states:
        return ""
    rows = ", ".join(f"('{name}', {1 if state == 'on' else 0})" for name, state in sorted(states.items()))
    return (f"INSERT INTO {TABLE} (name, state) VALUES {rows} ON DUPLICATE KEY UPDATE state = VALUES(state);\n")


def apply_sql(states: dict) -> str:
    lines = []
    for switch in SWITCHES:
        state = _state(states, switch)
        if switch.kind == "class":
            c = switch.data
            op = f"classes | {c.bit}" if state == "on" else f"classes & ~{c.bit}"
            lines.append(f"UPDATE aa_ability SET classes = {op} WHERE id = {c.ability};")
            continue
        for table, ids, column, value, replace in _writes(switch, state):
            lines.append(f"UPDATE {table} SET {column} = {value} WHERE id IN ({_ids(ids)}) AND {column} IN "
                         f"({_ids(replace)});")
    return "\n".join(lines) + "\n"


def uncap_sql() -> str:
    """Put back what the last run capped (before the switches apply)."""
    return (f"UPDATE aa_ranks r JOIN {CAP} c ON c.id = r.id SET r.expansion = c.expansion "
            f"WHERE r.expansion = {OFF_EXPANSION};\nDELETE FROM {CAP};\n")


def cap_sql() -> str:
    """Hide every in-era rank above MaxLevel (after the switches apply)."""
    return (f"INSERT IGNORE INTO {CAP} (id, expansion) SELECT id, expansion FROM aa_ranks WHERE level_req > {MAX_LEVEL} "
            f"AND expansion <= 6;\n"
            f"UPDATE aa_ranks r JOIN {CAP} c ON c.id = r.id SET r.expansion = {OFF_EXPANSION};\n")


def cap_check_sql() -> str:
    return (f"SELECT /* aalevelcap-check */ COUNT(*) FROM aa_ranks WHERE level_req > {MAX_LEVEL} AND expansion <= 6;\n")


def check_sql(states: dict) -> str:
    """One count (must be 0): ranks, abilities or class bits not as the states say."""
    wants = []
    for switch in SWITCHES:
        state = _state(states, switch)
        if switch.kind == "class":
            c = switch.data
            have = "<> 0" if state == "on" else "= 0"
            wants.append(f"(SELECT COUNT(*) FROM aa_ability WHERE id = {c.ability} AND classes & {c.bit} {have})")
            continue
        for table, ids, column, value, _ in _writes(switch, state):
            if column == "expansion":     # a rank the level cap hid counts as its switch's value
                wants.append(f"(SELECT COUNT(*) FROM aa_ranks r LEFT JOIN {CAP} c ON c.id = r.id WHERE r.id IN "
                             f"({_ids(ids)}) AND COALESCE(c.expansion, r.expansion) = {value})")
            else:
                wants.append(f"(SELECT COUNT(*) FROM {table} WHERE id IN ({_ids(ids)}) AND {column} = {value})")
    expected = sum(sum(len(w[1]) for w in _writes(s, "on")) if s.kind != "class" else 1 for s in SWITCHES)
    return f"SELECT /* aaswitch-check */ {expected} - ({' + '.join(wants)});\n"


def states_sql() -> str:
    return f"SELECT CONCAT(name, '=', IF(state = 1, 'on', 'off')) FROM {TABLE};\n"


def held_sql(states: dict) -> str:
    """Characters owning an AA its switch turns off for them (the rank goes inert: no refund). The class grant counts
    when the character's class is the cleared bit (class n is bit 1 << (n - 1))."""
    off = [sw for sw in SWITCHES if _state(states, sw) == "off" and sw.kind != "qol"]
    where = []
    ranks = [sw.data.ranks[0] for sw in off if sw.kind == "retag"]
    if ranks:
        where.append(f"h.aa_id IN ({_ids(ranks)})")
    abilities = [sw.data for sw in off if sw.kind == "enable"]
    if abilities:
        where.append(f"h.aa_id IN (SELECT first_rank_id FROM aa_ability WHERE id IN ({_ids(abilities)}))")
    where += [f"(h.aa_id = (SELECT first_rank_id FROM aa_ability WHERE id = {sw.data.ability}) AND "
              f"(1 << (c.class - 1)) = {sw.data.bit})" for sw in off if sw.kind == "class"]
    if not where:
        return "SELECT /* aaswitch-held */ 0 FROM DUAL WHERE FALSE;\n"
    return ("SELECT /* aaswitch-held */ h.id, c.name, h.aa_id, h.aa_value FROM character_alternate_abilities h JOIN "
            f"character_data c ON c.id = h.id WHERE {' OR '.join(where)};\n")


def main(argv: list | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    try:
        if args[:1] == ["names"] and len(args) == 1:
            sys.stdout.write("".join(f"{s.key} {s.default} {node_id(s)}\n" for s in SWITCHES))
            return 0
        if len(args) in (1, 2) and args[0] in ("write-sql", "apply-sql", "check-sql", "held-sql", "parse"):
            states = parse(args[1] if len(args) == 2 else "")
            command = {"write-sql": write_sql, "apply-sql": apply_sql, "check-sql": check_sql,
                       "held-sql": held_sql, "parse": lambda s: ""}[args[0]]
            sys.stdout.write(command(states))
            return 0
        simple = {"states-sql": states_sql, "uncap-sql": uncap_sql, "cap-sql": cap_sql, "cap-check-sql": cap_check_sql}
        if len(args) == 1 and args[0] in simple:
            sys.stdout.write(simple[args[0]]())
            return 0
    except ValueError as error:
        print(f"aaswitch: {error}", file=sys.stderr)
        return 2
    print("usage: python3 -m parallax_eqemu.eradata.aaswitch names | states-sql | uncap-sql | cap-sql | cap-check-sql | "
          "write-sql|apply-sql|check-sql|held-sql|parse ['name=on|off ...']", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
