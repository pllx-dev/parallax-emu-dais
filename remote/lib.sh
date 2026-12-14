#!/usr/bin/env bash
# Shared helpers for scripts that run on an EQEmu server as root.
SERVER_USER="${SERVER_USER:-eqemu}"
SERVER_DIR="${SERVER_DIR:-/home/eqemu/server}"
CONFIG="$SERVER_DIR/eqemu_config.json"

log() { echo "[parallax] $*"; }

server_db() { jq -r '.server.database.db' "$CONFIG"; }

# The control panel this server runs: the Dais (pllx-spire) once it is laid down, else stock Spire (.72-style
# baselines and servers not yet switched over). Its binary and its systemd unit share the name.
panel() { if [ -e "$SERVER_DIR/dais" ]; then echo dais; else echo spire; fi; }

# The panel matches any command line containing its launcher arguments, so the
# launcher is driven through a script file, never inline.
_launcher() {
    local script
    script="$(mktemp /tmp/parallax-launcher.XXXXXX)"
    printf '#!/bin/bash\ncd %s\n./%s eqemu-server:launcher %s\n' "$SERVER_DIR" "$(panel)" "$1" > "$script"
    chmod 755 "$script"
    su "$SERVER_USER" -c "$script" >/dev/null 2>&1 9<&- || true   # never hand the power lock to the game
    rm -f "$script"
}

# power-lock begin
# The Dais's power lock, <server>/pllx-power.lock: its restarts and power actions flock it, opening it read-write
# as the server user. Taken here on fd 9 without waiting and held until the calling script ends. The owner and
# 0664 are set on every run (coordinator 2026-11-11: a root:root 0644 file broke every Dais power action on .81).
# A child of a holder (era.sh run by tob_move.sh) inherits fd 9 and takes the same lock again.
power_lock_take() {
    local lock="$SERVER_DIR/pllx-power.lock"
    [ -e "$lock" ] || : > "$lock" || { echo "REFUSED: could not create $lock; nothing changed"; return 2; }
    { chown "$SERVER_USER:$(id -gn "$SERVER_USER")" "$lock" && chmod 664 "$lock"; } \
        || { echo "REFUSED: could not set $lock to $SERVER_USER 0664; nothing changed"; return 2; }
    if ! { [ -e /proc/$$/fd/9 ] && [ /proc/$$/fd/9 -ef "$lock" ]; }; then
        exec 9<"$lock"
    fi
    flock -n 9 || { echo "REFUSED: $lock is held (a Dais power action or restart countdown is under way);" \
                         "nothing changed"; return 2; }
}
# power-lock end

# eqemu-game.service (Dais 1.0.2, pllx-spire docs/parallax/systemd): the game runs in its own unit, which the Dais's
# watchdog starts once it has refreshed the launcher clone named in <server>/.dais-launcher.env. The unit is not enabled.
game_unit() { [ -e "${SYSTEMD_DIR:-/etc/systemd/system}/eqemu-game.service" ]; }

# The two keys the Dais's Stop and Start save: spire.launcher_start (its watchdog's "should the game run") and the legacy
# web-admin.launcher.isRunning, which both set false.
set_launcher_start() {
    local temporary
    temporary="$(mktemp)"
    jq ".spire.launcher_start = $1 | .\"web-admin\".launcher.isRunning = false" "$CONFIG" > "$temporary"
    replace_config "$temporary"
    rm -f "$temporary"
}

# dais-stop-contract begin
# The Dais's own stop (pllx-spire internal/eqemuserver/launcher.go stopProcessesUnlocked, a contract since pllx-spire
# 1240029d), mirrored because its CLI cannot run while our script holds pllx-power.lock (its PowerAction flocks the
# lock LOCK_NB on a new open): both keys saved first (else the watchdog restarts the unit), TERM to the server
# processes and launchers, 1 s, KILL what is left, then eqemu-game.service stopped (nothing left, so no 90 s wait for
# the world and zones that ignore SIGTERM). .dais-launcher.env is the Dais's: read, never written, here.
# tests/test_dais.py DaisStopContractTest fails if either side changes.
DAIS_STOP_GRACE_SECONDS=1
GAME_PROCESSES='world|zone|loginserver|ucs|queryserv'
_game_unit_stop() {
    local attempt
    set_launcher_start false
    pkill -TERM -u "$SERVER_USER" -x "$GAME_PROCESSES" || true
    pkill -TERM -u "$SERVER_USER" -f 'eqemu-server:launcher' || true
    sleep "$DAIS_STOP_GRACE_SECONDS"
    pkill -KILL -u "$SERVER_USER" -x "$GAME_PROCESSES" || true
    systemctl stop eqemu-game
    for attempt in $(seq 1 15); do
        pgrep -u "$SERVER_USER" -x "$GAME_PROCESSES" >/dev/null || return 0
        sleep 2
    done
    log "world or zone processes still running after stopping eqemu-game"; return 1
}
# dais-stop-contract end

launcher_stop() {
    local attempt
    if [ "$(panel)" = dais ]; then
        game_unit && { _game_unit_stop; return; }
        echo "REFUSED: this Dais server has no eqemu-game.service, and the Dais cannot stop the game while this" \
             "script holds pllx-power.lock; install the game unit (pllx-spire runbook \"Game unit and updater\")"
        return 1
    fi
    # A stop sent while the launcher is still spawning zones leaves stragglers; send it again.
    for attempt in $(seq 0 29); do
        [ $((attempt % 5)) -eq 0 ] && _launcher stop
        pgrep -u "$SERVER_USER" -x 'world|zone|loginserver|ucs|queryserv' >/dev/null || return 0
        sleep 2
    done
    log "server processes still running after stop"; return 1
}

# Replace the config with SOURCE in one rename, owned by the server user with REFERENCE's mode.
# The panel watches the config and crashes if it ever sees it unreadable (`install` leaves a root-only window).
# The official installer's log, last 60 lines, with both build credentials (DB_PASSWORD, PANEL_ADMIN_PASSWORD) masked
# by literal replacement: shown when the installer fails, since an image build discards the log (VPS smoke 8).
installer_log_tail() {
    local log="$1" line
    if [ ! -f "$log" ]; then echo "(no installer log at $log)"; return 0; fi
    echo "--- the official installer's log, last 60 lines (build credentials masked) ---"
    while IFS= read -r line || [ -n "$line" ]; do
        [ -z "${DB_PASSWORD:-}" ] || line="${line//"$DB_PASSWORD"/<db password>}"
        [ -z "${PANEL_ADMIN_PASSWORD:-}" ] || line="${line//"$PANEL_ADMIN_PASSWORD"/<panel password>}"
        printf '%s\n' "$line"
    done < <(tail -n 60 "$log")
    echo "--- end of the installer's log ---"
}

# The template's layer quest backup (layer-backup.tar.zst, checked against its manifest) into the folder audit_layer.sh's
# undo reads: through a fresh staging folder, one layer's regular files, its pair (-quests.tar, -quests.txt) and the
# -new-folders.txt template_from_live.sh packs with them (the undo removes those folders; codex-scan 2026-12-04, the
# 3-file contract), each replacing any older copy of that name (no stale file from an earlier extraction). An older
# archive without new-folders.txt stages the pair. Nothing replaced on any problem.
stage_layer_backup() {
    local archive="$1" dest="$2" staging name layer="" count=0 folders="" expected
    local pattern='^(audit-(classic-pop|parallax-ldon)-[0-9a-f]{12})-(quests\.tar|quests\.txt|new-folders\.txt)$'
    staging="$(mktemp -d)"
    if ! zstd -dc "$archive" | tar -xf - -C "$staging" --no-same-owner; then
        rm -rf "$staging"; echo "layer backup: $archive does not extract"; return 1
    fi
    for name in "$staging"/* "$staging"/.[!.]*; do
        [ -e "$name" ] || [ -L "$name" ] || continue
        name="${name##*/}"
        if ! [[ "$name" =~ $pattern ]] || [ -L "$staging/$name" ] || [ ! -f "$staging/$name" ] \
                || { [ -n "$layer" ] && [ "$layer" != "${BASH_REMATCH[1]}" ]; }; then
            rm -rf "$staging"; echo "layer backup: unexpected entry '$name' in $archive; nothing replaced"; return 1
        fi
        layer="${BASH_REMATCH[1]}"; count=$((count + 1))
        [ "${BASH_REMATCH[3]}" != new-folders.txt ] || folders="$layer-new-folders.txt"
    done
    expected=2; [ -z "$folders" ] || expected=3
    if [ "$count" != "$expected" ] || [ ! -f "$staging/$layer-quests.tar" ] \
            || [ ! -f "$staging/$layer-quests.txt" ]; then
        rm -rf "$staging"; echo "layer backup: $archive holds $count files, not one layer's pair; nothing replaced"
        return 1
    fi
    mkdir -p "$dest"
    for name in "$layer-quests.tar" "$layer-quests.txt" ${folders:+"$folders"}; do
        mv -f -T "$staging/$name" "$dest/$name" || { rm -rf "$staging"; return 1; }
    done
    rm -rf "$staging"
}

replace_config() {
    local source="$1" reference="${2:-$CONFIG}" temporary
    temporary="$(mktemp "$CONFIG.XXXXXX")"
    cat "$source" > "$temporary"
    chown "$SERVER_USER:$SERVER_USER" "$temporary"
    chmod "$(stat -c %a "$reference")" "$temporary"
    mv -f "$temporary" "$CONFIG"
}

launcher_start() {
    local clone
    set_launcher_start true
    if [ "$(panel)" = dais ] && game_unit; then
        # A panel restart no longer restarts the game: restart its unit on the clone the Dais named. Without one (fresh
        # install, or /tmp cleared at boot) the Dais's watchdog makes the clone and starts the unit, once no one holds
        # the power lock.
        # The file exists only once the Dais has made a clone: on a fresh server it is absent, and a failed sed
        # inside this assignment would end a `set -euo pipefail` caller silently (VPS smoke 3, 2026-12-04).
        clone=""
        if [ -f "$SERVER_DIR/.dais-launcher.env" ]; then
            clone="$(sed -n 's/^DAIS_LAUNCHER=//p' "$SERVER_DIR/.dais-launcher.env" | tail -1)"
        fi
        if [ -n "$clone" ] && [ -x "$clone" ]; then
            systemctl restart eqemu-game
        else
            systemctl start dais
        fi
        return
    fi
    systemctl restart "$(panel)"
}

# Lay down the Dais in place of the official installer's stock Spire (pllx-spire runbook-dais-deploy.md steps 2-8):
# ARTIFACT checked against SHA256 first (args: ARTIFACT SHA256 UNIT_DIR) (nothing changes on a mismatch), spire.disable_auto_updates on (its release
# repository is EQEmu/spire, so an auto-update would bring stock Spire back), `dais spire:migrate` as the server user,
# then UNIT_DIR's dais.service enabled, eqemu-game.service and its polkit rule laid down, stock Spire removed. Does not start it: launcher_start does.
install_dais() {
    local artifact="$1" sha256="$2" unit_dir="$3" units="${SYSTEMD_DIR:-/etc/systemd/system}" temporary
    [ "$(sha256sum "$artifact" | cut -d' ' -f1)" = "$sha256" ] \
        || { echo "REFUSED: $artifact is not the pinned Dais build ($sha256); nothing changed"; return 2; }
    cp "$artifact" "$SERVER_DIR/dais.new"
    chown "$SERVER_USER:$(id -gn "$SERVER_USER")" "$SERVER_DIR/dais.new"
    chmod 750 "$SERVER_DIR/dais.new"
    mv -f "$SERVER_DIR/dais.new" "$SERVER_DIR/dais"
    temporary="$(mktemp)"
    jq '.spire.disable_auto_updates = true' "$CONFIG" > "$temporary"
    replace_config "$temporary"
    rm -f "$temporary"
    (cd "$SERVER_DIR" && runuser -u "$SERVER_USER" -- ./dais spire:migrate) \
        || { echo "dais spire:migrate failed (the error names the table)"; return 1; }
    # a .74 rehearsal (template_install.sh NO_SERVICES=1) stops here: .74's own units and services stay as they are
    [ "${NO_SERVICES:-}" != 1 ] || return 0
    cp "$unit_dir/dais.service" "$unit_dir/eqemu-game.service" "$units/"
    chmod 644 "$units/dais.service" "$units/eqemu-game.service"
    mkdir -p "${POLKIT_DIR:-/etc/polkit-1/rules.d}"
    install -m 644 "$unit_dir/50-eqemu-game.rules" "${POLKIT_DIR:-/etc/polkit-1/rules.d}/50-eqemu-game.rules"
    systemctl disable spire >/dev/null 2>&1 || true
    rm -f "$units/spire.service" "$SERVER_DIR/spire"
    systemctl daemon-reload
    systemctl restart polkit
    systemctl enable dais   # eqemu-game stays disabled: the Dais's watchdog starts it
}

wait_for_zone_count() {
    local minimum="$1" seconds="$2" zones world
    for _ in $(seq 1 "$((seconds / 5))"); do
        [ "$(pgrep -u "$SERVER_USER" -x zone | wc -l)" -ge "$minimum" ] && return 0
        sleep 5
    done
    # A timeout says what was running (coordinator 2026-12-04, VPS smoke 3).
    zones="$(pgrep -u "$SERVER_USER" -x zone | wc -l)"
    if pgrep -u "$SERVER_USER" -x world >/dev/null; then world="world is running"; else world="world is not running"; fi
    echo "wait_for_zone_count: $zones of $minimum zone process(es) after $seconds s; $world" >&2
    return 1
}

# Players online, from the world console; prints a number or "unknown".
players_online_now() {
    local pkg="${PKG:-/opt/parallax-eqemu}" count
    # nc may exit non-zero after python already printed; keep exactly one line.
    # players = entries with a character; entries without one are named on stderr
    local reply note
    reply="$( (sleep 1; printf 'api get_client_list\r\n'; sleep 2) | timeout 6 nc 127.0.0.1 9000 || true)"
    count="$(printf '%s' "$reply" | PYTHONPATH="$pkg" python3 -c 'import sys; from parallax_emu.players import count_clients, read_build
n = count_clients(sys.stdin.read(), read_build(sys.argv[1])); print("unknown" if n is None else n)' "${SERVER_DIR:-}" 2>/dev/null || true)"
    note="$(printf '%s' "$reply" | PYTHONPATH="$pkg" python3 -c 'import sys; from parallax_emu.players import no_character_note
print(no_character_note(sys.stdin.read()))' 2>/dev/null || true)"
    [ -z "$note" ] || echo "NOTE  $note (not counted as players; the run drops them)" >&2
    echo "${count:-unknown}"
}

# Apply the PoM review's database half (content/pom-review/pom-review-changes.sql) to DB; it prints one count per
# check. Fails unless they are EXPECTED (space-separated), so a database that is not as reviewed stops the caller.
pom_review_apply() {
    local db="$1" script="$2" expected="$3" counts
    counts="$(set -o pipefail; mysql -N --batch "$db" < "$script" | cut -f2 | tr '\n' ' ')" || return 1
    counts="${counts% }"
    log "PoM review counts: $counts"
    [ "$counts" = "$expected" ] || { log "PoM review counts $counts, expected $expected"; return 1; }
}

# Preserve populated pickers. Fresh installs need only the bundled EQEmu community data.
install_door_table() (
    set -euo pipefail
    local db=$1 rows file digest
    file="${PKG:-/opt/parallax-eqemu}/remote/vendor/tool_game_objects.sql"
    digest=8e52ca59162c4b15c6c870a4275de0a696fd3ea80d2f4cd5b8aa832a14987bb1
    mysql "$db" -e "CREATE TABLE IF NOT EXISTS tool_game_objects (
        id INT NOT NULL AUTO_INCREMENT PRIMARY KEY, zoneid INT NOT NULL DEFAULT 0,
        zonesn VARCHAR(50) NOT NULL DEFAULT '', object_name VARCHAR(50) NOT NULL DEFAULT '',
        file_from VARCHAR(50), is_global TINYINT DEFAULT 0) ENGINE=InnoDB"
    rows=$(mysql -N "$db" -e 'SELECT COUNT(*) FROM tool_game_objects')
    if [[ "$rows" != 0 ]]; then
        [[ "$rows" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid #door catalog row count" >&2; return 1; }
        log "tool_game_objects already has $rows rows"
        return 0
    fi

    if [[ ! -r "$file" ]]; then
        echo "WARNING: bundled #door catalog unavailable; the object picker is empty. Installation continues." >&2
        return 0
    fi
    if ! printf '%s  %s\n' "$digest" "$file" | sha256sum --check --status; then
        echo "#door catalog SHA-256 mismatch; refusing to load it." >&2
        return 1
    fi

    # The pinned dump also drops the table. Load only its verified INSERT statements, atomically.
    {
        echo 'START TRANSACTION;'
        grep '^INSERT INTO `tool_game_objects` VALUES ' "$file" || return 1
        echo 'COMMIT;'
    } | mysql --default-character-set=utf8mb4 "$db"
)
