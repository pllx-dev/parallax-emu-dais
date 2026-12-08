"""Item eras from TAKP-first evidence (spec L1 §6; evidence order per the L1 addendum §2)."""

import os
from dataclasses import dataclass, field, replace

from parallax_eqemu import era
from parallax_eqemu.eradata import as_int, items, quests
from parallax_eqemu.eradata.zonewalk import Source


@dataclass(frozen=True)
class Decision:
    era: int | None
    rule: str
    review: bool
    answers: dict = field(default_factory=dict)
    note: str = ""


def _name(value: int) -> str:
    return era.era_name(value) if 0 <= value <= era.LAST_ERA else f"after LDoN ({value})"


def _keep_min(found: dict, item: int | None, kind: str, value: int) -> None:
    if item is None:
        return
    current = found.setdefault(item, {}).get(kind)
    if current is None or value < current:
        found[item][kind] = value


def earliest(source: Source, zone_eras: dict[str, int],
             spawned: dict[int, int] | None = None) -> dict[int, dict[str, int]]:
    """item -> {kind: earliest era} from drops, merchants, ground spawns, forage, fishing and starting items. An NPC
    counts where a spawn point places it, and also where a quest script spawns it (spawned: quest_spawns). A
    starting item counts in its start zones (0: every start zone, classic); GM-only rows do not count."""
    zone_by_id = {as_int(r["zoneidnumber"]): r["short_name"] for r in source.rows("zone", ["short_name", "zoneidnumber"])}
    spawn_zone: dict[int, set] = {}
    for row in source.rows("spawn2", ["spawngroupID", "zone"]):
        if row["zone"] in zone_eras:
            spawn_zone.setdefault(as_int(row["spawngroupID"]), set()).add(zone_eras[row["zone"]])
    npc_era: dict[int, int] = {}
    for row in source.rows("spawnentry", ["spawngroupID", "npcID"]):
        eras = spawn_zone.get(as_int(row["spawngroupID"]))
        if eras:
            npc = as_int(row["npcID"])
            if npc is None:
                continue
            npc_era[npc] = min(min(eras), npc_era.get(npc, 99))
    for npc, value in (spawned or {}).items():
        npc_era[npc] = min(value, npc_era.get(npc, 99))
    table_era, merchant_era = {}, {}
    for row in source.rows("npc_types", ["id", "loottable_id", "merchant_id"]):
        value = npc_era.get(as_int(row["id"]))
        if value is None:
            continue
        for column, target in (("loottable_id", table_era), ("merchant_id", merchant_era)):
            key = as_int(row[column])
            if key:
                target[key] = min(value, target.get(key, 99))
    drop_era = {}
    for row in source.rows("loottable_entries", ["loottable_id", "lootdrop_id"]):
        value = table_era.get(as_int(row["loottable_id"]))
        if value is not None:
            drop = as_int(row["lootdrop_id"])
            drop_era[drop] = min(value, drop_era.get(drop, 99))
    found: dict[int, dict[str, int]] = {}
    for row in source.rows("lootdrop_entries", ["lootdrop_id", "item_id"]):
        value = drop_era.get(as_int(row["lootdrop_id"]))
        if value is not None:
            _keep_min(found, as_int(row["item_id"]), "drop", value)
    for row in source.rows("merchantlist", ["merchantid", "item"]):
        value = merchant_era.get(as_int(row["merchantid"]))
        if value is not None:
            _keep_min(found, as_int(row["item"]), "merchant", value)
    for table, column, kind in (("ground_spawns", "item", "ground"), ("forage", "Itemid", "forage"),
                                ("fishing", "Itemid", "fishing")):
        for row in source.rows(table, ["zoneid", column]):
            zone = zone_by_id.get(as_int(row["zoneid"]))
            if zone in zone_eras:
                _keep_min(found, as_int(row[column]), kind, zone_eras[zone])
    for row in source.rows("starting_items", ["item_id", "zone_id_list", "status"]):
        if as_int(row["status"]):
            continue
        listed = {as_int(zone) for zone in str(row["zone_id_list"] or "0").split("|")}
        eras = [0] if 0 in listed or None in listed else [
            zone_eras[zone_by_id[zone]] for zone in listed if zone_by_id.get(zone) in zone_eras]
        if eras:
            _keep_min(found, as_int(row["item_id"]), "starting", min(eras))
    return found


# Routes that happen in one zone: with the quest folder, what reference_zone_only can check zone by zone.
ZONE_ROUTES = frozenset({"drop", "merchant", "ground", "forage", "fishing", "quest"})


def with_web(takp: dict, quarm: dict, web: dict[int, dict[str, int]]) -> None:
    """Add the item sites' findings (webitems.findings) as "web" evidence: AllaClone shows TAKP's live database,
    PQDI Quarm's; only sources with a spawn table count (event NPCs and EQResource stay review hints)."""
    for item, found in web.items():
        for site, target in (("allaclone", takp), ("pqdi", quarm)):
            if site in found:
                kinds = target.setdefault(item, {})
                kinds["web"] = min(found[site], kinds.get("web", found[site]))


def given_anywhere(source: Source, zone_eras: dict[str, int], quest_root: str) -> dict[int, int | None]:
    """Items a player can get on this database by any means -> the earliest era it gives them in (None when
    global loot is the only way: it drops in every zone). See given_routes."""
    return given_eras(given_routes(source, zone_eras, quest_root))


def given_eras(routes: dict[int, dict[str, int | None]]) -> dict[int, int | None]:
    """item -> its earliest era over the routes (given_routes), None when no route has one."""
    return {item: min((value for value in kinds.values() if value is not None), default=None)
            for item, kinds in routes.items()}


def given_routes(source: Source, zone_eras: dict[str, int], quest_root: str,
                 zone_ids: dict[str, int] | None = None) -> dict[int, dict[str, int | None]]:
    """item -> {route: earliest era} for every way this database gives it: a drop, merchant, ground spawn, forage
    or fishing in any zone (zone_eras: every zone), a starting item, a quest, a recipe, a summoning spell, or enabled
    global loot ("global", era None). zone_ids: as quest_spawns."""
    found = with_quests(earliest(source, zone_eras, quest_spawns(quest_root, zone_eras, zone_ids)),
                        quest_evidence(quest_root, zone_eras, turn_ins=True))
    given: dict[int, dict] = {item: dict(kinds) for item, kinds in with_made(source, found).items() if kinds}
    tables = {as_int(row["loottable_id"]) for row in source.rows("global_loot", ["loottable_id", "enabled"])
              if as_int(row["enabled"])}
    drops = {as_int(row["lootdrop_id"]) for row in source.rows("loottable_entries", ["loottable_id", "lootdrop_id"])
             if as_int(row["loottable_id"]) in tables}
    for row in source.rows("lootdrop_entries", ["lootdrop_id", "item_id"]):
        item = as_int(row["item_id"])
        if as_int(row["lootdrop_id"]) in drops and item is not None:
            given.setdefault(item, {})["global"] = None
    return given


def reference_zone_only(routes: dict[int, dict], zones: dict[int, set[str]], reference_zones: set[str]) -> set[int]:
    """Items our server gives only in zones TAKP or Quarm also have (reference_zones) and only by routes tied to a
    zone (routes: given_routes; zones: item -> the zones and quest folders our server gives it in). The references
    hold those zones as they were up to PoP and do not give the item there, so it is later content (owner
    2026-10-11: PEQ's Plane of Mischief holds all its iterations)."""
    return {item for item, kinds in routes.items()
            if set(kinds) <= ZONE_ROUTES and zones.get(item) and zones[item] <= reference_zones}


def with_quests(found: dict, quest: dict[int, int]) -> dict:
    """Add each quest item's era to found as "quest" evidence, keeping the earlier one."""
    for item, value in quest.items():
        current = found.setdefault(item, {}).get("quest")
        if current is None or value < current:
            found[item]["quest"] = value
    return found


def quest_spawns(root: str, zone_eras: dict[str, int], zone_ids: dict[str, int] | None = None) -> dict[int, int]:
    """NPC -> era of the earliest zone folder whose scripts spawn it (quests.spawn_calls; folders as in
    quest_evidence). zone_ids: folder -> zone id, for spawns by variable."""
    found: dict[int, int] = {}
    for directory, _, files in os.walk(root):
        top = os.path.relpath(directory, root).split(os.sep)[0]
        value = zone_eras.get(top, 0)
        zone_id = (zone_ids or {}).get(top)
        for name in files:
            if name.endswith(quests.SUFFIXES):
                with open(os.path.join(directory, name), encoding="latin1") as handle:
                    for npc in quests.spawn_calls(handle.read(), os.path.splitext(name)[1], zone_id):
                        found[npc] = min(value, found.get(npc, 99))
    return found


def quest_evidence(root: str, zone_eras: dict[str, int], turn_ins: bool = False) -> dict[int, int]:
    """Quest evidence per item: the era of the zone folder whose scripts hand it out (global and other non-zone
    folders count as classic). turn_ins: also every item call quests.item_calls recognises (turn-in checks,
    QuestReward, SummonCursorItem; owner 2026-10-10 for the TAKP and Quarm trees)."""
    found: dict[int, int] = {}
    for directory, _, files in os.walk(root):
        top = os.path.relpath(directory, root).split(os.sep)[0]
        value = zone_eras.get(top, 0)
        for name in files:
            if not name.endswith(quests.SUFFIXES):
                continue
            with open(os.path.join(directory, name), encoding="latin1") as handle:
                text = handle.read()
                calls = quests.item_calls(text, os.path.splitext(name)[1]) if turn_ins else [int(m.group(1)) for m in quests.HANDOUT.finditer(text)]
                for item in calls:
                    found[item] = min(value, found.get(item, 99))
    return found


def _recipes(source: Source) -> tuple[dict[int, set], dict[int, set]]:
    """(recipe -> items it makes, recipe -> items it uses up). Container rows are neither; a row that is both used
    and given back on success (PEQ's returned bowls and tools) is neither: the maker already has it."""
    made: dict[int, set] = {}
    used: dict[int, set] = {}
    for row in source.rows("tradeskill_recipe_entries",
                           ["recipe_id", "item_id", "successcount", "componentcount", "iscontainer"]):
        item, recipe = as_int(row["item_id"]), as_int(row["recipe_id"])
        if item is None or as_int(row["iscontainer"]):
            continue
        success, component = as_int(row["successcount"]) or 0, as_int(row["componentcount"]) or 0
        if success > 0 and component == 0:
            made.setdefault(recipe, set()).add(item)
        elif component > 0 and success == 0:
            used.setdefault(recipe, set()).add(item)
    return made, used


def recipe_items(source: Source) -> set[int]:
    made, _ = _recipes(source)
    return set().union(*made.values()) if made else set()


# Spell effects that create an item, the item id in the slot's effect_base_value (EQMacEmu/Server@84c3dd7
# common/spdat.h:210,287 and SecretsOTheP/EQMacEmu@b86fa32 common/spdat.h:220,297 SE_SummonItem 32 and
# SE_SummonItemIntoBag 109; EQEmu v23.10.3 common/spdat.h:1096,1173 the same; zone/spell_effects.cpp reads
# spell.base[i] as the item id for both).
SUMMON_EFFECTS = (32, 109)
SPELL_SLOTS = range(1, 13)
# A spell is learned from an item whose scrolleffect is the spell id: the scribe check compares
# item->Scroll.Effect only (EQMacEmu/Server@84c3dd7 zone/client_process.cpp:1287). Scrolls and tomes are
# ItemTypeSpell (item type 20 in EQMacEmu common/item_data.h:84 and EQEmu v23.10.3 common/item_data.h:81).
SCROLL_ITEMTYPE = 20


def _spells(source: Source) -> tuple[dict[int, set], dict[int, set]]:
    """(spell -> items it summons, spell -> items that give it: scrolls that teach it, and items of any type that
    cast it when clicked, e.g. Ton Po's Mystical Pouch summoning Shuriken of Eternity (owner 2026-10-11))."""
    columns = ["id"] + [f"effectid{i}" for i in SPELL_SLOTS] + [f"effect_base_value{i}" for i in SPELL_SLOTS]
    summons: dict[int, set] = {}
    for row in source.rows("spells_new", columns):
        for slot in SPELL_SLOTS:
            item = as_int(row[f"effect_base_value{slot}"])
            if as_int(row[f"effectid{slot}"]) in SUMMON_EFFECTS and item and item > 0:
                summons.setdefault(as_int(row["id"]), set()).add(item)
    scrolls: dict[int, set] = {}
    for row in source.rows("items", ["id", "itemtype", "scrolleffect", "clickeffect"]):
        spell = as_int(row["scrolleffect"])
        if as_int(row["itemtype"]) == SCROLL_ITEMTYPE and spell and spell > 0:
            scrolls.setdefault(spell, set()).add(as_int(row["id"]))
        click = as_int(row["clickeffect"])
        if click and click > 0:
            scrolls.setdefault(click, set()).add(as_int(row["id"]))
    return summons, scrolls


def spell_items(source: Source) -> set[int]:
    summons, _ = _spells(source)
    return set().union(*summons.values()) if summons else set()


def _lower(best: dict, era_of: dict, item: int, value: int) -> bool:
    """Record value as item's era of this kind when lower; True when it lowers the item's best era."""
    if value < era_of.get(item, value + 1):
        era_of[item] = value
    if value < best.get(item, value + 1):
        best[item] = value
        return True
    return False


def with_made(source: Source, found: dict) -> dict:
    """Add "spell" and "recipe" evidence (spec §6, owner 2026-10-10 for spells).

    An item a spell summons takes the spell's era: the earliest era of any scroll that teaches it or item that
    casts it on click (an undated one gives nothing). An item a recipe makes is obtainable from the latest of its
    components' earliest eras, taking the earliest recipe; a disabled recipe, or one with no components or a component no source dates,
    gives nothing. Spell-made items can be components and recipes can make scrolls, so this repeats until
    nothing changes."""
    made, used = _recipes(source)
    summons, scrolls = _spells(source)
    disabled = {as_int(r["id"]) for r in source.rows("tradeskill_recipe", ["id", "enabled"])
                if as_int(r["enabled"]) == 0}
    best = {item: min(kinds.values()) for item, kinds in found.items()
            if isinstance(kinds, dict) and kinds}
    recipe_era: dict[int, int] = {}
    spell_era: dict[int, int] = {}
    changed = True
    while changed:
        changed = False
        for spell, products in summons.items():
            dated = [best[item] for item in scrolls.get(spell, ()) if item in best]
            if not dated:
                continue
            for item in products:
                changed |= _lower(best, spell_era, item, min(dated))
        for recipe, products in made.items():
            components = used.get(recipe)
            if recipe in disabled or not components or any(c not in best for c in components):
                continue
            value = max(best[c] for c in components)
            for item in products:
                changed |= _lower(best, recipe_era, item, value)
    for kind, eras in (("spell", spell_era), ("recipe", recipe_era)):
        for item, value in eras.items():
            found.setdefault(item, {})[kind] = value
    return found


def decide(item: int, *, custom: bool, takp, quarm, peq, in_takp: bool, in_quarm: bool, peq_tag, owner,
           eqts=None, quarm_gate=None, eqts_item=None, category=None) -> Decision:
    """Addendum §2 evidence order, first match wins. category: (name, reason, owner_set) from §3."""
    answers = {"takp": takp, "quarm": quarm, "peq": peq, "eqtradeskills": eqts, "quarm gate": quarm_gate,
               "eqtradeskills item": eqts_item}
    if owner is not None:
        return Decision(owner, "owner", False, answers)
    if custom:
        return Decision(None, "custom", False, answers)
    if takp is not None:
        if quarm is not None and quarm != takp:
            # TAKP is trusted over Quarm (owner 2026-10-12): no review, but the note keeps what Quarm said.
            return Decision(takp, "takp", False, answers, f"TAKP: {_name(takp)}, Quarm: {_name(quarm)}")
        return Decision(takp, "takp", False, answers)
    if quarm is not None:
        return Decision(quarm, "quarm", False, answers)
    if quarm_gate is not None:
        return Decision(quarm_gate, "quarm gate", False, answers)
    if eqts is not None and eqts <= era.LAST_ERA:
        return Decision(eqts, "eqtradeskills", False, answers)
    # TAKP has the item, so it is PoP or earlier: a later EQTradeskills item era is not believed.
    if eqts_item is not None and (not in_takp or eqts_item <= era.LAST_ERA):
        return Decision(eqts_item, "eqtradeskills item", False, answers)
    if not (in_takp or in_quarm):             # step 8: only items TAKP and Quarm both lack
        if peq_tag is not None:
            return Decision(peq_tag, "peq tag", False, answers)
        if peq is not None:
            return Decision(peq, "peq", False, answers)
    if category is not None:
        name, reason, owner_set = category
        note = "" if owner_set else f"category suggested: {name} ({reason})"
        return Decision(None, f"category:{name}", not owner_set, answers, note)
    later = f"; EQTradeskills: {_name(eqts)}" if eqts is not None else ""
    later += f"; EQTradeskills item: {_name(eqts_item)}" if eqts_item is not None else ""
    return Decision(4, "none", True, answers, "no source" + later)


def _cross_checked(decision: Decision, ours: int | None, theirs: int | None) -> Decision:
    """Note an item whose recipe era by our evidence (ours: TAKP, else Quarm, else PEQ) differs from
    EQTradeskills' era, when that is LDoN or earlier. The rule's era stands and the note never sends the item to
    review: TAKP's and Quarm's recipe eras are trusted (owner 2026-10-11), and EQTradeskills already outranks a
    PEQ recipe (step 6 before step 8). The owner's decision is never reopened."""
    if (decision.rule in ("owner", "custom") or ours is None or theirs is None or ours == theirs
            or theirs > era.LAST_ERA):      # controller 2026-10-10: GoD and later re-listings are not checked
        return decision
    text = f"ours (recipe): {_name(ours)}; EQTradeskills: {_name(theirs)}"
    return replace(decision, note=f"{decision.note}; {text}" if decision.note else text)


def decide_all(somw_items, peq_items, takp_items, quarm_items, takp_ev, quarm_ev, peq_ev, peq_tags,
               owner: dict[int, int], eqts: dict[int, int] | None = None, quarm_gates: dict[int, int] | None = None,
               eqts_items: dict[int, int] | None = None,
               categories: dict[int, tuple[str, str, bool]] | None = None) -> dict[int, Decision]:
    """eqts: item -> EQTradeskills' earliest recipe era (step 6 and the recipe cross-check); quarm_gates: item ->
    Quarm's items.min_expansion era (step 5); eqts_items: item -> EQTradeskills item era (step 7); categories:
    item -> (category, reason, owner_set) (step 9)."""
    eqts, quarm_gates, eqts_items, categories = eqts or {}, quarm_gates or {}, eqts_items or {}, categories or {}

    def best(ev, item):
        values = list(ev.get(item, {}).values()) if isinstance(ev.get(item), dict) else [ev.get(item)]
        values = [v for v in values if v is not None]
        return min(values) if values else None

    def recipe(item):
        for ev in (takp_ev, quarm_ev, peq_ev):
            kinds = ev.get(item)
            if isinstance(kinds, dict) and kinds.get("recipe") is not None:
                return kinds["recipe"]
        return None

    return {item: _cross_checked(
                decide(item, custom=item not in peq_items, takp=best(takp_ev, item), quarm=best(quarm_ev, item),
                       peq=best(peq_ev, item), in_takp=item in takp_items, in_quarm=item in quarm_items,
                       peq_tag=peq_tags.get(item), owner=owner.get(item), eqts=eqts.get(item),
                       quarm_gate=quarm_gates.get(item), eqts_item=eqts_items.get(item),
                       category=categories.get(item)),
                recipe(item), eqts.get(item))
            for item in somw_items}


def to_item_eras(decisions: dict[int, Decision]) -> dict[int, items.ItemEra]:
    return {item: items.ItemEra(d.era, d.rule + (f": {d.note}" if d.note else ""), d.review)
            for item, d in decisions.items()}


def carried_over(decisions: dict[int, Decision], previous_overrides: dict[int, int]) -> list[str]:
    lines = []
    for item, chosen in sorted(previous_overrides.items()):
        decision = decisions.get(item)
        takp = decision.answers.get("takp") if decision else None
        if takp is not None and takp != chosen:
            lines.append(f"{item}: your decision {_name(chosen)}; TAKP now {_name(takp)}")
    return lines
