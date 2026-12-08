"""Frostfell tasks (owner GO 2026-11-20, the pilot for "real tasks for quests"; plan inbox
writer-frostfell-tasks-plan-20261120.md). Classic EQ had no Frostfell, so these are ours, with era-2 items only:

- Santug's List (LIST): loot 5 stolen gift boxes from Frostfell goblins (any zone), then speak with any Santug.
- Santug's Deliveries (DELIVERIES, 3 fixed variants; Santug offers one by character id % 3): deliver 4 gift boxes he
  hands out to the Santug of 4 cities.
- The Helpers' Tour (TOUR): speak with Santug's 5 helpers in PoK, then with Santug there.

Once per character per season: each task's own replay timer (40 days, its own group). Each lasts 7 days, so one
taken late expires rather than hangs once Santug is gone. No era or flag column exists on tasks: they are gated by
the giver, who only spawns while the frostfell flag is on. events.load() adds these rows to the frostfell block; the
events step records, adds, checks and undoes them like its other rows. Reward exp is level based (negative
exp_reward = -(max_level * 100 + percent), zone/task_client_state.cpp).
"""

from parallax_eqemu.eradata.events_quests import GIFT_BOXES, GOBLIN, SANTUG

LIST, DELIVERIES, TOUR = 3200001, (3200002, 3200003, 3200004), 3200005
DAY, SEASON, WEEK = 86400, 40 * 86400, 7 * 86400
ZONE_IDS = {"qeynos2": 2, "rivervale": 19, "erudnext": 24, "halas": 29, "neriaka": 40, "oggok": 49, "grobb": 52,
            "gfaydark": 54, "akanon": 55, "kaladima": 60, "felwithea": 61, "cabeast": 106, "poknowledge": 202}
CITY_NAMES = {"qeynos2": "North Qeynos", "rivervale": "Rivervale", "erudnext": "Erudin", "halas": "Halas",
              "neriaka": "Neriak", "oggok": "Oggok", "grobb": "Grobb", "gfaydark": "the Greater Faydark",
              "akanon": "Ak'Anon", "kaladima": "Kaladim", "felwithea": "Felwithe", "cabeast": "Cabilis"}
VARIANTS = (("qeynos2", "halas", "rivervale", "erudnext"), ("neriaka", "oggok", "grobb", "cabeast"),
            ("gfaydark", "akanon", "kaladima", "felwithea"))
DELIVERY_BOXES = (9505, 9506, 9507, 9508)               # red, blue, green, black (lore: one of each)
DOLLS = (29652, 29653, 29654)                             # era-2 toy dolls, one per delivery variant
TOUR_BOX = 9509
HELPERS = ("Zoptik", "M.C._Tinkerton", "Graat_Gigglegibber", "Kuutas_Gigglegibber", "Stirt_Gigglegibber")

TASK_COLUMNS = ("id", "type", "duration", "duration_code", "title", "description", "reward_text", "reward_id_list",
                "cash_reward", "exp_reward", "reward_method", "min_level", "max_level", "repeatable",
                "completion_emote", "replay_timer_group", "replay_timer_seconds", "enabled")
ACT_COLUMNS = ("taskid", "activityid", "req_activity_id", "step", "activitytype", "target_name", "goalmethod",
               "goalcount", "description_override", "npc_match_list", "item_id_list", "item_list", "zones",
               "zone_version", "optional", "list_group")
LOOT, DELIVER, SPEAK = 3, 1, 4


def _task(task_id, title, text, reward_text, items, cash, exp, emote):
    return (task_id, 0, WEEK, 0, title, text, reward_text, items, cash, exp, 0, 0, 0, 1, emote, task_id, SEASON, 1)


def _act(task_id, n, kind, target, npc, *, req=-1, step=0, count=1, items="", item_name="", zone=""):
    return (task_id, n, req, step, kind, target, 0, count, "", npc, items, item_name, zone, -1, 0, 0)


def tables() -> dict:
    tasks, acts = [], []
    tasks.append(_task(LIST, "Santug's List",
                       "The Frostfell goblins have been stealing Santug Claugg's presents! Take back five stolen gift "
                       "boxes from the goblins near any city's Santug, then report to Santug.",
                       "Santug's thanks", "", 5000, -6505,
                       "Santug Claugg beams. 'Five presents saved! Happy Frostfell, friend!'"))
    acts.append(_act(LIST, 0, LOOT, "Frostfell goblins", GOBLIN, count=5, items="|".join(map(str, GIFT_BOXES)),
                     item_name="stolen gift boxes"))
    acts.append(_act(LIST, 1, SPEAK, "Santug Claugg", SANTUG, req=0, step=1))
    for task_id, cities, doll in zip(DELIVERIES, VARIANTS, DOLLS):
        names = ", ".join(CITY_NAMES[c] for c in cities)
        tasks.append(_task(task_id, "Santug's Deliveries",
                           f"Santug Claugg needs four presents delivered to his helpers in {names}. Ask Santug in "
                           "the Plane of Knowledge for the [boxes], then hand each one to the Santug in that city.",
                           "A Frostfell toy", str(doll), 0, -6508,
                           "Santug Claugg claps. 'Every present delivered! This one is for you.'"))
        for n, (city, box) in enumerate(zip(cities, DELIVERY_BOXES)):
            acts.append(_act(task_id, n, DELIVER, f"Santug Claugg in {CITY_NAMES[city]}", SANTUG, items=str(box),
                             item_name="a Frostfell gift box", zone=str(ZONE_IDS[city])))
    pok = str(ZONE_IDS["poknowledge"])
    tasks.append(_task(TOUR, "The Helpers' Tour",
                       "Santug Claugg's helpers in the Plane of Knowledge have been slacking. Say hello to each of "
                       "them, then come back to Santug.", "A Frostfell gift box", str(TOUR_BOX), 0, -2010,
                       "Santug Claugg laughs. 'That woke them up! Here, a little something.'"))
    for n, helper in enumerate(HELPERS):
        acts.append(_act(TOUR, n, SPEAK, helper.replace("_", " "), helper, zone=pok))
    acts.append(_act(TOUR, len(HELPERS), SPEAK, "Santug Claugg", SANTUG, req=-1, step=1, zone=pok))
    return {"tasks": {"columns": list(TASK_COLUMNS), "rows": [list(t) for t in tasks]},
            "task_activities": {"columns": list(ACT_COLUMNS), "rows": [list(a) for a in acts]}}
