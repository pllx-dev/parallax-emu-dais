#!/usr/bin/env bash
# Keep players out while a server is swapped (coordinator 2026-11-11, after the v9 rollout's .73 stop): from before the
# audit layer's undo until verify and the boot sweep pass, and after a stopped run until R2 verifies.
# MODE=lock|unlock|status. EQEmu's world lock turns away every login below GM:MinStatusToBypassLockedServer
# (world/login_server.cpp:74; world/console.cpp:526 ConsoleLock). The console lock is held in memory only, and a world
# restart (era.sh stops and starts the launcher) reads server.world.locked from eqemu_config.json again, so lock sets
# both. The config value before the lock is kept in $SERVER_DIR/.parallax-world-lock.json; unlock puts it back.
# Exit: 0 done, 1 the running world did not confirm (the config half stays: never less locked on a failure), 2 bad MODE.
set -uo pipefail
PKG="${PKG:-/opt/parallax-eqemu}"
# shellcheck source=remote/lib.sh
. "${LIB:-$PKG/remote/lib.sh}"
MARKER="$SERVER_DIR/.parallax-world-lock.json"

world_running() { pgrep -u "$SERVER_USER" -x world >/dev/null; }

# One console command through world's localhost console (localhost is admin: common/net/console_server_connection.cpp:29)
console() { (sleep 1; printf '%s\r\n' "$1"; sleep 2) | timeout 6 nc 127.0.0.1 9000 2>/dev/null || true; }

set_config() {  # a jq filter applied to the config, replaced in one rename
    local temporary
    temporary="$(mktemp)"
    jq "$@" "$CONFIG" > "$temporary" || { rm -f "$temporary"; log "could not edit $CONFIG"; return 1; }
    replace_config "$temporary"
    rm -f "$temporary"
}

case "${MODE:-}" in
    lock)
        if [ ! -f "$MARKER" ]; then      # a second lock keeps the value from before the first
            jq --arg since "$(date -Is)" '{previous: (.server.world.locked // null), since: $since}' "$CONFIG" \
                > "$MARKER" || exit 1
        fi
        set_config '.server.world.locked = "true"' || exit 1
        if world_running; then
            reply="$(console lock)"
            if ! grep -q "World locked" <<<"$reply"; then
                log "the running world did not confirm the lock (config is locked): ${reply:0:200}"
                exit 1
            fi
            echo "world locked (config and the running world)"
        else
            echo "world locked (config; world not running)"
        fi
        ;;
    unlock)
        if [ ! -f "$MARKER" ]; then
            echo "not locked by parallax; nothing changed (config locked: $(jq -c '.server.world.locked' "$CONFIG"))"
            exit 0
        fi
        previous="$(jq -c '.previous' "$MARKER")"
        if [ "$previous" = null ]; then
            set_config 'del(.server.world.locked)' || exit 1
        else
            set_config --argjson previous "$previous" '.server.world.locked = $previous' || exit 1
        fi
        if world_running; then
            reply="$(console unlock)"
            if ! grep -q "World unlocked" <<<"$reply"; then
                log "the running world did not confirm the unlock (config restored): ${reply:0:200}"
                exit 1
            fi
        fi
        rm -f "$MARKER"
        echo "world unlocked (config locked: $(jq -c '.server.world.locked' "$CONFIG"), as before the lock)"
        ;;
    status)
        echo "config locked: $(jq -c '.server.world.locked' "$CONFIG")"
        if [ -f "$MARKER" ]; then echo "locked by parallax since $(jq -r '.since' "$MARKER")"
        else echo "not locked by parallax"; fi
        ;;
    *)
        echo "MODE must be lock, unlock or status"
        exit 2
        ;;
esac
