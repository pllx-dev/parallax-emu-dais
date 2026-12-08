"""Find quest scripts in era zones that hand out items from after LDoN."""

import os
import re
from dataclasses import dataclass

from parallax_eqemu import era

HANDOUT = re.compile(
    r"(?i)\b(?:summon_?item_?into_?inventory|summon_?fixed_?item|summon_?bagged_?items|summon_?item|add_?item)"
    r"\s*\(\s*(?:\{[^}]*?\bitem_id['\"]?\s*(?:=>|=)\s*)?(\d+)"
)
SUFFIXES = (".lua", ".pl")

# Item calls of the pinned TAKP and Quarm quest trees (Lua only; surveyed on .74 2026-10-10), as call -> where the
# item ids are: ("arg", n) the n-th argument; ("keys", n) the n-th argument's item1..item4 table values; ("list", n)
# the n-th argument's table elements; ("reward", n) QuestReward after its target, positional (copper, silver, gold,
# platinum, itemid, exp) or one table with itemid / items (EQMacEmu/Server@84c3dd7 zone/lua_client.cpp:1178-1236).
ITEM_CALLS = {
    "check_turn_in": ("keys", 2),          # item_lib.check_turn_in(npc, trade, {item1 = id, ...})
    "check_turn_in_nomq": ("keys", 2),
    "count_handed_item": ("list", 2),              # item_lib.count_handed_item(npc, trade, {id, ...})
    "QuestReward": ("reward", 1),
    "SummonCursorItem": ("arg", 0),
    "SummonItem": ("arg", 0),
    "AddItem": ("arg", 0),                         # NPC loot added by the script
}
CALL = re.compile(r"[.:](" + "|".join(sorted(ITEM_CALLS, key=len, reverse=True)) + r")\s*\(")
INTEGER = re.compile(r"\d+")
CHOOSE = re.compile(r"eq\.ChooseRandom\s*\(", re.IGNORECASE)
ITEM_KEY = re.compile(r"item\d+")
QUEST_REWARD_ITEM = 5                              # (target, copper, silver, gold, platinum, itemid, ...)


def _arguments(text: str, start: int) -> list[str] | None:
    """The top-level comma-separated arguments of the call whose "(" is at start; None when unbalanced."""
    depth, quote, parts, begin, index = 0, None, [], start + 1, start
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char in "({[":
            depth += 1
        elif char in ")}]":
            depth -= 1
            if depth == 0:
                parts.append(text[begin:index])
                return [part.strip() for part in parts]
        elif char == "," and depth == 1:
            parts.append(text[begin:index])
            begin = index + 1
        index += 1
    return None


def _table(argument: str) -> list[tuple[str | None, str]]:
    """{a = x, y} -> [("a", "x"), (None, "y")]; anything that is not a table literal -> []."""
    if not argument.startswith("{"):
        return []
    elements = _arguments(argument, 0)
    pairs = []
    for element in elements or []:
        key, sep, value = element.partition("=")
        if sep and re.fullmatch(r"\s*[A-Za-z_]\w*\s*", key):
            pairs.append((key.strip(), value.strip()))
        elif element:
            pairs.append((None, element))
    return pairs


def _ids(expression: str) -> list[int]:
    """An item id literal, or every literal of eq.ChooseRandom(...); anything else (a variable) gives nothing."""
    expression = expression.strip()
    if INTEGER.fullmatch(expression):
        return [int(expression)]
    choose = CHOOSE.match(expression)
    if choose:
        arguments = _arguments(expression, choose.end() - 1) or []
        return [int(a) for a in arguments if INTEGER.fullmatch(a)]
    return []


def _call_ids(kind: tuple, arguments: list[str]) -> list[int]:
    if len(arguments) <= kind[1]:
        return []
    argument = arguments[kind[1]]
    if kind[0] == "arg":
        return _ids(argument)
    if kind[0] == "keys":
        return [i for key, value in _table(argument) if key and ITEM_KEY.fullmatch(key) for i in _ids(value)]
    if kind[0] == "list":
        return [i for key, value in _table(argument) if key is None for i in _ids(value)]
    # QuestReward: one table, or positional
    if argument.startswith("{"):
        found = []
        for key, value in _table(argument):
            if key == "itemid":
                found += _ids(value)
            elif key == "items":
                found += [i for inner, element in _table(value) if inner is None for i in _ids(element)]
        return found
    return _ids(arguments[QUEST_REWARD_ITEM]) if len(arguments) > QUEST_REWARD_ITEM else []


LONG_BRACKET = re.compile(r"\[(=*)\[")


def _blank(text: str) -> str:
    """Spaces for text, keeping its line breaks."""
    return re.sub(r"[^\n]", " ", text)


def _end_of_line(text: str, start: int) -> int:
    end = text.find("\n", start)
    return len(text) if end < 0 else end


def code_only(text: str, suffix: str) -> str:
    """The script with comments and string contents blanked (line breaks kept): Lua "-- ..." and "--[[ ... ]]"
    (any level of "="), Lua long strings, Perl "# ..." (not "$#"). Quotes stay, so calls keep their shape."""
    lua = suffix == ".lua"
    out, index = [], 0
    while index < len(text):
        char = text[index]
        if char in "'\"":
            end = index + 1
            while end < len(text) and text[end] != char and not (lua and text[end] == "\n"):
                end += 2 if text[end] == "\\" else 1
            end = min(end, len(text) - 1)
            out.append(char + _blank(text[index + 1:end]) + text[end])
            index = end + 1
            continue
        if lua and (text.startswith("--", index) or LONG_BRACKET.match(text, index)):
            comment = text.startswith("--", index)
            bracket = LONG_BRACKET.match(text, index + 2 if comment else index)
            if bracket:
                close = text.find("]" + bracket.group(1) + "]", bracket.end())
                end = len(text) if close < 0 else close + len(bracket.group(1)) + 2
            else:
                end = _end_of_line(text, index)
            out.append(_blank(text[index:end]))
            index = end
            continue
        if not lua and char == "#" and text[index - 1:index] != "$":
            end = _end_of_line(text, index)
            out.append(_blank(text[index:end]))
            index = end
            continue
        out.append(char)
        index += 1
    return "".join(out)


def item_calls(text: str, suffix: str = ".lua") -> list[int]:
    """Item ids handed out, taken in or added as loot by a quest script: HANDOUT plus the ITEM_CALLS arguments.
    Only arguments of those calls count, never any other number in the file, a comment or a string."""
    text = code_only(text, suffix)
    found = {int(match.group(1)) for match in HANDOUT.finditer(text)}
    for match in CALL.finditer(text):
        arguments = _arguments(text, match.end() - 1)
        if arguments is not None:
            found.update(_call_ids(ITEM_CALLS[match.group(1)], arguments))
    return sorted(item for item in found if item > 0)


# NPC spawns by script (quest::spawn/spawn2/unique_spawn in Perl, eq.spawn2/unique_spawn in Lua): the NPC id is
# the first argument. Event NPCs such as Plane of Mischief's treasure goblins exist only this way (owner
# 2026-10-11; TAKP mischiefplane/encounters/mainhalltreasure.lua spawns #Blich and #Dupple).
SPAWN = re.compile(r"(?:quest::|\beq\.)(?:spawn2|spawn|unique_spawn)\s*\(")


def spawn_calls(text: str, suffix: str = ".lua", zone_id: int | None = None) -> list[int]:
    """NPC ids a quest script spawns: literal first arguments of the spawn calls (eq.ChooseRandom counts each).
    A spawn call whose id is a variable (Plane of Time's `local RZ_TYPE = 223006` ... eq.spawn2(RZ_TYPE, ...))
    counts every number in the script inside the zone's own NPC id range (zone_id * 1000 to +999; NPC ids are
    numbered per zone)."""
    text = code_only(text, suffix)
    found = set()
    by_variable = False
    for match in SPAWN.finditer(text):
        arguments = _arguments(text, match.end() - 1)
        if arguments:
            ids = _ids(arguments[0])
            found.update(ids)
            by_variable |= not ids
    if by_variable and zone_id:
        found.update(number for number in map(int, INTEGER.findall(text))
                     if zone_id * 1000 <= number < zone_id * 1000 + 1000)
    return sorted(npc for npc in found if npc > 0)


@dataclass(frozen=True)
class QuestHit:
    path: str
    line: int
    item_id: int
    era: int


def scan(root: str, zone_eras: dict[str, int], item_eras: dict[int, int]) -> list[QuestHit]:
    hits = []
    for directory, _, files in os.walk(root):
        relative = os.path.relpath(directory, root)
        top = relative.split(os.sep)[0]
        if zone_eras.get(top, 0) > era.LAST_ERA:
            continue
        for name in sorted(files):
            if not name.endswith(SUFFIXES):
                continue
            path = os.path.join(directory, name)
            with open(path, encoding="latin1") as handle:
                for number, text in enumerate(handle, 1):
                    for match in HANDOUT.finditer(text):
                        item = int(match.group(1))
                        item_era = item_eras.get(item)
                        if item_era is not None and item_era > era.LAST_ERA:
                            hits.append(QuestHit(os.path.relpath(path, root), number, item, item_era))
    return hits
