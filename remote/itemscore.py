"""Which item is better for a class: stats only. Pure functions, no database, no gearup rules.

Callers: remote/gearup_bis.py (the #gearup table) and, later, the Mercs kit derivation. Each caller decides which
items are eligible (era, raid, no-drop) and passes a Profile; this module only ranks.
"""
import re
from dataclasses import dataclass

# EQ equipment slot -> bit in items.slots
SLOT_BITS = {0: 1, 1: 2, 2: 4, 3: 8, 5: 32, 6: 64, 7: 128, 8: 256, 9: 512, 11: 2048, 12: 4096, 13: 8192,
             14: 16384, 15: 32768, 17: 131072, 18: 262144, 19: 524288, 20: 1048576, 21: 2097152, 22: 4194304}
SLOT_NAMES = {0: "charm", 1: "ear", 2: "head", 3: "face", 5: "neck", 6: "shoulder", 7: "arms", 8: "back",
              9: "wrist", 11: "range", 12: "hands", 13: "primary", 14: "secondary", 15: "ring", 17: "chest",
              18: "legs", 19: "feet", 20: "waist", 21: "powersource", 22: "ammo"}
PAIRED = {1: 4, 9: 10, 15: 16}  # first slot -> the second slot the engine fills from the same rows

CLASS_IDS = {"WAR": 1, "CLR": 2, "PAL": 3, "RNG": 4, "SHD": 5, "DRU": 6, "MNK": 7, "BRD": 8, "ROG": 9, "SHM": 10,
             "NEC": 11, "WIZ": 12, "MAG": 13, "ENC": 14, "BST": 15, "BER": 16}
CLASS_BIT = {name: 1 << (cid - 1) for name, cid in CLASS_IDS.items()}
ID_NAME = {cid: name for name, cid in CLASS_IDS.items()}
ARCHETYPE = {"WAR": "tank", "PAL": "tank", "SHD": "tank", "CLR": "priest", "DRU": "priest", "SHM": "priest",
             "NEC": "caster", "WIZ": "caster", "MAG": "caster", "ENC": "caster", "MNK": "melee", "ROG": "melee",
             "BER": "melee", "RNG": "hybrid", "BST": "hybrid", "BRD": "bard"}
# Classes that dual wield and the level they get it. They hold a 1H weapon in the secondary, never a shield; every
# other class (tanks, priests, casters) holds a shield or other non-weapon. Levels are the owner's/server's to correct.
DUAL_WIELD_LEVEL = {"MNK": 1, "ROG": 13, "RNG": 17, "BRD": 17, "BST": 17, "BER": 17}
DUAL_WIELD = set(DUAL_WIELD_LEVEL)
REAL_RANGE_TYPES = {5, 19}   # bow, thrown

# item types
T_CHARM, T_AUGMENT, T_SHIELD, T_BOW, T_THROWN, T_ARROW = 52, 54, 8, 5, 19, 27
TWO_HANDED = {1, 4, 35}
ONE_HANDED_WEAPONS = {0, 2, 3, 45}
WEAPON_TYPES = ONE_HANDED_WEAPONS | TWO_HANDED

# stat weights per archetype
RESISTS = ("fr", "mr", "cr", "dr", "pr", "svcorruption")
_COMMON = dict(avoidance=0.5, accuracy=0.3, shielding=1.0, dotshielding=0.5, spellshield=0.5, stunresist=0.5,
               strikethrough=0.5, combateffects=0.5, damageshield=0.3, dsmitigation=1.0)
WEIGHTS = {
    "tank": dict(ac=3.0, hp=0.12, endur=0.02, astr=1.0, asta=1.5, aagi=1.0, adex=0.8, attack=0.4, haste=1.5, regen=3.0,
                 **{r: 0.3 for r in RESISTS}, **_COMMON),
    "melee": dict(ac=1.5, hp=0.08, endur=0.03, astr=1.5, asta=0.8, aagi=1.0, adex=1.5, attack=0.8, haste=2.0, regen=2.0,
                  **{r: 0.15 for r in RESISTS}, **_COMMON),
    "hybrid": dict(ac=1.8, hp=0.10, mana=0.06, endur=0.02, astr=1.2, asta=1.0, aagi=0.8, adex=1.0, aint=0.3, awis=0.8,
                   attack=0.6, haste=1.5, regen=2.0, manaregen=2.0, **{r: 0.2 for r in RESISTS}, **_COMMON),
    "bard": dict(ac=1.8, hp=0.09, mana=0.05, endur=0.02, astr=1.0, asta=1.0, aagi=1.0, adex=1.3, acha=1.0, attack=0.6,
                 haste=1.5, regen=2.0, manaregen=1.0, **{r: 0.2 for r in RESISTS}, **_COMMON),
    "priest": dict(ac=1.0, hp=0.08, mana=0.12, astr=0.1, asta=0.8, aagi=0.1, awis=2.0, regen=1.0, manaregen=5.0,
                   healamt=0.5, spelldmg=0.2, **{r: 0.15 for r in RESISTS}, **_COMMON),
    "caster": dict(ac=0.8, hp=0.06, mana=0.14, asta=0.6, aint=2.0, manaregen=5.0, regen=1.0, spelldmg=0.5,
                   **{r: 0.15 for r in RESISTS}, **_COMMON),
}
HEROIC = ("heroic_str", "heroic_sta", "heroic_agi", "heroic_dex", "heroic_int", "heroic_wis", "heroic_cha")
RESIST_CAP = 70          # a resist past this adds nothing, so a +100 all-resist item cannot outrank real stats
HEROIC_WEIGHT = 3.0
FOCUS_BONUS, CLICK_BONUS, PROC_BONUS, WEAPON_RATIO = 8.0, 3.0, 2.0, 12.0
NOT_AT_FULL_POWER = 0.85
JUNK_NAME = re.compile(r"^(GM|Test|\*|Placeholder|NOT USED|Unused)|\bDO NOT\b|\bTEST\b", re.I)


@dataclass(frozen=True)
class Profile:
    cls: str                 # "WAR".."BER"
    level: int
    era_cap: int = 99        # items with a later era are not eligible
    allow_effects: bool = True    # focus/click/proc bonus counts
    allow_nodrop: bool = True


def _n(item, key):
    try:
        return float(item.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def score(item, profile):
    """Higher is better for the profile's class. Weapons also get a damage/delay ratio."""
    weights = WEIGHTS[ARCHETYPE[profile.cls]]
    total = sum(min(_n(item, key), RESIST_CAP) * w if key in RESISTS else _n(item, key) * w
                for key, w in weights.items())
    total += HEROIC_WEIGHT * sum(_n(item, key) for key in HEROIC)
    if profile.allow_effects:
        total += FOCUS_BONUS * (_n(item, "focuseffect") > 0) + CLICK_BONUS * (_n(item, "clickeffect") > 0)
        total += PROC_BONUS * (_n(item, "procrate") > 0)
    if _n(item, "damage") > 0 and _n(item, "delay") > 0:
        total += WEAPON_RATIO * _n(item, "damage") / _n(item, "delay")
    if _n(item, "reclevel") > profile.level:
        total *= NOT_AT_FULL_POWER
    return total


def eligible(item, profile, augment=False):
    """Class, level, era and the always-excluded kinds. Race and deity are the caller's concern.
    augment=True asks for augments only (they are never eligible for a worn slot)."""
    if int(_n(item, "minstatus")) > 0 or int(_n(item, "book")) > 0 or (int(_n(item, "itemtype")) == T_AUGMENT) != augment:
        return False
    if not int(_n(item, "classes")) & CLASS_BIT[profile.cls] or _n(item, "reqlevel") > profile.level:
        return False
    if not profile.allow_nodrop and int(_n(item, "nodrop")) == 0:  # items.nodrop: 0 = no trade
        return False
    era = int(_n(item, "era"))
    if era < 0 or era > profile.era_cap or JUNK_NAME.search(item.get("name", "")):
        return False
    return True


def fits_slot(item, slot, cls, dual_wield=False):
    """Item types a slot accepts. An augment never, a charm only in the charm slot; weapons by type."""
    itemtype = int(_n(item, "itemtype"))
    if not int(_n(item, "slots")) & SLOT_BITS[slot] or itemtype == T_AUGMENT:
        return False
    if slot == 0:
        return itemtype == T_CHARM
    if itemtype == T_CHARM:
        return False
    if slot == 13:
        return itemtype in WEAPON_TYPES or itemtype not in (T_SHIELD, T_ARROW, T_BOW, T_THROWN)
    if slot == 14:
        if dual_wield:
            return itemtype in ONE_HANDED_WEAPONS
        return itemtype not in WEAPON_TYPES and itemtype not in (T_ARROW, T_BOW, T_THROWN)
    if slot == 11:
        return itemtype != T_ARROW
    if slot == 22:
        return itemtype in (T_ARROW, T_THROWN)
    return True


# Augments. items.augtype is a bitmask of the slot types an augment fits (bit type-1); items.augrestrict limits the host
# item (codes as in the EQEmu item struct; the ones we resolve are listed, any other code is skipped by the generator).
AUG_RESTRICT_TYPES = {
    0: None, 1: "armor", 2: WEAPON_TYPES | {5}, 3: {0, 2, 3}, 4: TWO_HANDED, 5: {0}, 6: {3}, 7: {2, 35}, 8: {45},
    9: {1}, 10: {4}, 11: {35}, 12: {5},
}


def aug_fits_type(item, aug_type):
    return bool(int(_n(item, "augtype")) & (1 << (aug_type - 1)))


def aug_restrict_resolved(code):
    return code in AUG_RESTRICT_TYPES


def aug_restrict_fits(code, host_itemtype):
    """Does an augment with this augrestrict code fit a host item of this item type? Unknown codes never fit."""
    if code not in AUG_RESTRICT_TYPES:
        return False
    allowed = AUG_RESTRICT_TYPES[code]
    if allowed is None:
        return True
    if allowed == "armor":
        return host_itemtype not in WEAPON_TYPES | {5, T_SHIELD}
    return host_itemtype in allowed
