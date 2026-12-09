"""Pinned versions and fixed values for the public install path. Each release asset is checked by its sha256 before
use. The private installer's settings star-import this module, so each pin has exactly one copy."""

# The Dais, the control panel every Parallax server runs in place of Spire.
DAIS_VERSION = "d51c6655"   # public Dais 1.0.4
DAIS_CHANNEL_URL = "https://github.com/pllx-dev/dais-public/releases/download"
DAIS_RELEASE = "dais-v1.0.4"
DAIS_ASSET = "dais-1.0.4-linux-amd64"
DAIS_SHA256 = "9cb776308d290f0cb8ba205de85089a0ac7d6871dc8bdd539313ad03f61ca580"
PERL_RELEASE = "vendor-eqemu-perl-5.32.1"
PERL_ASSET = "eqemu-perl-5.32.1-ubuntu24.04-x64.tar.gz"
PERL_SHA256 = "5de8dd6c0fe04caf429bfc7798b81cf248952b6098c27dd10cad0ec0d2407094"
CPANM_SHA256 = "137e8c5856e09867f6d7631d6d67a5e7778166962e29830c573cbbbab6ed2e21"  # remote/vendor/cpanm 1.7049
PERL_MODULES = [
    "Data::Dumper", "DBD::mysql@4.050", "DBI", "File::Find", "File::Path",
    "JSON", "List::Util", "Module::Refresh", "Net::Telnet", "Switch",
]
# The ToB server build every edition runs, and per template edition its template release and manifest sha256.
TOB_RELEASE = "vendor-eqemu-tob-58188e2b8"
TOB_ASSET = "parallax-58188e2b8.tar.gz"
TOB_SHA256 = "c651524be123ddd798fe560c9f4649af5ad9ea1759af43876046572b152140eb"
EDITION_TEMPLATES = {'classic-pop': ('classic-pop-v6', '04a8eb63117987e121d5da1f2db0db614395caef3a71243cdec4a8d9e0a60937'), 'parallax-ldon': ('parallax-ldon-v6', 'e7a13e24d6933cf59b0d0ecdf3699ea59f1f2e40523179618cb1a40365b37b02')}

# Loaded by `features` only while their table is missing (they start with DROP TABLE), pinned to the server's tag.
FEATURE_SQL = {
    "bot_tables_bootstrap.sql": "utils/sql/bot_tables_bootstrap.sql",
    "merc_tables_bootstrap.sql": "utils/sql/merc_tables_bootstrap.sql",
    "tool_gearup_armor_sets.sql": "utils/sql/git/optional/2020_07_20_tool_gearup_armor_sets.sql",
}
FEATURE_MODES = ("classic", "solo")

SERVER_USER = "eqemu"
SERVER_DIR = "/home/eqemu/server"
REMOTE_PACKAGE_DIR = "/opt/parallax-eqemu"
DATABASE_NAME = "peq"

POP_ZONE = "mischiefplane"
# Always-on zones: Mischief for the theatre and chest, the PoK, Bazaar and Tranquility hubs, and the GM zone.
POP_STATIC_ZONES = ["mischiefplane", "poknowledge", "bazaar", "potranquility", "cshome"]
# Boats across zones: the boat-only zones, always on only while the route ships sail (era.sh, server_config
# boat-zones). The Erudin <-> Qeynos crossing has to be up for its ships, and the Kunark sea (timorous, firiona,
# overthere) for theirs; each only while a route through it sails.
BOAT_STATIC_ZONES = ["erudsxing", "timorous", "firiona", "overthere"]
# names in the EQEmu installer's default staticZones that are no zone (its launcher slot fails every boot)
NOT_ZONES = ("freeporte",)
# Gates of Discord zones from the installer's default staticZones: no boat goes there and players can't zone in at
# these eras, so every era run (server_config boat-zones) drops them; nedaria stays.
NOT_STATIC_ZONES = ("abysmal", "natimbi")
POP_CLIENT_FEATURES = 524287

LOGIN_DIR = "/home/eqemu/login"
LOGIN_DATABASE = "login"
EQEMU_REPO = "EQEmu/EQEmu"
EQEMU_RELEASE = "v23.10.3"
EQEMU_ASSET = "eqemu-server-linux-x64.zip"
EQEMU_ASSET_SHA256 = "ca37eb4500c6df9f84c6e44322728c039da262832e5a86abc44ad07c94562042"
LOGINSERVER_SHA256 = "c6e1366b72ddf4bb80586925e92ad522f8e28b6cd8ba071901729dcbdd40f811"
# Ubuntu packages for image and install builds come from this dated snapshot (snapshot.ubuntu.com; apt --snapshot on
# those apt runs only, so a running host keeps its normal unattended security updates).
UBUNTU_SNAPSHOT = "20261204T000000Z"
LOGIN_OPCODES_SHA256 = {
    "login_opcodes.conf": "cc486e1007599b853bb215ddd2f9de41ed6b00226f1c1923645dd3b621c5226d",
    "login_opcodes_sod.conf": "5169423981acdf740fd7d376d20fd67c1349344e663b786895233f3dc4b50a54",
}
# login_accounts.id is MAX(id)+1 over the source's rows; a reserved row at FIRST_ID - 1 sets where numbering continues.
LOCAL_LOGIN_FIRST_ID = 1000
RESERVED_ACCOUNT = "_reserved_ids"
