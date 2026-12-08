"""Guild bank in Plane of Knowledge, and the PoK door-64 guild building (owner 2026-11-30/12-01; player UI / quality of
life switch, default off).

The engine (ToB build guildbank-anywhere and later) reads the rule Guild:BankZones: empty = guild halls only (stock:
zone 345 guildhall), else the zones listed. The owner wants a switch, not a zone picker:
- off (parallax_server.guildbank NULL or 0): Guild:BankZones "" (stock), and none of the building below;
- on: Guild:BankZones "guildhall,poknowledge" and the guild building behind PoK door 64 (POKDOOR503, by the Qeynos
  stone, on the good side of PoK). Coordinator decisions 2026-12-01 (writer-pok-guildhall-build-20261201.txt):
  - door 64 opens to any guild member (doors.guild = -1; the engine's GuildDoor rule, pok-guildhall f48445f8c);
  - on the platform at the back wall, facing South (owner 2026-12-01): a guild banker (class 66), a banker (40), a
    soulbinder in the centre, a guild tribute master (64) and a parcels clerk (41, is_parcel_merchant); a desk
    (VSDESK301) in front of and a bookcase (VTBKSHF302) behind each of the four that are not the soulbinder (doors
    rows, opentype 58);
  - a porter (one NPC: merchant and porter) selling one travel stone per live PoK stone in era; a stone handed in
    sends you where that PoK stone lands and keeps vanilla's guild_portal-<guild> bucket for a day, so guildmates
    [travel] there without a stone;
  - two doorwardens outside (good races: door 64 is on the +y half with the good cities' stones) who greet whoever
    walks up and explain the hall in say-links;
  - the healing pool: the box inside the owner's four corners, vanilla's 2x area regen, an invisible #Healer;
  - vanilla .72's 23 guild tribute tiers (tributes 60-82, 208 levels) and their 208 benefit items, which .81 lacks.
  The provisional Guild Banker by the PoK bank (plan 1) is dropped; off still clears it from a copy that has it.
Every era run writes the stored state again (the era run stops the game; a player picks the zones up at zone-in).
Only rows that are ours (id and name) are written or removed. Item rows (travel stones, tribute benefit items) are made
once and kept when off: a player may hold a stone, and nothing spawns or sells them while off.
On an engine without the any-guild door the CLI refuses on (engine_has_guildbank): the door would admit only PCs
without a guild.
"""

import argparse
import os
import sys
from typing import NamedTuple

RULE = "Guild:BankZones"
ON_ZONES = "guildhall"     # the guild bank is in the vault (guildhall 345), not in PoK (owner 2026-12-01)
OFF_ZONES = ""
COLUMN = "guildbank"
SWITCH = f"COALESCE((SELECT {COLUMN} FROM parallax_server WHERE id = 1), 0)"
MARK = "-- parallax guildbank switch (writer): written by the era run while the switch is on; removed when off"

# PARALLAX_BUILD (release tar sha256) of the ToB builds with Guild:BankZones AND the any-guild door (doors.guild -1).
# 04d90db1c (34afa716...) and db77e12b1 (e84a4c93...) have the bank but read -1 as GUILD_NONE: not listed.
GUILDBANK_BUILDS = ("b2bb4ef79deb32474d32e636f6c62f68bb8e4f0c28ba5dfe3248b3b8ea23d671",    # 62f7a6216 (04d90db1c + door + Find)
                    "cca4414ef5a8b653b6ff7dd0d95dc8edef3e4aafe9b4549f6455520a79ec1225",    # 420ada262
                    "eaf967ca115150cb2f55ed34d8da88491c2299f4fe6b26c047d42e1fb8b2dce5",    # 24cdc1b57
                    "c651524be123ddd798fe560c9f4649af5ad9ea1759af43876046572b152140eb")    # 58188e2b8 (Mercs A)

# --- the door ---------------------------------------------------------------------------------------------------
DOOR_ID, DOOR_DOORID, DOOR_NAME = 2073, 64, "POKDOOR503"
ANY_GUILD = -1
# The former stopgap key is obsolete: the engine itself stops
# NPCs opening guild doors (coordinator GO 2026-12-02). Both states clear it from door 64; never set it there again
# (the vault's closed doors reuse it as their never-matching key: VAULT_CLOSED).
# 500169 stays reserved: no item row, never create it (id_ranges.json).
OLD_DOOR_KEY = 500169

# Always, whatever the switch (owner 2026-12-01): Frans_Henkal, vanilla .72's npc 202492, the main-bank parcels
# merchant next to Banker Granger/Ceridan, at vanilla's spot, with vanilla's 21 items (her own list: .81's 202132 is
# Kirem_Deepfacet's) and is_parcel_merchant 1. Vanilla's npc/spawngroup/spawn2 ids (free on .81); item 81843 copied.
FRANS_NPC, FRANS_GROUP, FRANS_SPAWN2, FRANS_MERCHANT = 202492, 275166, 250545, 3370000
FRANS_NAME, FRANS_GROUP_NAME = "Frans_Henkal", "poknowledge_Frans_Henkal"
FRANS_SPOT = (460.75, 427.13, -125.81, 52.4)
FRANS_ITEMS = (10011, 10015, 10016, 10017, 10018, 10019, 10020, 10021, 10022, 10023, 10024, 10025, 10026, 10027, 10028,
               10029, 10030, 10031, 10034, 10035, 81843)
_DATA_DIR = os.path.join(os.path.dirname(__file__), "guildbank_data")


class Npc(NamedTuple):
    npc: int               # npc_types id = spawngroup id = spawn2 id
    name: str
    last_name: str
    template: int          # npc_types row copied for the look
    spot: tuple            # x, y, z, heading (0 N, 128 W, 256 S, 384 E)
    overrides: dict
    zone: str = "poknowledge"


BANKER_CERIDAN, SOULBINDER_JERA, GUARDIAN_RIRAK, GUARDIAN_ABOEKOR = 202146, 202120, 202101, 202112
PORTER_MERCHANT = 3360000
# Dalvin's own list (owner 2026-12-01: he did nothing on right-click with merchant_id 0): a copy of Caden_Zharik's
# (PoK's parcels merchant, list 202129 on .81) five general supplies
PARCELS_MERCHANT = 3360001
PARCELS_ITEMS = (16592, 13037, 13106, 18516, 9729)
SOUTH, WEST, EAST = 256, 128, 384

# owner 2026-12-01: the five stand at the back wall (y 332 in the zone map, straight from x -227 to -164; a pillar
# reaches y 327 by the two end spots), floor -156. East to west: treasurer, Tolvane, soulbinder (the centre, at the
# owner's /loc x), tribute, parcels; the same 18.97 spacing as before. Desks in front, bookcases behind (FURNITURE).
# Looks (owner 2026-12-02: the vault NPCs showed as plain unarmoured humans; the PoK templates' outfit, texture 20, does
# not show in guildhall). Every look field is set here, never left to the template: vanilla .72's own guildhall NPCs.
_LOOK = {"race": 1, "face": 0, "size": 6, "helmtexture": 47, "d_melee_texture1": 0, "d_melee_texture2": 0}
TREASURER_LOOK = {**_LOOK, "gender": 0, "texture": 11}              # .72 a_guild_treasurer 345003
ROBE_LOOK = {**_LOOK, "texture": 10}                                # .72 a_bank_broker 345002's robe
SENTINEL_LOOK = {**_LOOK, "gender": 0, "texture": 3,                # .72 Guardian_Jasmina: plate, sword and shield
                 "d_melee_texture1": 10000, "d_melee_texture2": 11018}
ORSIN_LOOK = {**ROBE_LOOK, "gender": 0}                             # both Orsin spawns look the same (PoK and vault)
PLATFORM_Y, PLATFORM_Z = 320.0, -152.62
# the guild treasurer moved to the vault (owner 2026-12-01): the vault guide takes his place and desk
GUIDE_POK = Npc(3360012, "Orsin_Coinwarden", "Keeper of the Vault", BANKER_CERIDAN,
                (-193.76, PLATFORM_Y, PLATFORM_Z, SOUTH), {"class": 1, **ORSIN_LOOK})   # back wall centre, no desk
BANKER_NPC = Npc(3360001, "Banker_Tolvane", "Banker", BANKER_CERIDAN, (-174.79, PLATFORM_Y, PLATFORM_Z, SOUTH),
                 {"class": 40})
# the soulbinder at the front of the stage, centre, by the pool (the platform edge is y 265; owner 2026-12-02)
SOULBINDER = Npc(3360004, "Soulbinder_Kelvan", "Soulbinder", SOULBINDER_JERA, (-193.9, 268.0, PLATFORM_Z, SOUTH),
                 {"gender": 0})
# Ilsabet_Graymantle, guild tribute, at desk 3 (owner 2026-12-02, final: guild tribute in both PoK and the vault)
TRIBUTE = Npc(3360002, "Ilsabet_Graymantle", "Guild Tribute Master", BANKER_CERIDAN,
              (-212.73, PLATFORM_Y, PLATFORM_Z, SOUTH), {"class": 64, "gender": 1})
PARCELS = Npc(3360003, "Dalvin_Quickstep", "Parcels", BANKER_CERIDAN, (-231.70, PLATFORM_Y, PLATFORM_Z, SOUTH),
              {"class": 41, "is_parcel_merchant": 1, "merchant_id": PARCELS_MERCHANT})
PORTER = Npc(3360005, "Zelnik_Copperspark", "Guild Porter", BANKER_CERIDAN, (-149.72, 226.62, -156.62, EAST),
             {"class": 41, "race": 12, "size": 3, "merchant_id": PORTER_MERCHANT})
WARDEN_A = Npc(3360006, "Brokkar_Ironhelm", "Guild Hall Doorwarden", GUARDIAN_RIRAK, (-182.0, 166.0, -156.62, SOUTH),
               {"race": 8, "gender": 0})
WARDEN_B = Npc(3360007, "Ilyssa_Dawnwhisper", "Guild Hall Doorwarden", GUARDIAN_ABOEKOR,
               (-205.0, 167.0, -156.62, SOUTH), {"race": 5, "gender": 1})
HEALER = Npc(3360008, "#Guildhall_Healer", "", BANKER_CERIDAN, (-194.38, 232.0, -160.62, 0),
             {"race": 127, "bodytype": 11, "size": 1, "untargetable": 1, "show_name": 0, "findable": 0,
              "trackable": 0})
# The shared guild vault in guildhall 345,
# version 0, static while on. Floor z 0; the open hall x -48..48, y -50..50; the entrance passage x -12..12 south of
# y -75; a gallery at z 30 round the hall (railings at y +-52). The treasury counter at the north end faces the
# arrival point; sentinels in the passage and on the gallery (guildhall.map checked).
VAULT_ZONE, VAULT_ZONE_ID = "guildhall", 345
VAULT_ARRIVAL = (0.0, -38.0, 3.0, 0.0)              # x, y, z, heading: where the guide sends you
POK_RETURN = (-193.76, 300.0, -152.62, 0.0)         # in front of the guide in the PoK hall, facing him
NORTH = 0
_SENTINEL = {**SENTINEL_LOOK, "special_abilities": "'24,1^35,1^49,1'", "npc_aggro": 0, "aggroradius": 0,
             "assistradius": 0}
# The vault’s two built-in desks hold one treasurer and one tribute master.
# per desk (west desk: vanilla's treasurer spots; east desk: vanilla's bank broker spots)
TREASURER_W = Npc(3360010, "a_guild_treasurer", "Guild Banker", BANKER_CERIDAN, (-37.0, -4.0, 2.7, 125),
                  {"class": 66, **TREASURER_LOOK}, VAULT_ZONE)
TREASURER_E = Npc(3360011, "a_guild_treasurer", "Guild Banker", BANKER_CERIDAN, (38.0, -4.0, 4.1, 386),
                  {"class": 66, **TREASURER_LOOK}, VAULT_ZONE)
GUIDE_VAULT = Npc(3360013, "Orsin_Coinwarden", "Keeper of the Vault", BANKER_CERIDAN, (-10.0, -40.0, 3.0, NORTH),
                  {"class": 1, **ORSIN_LOOK}, VAULT_ZONE)
VAULT_TRIBUTE = Npc(3360014, "Brannoc_Ledgerhand", "Guild Tribute Master", BANKER_CERIDAN, (-45.0, 10.0, 4.1, 67),
                    {"class": 64, **ROBE_LOOK, "gender": 0}, VAULT_ZONE)
VAULT_TRIBUTE_E = Npc(3360021, "Wenna_Coldbrook", "Guild Tribute Master", BANKER_CERIDAN, (43.0, 12.0, 2.7, 446),
                      {"class": 64, **ROBE_LOOK, "gender": 1}, VAULT_ZONE)
# the gallery sentinels stand at the railing (its face y +-51.2 to 52.2; walkway floor z 30) looking down into the hall
# (the two passage sentinels, 3360015-16, stood behind the exit hallway's closed door: removed, owner 2026-12-02)
SENTINELS = tuple(Npc(3360017 + k, "a_vault_sentinel", "", GUARDIAN_RIRAK, spot, _SENTINEL, VAULT_ZONE) for k, spot in
                  enumerate(((-24.0, -53.7, 33.0, NORTH), (24.0, -53.7, 33.0, NORTH),        # south gallery railing
                             (-24.0, 53.0, 33.0, SOUTH), (24.0, 53.0, 33.0, SOUTH))))        # north gallery railing
VAULT_NPCS = (TREASURER_W, TREASURER_E, GUIDE_VAULT, VAULT_TRIBUTE, VAULT_TRIBUTE_E) + SENTINELS
NPCS = (GUIDE_POK, BANKER_NPC, TRIBUTE, PARCELS, SOULBINDER, PORTER, WARDEN_A, WARDEN_B, HEALER) + VAULT_NPCS
# plan 1's provisional banker by the PoK bank, and the PoK guild treasurer (moved to the vault): off and on clear them
FORMER = ((3360000, "Guild_Banker", "parallax_guildbank_banker"),
          (3360000, "a_guild_treasurer", "parallax_guildhall_a_guild_treasurer"),
          (3360002, "Ilsabet_Graymantle", "parallax_guildvault_ilsabet_graymantle_3360002"),   # her vault rows (2026-12-02)
          (3360015, "a_vault_sentinel", "parallax_guildvault_a_vault_sentinel_3360015"),      # the passage sentinels,
          (3360016, "a_vault_sentinel", "parallax_guildvault_a_vault_sentinel_3360016"))      # behind door #5 (owner)

class Furniture(NamedTuple):
    id: int                # doors.id (id_ranges.json "doors")
    doorid: int            # PoK doorid: a free one above PoK's own (max 214); uint8 in the ToB door packet
    model: str             # PoK furniture, opentype 58, no destination
    x: float
    y: float
    z: float               # the floor: model origins sit at floor level
    heading: int           # front = heading - 90 deg (PoK's own library bookcases); 384 faces South, to the door
    size: int
    zone: str = "poknowledge"
    locked: bool = False   # never opens: keyitem = a nonexistent item, lockpick far above any skill, no keyring


FLOOR_Z, FACE_SOUTH = -156.0, 384
DESK_Y, SHELF_Y = 316.0, 325.5     # desk 4 in front of the NPC; bookcase in front of the wall and the end pillars
# desk 1 (x -155.82) is the personal tribute master's (Tharvin, personaltribute.py; empty while that switch is off), then
# the banker's, the guild tribute master's and the parcels desk; the centre (Orsin) has none (owner 2026-12-02)
DESK_XS = (-155.82, -174.79, -212.73, -231.70)      # desk 1 Tharvin, Tolvane, Ilsabet, Dalvin (owner 2026-12-02)
FURNITURE = tuple(
    [Furniture(3360000 + k, 215 + k, "VSDESK301", x, DESK_Y, FLOOR_Z, FACE_SOUTH, 250) for k, x in enumerate(DESK_XS)] +
    [Furniture(3360004 + k, 219 + k, "VTBKSHF302", x, SHELF_Y, FLOOR_Z, FACE_SOUTH, 150) for k, x in enumerate(DESK_XS)])

# The vault’s treasury (both models draw in the ToB
# client): in the north recess behind the hall (open floor z -0.2, y 38-75; a dead end, off every walking path), lamps
# at the desk ends. doorid 1-17 (guildhall has no door rows of its own). Table top: 4.2 above the floor at size 100.
_V, _VF = VAULT_ZONE, -0.2
_DECOR_1 = tuple(Furniture(3360020 + k, 1 + k, model, x, y, z, heading, size, _V) for k, (model, x, y, z, heading, size)
                 in enumerate((
                        ("IT35083", -5.0, 62.0, _VF, 384, 100),              # coin strongbox  } the centrepiece
                        ("IT35082", 5.0, 62.0, _VF, 384, 100),               # coin trough     }
                        ("IT20127", -14.0, 64.0, _VF, 384, 150),             # chests round it
                        ("IT20128", 14.0, 64.0, _VF, 384, 150),
                        ("IT20130", -10.0, 54.0, _VF, 384, 120),
                        ("IT20129", 10.0, 54.0, _VF, 384, 120),
                        ("OBJ_TABLE_A", 0.0, 70.0, _VF, 384, 100),           # against the north wall (y 75)
                        ("IT23990", -2.5, 70.0, 4.0, 384, 100),              # pot of gold  } on the table
                        ("IT40074", 2.5, 70.0, 4.0, 384, 100),               # ingots       }
                        (None, 0, 0, 0, 0, 0),                               # (west desk lamp: the zone has its own)
                        (None, 0, 0, 0, 0, 0),                               # (a floor lamp, removed: FORMER_DOORS)
                        ("OBJ_BANKLAMP_", 34.0, -4.0, 4.2, 384, 100),        # desk lamp on the east desk's top
                        (None, 0, 0, 0, 0, 0),
                        ("OBJ_MINECART_GUILD", 24.0, 66.0, _VF, 384, 100),   # the ore cart
                        ("IT64", -24.0, 66.0, _VF, 384, 400),                # money sacks
                        ("IT64", -27.0, 61.0, _VF, 384, 400),
                        ("IT64", 27.0, 61.0, _VF, 384, 400))) if model)
# More treasure all round the vault (owner 2026-12-02): the bands under both galleries (y +-70), the four corners, the
# side walls; standing lanterns at the desk ends (the desk lamps went onto the desk tops, z 4.2 from the map). The
# centre path, the desks and the closed doors stay clear (guildhall.map: every spot on the floor, 4+ from any wall).
# Furniture faces heading - 90 deg: 384 south, 128 north, 0 east, 256 west. ids 3360050+ (id_ranges.json).
_N, _S, _E, _W = 384, 128, 0, 256
_DECOR_2 = tuple(Furniture(3360050 + k, 23 + k, model, x, y, _VF, heading, size, _V) for k, (model, x, y, heading, size)
                 in enumerate((
                     ("OBJ_GUILDLANT", -34.0, -12.0, _N, 100), ("OBJ_GUILDLANT", -34.0, 20.0, _N, 100),   # west desk ends
                     ("OBJ_GUILDLANT", 34.0, -12.0, _N, 100), ("OBJ_GUILDLANT", 34.0, 20.0, _N, 100),     # east desk ends
                     ("IT20127", -40.0, 70.0, _N, 130), ("IT20128", 40.0, 70.0, _N, 130),                 # under the north
                     ("IT35083", -52.0, 70.0, _N, 100), ("IT35082", 52.0, 70.0, _N, 100),                 # gallery
                     ("IT23990", -46.0, 64.0, _N, 100), ("IT40074", 46.0, 64.0, _N, 100),
                     ("IT64", -60.0, 68.0, _N, 400), ("IT64", 60.0, 68.0, _N, 400),                       # NW, NE corners
                     ("IT20130", -20.0, -70.0, _S, 120), ("IT20129", 20.0, -70.0, _S, 120),               # under the south
                     ("IT35083", -34.0, -70.0, _S, 100), ("IT35082", 34.0, -70.0, _S, 100),               # gallery (the
                     ("IT20127", -46.0, -70.0, _S, 150), ("IT20128", 46.0, -70.0, _S, 150),               # exit door at
                     ("IT23990", -54.0, -62.0, _S, 100), ("IT40074", 54.0, -62.0, _S, 100),               # x 0 kept clear)
                     ("IT64", -60.0, -68.0, _S, 400), ("IT64", 60.0, -68.0, _S, 400),                     # SW, SE corners
                     ("IT35083", -60.0, 34.0, _E, 100), ("IT20129", -60.0, -36.0, _E, 120),               # west wall
                     ("IT35082", 60.0, 34.0, _W, 100), ("IT20130", 60.0, -36.0, _W, 120))))               # east wall
VAULT_DECOR = _DECOR_1 + _DECOR_2
# The vault’s closed openings:
# the zone's own closed wall door OBJ_KEY_DOOR_ (keyhole arch, 16 wide, origin at its centre, z = floor + 11.65) in the
# crafting wing's and the pool/porter wing's two openings each and the exit hallway's mouth. Locked so a click never
# opens it (Doors::HandleClick opens a door with no key, no lockpick and no guild for anyone; lockpick 0 is pickable by
# any rogue): keyitem 500169 (reserved, no item row), lockpick 32000, nokeyring 1. The owner checked #2 in game: it
# shows, blocks walking, says locked.
LOCK_KEY, LOCK_PICK = OLD_DOOR_KEY, 32000
VAULT_CLOSED = tuple(Furniture(fid, doorid, "OBJ_KEY_DOOR_", x, y, 11.65, heading, 100, _V, True)
                     for fid, doorid, x, y, heading in (
                         (3360038, 19, 67.50, 54.99, 384),     # 1 crafting wing, north (Loom/Brew side)
                         (3360037, 18, 67.50, -54.99, 384),    # 2 crafting wing, south (Oven/Forge side): the test row
                         (3360039, 20, -67.50, 54.99, 128),    # 3 pool wing, north (Healing_Pool side)
                         (3360042, 21, -67.50, -54.99, 128),   # 4 porter wing, south (Portal_Stone side)
                         (3360043, 22, 0.00, -76.50, 0)))      # 5 the exit hallway's mouth on the hall
# Retired door rows are removed in both states: a test row and two floor lamps
DECOR_TEST = ((3360040, 1, "IT20130"), (3360041, 2, "OBJ_MINECART_GUILD"), (3360030, 11, "OBJ_BANKLAMP_"),
              (3360032, 13, "OBJ_BANKLAMP_"),
              (3360029, 10, "OBJ_BANKLAMP_"))     # the west desk lamp: the zone has its own lamp there (owner 2026-12-02)
ALL_FURNITURE = FURNITURE + VAULT_DECOR + VAULT_CLOSED

# the pool: the box inside the owner's four corners (plan4), floor -3 to floor +10
POOL = (-215.93, -171.73, 201.15, 263.22, -163.62, -150.62)


# --- the porter's stones: one per live PoK stone in era (.81, 2026-12-01; Crescent Reach's is out of era) -----------
class Stone(NamedTuple):
    item: int
    door: int              # doors.id in poknowledge
    doorid: int
    door_name: str
    zone: str
    zone_id: int
    label: str
    x: float
    y: float
    z: float
    heading: float


_STONES = (   # doors.id, doorid, name, dest zone, zone id, label, dest x, y, z, heading (the stone's own landing)
    (2055, 18, "POKCABPORT500", "fieldofbone", 78, "The Field of Bone (Cabilis)", 1843.5, -3000, 10, 0),
    (2056, 19, "POKGROPORT500", "innothule", 46, "Innothule Swamp (Grobb)", -34, -721, -27, 221.21),
    (2057, 20, "POKNRKPORT500", "nektulos", 25, "The Nektulos Forest (Neriak)", -345.42, 733.98, -5.57, 128),
    (2058, 21, "POKOGPORT500", "feerrott", 47, "The Feerrott (Oggok)", -161.403, 880, -7, 248),
    (2059, 22, "POKPPORT500", "tox", 38, "Toxxulia Forest (Paineel)", 296, -2330, -45.4, 127),
    (2054, 23, "POKOVPORT500", "overthere", 93, "The Overthere", 1921.9, 3134.65, -49.34, 255),
    (2053, 24, "POKAAPORT500", "steamfont", 56, "Steamfont Mountains (Ak'Anon)", 933.79, -1358, -109, 0),
    (2052, 25, "POKFPTPORT500", "freportw", 9, "West Freeport", 77.31, -660.57, -30.24, 0),
    (2051, 26, "POKFVPORT500", "firiona", 84, "Firiona Vie", 4694.75, -456.23, 12.5, 0),
    (2050, 27, "POKPTPORT500", "potranquility", 203, "The Plane of Tranquility", -1446, 773.065, -878, 119),
    (2049, 28, "POKQNSPORT500", "qeynos2", 2, "North Qeynos", 484.484, 194, 2, 3),
    (2048, 29, "POKSHPORT500", "shadeweaver", 165, "Shadeweaver's Thicket", -2425.1, -3000, -216, 238),
    (2047, 30, "POKTGDPORT500", "greatdivide", 118, "The Great Divide (Thurgadin)", -1813.22, 0, 393.44, 0),
    (2046, 31, "POKTNPORT500", "nexus", 152, "The Nexus", 442, 48, -29, 128),
    (2045, 32, "POKERPORT500", "tox", 38, "Toxxulia Forest (Erudin)", -569, 2325, -43.4, 39),
    (2044, 33, "POKFELPORT500", "gfaydark", 54, "The Greater Faydark (Felwithe)", -1820, -2244, 1, 17),
    (2043, 34, "POKHALPORT500", "everfrost", 30, "Everfrost Peaks (Halas)", -78.1207, 2872, -62, 238.73),
    (2042, 35, "POKKALPORT500", "butcher", 68, "Butcherblock Mountains (Kaladim)", -506.765, 1741, -1, 2.95001),
    (2041, 36, "POKKELPORT500", "gfaydark", 54, "The Greater Faydark (Kelethin)", -738, -185, -2, 163.29),
    (2040, 37, "POKRVPORT500", "misty", 33, "Misty Thicket (Rivervale)", -1262.71, -546, 8, 2),
    (12285, 152, "OBJ_PORT_GUKTA", "rathemtn", 50, "The Rathe Mountains (Gukta)", 309.5, -1166, -0.5, 17),
)
FIRST_STONE = 500146
STONES = tuple(Stone(FIRST_STONE + i, *row) for i, row in enumerate(_STONES))
STONE_PRICE = 10000          # 10 platinum, vanilla's crystals for the near places
STONE_ICON, STONE_IDFILE = 963, "IT63"    # vanilla's Karana Plains Pebble look


def stone_name(s: Stone) -> str:
    return f"Travel Stone: {s.label}"[:64]


# --- guild tribute (vanilla .72: tributes 60-82 isguild 1, 208 levels, their 208 benefit items) ----------------------
TRIBUTE_FILE = os.path.join(os.path.dirname(__file__), "guildbank_tribute.sql")
TRIBUTE_FIRST, TRIBUTE_LAST = 60, 82


def tribute_sql() -> str:
    with open(TRIBUTE_FILE) as handle:
        return handle.read()


def tribute_data() -> dict:
    """The tribute ids and names, the level count and the item ids in the data file (for checks and tests)."""
    import re
    tributes, items, levels = {}, [], 0
    for line in tribute_sql().splitlines():
        if line.startswith("INSERT IGNORE INTO `tributes`"):
            found = re.search(r"VALUES \((\d+),\d+,'((?:[^'\\]|\\.)*)'", line)
            tributes[int(found.group(1))] = found.group(2)
        elif line.startswith("INSERT IGNORE INTO `tribute_levels`"):
            levels += 1
        elif line.startswith("INSERT IGNORE INTO `items`"):
            items.append(int(re.search(r"VALUES \((\d+),", line).group(1)))
    return {"tributes": tributes, "levels": levels, "items": items}


def engine_has_guildbank(build_sha: str) -> bool:
    return build_sha.strip() in GUILDBANK_BUILDS


# --- SQL -----------------------------------------------------------------------------------------------------------
def _q(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "''") + "'"


def _rule(value: str) -> str:
    return (f"INSERT IGNORE INTO rule_values (ruleset_id, rule_name, rule_value, notes) VALUES (1, '{RULE}', '', "
            "'Guild bank zones (parallax guildbank switch: off = guild halls, on = guild halls + PoK)');\n"
            f"UPDATE rule_values SET rule_value = '{value}' WHERE ruleset_id = 1 AND rule_name = '{RULE}';\n")


def _group(n: Npc) -> str:
    """spawngroup.name is a UNIQUE key and INSERT IGNORE skips a clash silently, so the vault's groups carry the id
    (two treasurers, six sentinels and the guide share names; the PoK guide is an Orsin_Coinwarden too). The PoK
    building's names stay as live has them."""
    if n.zone != "poknowledge":
        return f"parallax_guildvault_{n.name.strip('#').lower()}_{n.npc}"
    return "parallax_guildhall_" + n.name.strip("#").lower()


def _delete_npc(npc: int, name: str, group: str) -> str:
    """Only this NPC's rows (by id and name): another owner's row at an id stays."""
    return (f"DELETE FROM spawn2 WHERE id = {npc} AND spawngroupID = {npc};\n"
            f"DELETE FROM spawnentry WHERE spawngroupID = {npc} AND npcID = {npc};\n"
            f"DELETE FROM spawngroup WHERE id = {npc} AND name = {_q(group)};\n"
            f"DELETE FROM npc_types WHERE id = {npc} AND name = {_q(name)};\n")


def _insert_npc(n: Npc) -> str:
    x, y, z, heading = n.spot
    sets = {"merchant_id": 0, "is_parcel_merchant": 0, **n.overrides}
    extra = "".join(f", {k} = {v}" for k, v in sets.items())
    return ("DROP TEMPORARY TABLE IF EXISTS parallax_guildhall_npc;\n"
            f"CREATE TEMPORARY TABLE parallax_guildhall_npc SELECT * FROM npc_types WHERE id = {n.template};\n"
            f"UPDATE parallax_guildhall_npc SET id = {n.npc}, name = {_q(n.name)}, lastname = {_q(n.last_name)}, "
            f"loottable_id = 0, npc_spells_id = 0, npc_faction_id = 0{extra};\n"
            "INSERT IGNORE INTO npc_types SELECT * FROM parallax_guildhall_npc;\n"
            "DROP TEMPORARY TABLE parallax_guildhall_npc;\n"
            f"INSERT IGNORE INTO spawngroup (id, name, spawn_limit) VALUES ({n.npc}, {_q(_group(n))}, 0);\n"
            f"INSERT IGNORE INTO spawnentry (spawngroupID, npcID, chance) VALUES ({n.npc}, {n.npc}, 100);\n"
            f"INSERT IGNORE INTO spawn2 (id, spawngroupID, zone, version, x, y, z, heading, respawntime, min_expansion, "
            f"max_expansion) VALUES ({n.npc}, {n.npc}, {_q(n.zone)}, 0, {x}, {y}, {z}, {heading}, 640, -1, -1);\n")


def _npc_count(n: Npc) -> str:
    return (f"(SELECT COUNT(*) FROM npc_types WHERE id = {n.npc} AND name = {_q(n.name)}) + "
            f"(SELECT COUNT(*) FROM spawngroup WHERE id = {n.npc} AND name = {_q(_group(n))}) + "
            f"(SELECT COUNT(*) FROM spawnentry WHERE spawngroupID = {n.npc} AND npcID = {n.npc}) + "
            f"(SELECT COUNT(*) FROM spawn2 WHERE id = {n.npc} AND spawngroupID = {n.npc} AND zone = {_q(n.zone)})")


_DOOR_WHERE = (f"WHERE id = {DOOR_ID} AND zone = 'poknowledge' AND version = 0 AND doorid = {DOOR_DOORID} AND "
               f"name = '{DOOR_NAME}'")


def frans_row() -> dict:
    import json
    with open(os.path.join(_DATA_DIR, "frans.json")) as handle:
        data = json.load(handle)
    row = dict(zip(data["columns"], data["row"]))
    row.update(merchant_id=FRANS_MERCHANT, is_parcel_merchant=1, loottable_id=0, npc_faction_id=0)
    return {"columns": data["columns"], "row": [row[c] for c in data["columns"]]}


def _value(v) -> str:
    if v is None:
        return "NULL"
    return _q(v) if isinstance(v, str) else repr(v)


def frans_sql() -> str:
    data = frans_row()
    cols = ", ".join(f"`{c}`" for c in data["columns"])
    x, y, z, heading = FRANS_SPOT
    with open(os.path.join(_DATA_DIR, "frans_items.sql")) as handle:
        items = handle.read()
    rows = ",\n".join(f"  ({FRANS_MERCHANT}, {slot}, {item}, -1100, 0, -1, -1)" for slot, item in enumerate(FRANS_ITEMS, 1))
    return (_delete_npc(FRANS_NPC, FRANS_NAME, FRANS_GROUP_NAME).replace(
                f"DELETE FROM spawn2 WHERE id = {FRANS_NPC}", f"DELETE FROM spawn2 WHERE id = {FRANS_SPAWN2}")
            .replace(f"spawngroupID = {FRANS_NPC}", f"spawngroupID = {FRANS_GROUP}")
            .replace(f"spawngroup WHERE id = {FRANS_NPC}", f"spawngroup WHERE id = {FRANS_GROUP}") +
            f"INSERT INTO npc_types ({cols}) VALUES ({', '.join(_value(v) for v in data['row'])});\n"
            f"INSERT INTO spawngroup (id, name, spawn_limit) VALUES ({FRANS_GROUP}, {_q(FRANS_GROUP_NAME)}, 0);\n"
            f"INSERT INTO spawnentry (spawngroupID, npcID, chance) VALUES ({FRANS_GROUP}, {FRANS_NPC}, 100);\n"
            f"INSERT INTO spawn2 (id, spawngroupID, zone, version, x, y, z, heading, respawntime, min_expansion, "
            f"max_expansion) VALUES ({FRANS_SPAWN2}, {FRANS_GROUP}, 'poknowledge', 0, {x}, {y}, {z}, {heading}, 640, -1, -1);\n"
            + items +
            f"DELETE FROM merchantlist WHERE merchantid = {FRANS_MERCHANT};\n"
            "INSERT INTO merchantlist (merchantid, slot, item, faction_required, level_required, min_expansion, "
            f"max_expansion) VALUES\n{rows};\n")


def _frans_problems() -> str:
    return (f"((4 - ((SELECT COUNT(*) FROM npc_types WHERE id = {FRANS_NPC} AND name = {_q(FRANS_NAME)} AND "
            f"merchant_id = {FRANS_MERCHANT} AND is_parcel_merchant = 1) + "
            f"(SELECT COUNT(*) FROM spawngroup WHERE id = {FRANS_GROUP} AND name = {_q(FRANS_GROUP_NAME)}) + "
            f"(SELECT COUNT(*) FROM spawnentry WHERE spawngroupID = {FRANS_GROUP} AND npcID = {FRANS_NPC}) + "
            f"(SELECT COUNT(*) FROM spawn2 WHERE id = {FRANS_SPAWN2} AND spawngroupID = {FRANS_GROUP} AND "
            f"zone = 'poknowledge'))) + ABS({len(FRANS_ITEMS)} - (SELECT COUNT(*) FROM merchantlist m JOIN items i "
            f"ON i.id = m.item WHERE m.merchantid = {FRANS_MERCHANT})))")


def _furniture_where(f: Furniture) -> str:
    return f"id = {f.id} AND zone = '{f.zone}' AND version = 0 AND doorid = {f.doorid} AND name = '{f.model}'"


def _furniture_delete_sql() -> str:
    test = "".join(f"DELETE FROM doors WHERE id = {i} AND zone = '{VAULT_ZONE}' AND version = 0 AND doorid = {d} AND "
                   f"name = '{m}';\n" for i, d, m in DECOR_TEST)
    return test + "".join(f"DELETE FROM doors WHERE {_furniture_where(f)};\n" for f in ALL_FURNITURE)


def _furniture_sql() -> str:
    rows = ",\n".join(f"  ({f.id}, {f.doorid}, '{f.zone}', 0, '{f.model}', {f.x}, {f.y}, {f.z}, {f.heading}, 58, 0, "
                      f"'NONE', {f.size}, {_lock(f)})" for f in ALL_FURNITURE)
    return (_furniture_delete_sql() +
            "INSERT INTO doors (id, doorid, zone, version, name, pos_x, pos_y, pos_z, heading, opentype, guild, "
            f"dest_zone, size, keyitem, lockpick, nokeyring) VALUES\n{rows};\n")


def _lock(f: Furniture) -> str:
    return f"{LOCK_KEY}, {LOCK_PICK}, 1" if f.locked else "0, 0, 0"


def _furniture_count() -> str:
    ours = ", ".join(f"({f.id}, {f.doorid}, '{f.zone}', '{f.model}')" for f in ALL_FURNITURE)
    return f"(SELECT COUNT(*) FROM doors WHERE version = 0 AND (id, doorid, zone, name) IN ({ours}))"


def _locks_missing() -> str:
    """The vault's closed doors (VAULT_CLOSED) that are there but not locked: they would open for anyone."""
    ours = ", ".join(f"({f.id}, {f.doorid}, '{f.zone}', '{f.model}')" for f in VAULT_CLOSED)
    return (f"(SELECT COUNT(*) FROM doors WHERE version = 0 AND (id, doorid, zone, name) IN ({ours}) AND NOT "
            f"(keyitem = {LOCK_KEY} AND lockpick = {LOCK_PICK} AND nokeyring = 1 AND guild = 0))")


def _decor_test_count() -> str:
    """Remove retired test rows in both states."""
    test = ", ".join(f"({i}, {d}, '{VAULT_ZONE}', '{m}')" for i, d, m in DECOR_TEST)
    return f"(SELECT COUNT(*) FROM doors WHERE version = 0 AND (id, doorid, zone, name) IN ({test}))"


def _parcels_list_sql() -> str:
    rows = ",\n".join(f"  ({PARCELS_MERCHANT}, {slot}, {item}, -1100, 0, -1, -1)"
                      for slot, item in enumerate(PARCELS_ITEMS, 1))
    return (f"DELETE FROM merchantlist WHERE merchantid = {PARCELS_MERCHANT};\n"
            "INSERT INTO merchantlist (merchantid, slot, item, faction_required, level_required, min_expansion, "
            f"max_expansion) VALUES\n{rows};\n")


def _empty_parcel_lists() -> str:
    """Parcel merchants (any, ours or not) whose merchant list is empty: right-click does nothing for them."""
    return ("(SELECT COUNT(*) FROM npc_types n WHERE n.is_parcel_merchant = 1 AND NOT EXISTS "
            "(SELECT 1 FROM merchantlist m WHERE m.merchantid = n.merchant_id AND n.merchant_id > 0))")


def _stones_sql() -> str:
    rows = ",\n".join(f"  ({s.item}, {_q(stone_name(s))}, {_q(stone_name(s))}, '{STONE_IDFILE}', {STONE_ICON}, 11, 1, 1, "
                      f"{STONE_PRICE}, 1, 1, 1, 65535, 65535)" for s in STONES)
    sql = ("INSERT IGNORE INTO items (id, Name, lore, idfile, icon, itemtype, nodrop, norent, price, size, weight, "
           f"stacksize, races, classes) VALUES\n{rows};\n"
           f"DELETE FROM merchantlist WHERE merchantid = {PORTER_MERCHANT};\n")
    # sold only while that PoK stone's own door row is there, with its era filter
    for slot, s in enumerate(STONES, 1):
        sql += ("INSERT INTO merchantlist (merchantid, slot, item, min_expansion, max_expansion, content_flags, "
                f"content_flags_disabled) SELECT {PORTER_MERCHANT}, {slot}, {s.item}, d.min_expansion, d.max_expansion, "
                f"d.content_flags, d.content_flags_disabled FROM doors d WHERE d.id = {s.door} AND d.zone = 'poknowledge' "
                f"AND d.version = 0 AND d.doorid = {s.doorid} AND d.name = '{s.door_name}' "
                f"AND LOWER(d.dest_zone) = '{s.zone}';\n")
    return sql


def _tribute_names() -> str:
    return ", ".join(_q(name) for name in tribute_data()["tributes"].values())


def _tribute_off_sql() -> str:
    return (f"DELETE tl FROM tribute_levels tl JOIN tributes t ON t.id = tl.tribute_id AND t.isguild = 1 "
            f"AND t.name IN ({_tribute_names()}) WHERE tl.tribute_id BETWEEN {TRIBUTE_FIRST} AND {TRIBUTE_LAST};\n"
            f"DELETE FROM tributes WHERE isguild = 1 AND id BETWEEN {TRIBUTE_FIRST} AND {TRIBUTE_LAST} "
            f"AND name IN ({_tribute_names()});\n")


_VAULT_WHERE = f"WHERE zoneidnumber = {VAULT_ZONE_ID} AND short_name = '{VAULT_ZONE}' AND version = 0"
# the vault's name (owner 2026-12-02): zone.long_name is what server-made text prints (OP_NewZone carries it too); the
# ToB clients read their own name from Resources/ZoneNames.txt, entry 345.
VAULT_NAME_ON, VAULT_NAME_OFF = "The Guild Vault", "Guild Hall"


def _vault_rehome_sql() -> str:
    """Characters saved in the vault go to the PoK hall (the era run has the server stopped): the ToB client will not
    enter the world from a guild-hall zone, and a closed vault must not hold anyone."""
    x, y, z, heading = POK_RETURN
    return (f"UPDATE character_data SET zone_id = 202, zone_instance = 0, x = {x}, y = {y}, z = {z}, "
            f"heading = {heading} WHERE zone_id = {VAULT_ZONE_ID};\n")


def on_sql() -> str:
    sql = _rule(ON_ZONES)
    sql += f"UPDATE zone SET bypass_expansion_check = 1 {_VAULT_WHERE};\n"     # the vault opens; the Lobby stays shut
    sql += f"UPDATE zone SET long_name = {_q(VAULT_NAME_ON)} {_VAULT_WHERE} AND long_name = {_q(VAULT_NAME_OFF)};\n"
    for npc, name, group in FORMER:
        if not any(n.npc == npc and n.name == name and _group(n) == group for n in NPCS):
            sql += _delete_npc(npc, name, group)
    sql += "".join(_delete_npc(n.npc, n.name, _group(n)) + _insert_npc(n) for n in NPCS)
    sql += (f"UPDATE doors SET guild = {ANY_GUILD}, keyitem = 0 {_DOOR_WHERE} AND guild IN (0, {ANY_GUILD}) AND "
            f"keyitem IN (0, {OLD_DOOR_KEY});\n")
    sql += _furniture_sql()
    sql += _stones_sql()
    sql += _parcels_list_sql()
    sql += tribute_sql()
    sql += frans_sql()
    return sql


def off_sql() -> str:
    sql = _rule(OFF_ZONES)
    sql += f"UPDATE zone SET bypass_expansion_check = 0 {_VAULT_WHERE};\n"
    sql += f"UPDATE zone SET long_name = {_q(VAULT_NAME_OFF)} {_VAULT_WHERE} AND long_name = {_q(VAULT_NAME_ON)};\n"
    sql += _vault_rehome_sql()
    sql += "".join(_delete_npc(*former) for former in FORMER)
    sql += "".join(_delete_npc(n.npc, n.name, _group(n)) for n in NPCS)
    sql += f"UPDATE doors SET guild = 0 {_DOOR_WHERE} AND guild = {ANY_GUILD};\n"
    sql += f"UPDATE doors SET keyitem = 0 {_DOOR_WHERE} AND keyitem = {OLD_DOOR_KEY};\n"
    sql += _furniture_delete_sql()
    sql += f"DELETE FROM merchantlist WHERE merchantid = {PORTER_MERCHANT};\n"
    sql += f"DELETE FROM merchantlist WHERE merchantid = {PARCELS_MERCHANT};\n"
    sql += _tribute_off_sql()
    sql += frans_sql()
    return sql


def check_sql(state: str) -> str:
    """One count (must be 0) for the stored state: the rule not as the switch says, the building not all there (on) or
    any of it left (off)."""
    t = tribute_data()
    stones_in = ", ".join(f"({s.door}, {s.doorid}, '{s.door_name}')" for s in STONES)
    door_rows = (f"(SELECT COUNT(*) FROM doors WHERE zone = 'poknowledge' AND version = 0 AND (id, doorid, name) IN "
                 f"({stones_in}))")
    sold = f"(SELECT COUNT(*) FROM merchantlist WHERE merchantid = {PORTER_MERCHANT})"
    ours_tributes = (f"(SELECT COUNT(*) FROM tributes WHERE isguild = 1 AND id BETWEEN {TRIBUTE_FIRST} AND "
                     f"{TRIBUTE_LAST} AND name IN ({_tribute_names()}))")
    levels = f"(SELECT COUNT(*) FROM tribute_levels WHERE tribute_id BETWEEN {TRIBUTE_FIRST} AND {TRIBUTE_LAST})"
    door_any = f"(SELECT COUNT(*) FROM doors {_DOOR_WHERE} AND guild = {ANY_GUILD} AND keyitem = 0)"
    vault_open = f"(SELECT COUNT(*) FROM zone {_VAULT_WHERE} AND bypass_expansion_check = 1)"
    vault_named = f"(SELECT COUNT(*) FROM zone {_VAULT_WHERE} AND long_name = {_q(VAULT_NAME_ON)})"
    door_left = f"(SELECT COUNT(*) FROM doors {_DOOR_WHERE} AND (guild = {ANY_GUILD} OR keyitem = {OLD_DOOR_KEY}))"
    npcs = " + ".join(_npc_count(n) for n in NPCS)
    if state == "on":
        stone_items = (f"(SELECT COUNT(*) FROM items WHERE id BETWEEN {STONES[0].item} AND {STONES[-1].item} "
                       f"AND Name LIKE 'Travel Stone: %')")
        tribute_items = f"(SELECT COUNT(*) FROM items WHERE id IN ({', '.join(map(str, t['items']))}))"
        return (f"SELECT /* guildbank-check */ (SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = "
                f"'{RULE}' AND rule_value <> '{ON_ZONES}') + ({4 * len(NPCS)} - ({npcs})) + (1 - {door_any}) + "
                f"({len(STONES)} - {stone_items}) + ABS({door_rows} - {sold}) + "
                f"({len(t['tributes'])} - {ours_tributes}) + ({t['levels']} - {levels}) + "
                f"({len(t['items'])} - {tribute_items}) + ({len(ALL_FURNITURE)} - {_furniture_count()}) + {_decor_test_count()} + {_locks_missing()} + {_frans_problems()} + "
                f"(1 - {vault_open}) + (1 - {vault_named}) + {_empty_parcel_lists()};\n")
    if state == "off":
        return (f"SELECT /* guildbank-check */ (SELECT COUNT(*) FROM rule_values WHERE ruleset_id = 1 AND rule_name = "
                f"'{RULE}' AND rule_value <> '{OFF_ZONES}') + {npcs} + {door_left} + {sold} + {ours_tributes} + "
                f"{_furniture_count()} + {_decor_test_count()} + {_frans_problems()} + {vault_open} + {vault_named} + {_empty_parcel_lists()} + "
                f"(SELECT COUNT(*) FROM character_data WHERE zone_id = {VAULT_ZONE_ID});\n")
    raise ValueError(f"state must be on or off, not {state!r}")


# --- scripts -------------------------------------------------------------------------------------------------------
WARDEN_LINES = {
    "member": "Well met, {name}. The hall is open to every sworn guild. Go on in, and mind the pool; it is warmer "
              "than it looks.",
    "stranger": "Hold there, {name}. This hall is for guild members only. Ask me about [the hall] if you would know "
                "more.",
    "hail": "Well met. This is the guild hall of the Plane of Knowledge, shared by every guild in the realm. Would you "
            "know [who may enter] or [what lies inside]?",
    "who may enter": "Any adventurer sworn to a guild may pass these doors; the door knows its own. Those who walk "
                     "alone must find a guild first, and then they are welcome.",
    "what lies inside": "The Keeper of the Vault takes guild members to the guild vault, where the treasurers keep "
                        "each guild's coffers. Here there is a banker for your own coin, and the tribute keeper takes "
                        "your guild's offerings, here or in the vault. The courier holds your parcels, and the "
                        "soulbinder will bind you to the hall. The porter sells travel stones that send you on, and "
                        "the pool restores body and mind twice as fast.",
}


def _lua(text: str) -> str:
    """A WARDEN_LINES line as a Lua string expression: {name} is the player, [x] a say-link."""
    import re
    out = text.replace('"', '\\"').replace("{name}", '" .. e.other:GetCleanName() .. "')
    out = re.sub(r"\[([^\]]+)\]", lambda m: '[" .. eq.say_link("' + m.group(1) + '") .. "]', out)
    return '"' + out + '"'


def _warden_script(n: Npc) -> str:
    x, y, z, _ = n.spot
    L = {k: _lua(v) for k, v in WARDEN_LINES.items()}
    return f"""{MARK}
-- {n.name}, a doorwarden at the PoK guild hall (door 64): greets whoever walks up, explains the hall.
-- The door itself keeps PCs without a guild out (doors.guild -1); the warden only talks.
-- A clicked say-link is spoken as /say, and event_say only reaches the speaker's target. The walk-up greeting comes
-- with no target, so the warden also listens nearby (proximity say) unless it is the target (then event_say answers).
function event_spawn(e)
  eq.set_proximity({x - 10}, {x + 10}, {y - 10}, {y + 10}, {z - 10}, {z + 10}, true)
end

function event_enter(e)
  local key = "greeted-" .. e.other:CharacterID()
  local last = tonumber(e.self:GetEntityVariable(key)) or 0
  if os.time() - last < 300 then
    return
  end
  e.self:SetEntityVariable(key, tostring(os.time()))
  if e.other:IsInAGuild() then
    e.self:Say({L["member"]})
  else
    e.self:Say({L["stranger"]})
  end
end

local function answer(e, targeted)
  if e.message:findi("who may enter") then
    e.self:Say({L["who may enter"]})
  elseif e.message:findi("what lies inside") then
    e.self:Say({L["what lies inside"]})
  elseif e.message:findi("the hall") or (targeted and e.message:findi("hail")) then
    e.self:Say({L["hail"]})
  end
end

function event_say(e)
  answer(e, true)
end

function event_proximity_say(e)
  if e.other:GetTarget():GetID() == e.self:GetID() then     -- no target: a null mob, its GetID() is false
    return
  end
  answer(e, false)                                            -- links only: a hail meant for someone else is not ours
end

function event_trade(e)
  local item_lib = require("items")
  item_lib.return_items(e.self, e.other, e.trade)
end
"""


def _porter_script() -> str:
    table = "\n".join(f"  [{s.item}] = {{\"{s.label}\", {s.zone_id}, {s.x}, {s.y}, {s.z}, {s.heading}}},"
                      for s in STONES)
    return f"""{MARK}
-- {PORTER.name}, the guild hall porter (vanilla's Zeflmin and #Porter in one NPC, no popup): sells one travel stone per
-- PoK stone in era. Hand one in and you go where that PoK stone lands; the guild's geode stays aligned there for a day
-- (vanilla's guild_portal-<guild> bucket), so guildmates can [travel] without a stone.
local stones = {{
{table}
}}

local function portal(e)
  return "guild_portal-" .. e.other:GuildID()
end

local function send(e, id)
  local d = stones[id]
  e.other:MovePC(d[2], d[3], d[4], d[5], d[6])
end

function event_say(e)
  if not e.other:IsInAGuild() then
    e.self:Say("I serve the guilds of this hall, friend. Find yourself a guild first.")
    return
  end
  local id = tonumber(eq.get_data(portal(e))) or 0
  if e.message:findi("travel") then
    if stones[id] then
      e.self:Say("Off you go to " .. stones[id][1] .. ". Mind your footing!")
      send(e, id)
    else
      e.self:Say("The geode is not aligned for your guild today. Buy a travel stone from me and hand it back.")
    end
  elseif e.message:findi("hail") then
    e.self:Say("Hail, " .. e.other:GetCleanName() .. "! Buy a travel stone from me and hand it back, and the geode "
      .. "will send you to that stone's place in a blink. It stays aligned for your guild until this time tomorrow.")
    if stones[id] then
      e.self:Say("Today your guild's geode points to " .. stones[id][1] .. ". Shall I [" .. eq.say_link("travel") .. "]?")
    end
  end
end

function event_trade(e)
  local item_lib = require("items")
  if e.other:IsInAGuild() then
    for id, d in pairs(stones) do
      if item_lib.check_turn_in(e.trade, {{item1 = id}}) then
        eq.set_data(portal(e), tostring(id), "86400")
        e.self:Emote("takes the stone and mutters over the geode. 'Aligned to " .. d[1] .. " for your guild. Hold on!'")
        send(e, id)
        break
      end
    end
  end
  item_lib.return_items(e.self, e.other, e.trade)
end
"""


def _soulbinder_script() -> str:
    return f"""{MARK}
-- {SOULBINDER.name}, soulbinder of the PoK guild hall: binds you where you stand.
function event_say(e)
  if e.message:findi("bind your soul") or e.message:findi("bind my soul") then
    e.self:Say("Then be bound to this hall, " .. e.other:GetCleanName() .. ". Your soul will return here should you fall.")
    e.other:SetBindPoint()
  elseif e.message:findi("hail") then
    e.self:Say("Greetings, " .. e.other:GetCleanName() .. ". When a hero falls, the soul returns to the place it was "
      .. "last bound. Shall I [" .. eq.say_link("bind your soul") .. "] to this hall?")
  end
end

function event_trade(e)
  local item_lib = require("items")
  item_lib.return_items(e.self, e.other, e.trade)
end
"""


def _healer_script() -> str:
    min_x, max_x, min_y, max_y, min_z, max_z = POOL
    return f"""{MARK}
-- The PoK guild hall's healing pool (vanilla guildhall #Healer): 2x area regen inside the pool's box, normal outside.
function event_spawn(e)
  eq.set_proximity({min_x}, {max_x}, {min_y}, {max_y}, {min_z}, {max_z})
end

function event_enter(e)
  e.other:EnableAreaRegens(2000)
  e.other:SendColoredText(0, "You are filled with new energy as you near the healing pool.")
  e.other:AddNimbusEffect(412)
end

function event_exit(e)
  e.other:DisableAreaRegens()
  e.other:SendColoredText(0, "The energy fades away as you leave the healing pool.")
  e.other:RemoveNimbusEffect(412)
end

function event_trade(e)
  local item_lib = require("items")
  item_lib.return_items(e.self, e.other, e.trade)
end
"""


GUIDE_LINES = {
    "member": "Well met, {name}. Every sworn guild keeps its treasure in the guild vault, and I keep the way there. "
              "Shall I take you to [the vault]?",
    "going": "Hold fast.",
    "stranger": "The vault opens only to those sworn to a guild, friend. Find a guild first, then come see me.",
    "vault": "The vault is safe in our keeping. When your business is done, I can [return to the hall] of the Plane "
             "of Knowledge.",
}
SENTINEL_LINES = {
    "passage": "Halt. This passage is sealed, and the vault is under guard. Your business is with the treasurers.",
    "gallery": "Eyes up, friend. The vault is watched from above. Keep to your own guild's coffers.",
}


def _guide_pok_script() -> str:
    x, y, z, heading = VAULT_ARRIVAL
    L = {k: _lua(v) for k, v in GUIDE_LINES.items()}
    return f"""{MARK}
-- {GUIDE_POK.name}, Keeper of the Vault, in the PoK door-64 hall: guild members only, [the vault] ports to the shared
-- guild vault (guildhall {VAULT_ZONE_ID}, version 0; its own script there sends them back).
function event_say(e)
  if not e.other:IsInAGuild() then
    if e.message:findi("hail") or e.message:findi("the vault") then
      e.self:Say({L["stranger"]})
    end
    return
  end
  if e.message:findi("the vault") then
    e.self:Say({L["going"]})
    e.other:MovePC({VAULT_ZONE_ID}, {x}, {y}, {z}, {heading})
  elseif e.message:findi("hail") then
    e.self:Say({L["member"]})
  end
end

function event_trade(e)
  local item_lib = require("items")
  item_lib.return_items(e.self, e.other, e.trade)
end
"""


def _guide_vault_script() -> str:
    x, y, z, heading = POK_RETURN
    L = {k: _lua(v) for k, v in GUIDE_LINES.items()}
    return f"""{MARK}
-- {GUIDE_VAULT.name} in the guild vault: [return to the hall] ports anyone here back to the PoK door-64 hall (the
-- vault has no other way out: no zone points, no Lobby portal).
function event_say(e)
  if e.message:findi("return to the hall") then
    e.self:Say({L["going"]})
    e.other:MovePC(202, {x}, {y}, {z}, {heading})
  elseif e.message:findi("hail") then
    e.self:Say({L["vault"]})
  end
end

function event_trade(e)
  local item_lib = require("items")
  item_lib.return_items(e.self, e.other, e.trade)
end
"""


def _sentinel_script() -> str:
    L = {k: _lua(v) for k, v in SENTINEL_LINES.items()}
    return f"""{MARK}
-- a vault sentinel (all six): static, immune to players and aggro (special abilities 24, 35, 49). The two in the
-- passage greet whoever walks up; the four on the gallery (z above 20) speak when someone walks onto the floor below.
function event_spawn(e)
  local x, y, z = e.self:GetX(), e.self:GetY(), e.self:GetZ()
  if z > 20 then
    local near, far = 6, 26
    if y > 0 then
      eq.set_proximity(x - 15, x + 15, y - far, y - near, -5, 12)
    else
      eq.set_proximity(x - 15, x + 15, y + near, y + far, -5, 12)
    end
  else
    eq.set_proximity(x - 10, x + 10, y - 10, y + 10, z - 10, z + 10)
  end
end

function event_enter(e)
  local key = "warned-" .. e.other:CharacterID()
  local last = tonumber(e.self:GetEntityVariable(key)) or 0
  if os.time() - last < 300 then
    return
  end
  e.self:SetEntityVariable(key, tostring(os.time()))
  if e.self:GetZ() > 20 then
    e.self:Say({L["gallery"]})
  else
    e.self:Say({L["passage"]})
  end
end
"""


# The vault's player.lua (owner bug 2026-12-02): stock quests/guildhall/player.lua calls SendToGuildHall() in version 0,
# which bounces everyone from the shared vault into their guild's own instance (none of our NPCs there), and sends the
# unguilded to the closed Guild Lobby. While on, ours replaces it (the stock file kept beside it); off puts it back.
VAULT_PLAYER = "player.lua"
VAULT_PLAYER_STOCK = "player.lua.parallax-stock"


def vault_player_script() -> str:
    x, y, z, heading = POK_RETURN
    return f"""{MARK}
-- The shared guild vault (guildhall {VAULT_ZONE_ID}, version 0) while the guild bank switch is on; the stock file waits in
-- {VAULT_PLAYER_STOCK}. Nobody is sent on to a guild's own instance: everyone stays in the one shared vault.
-- The unguilded go back to the PoK door-64 hall (the Guild Lobby is closed).
function event_connect(e)
  event_enter_zone(e)
end

function event_enter_zone(e)
  if not e.self:IsInAGuild() then
    e.self:MovePC(202, {x}, {y}, {z}, {heading})
  end
end
"""


def _write(folder: str, path: str, text: str) -> None:
    os.makedirs(folder, exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    os.chmod(path, 0o644)
    if os.geteuid() == 0:                      # era.sh runs as root; the server reads as the quests' owner
        owner = os.stat(folder)
        os.chown(path, owner.st_uid, owner.st_gid)


def _sync_vault_player(folder: str, on: bool) -> list:
    """On: the stock player.lua moved aside (once) and ours written. Off: ours removed and the stock file back."""
    path, stock = os.path.join(folder, VAULT_PLAYER), os.path.join(folder, VAULT_PLAYER_STOCK)
    current = None
    if os.path.exists(path):
        with open(path) as handle:
            current = handle.read()
    ours = current is not None and current.startswith(MARK)
    if on:
        text = vault_player_script()
        if current == text:
            return [f"in place {VAULT_PLAYER}"]
        if current is not None and not ours:
            if os.path.exists(stock):
                return [f"left alone (not ours, and {VAULT_PLAYER_STOCK} already there) {VAULT_PLAYER}"]
            os.rename(path, stock)
        _write(folder, path, text)
        return [f"installed {VAULT_PLAYER}"]
    if current is not None and not ours:
        return [f"left alone (not ours) {VAULT_PLAYER}"] if os.path.exists(stock) else []    # the stock file: off
    report = []
    if ours:
        os.remove(path)
        report.append(f"removed {VAULT_PLAYER}")
    if os.path.exists(stock):
        os.rename(stock, path)
        report.append(f"restored stock {VAULT_PLAYER}")
    return report


def scripts() -> dict:
    """quests/poknowledge/<file> -> text, written while on."""
    return {PORTER.name + ".lua": _porter_script(), SOULBINDER.name + ".lua": _soulbinder_script(),
            WARDEN_A.name + ".lua": _warden_script(WARDEN_A), WARDEN_B.name + ".lua": _warden_script(WARDEN_B),
            HEALER.name + ".lua": _healer_script(), GUIDE_POK.name + ".lua": _guide_pok_script()}


def vault_scripts() -> dict:
    """quests/guildhall/<file> -> text, written while on."""
    return {GUIDE_VAULT.name + ".lua": _guide_vault_script(), SENTINELS[0].name + ".lua": _sentinel_script()}


def sync_quests(quests: str, on: bool) -> str:
    """Our scripts while on, none of them otherwise; a file we did not write is left alone."""
    report = []
    for zone, files in (("poknowledge", scripts()), (VAULT_ZONE, vault_scripts())):
        report += _sync_folder(os.path.join(quests, zone), files, on)
    report += _sync_vault_player(os.path.join(quests, VAULT_ZONE), on)
    return "; ".join(report) or "nothing"


def _sync_folder(folder: str, files: dict, on: bool) -> list:
    report = []
    for name, text in files.items():
        path = os.path.join(folder, name)
        current = None
        if os.path.exists(path):
            with open(path) as handle:
                current = handle.read()
            if not current.startswith(MARK):
                report.append(f"left alone (not ours) {name}")
                continue
        if not on:
            if current is not None:
                os.remove(path)
                report.append(f"removed {name}")
            continue
        if current == text:
            report.append(f"in place {name}")
            continue
        _write(folder, path, text)
        report.append(f"installed {name}")
    return report


def main(argv: list | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] == ["quests"]:
        parser = argparse.ArgumentParser(prog="python3 -m parallax_eqemu.eradata.guildbank quests")
        parser.add_argument("--quests", required=True)
        parser.add_argument("--state", required=True, choices=("on", "off"))
        try:
            options = parser.parse_args(args[1:])
        except SystemExit as stop:
            return int(stop.code or 0)
        print(f"guildbank quests: {sync_quests(options.quests, options.state == 'on')}")
        return 0
    commands = {"on-sql": on_sql, "off-sql": off_sql}
    if args and args[0] in commands and len(args) == 1:
        sys.stdout.write(commands[args[0]]())
        return 0
    if len(args) == 2 and args[0] == "check-sql" and args[1] in ("on", "off"):
        sys.stdout.write(check_sql(args[1]))
        return 0
    if len(args) == 2 and args[0] == "has-engine":
        return 0 if engine_has_guildbank(args[1]) else 1
    print("usage: python3 -m parallax_eqemu.eradata.guildbank on-sql | off-sql | check-sql on|off | has-engine SHA"
          " | quests --quests DIR --state on|off", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
