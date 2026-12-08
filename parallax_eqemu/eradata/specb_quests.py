"""Spec B quest-file changes (build slice 7): two files, patched by exact text and put back by the restore half.

- potranquility/Bor_Wharhammer.pl summons the Berserker Emblem, which is 32013 on ours (32000 in vanilla; TAKP numbers
  32000 as another item): both 32000s become 32013.
- global/global_player.lua (the global player script that runs on ours: Lua registers before Perl,
  zone/main.cpp:447, and only the first global_player found by precedence runs,
  zone/quest_parser_collection.cpp:1209-1228) gets a wrapper around event_connect for switch_off_chars = lock (owner
  Q2): a character of a race or class whose switch is off gets a message and goes back to character select
  (Client::WorldKick, zone/client.cpp:3342); nothing in the character changes. The list of locked races and classes is
  the data bucket parallax_specb_locked, which the step's SQL keeps ("|r522|r330|c16|" style, empty when none).

apply(): each file's current text is kept as <backup>/<file>.orig and the patched text written, unless the file is
already patched. A file whose text is not what the patch expects is left alone and reported. restore(): a file is put
back only while it still is exactly the patched text of its kept original; a file changed since is left alone and
reported. File owner and mode are kept.
"""

import os
import sys

BOR = "potranquility/Bor_Wharhammer.pl"
PLAYER = "global/global_player.lua"
BEGIN = "-- parallax spec B: switch_off_chars = lock (parallax_eqemu/eradata/specb_quests.py) begin"
END = "-- parallax spec B end"
KICK_TIMER = "parallax_specb_kick"
KICK_DELAY_MS = 10000
# the first version (2026-11-14, 49999ee): kicked in the same moment, so the client never showed the message (owner
# SB11); kept so restore() recognises a file it patched and the current text replaces it at the next era run
LOCK_V1 = f"""
{BEGIN}
local parallax_specb_connect = event_connect
function event_connect(e)
  local locked = eq.get_data("parallax_specb_locked") or ""
  local race, class = e.self:GetRace(), e.self:GetClass()
  if locked:find("|r" .. race .. "|", 1, true) or locked:find("|c" .. class .. "|", 1, true) then
    e.self:Message(13, "This race or class is switched off on this server. Your character is kept as it is "
      .. "and can play again when it is switched back on.")
    e.self:WorldKick()
    return
  end
  if parallax_specb_connect then
    return parallax_specb_connect(e)
  end
end
{END}
"""
# the second version (2026-11-14, 2862d35): its text said "character select", but WorldKick goes to server select
# (owner SB11 re-check 2026-11-15); the zone server cannot put a client at character select (only the client's /camp
# does: OP_Camp, camp_timer, OP_LogoutReply, zone/client_packet.cpp:4307, zone/client_process.cpp:674,742)
LOCK_V2 = f"""
{BEGIN}
local parallax_specb_connect = event_connect
local parallax_specb_timer = event_timer
local parallax_specb_text = "This race or class is switched off on this server. Your character is kept as it is "
  .. "and can play again when it is switched back on. You will return to character select in a few seconds."
function event_connect(e)
  local locked = eq.get_data("parallax_specb_locked") or ""
  local race, class = e.self:GetRace(), e.self:GetClass()
  if locked:find("|r" .. race .. "|", 1, true) or locked:find("|c" .. class .. "|", 1, true) then
    e.self:Message(13, parallax_specb_text)
    e.self:SendMarqueeMessage(15, parallax_specb_text, {KICK_DELAY_MS})
    e.self:Popup("Switched off on this server", parallax_specb_text)
    e.self:Stun({KICK_DELAY_MS + 2000})
    eq.set_timer("{KICK_TIMER}", {KICK_DELAY_MS}, e.self)
    return
  end
  if parallax_specb_connect then
    return parallax_specb_connect(e)
  end
end
function event_timer(e)
  if e.timer == "{KICK_TIMER}" then
    eq.stop_timer("{KICK_TIMER}", e.self)
    e.self:WorldKick()
    return
  end
  if parallax_specb_timer then
    return parallax_specb_timer(e)
  end
end
{END}
"""

# the third version (2026-11-15): races and classes only; the anniversary combos (2026-11-19) lock a race/class pair
LOCK_V3 = f"""
{BEGIN}
local parallax_specb_connect = event_connect
local parallax_specb_timer = event_timer
local parallax_specb_text = "This race or class is switched off on this server. Your character is kept as it is "
  .. "and can play again when it is switched back on. You will return to server select in a few seconds."
function event_connect(e)
  local locked = eq.get_data("parallax_specb_locked") or ""
  local race, class = e.self:GetRace(), e.self:GetClass()
  if locked:find("|r" .. race .. "|", 1, true) or locked:find("|c" .. class .. "|", 1, true) then
    e.self:Message(13, parallax_specb_text)
    e.self:SendMarqueeMessage(15, parallax_specb_text, {KICK_DELAY_MS})
    e.self:Popup("Switched off on this server", parallax_specb_text)
    e.self:Stun({KICK_DELAY_MS + 2000})
    eq.set_timer("{KICK_TIMER}", {KICK_DELAY_MS}, e.self)
    return
  end
  if parallax_specb_connect then
    return parallax_specb_connect(e)
  end
end
function event_timer(e)
  if e.timer == "{KICK_TIMER}" then
    eq.stop_timer("{KICK_TIMER}", e.self)
    e.self:WorldKick()
    return
  end
  if parallax_specb_timer then
    return parallax_specb_timer(e)
  end
end
{END}
"""

# the current version: the message in chat, as a marquee and as a popup, the character frozen in place, and the kick
# KICK_DELAY_MS later from a player timer (eq.set_timer on the client fires event_timer in the player scripts); a race,
# a class or a race/class pair ("|r4c15|", the anniversary combos) can be locked
LOCK = f"""
{BEGIN}
local parallax_specb_connect = event_connect
local parallax_specb_timer = event_timer
local parallax_specb_text = "This race or class is switched off on this server. Your character is kept as it is "
  .. "and can play again when it is switched back on. You will return to server select in a few seconds."
function event_connect(e)
  local locked = eq.get_data("parallax_specb_locked") or ""
  local race, class = e.self:GetRace(), e.self:GetClass()
  if locked:find("|r" .. race .. "|", 1, true) or locked:find("|c" .. class .. "|", 1, true)
      or locked:find("|r" .. race .. "c" .. class .. "|", 1, true) then
    e.self:Message(13, parallax_specb_text)
    e.self:SendMarqueeMessage(15, parallax_specb_text, {KICK_DELAY_MS})
    e.self:Popup("Switched off on this server", parallax_specb_text)
    e.self:Stun({KICK_DELAY_MS + 2000})
    eq.set_timer("{KICK_TIMER}", {KICK_DELAY_MS}, e.self)
    return
  end
  if parallax_specb_connect then
    return parallax_specb_connect(e)
  end
end
function event_timer(e)
  if e.timer == "{KICK_TIMER}" then
    eq.stop_timer("{KICK_TIMER}", e.self)
    e.self:WorldKick()
    return
  end
  if parallax_specb_timer then
    return parallax_specb_timer(e)
  end
end
{END}
"""
LOCK_OLD = (LOCK_V1, LOCK_V2, LOCK_V3)    # every earlier text restore() recognises


# the anniversary combos' guildmasters (plan docs/superpowers/plans/2026-11-19-anniversary-combos-plan.md): new files,
# written when absent and removed by restore while still exactly this text. Their NPCs exist only while the switch is
# on, so the files are inert otherwise. Shape of the vanilla note hand-ins (halas/#Field_Priest_Keven.lua,
# qeynos2/LuSun.lua): the starting note for the guild tunic.
GUILDMASTER = """-- items: {note}, {tunic} (parallax spec B anniversary combo; parallax_eqemu/eradata/specb_quests.py)
function event_spawn(e)
	local xloc = e.self:GetX();
	local yloc = e.self:GetY();
	eq.set_proximity(xloc - 50, xloc + 50, yloc - 50, yloc + 50);
end

function event_enter(e)
	if e.other:HasItem({note}) then
		e.other:Message(MT.Yellow, "{greet}");
	end
end

function event_say(e)
	if e.message:findi("hail") then
		e.self:Say("{hail}");
	end
end

function event_trade(e)
	local item_lib = require("items");
	if item_lib.check_turn_in(e.trade, {{item1 = {note}}}) then
		e.self:Say("{welcome}");
		e.other:SummonItem({tunic});
		e.other:Ding();
		e.other:AddEXP(100);
	end
	item_lib.return_items(e.self, e.other, e.trade)
end
"""
NEW_FILES = {
    "gfaydark/Packmaster_Faelynn.lua": GUILDMASTER.format(
        note=500101, tunic=13574,
        greet="Packmaster Faelynn looks up from the wolf at her feet. 'Tunare has sent you to me, I think. Read the "
              "note in your inventory and hand it to me when you are ready to begin your training.'",
        hail="Well met. I am Faelynn, packmaster of Kelethin. The beasts of the Faydark answer to those who listen.",
        welcome="Welcome to the pack. Wear this tunic so that others know you walk with the beasts of the Faydark. "
                "Train with me as you grow, and the spirits will send you a companion of your own."),
    "rathemtn/Brother_Gribbit.lua": GUILDMASTER.format(
        note=500102, tunic=13507,
        greet="A froglok in simple robes turns to you without a sound. 'You carry a summons. Read the note in your "
              "inventory and hand it to me when you are ready to begin.'",
        hail="Peace, brother. I am Gribbit. Here we train the body until the mind is as still as the swamp at dawn.",
        welcome="Welcome. Wear this tunic, empty your mind, and return to me as you grow; I will train you in the "
                "ways of the open hand."),
}

# earlier texts spec B wrote for a script, recognised by restore so an era run replaces them (Vaedra's first script,
# before the camp ports were added).
# Vaedra's earlier texts, recognised and replaced: v1 before the camp ports; v2 checked HasItem, which Lua_Client
# lacks, so a carried or augmented Adventurer's Stone never opened the ports (owner 2026-11-26)
FORMER_TEXTS = {"poknowledge/Vaedra_Ashscale.lua": []}
for _version in ("v1", "v2"):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "specb_data",
                           f"drakkin-agent.{_version}.lua")) as _handle:
        FORMER_TEXTS["poknowledge/Vaedra_Ashscale.lua"].append(_handle.read())

# where a script used to be written: restore removes a copy left there under its old marker (Gukta is zone 50,
# rathemtn; there is no 'gukta' zone, coordinator 2026-11-23)
FORMER_PATHS = {"gukta/Brother_Gribbit.lua": "rathemtn/Brother_Gribbit.lua"}

# the Drakkin Wayfarer agent in PoK (owner 2026-11-19): vanilla's city-agent script, kept as data beside the block
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "specb_data", "drakkin-agent.lua")) as _handle:
    NEW_FILES["poknowledge/Vaedra_Ashscale.lua"] = _handle.read()

def _patch_bor(text: str) -> str | None:
    if text.count("32000") != 2 or "quest::summonitem(32000);" not in text:
        return None
    return text.replace("32000", "32013")


POM_BEGIN = "\n-- BEGIN PARALLAX POM MASK CUSTODY"


def _patch_player(text: str) -> str | None:
    """The lock block goes above PoM's mask custody block when there is one (PoM's installer appended its block after
    ours and pins the whole file's sha256), so restore then apply gives the file back byte for byte; else at the end."""
    if "function event_connect" not in text or BEGIN in text:
        return None
    at = text.find(POM_BEGIN)
    if at >= 0:
        return text[:at] + LOCK + text[at:]
    return text + ("" if text.endswith("\n") else "\n") + LOCK


PATCHES = {BOR: (_patch_bor, lambda text: "32000" not in text and "summonitem(32013)" in text),
           PLAYER: (_patch_player, lambda text: BEGIN in text)}

# The PoK guildmasters take their class's PoK recruit note (owner GO 2026-11-25, the generic PoK home start;
# specb_data/pok_starts.json): one branch at the top of each GM's EVENT_ITEM. The note only comes to characters who
# start in PoK (specb.POK_NOTE_ROW), so the GMs' other hand-ins and talk are unchanged for everyone else.
POK_GM_BEGIN = "  # parallax PoK recruit note (parallax_eqemu/eradata/specb_quests.py) begin"
POK_GM_END = "  # parallax PoK recruit note end"
POK_GM_ANCHOR = "sub EVENT_ITEM {\n"


def _pok_gm_patch(note: int, gear: list, class_name: str):
    lines = [POK_GM_BEGIN,
             f"  if (plugin::check_handin(\\%itemcount, {note} => 1)) {{",
             f"    quest::say(\"Welcome, recruit. Knowledge is the first weapon of every {class_name.lower()}. "
             f"Wear this, and return to me as you grow; I will train you.\");"]
    lines += [f"    quest::summonitem({item});" for item in gear]
    lines += ["    quest::ding();", "    quest::exp(100);", "    return;", "  }", POK_GM_END]
    block = "\n".join(lines) + "\n"

    def patch(text: str) -> str | None:
        if text.count(POK_GM_ANCHOR) != 1 or POK_GM_BEGIN in text:
            return None
        return text.replace(POK_GM_ANCHOR, POK_GM_ANCHOR + block, 1)
    return patch


# earlier hand-in texts restore recognises: the first gave vanilla's gear ids, before our all-race copies (owner bug
# 2026-11-25: a Drakkin mage's robe was Human-only); live servers carry it until an era run replaces it
FORMER_PATCHES = {}
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "specb_data", "pok_starts.json")) as _handle:
    _pok = __import__("json").load(_handle)
    _copies = {int(c): int(v) for c, v in _pok.get("gear_copies", {}).items()}
    for _start in _pok["classes"].values():
        _rel = f"poknowledge/{_start['gm_name']}.pl"
        PATCHES[_rel] = (_pok_gm_patch(int(_start["note"]), [int(i) for i in _start["gear"]], _start["class_name"]),
                         lambda text: POK_GM_BEGIN in text)
    for _klass, _start in _pok["classes"].items():
        _first = _pok.get("former_gear", {}).get(_klass)
        if _first:
            FORMER_PATCHES[f"poknowledge/{_start['gm_name']}.pl"] = [
                _pok_gm_patch(int(_start["note"]), [int(i) for i in _first], _start["class_name"])]


# The camp magi's port back to PoK (owner 2026-11-27: "each camp magus needs a port back to PoK"): the five Wayfarers
# camp magi and Nedaria's Magus_Wenla get a [Plane of Knowledge] option, for anyone, landing in front of Vaedra and
# Soulbinder Jera (-38/-53, -221). It is offered only while the bucket parallax_specb_pok is "1": PoK open at the
# server's era (PoP on, or the PoK-home hub below it; specb.py keeps the bucket), the way Vaedra's Nedaria port reads
# parallax_specb_nedaria. A wrapper around the magus's own event_say: its talk and ports are unchanged. The camp
# scripts' stone check called HasItem, which Lua_Client lacks (zone/lua_client.cpp), so their whole say event failed
# for anyone without the stone on the keyring; it now reads the stone as Vaedra does (carried or as an augment).
MAGI = ("butcher/Magus_Tira.lua", "ecommons/Magus_Zeir.lua", "everfrost/Magus_Delin.lua", "nro/Magus_Arindri.lua",
        "sro/Magus_Jerira.lua", "nedaria/Magus_Wenla.lua")
MAGUS_BEGIN = "-- parallax PoK port (parallax_eqemu/eradata/specb_quests.py) begin"
MAGUS_END = "-- parallax PoK port end"
MAGUS_STONE_OLD = "e.other:HasItem(41000)"
MAGUS_STONE_NEW = "e.other:CountItem(41000) > 0 or e.other:HasAugmentEquippedByID(41000)"
MAGUS_LANDING = (202, -45.5, -211.0, -157.2, 256)     # PoK, between Jera and Vaedra, a step in front, facing them
MAGUS_PORT = f"""
{MAGUS_BEGIN}
local parallax_pok_say = event_say
function event_say(e)
	local pok = eq.get_data("parallax_specb_pok") == "1"
	if pok and e.message:findi("plane of knowledge") then
		e.self:Say("The Farstone will carry you to the Plane of Knowledge.")
		e.other:MovePC({", ".join(str(v) for v in MAGUS_LANDING)})
		return
	end
	parallax_pok_say(e)
	if pok and e.message:findi("hail") then
		e.self:Say("I can also send you back to the [" .. eq.say_link("plane of knowledge", false, "Plane of Knowledge") .. "].")
	end
end
{MAGUS_END}
"""


def _patch_magus(text: str) -> str | None:
    if text.count("function event_say(e)") != 1 or MAGUS_BEGIN in text or text.count(MAGUS_STONE_OLD) > 1:
        return None
    text = text.replace(MAGUS_STONE_OLD, MAGUS_STONE_NEW)
    return text + ("" if text.endswith("\n") else "\n") + MAGUS_PORT


for _rel in MAGI:
    PATCHES[_rel] = (_patch_magus, lambda text: MAGUS_BEGIN in text)

def _patched_versions(rel: str, patch, original: str) -> set:
    """Every text this module ever wrote for the file from its original (the current patch and older ones)."""
    versions = {patch(original)}
    if rel == PLAYER:
        versions |= {original + ("" if original.endswith("\n") else "\n") + old for old in LOCK_OLD}
    for former in FORMER_PATCHES.get(rel, []):
        versions.add(former(original))
    return versions


# quest files are read and written byte for byte: vanilla's have Windows-1252 bytes (a PoK GM's .pl has 0x92; proof
# pea-pok-4 step 3), which strict UTF-8 refuses
_BYTES = {"encoding": "utf-8", "errors": "surrogateescape"}


def _read(path: str) -> str:
    with open(path, **_BYTES) as handle:
        return handle.read()


def _read_player(path: str) -> str:
    """Shared global callbacks must retain the other owner's exact base line endings."""
    with open(path, newline="", **_BYTES) as handle:
        return handle.read()


def _write(path: str, text: str, like: str) -> None:
    stat = os.stat(like)
    with open(path, "w", **_BYTES) as handle:
        handle.write(text)
    os.chmod(path, stat.st_mode & 0o7777)
    if os.geteuid() == 0:
        os.chown(path, stat.st_uid, stat.st_gid)


def _new_files_apply(quests: str, backup: str) -> list[str]:
    report = []
    for rel, text in NEW_FILES.items():
        path = os.path.join(quests, rel)
        if os.path.exists(path):
            report.append(f"already there {rel}" if _read(path) == text else f"left alone (another file there): {rel}")
            continue
        directory = os.path.dirname(path)
        if not os.path.isdir(directory):
            report.append(f"missing zone folder: {os.path.dirname(rel)}")
            continue
        with open(path, "w") as handle:
            handle.write(text)
        stat = os.stat(directory)
        os.chmod(path, 0o644)
        if os.geteuid() == 0:
            os.chown(path, stat.st_uid, stat.st_gid)
        marker = os.path.join(backup, rel + ".added")
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w") as handle:
            handle.write("written by spec B\n")
        report.append(f"added {rel}")
    return report


def _written_versions(text: str) -> set:
    """The texts spec B wrote for a script: now, and before the notes moved under the item link limit (specb.RENUMBERED,
    2026-11-23), so an era run replaces a script that names the old id."""
    from parallax_eqemu.eradata.specb import RENUMBERED, INTERMEDIATE_NOTE_IDS
    versions={text}
    for mapping in (RENUMBERED,INTERMEDIATE_NOTE_IDS):
        former=text
        for old,new in mapping.items():
            former=former.replace(str(new),str(old))
        versions.add(former)
    return versions


def _new_files_restore(quests: str, backup: str) -> list[str]:
    report = []
    written = list(NEW_FILES.items()) + [(old, NEW_FILES[new]) for old, new in FORMER_PATHS.items()]
    for rel, text in written:
        marker = os.path.join(backup, rel + ".added")
        path = os.path.join(quests, rel)
        ours = os.path.exists(path) and (_read(path) in _written_versions(text) or _read(path) in FORMER_TEXTS.get(rel, []))
        if not os.path.exists(marker):
            # a file with no marker that is exactly one of spec B's own texts is spec B's (the marker was lost:
            # Vaedra's v1 on .81/.71/.73, 2026-11-26); anything else is not ours and stays
            if ours:
                os.remove(path)
                report.append(f"removed {rel} (spec B's own text, no marker)")
            continue
        if ours:
            os.remove(path)
            report.append(f"removed {rel}")
        elif os.path.exists(path):
            report.append(f"left alone (changed since spec B wrote it): {rel}")
        os.remove(marker)
    return report


def apply(quests: str, backup: str) -> list[str]:
    report = []
    for rel, (patch, patched) in PATCHES.items():
        path = os.path.join(quests, rel)
        if not os.path.exists(path):
            report.append(f"missing: {rel}")
            continue
        text = _read_player(path) if rel == PLAYER else _read(path)
        if patched(text):
            report.append(f"already patched {rel}")
            continue
        new = patch(text)
        if new is None:
            report.append(f"not patched (unexpected content): {rel}")
            continue
        kept = os.path.join(backup, rel + ".orig")
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        with open(kept, "w", **_BYTES) as handle:
            handle.write(text)
        _write(path, new, path)
        report.append(f"patched {rel}")
    return report + _new_files_apply(quests, backup)


def _player_block_out(path: str) -> bool:
    """global_player.lua has more than one owner (spec B's lock block; the PoM mask custody hook, Codex): spec B owns
    only its marked block, so restore takes out exactly that block, whatever else the file holds. Each block wraps
    event_connect/event_timer as it finds them at load, so the blocks chain in any order."""
    text = _read_player(path)
    for block in (LOCK, *LOCK_OLD):
        if block in text:
            _write(path, text.replace(block, "", 1), path)
            return True
    return False


def restore(quests: str, backup: str) -> list[str]:
    report = _new_files_restore(quests, backup)
    for rel, (patch, _) in PATCHES.items():
        kept = os.path.join(backup, rel + ".orig")
        path = os.path.join(quests, rel)
        if not os.path.exists(kept):
            continue
        if rel == PLAYER and os.path.exists(path) and _player_block_out(path):
            os.remove(kept)
            report.append(f"restored {rel}")
            continue
        original = _read_player(kept) if rel == PLAYER else _read(kept)
        current = (_read_player(path) if rel == PLAYER else _read(path)) if os.path.exists(path) else None
        if current is not None and current in _patched_versions(rel, patch, original):
            _write(path, original, path)
            os.remove(kept)
            report.append(f"restored {rel}")
        else:
            report.append(f"left alone (changed since spec B wrote it): {rel}")
    return report


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    try:
        command = args[0]
        quests = args[args.index("--quests") + 1]
        backup = args[args.index("--backup") + 1]
        if command not in ("apply", "restore"):
            raise ValueError(command)
    except (IndexError, ValueError):
        print("usage: python3 -m parallax_eqemu.eradata.specb_quests apply|restore --quests DIR --backup DIR",
              file=sys.stderr)
        return 2
    for line in (apply if command == "apply" else restore)(quests, backup):
        print(f"specb quests: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
