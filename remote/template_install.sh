#!/usr/bin/env bash
# A Parallax server from its edition's template alone, with no stock EQEmu installer under it (PLAN v2, coordinator
# approved 2026-12-04). Run as root once host_setup.sh has laid the packages, the server user and EQEmu Perl. Native
# installs and the Docker profile's first run both use it (codex-boot's shared-package contract: one verifier, seed
# only a fresh target, the install state recorded, an interrupted first run reported with how to recover, never an
# automatic delete). Nothing is downloaded: every input is staged and checked first.
#
# In order:
#   1. checks, before anything changes: the template can install alone (template.py installable, its manifest.json
#      against MANIFEST_SHA256 when given), is EDITION's, names the bundle's build and carries this pack's layer;
#      the bundle and the Dais match their sha256; the database and the server folder are fresh
#   2. the database and its user (the password on stdin)
#   3. the seed: schema.sql.zst (player, state, login, bot and merc tables' structure, the reference rows), then
#      content.sql.zst (content, system and parallax tables at the pack's layer)
#   4. the files: bin/, patches and opcodes from the bundle (real files, bin/ against its SHA256SUMS), the stock
#      login opcodes from remote/login/ under their pins, quests, maps, the layer's quest backup, PARALLAX_BUILD
#   5. the configs from remote/skeleton (0600, the password on stdin), then names, address and login servers
#   6. #door's table, the Dais (spire:migrate), the edition and the pack recorded; the game started
# The era run and verify come after, from the caller (cli.py), as for every install.
#
# State: $SERVER_DIR/PARALLAX_INSTALL, one line per step reached: "template <name> <manifest sha256>", "seeding",
# "seeded", "installed". A rerun continues after the seed; it never loads the database twice.
# Env: EDITION, TEMPLATE (the staged folder), MANIFEST_SHA256 (the pin; empty for a local copy already checked),
#      BUNDLE, BUNDLE_SHA, DAIS_SHA256 ($PKG/artifacts/dais), SERVER_LONG_NAME, SERVER_SHORT_NAME, SERVER_ADDRESS,
#      SHARED_LOGIN (empty: none), DB_PASSWORD, DB_NAME (default peq), DB_USER (default eqemu), PACK_JSON (default the
#      package's pack); NO_SERVICES (1: a .74 rehearsal beside .74's own server: the Dais binary and its tables, but
#      no unit, polkit rule or systemctl call, and nothing started; its own DB_NAME, DB_USER and SERVER_DIR);
#      CHECK_BEFORE_ERA (1: the caller will run the era even on an already installed database);
#      SWITCHES_JSON (optional: a live server's switches, `python3 -m parallax_emu.switches export`, applied instead of
#      the edition's defaults in SWITCH_DEFAULTS, default the package's content/era/switch-defaults.json);
#      PKG, LIB, SERVER_DIR, SERVER_USER, SYSTEMD_DIR, POLKIT_DIR.
# Exit: 0 installed and started (or already installed); 2 refused, nothing changed; 4 an earlier run stopped while
#       loading the database: nothing changed, the recovery is printed; 1 failed after the change began (the state
#       says where; rerun once the cause is fixed).
set -Eeuo pipefail
# shellcheck disable=SC2154  # rc is assigned inside the trap
trap 'rc=$?; echo "[parallax] FAILED at template_install.sh line $LINENO: $BASH_COMMAND (exit $rc)" >&2' ERR
PKG="${PKG:-/opt/parallax-eqemu}"
# shellcheck source=remote/lib.sh
. "${LIB:-$PKG/remote/lib.sh}"
export LC_ALL=C.UTF-8
DB_NAME="${DB_NAME:-peq}"
DB_USER="${DB_USER:-eqemu}"
NO_SERVICES="${NO_SERVICES:-}"
PACK_JSON="${PACK_JSON:-$PKG/content/era/pack.json}"
STATE_FILE="$SERVER_DIR/PARALLAX_INSTALL"
OPCODE_FILES="opcodes.conf mail_opcodes.conf login_opcodes_tob.conf"
py() { PYTHONPATH="$PKG" PYTHONDONTWRITEBYTECODE=1 python3 "$@"; }

check_carried() { py -m parallax_eqemu.template check-carried "$TEMPLATE" "$DB_NAME"; }

# Templates carry the effective AA setting but omit the source server's own record.
record_template_throne() {
    local recorded
    recorded="$(mysql -N "$DB_NAME" -e "SELECT throne FROM parallax_server WHERE id = 1")"
    case "$recorded" in
        0|1) return 0 ;;
        NULL)
            mysql "$DB_NAME" -e "UPDATE parallax_server SET throne = (
                SELECT enabled FROM aa_ability WHERE id = 511 AND enabled IN (0, 1)
            ) WHERE id = 1 AND throne IS NULL"
            recorded="$(mysql -N "$DB_NAME" -e "SELECT throne FROM parallax_server WHERE id = 1")"
            [[ "$recorded" = 0 || "$recorded" = 1 ]] && return 0
            ;;
    esac
    echo "Cannot initialize the Throne of Heroes record: need server row 1 and AA 511 enabled at 0 or 1" >&2
    return 1
}

refuse() { echo "REFUSED: $*; nothing changed"; exit 2; }

# 1. checks --------------------------------------------------------------------------------------------------------
case "${EDITION:-}" in classic-pop|parallax-ldon) ;; *) refuse "EDITION '${EDITION:-}' (classic-pop or parallax-ldon)" ;; esac
[[ "$DB_NAME" =~ ^[A-Za-z0-9_]+$ ]] || refuse "database name '$DB_NAME'"
[[ "$DB_USER" =~ ^[A-Za-z0-9_]{1,32}$ ]] || refuse "database user '$DB_USER'"
case "$NO_SERVICES" in ""|1) ;; *) refuse "NO_SERVICES '$NO_SERVICES' (empty or 1)" ;; esac
export NO_SERVICES
[ -n "${DB_PASSWORD:-}" ] || refuse "DB_PASSWORD is not set"
[ -d "${TEMPLATE:-}" ] || refuse "no template folder '${TEMPLATE:-}'"
pin=()
[ -z "${MANIFEST_SHA256:-}" ] || pin=(--manifest-sha256 "$MANIFEST_SHA256")
if ! problems="$(py -m parallax_eqemu.template installable "$TEMPLATE" "${pin[@]}")"; then
    refuse "the template cannot install on its own: $(echo "$problems" | paste -sd ';' | sed 's/;/; /g')"
fi
manifest_sha="$(sha256sum "$TEMPLATE/manifest.json" | cut -d' ' -f1)"
name="$(jq -r .name "$TEMPLATE/manifest.json")"
[[ "$name" =~ ^[a-z0-9][a-z0-9.-]*$ ]] || refuse "template name '$name'"
template_edition="$(jq -r .edition "$TEMPLATE/manifest.json")"
[ "$template_edition" = "$EDITION" ] || refuse "$name is a $template_edition template, not $EDITION"
template_build="$(jq -r .build "$TEMPLATE/manifest.json")"
[ "$template_build" = "${BUNDLE_SHA:-}" ] || refuse "$name needs build $template_build, the bundle is ${BUNDLE_SHA:-unset}"
if [ ! -f "${BUNDLE:-}" ] || [ "$(sha256sum "$BUNDLE" | cut -d' ' -f1)" != "$BUNDLE_SHA" ]; then
    refuse "the bundle '${BUNDLE:-}' is not sha256 $BUNDLE_SHA"
fi
[ "$(sha256sum "$PKG/artifacts/dais" 2>/dev/null | cut -d' ' -f1)" = "${DAIS_SHA256:-}" ] \
    || refuse "$PKG/artifacts/dais is not the pinned Dais build (${DAIS_SHA256:-unset})"
# The template must hold the pack this package applies (its recorded layer is the pack's): an install never patches
# a database up to the pack (no layer undo, no catch-up steps); an older template is produced again instead.
carried="$(py -m parallax_eqemu.template carried-pack "$TEMPLATE" "$PACK_JSON")"
pack="$(jq -r .version "$PACK_JSON")"
[ -n "$carried" ] || refuse "$name does not carry $pack (its layer is not the pack's); produce a template from a \
server on $pack"
[[ "$carried" =~ ^[a-z0-9.-]+$ ]] || refuse "pack version '$carried'"
# The edition's switches (coordinator DECISIONS 2026-12-05): its designed defaults from the pack, or a live server's
# export to clone it; set on the new record before the first era run, which builds the content they switch.
switch_from=()
[ -z "${SWITCHES_JSON:-}" ] || switch_from=(--from "$SWITCHES_JSON")
if ! switch_sql="$(py -m parallax_emu.switches sql --edition "$EDITION" \
        --defaults "${SWITCH_DEFAULTS:-$PKG/content/era/switch-defaults.json}" "${switch_from[@]}" 2>&1)"; then
    refuse "the switches: $switch_sql"
fi

tables() { mysql -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = '$DB_NAME'"; }
state_has() { [ -f "$STATE_FILE" ] && grep -qxF "$1" "$STATE_FILE"; }
if [ -f "$STATE_FILE" ]; then
    recorded="$(head -1 "$STATE_FILE")"
    [ "$recorded" = "template $name $manifest_sha" ] \
        || refuse "this server was installed from '${recorded#template }', not $name $manifest_sha"
    if state_has seeded && { ! state_has installed || [ "${CHECK_BEFORE_ERA:-}" = 1 ]; }; then
        check_carried
    fi
    if state_has installed; then
        record_template_throne
        echo "already installed from $name"
        exit 0
    fi
    if state_has seeding && ! state_has seeded; then
        echo "An earlier run stopped while loading the database $DB_NAME from $name: it may be partial."
        echo "Nothing changed and nothing deleted. To start again, once you have checked nothing in it is needed:"
        echo "  mysql -e 'DROP DATABASE \`$DB_NAME\`' && rm $STATE_FILE $CONFIG $SERVER_DIR/login.json"
        echo "then run the install again."
        exit 4
    fi
else
    [ ! -e "$CONFIG" ] || refuse "$CONFIG exists: not a fresh target (convert takes an existing server)"
    count="$(tables)"
    [ "$count" = 0 ] || refuse "database $DB_NAME already has $count tables: not a fresh target (convert takes an \
existing server)"
    install -d -o "$SERVER_USER" -g "$(id -gn "$SERVER_USER")" "$SERVER_DIR"
    echo "template $name $manifest_sha" > "$STATE_FILE"
fi
log "installing $EDITION from $name ($carried, build ${BUNDLE_SHA:0:12}) into $SERVER_DIR"

# 2. the database and its user -------------------------------------------------------------------------------------
log "database $DB_NAME and its user"
mysql <<SQL
CREATE DATABASE IF NOT EXISTS \`$DB_NAME\`;
CREATE USER IF NOT EXISTS '$DB_USER'@'localhost' IDENTIFIED BY '${DB_PASSWORD}';
CREATE USER IF NOT EXISTS '$DB_USER'@'127.0.0.1' IDENTIFIED BY '${DB_PASSWORD}';
ALTER USER '$DB_USER'@'localhost' IDENTIFIED BY '${DB_PASSWORD}';
ALTER USER '$DB_USER'@'127.0.0.1' IDENTIFIED BY '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON \`$DB_NAME\`.* TO '$DB_USER'@'localhost';
GRANT ALL PRIVILEGES ON \`$DB_NAME\`.* TO '$DB_USER'@'127.0.0.1';
FLUSH PRIVILEGES;
SQL

# 3. the seed, once -------------------------------------------------------------------------------------------------
if ! state_has seeded; then
    echo seeding >> "$STATE_FILE"
    log "the schema (structure and reference rows), then the content at $carried"
    zstd -dc "$TEMPLATE/schema.sql.zst" | mysql --skip-force "$DB_NAME"
    zstd -dc "$TEMPLATE/content.sql.zst" | mysql --skip-force "$DB_NAME"
    check_carried
    echo seeded >> "$STATE_FILE"
fi

# 4. the files -------------------------------------------------------------------------------------------------------
log "the build ${BUNDLE_SHA:0:12}: bin/, patches and opcodes as real files"
for folder in bin assets assets/opcodes assets/patches maps mods quests shared logs parallax-backups; do
    install -d -o "$SERVER_USER" -g "$(id -gn "$SERVER_USER")" "$SERVER_DIR/$folder"
done
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar -xzf "$BUNDLE" -C "$work" --no-same-owner
build="$(find "$work" -mindepth 1 -maxdepth 1 -type d | head -1)"
if [ ! -f "$build/SHA256SUMS" ] || [ ! -d "$build/patches" ] || [ ! -d "$build/opcodes" ]; then
    echo "the bundle's layout is not a ToB build's"; exit 1
fi
(cd "$build" && sha256sum -c --quiet SHA256SUMS) || { echo "the bundle's bin/ does not match its SHA256SUMS"; exit 1; }
install -m 755 "$build"/bin/* "$SERVER_DIR/bin/"
(cd "$SERVER_DIR" && sha256sum -c --quiet "$build/SHA256SUMS") || { echo "installed bin/ fails SHA256SUMS"; exit 1; }
for file in "$build"/patches/*.conf; do
    rm -f "$SERVER_DIR/assets/patches/${file##*/}"
    install -m 644 "$file" "$SERVER_DIR/assets/patches/"
done
for opcodes in $OPCODE_FILES; do
    rm -f "$SERVER_DIR/assets/opcodes/$opcodes"
    install -m 644 "$build/opcodes/$opcodes" "$SERVER_DIR/assets/opcodes/"
done
# the two stock login opcode files the official installer linked from its v23.10.3 checkout, from the repo
py -c 'from parallax_emu import pins as settings
for name, digest in sorted(settings.LOGIN_OPCODES_SHA256.items()): print(f"{digest}  {name}")' > "$work/login.sums"
(cd "$PKG/remote/login" && sha256sum -c --quiet "$work/login.sums") \
    || { echo "remote/login's opcode files do not match settings.LOGIN_OPCODES_SHA256"; exit 1; }
while read -r _ opcodes; do
    rm -f "$SERVER_DIR/assets/opcodes/$opcodes"
    install -m 644 "$PKG/remote/login/$opcodes" "$SERVER_DIR/assets/opcodes/"
done < "$work/login.sums"

log "quests and maps from $name"
rm -rf "$SERVER_DIR/quests" "$SERVER_DIR/maps"
mkdir -p "$SERVER_DIR/quests" "$SERVER_DIR/maps"
zstd -dc "$TEMPLATE/quests.tar.zst" | tar -xf - -C "$SERVER_DIR/quests" --no-same-owner
zstd -dc "$TEMPLATE/maps.tar.zst" | tar -xf - -C "$SERVER_DIR/maps" --no-same-owner
ln -sfn quests/lua_modules "$SERVER_DIR/lua_modules"
ln -sfn quests/plugins "$SERVER_DIR/plugins"
stage_layer_backup "$TEMPLATE/layer-backup.tar.zst" "$SERVER_DIR/parallax-backups"
echo "$BUNDLE_SHA" > "$SERVER_DIR/PARALLAX_BUILD"
chown -R "$SERVER_USER:$(id -gn "$SERVER_USER")" "$SERVER_DIR/bin" "$SERVER_DIR/assets" "$SERVER_DIR/quests" \
    "$SERVER_DIR/maps" "$SERVER_DIR/parallax-backups" "$SERVER_DIR/PARALLAX_BUILD"
chown -h "$SERVER_USER:$(id -gn "$SERVER_USER")" "$SERVER_DIR/lua_modules" "$SERVER_DIR/plugins"

# 5. the configs ----------------------------------------------------------------------------------------------------
log "config: from the skeleton; own login server (plus the shared one when set), private console, names"
as_user() { runuser -u "$SERVER_USER" -- env -i PATH=/usr/bin:/bin PYTHONPATH="$PKG" PYTHONDONTWRITEBYTECODE=1 "$@"; }
if [ ! -e "$CONFIG" ]; then
    printf '%s' "$DB_PASSWORD" | as_user python3 -m parallax_eqemu.server_config fresh --file "$CONFIG" \
        --skeleton "$PKG/remote/skeleton/eqemu_config.json" --database "$DB_NAME" --user "$DB_USER"
fi
if [ ! -e "$SERVER_DIR/login.json" ]; then
    printf '%s' "$DB_PASSWORD" | as_user python3 -m parallax_emu.login local-config --file "$SERVER_DIR/login.json" \
        --database "$DB_NAME" --user "$DB_USER"
fi
as_user python3 -m parallax_eqemu.server_config base --file "$CONFIG" --long-name "$SERVER_LONG_NAME" \
    --short-name "$SERVER_SHORT_NAME" --address "$SERVER_ADDRESS" --shared-login "${SHARED_LOGIN:-}"
as_user python3 -m parallax_eqemu.server_config pop --file "$CONFIG"
if [ -n "${SHARED_LOGIN:-}" ]; then
    # Own login ids start at 1000 so they never meet the shared login's (spec 2026-10-12).
    py -m parallax_emu.login reserved-sql --first-id 1000 --only-if-empty | mysql "$DB_NAME"
fi

# 6. the Dais, the record, the start --------------------------------------------------------------------------------
install_door_table "$DB_NAME"
log "the Dais"
install_dais "$PKG/artifacts/dais" "$DAIS_SHA256" "$PKG/remote/systemd"
EDITION="$EDITION" bash "$PKG/remote/record.sh"
record_template_throne
mysql "$DB_NAME" -e "UPDATE parallax_server SET pack_version = '$carried', hardening_version = '$carried' WHERE id = 1"
log "switches: ${SWITCHES_JSON:-the defaults for $EDITION}"
mysql "$DB_NAME" -e "$switch_sql"
if [ -z "${SWITCHES_JSON:-}" ] && [ "${GUILD_HALL_DEFAULT:-off}" = on ]; then
    mysql "$DB_NAME" -e "UPDATE parallax_server SET guildbank=1, banners=1 WHERE id=1;
        DELETE FROM parallax_switch_registry WHERE id='banners' AND kind='step'"
fi
echo installed >> "$STATE_FILE"
if [ "$NO_SERVICES" = 1 ]; then
    set_launcher_start false
    log "installed $EDITION from $name (a rehearsal: nothing started)"
    exit 0
fi
log "installed $EDITION from $name; starting the game"
launcher_start
wait_for_zone_count 1 300 || { log "no zone process after 300 s (see $SERVER_DIR/logs and the Dais's log)"; exit 1; }
log "template install done"
