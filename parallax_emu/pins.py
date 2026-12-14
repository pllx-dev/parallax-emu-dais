"""Pinned versions and fixed values for the public install path. Each release asset is checked by its sha256 before
use. The private installer's settings star-import this module, so each pin has exactly one copy."""

# The Dais, the control panel every Parallax server runs in place of Spire.
DAIS_VERSION = "b84deadb"   # Dais 1.0.8
DAIS_CHANNEL_URL = "https://github.com/pllx-dev/dais-public/releases/download"
DAIS_RELEASE = "dais-v1.0.8"
DAIS_ASSET = "dais-1.0.8-linux-amd64"
DAIS_SHA256 = "6a197eea1eb5e519b39a1fd268096d7534e36a6038162d0d2c53346815d9749b"
PERL_RELEASE = "vendor-eqemu-perl-5.32.1"
PERL_ASSET = "eqemu-perl-5.32.1-ubuntu24.04-x64.tar.gz"
PERL_SHA256 = "5de8dd6c0fe04caf429bfc7798b81cf248952b6098c27dd10cad0ec0d2407094"
CPANM_SHA256 = "137e8c5856e09867f6d7631d6d67a5e7778166962e29830c573cbbbab6ed2e21"  # remote/vendor/cpanm 1.7049
PERL_MODULES = [
    "Data::Dumper", "DBD::mysql@4.050", "DBI", "File::Find", "File::Path",
    "JSON", "List::Util", "Module::Refresh", "Net::Telnet", "Switch",
]
# The ToB server build every edition runs, and per template edition its template release and manifest sha256.
TOB_RELEASE = "vendor-eqemu-tob-971d4ca23"
TOB_ASSET = "parallax-971d4ca23.tar.gz"
TOB_SHA256 = "8efd016917ee25858f9936b50ae952f99aaf51e7871e456155bdd9f4ad370639"
# Engine builds the pinned template manifests were made on. 971d4ca23 differs from f0cd101a3 only in Mercs and world
# client-list code (no schema or data change), so the v8 templates stay valid and are accepted here.
TEMPLATE_BUILDS = ("9886996ab1ec10b7fdb3f3edf50f40e6cfc5ec4792b3db411b872b8c171fb638",)
EDITION_TEMPLATES = {'classic-pop': ('classic-pop-v8', '4f5d274df4b60680107ade838abed0db3accbc3f28ea619826035b9ce3b54221'), 'parallax-ldon': ('parallax-ldon-v8', '236cd2a5f03369ec0b4cdbdca0a74f2147f2e36f560ba9a3be809cd230f51626')}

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
