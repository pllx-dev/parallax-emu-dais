#!/usr/bin/env bash
# Checks that an EQEmu install and its panel (the Dais, or stock Spire on .72-style baselines) are healthy. Run as root on the server.
# Exit code is the number of failed checks.
set -u

SERVER_DIR="${SERVER_DIR:-/home/eqemu/server}"
CONFIG="$SERVER_DIR/eqemu_config.json"
WAIT_SECONDS="${WAIT_SECONDS:-180}"
failures=0
panel=spire; [ -e "$SERVER_DIR/dais" ] && panel=dais

check() {
    local description="$1"; shift
    if "$@" >/dev/null 2>&1; then
        echo "PASS  $description"
    else
        echo "FAIL  $description"
        failures=$((failures + 1))
    fi
}

config_value() { jq -r "$1" "$CONFIG"; }

# stdin: `sudo -l -U eqemu`. OK when every passwordless grant is exactly registry phase 2's one rule (coordinator
# GO (A) 2026-11-18: eqemu may run the root-owned parallax-switch, nothing else, no arguments in the rule).
eqemu_sudo_ok() {
    ! grep NOPASSWD | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' \
        | grep -qvxF '(root) NOPASSWD: /opt/parallax-eqemu/bin/parallax-switch'
}

zone_count() { pgrep -u eqemu -x zone | wc -l; }

world_log_has() {
    local log
    log=$(ls -t "$SERVER_DIR"/logs/world_*.log 2>/dev/null | head -1)
    [ -n "$log" ] && grep -q "$1" "$log"
}

console_lists_zones() {
    (sleep 1; printf 'api get_zone_list\r\n'; sleep 2) | timeout 6 nc 127.0.0.1 9000 | grep -q zone_os_pid
}

# Wait for the panel's launcher to bring the server up (zones, login, and a world console that answers) before judging it.
for _ in $(seq 1 "$((WAIT_SECONDS / 5))"); do
    [ "$(zone_count)" -ge 1 ] && world_log_has "Connected to Loginserver" && console_lists_zones && break
    sleep 5
done

min_zones=$(config_value '."web-admin".launcher.minZoneProcesses')

echo "== config"
check "world.loginserver1 points at the local login server" \
    test "$(config_value '.server.world.loginserver1.host')" = "127.0.0.1"
check "no legacy world.loginserver block (the panel drops it)" \
    test "$(config_value '.server.world.loginserver')" = "null"
check "world console (telnet) enabled on 127.0.0.1:9000" \
    test "$(config_value '.server.world.telnet | "\(.enabled) \(.ip):\(.port)"')" = "true 127.0.0.1:9000"
check "world servertalk (tcp) on 9001" \
    test "$(config_value '.server.world.tcp.port')" = "9001"
check "world.key is not the sample value" \
    test "$(config_value '.server.world.key')" != "somerandomlongstringofcharacters"
# Not a public address: a LAN, a tailnet (100.64.0.0/10, the Docker profile on a VPS) or loopback (a local-only
# Docker profile) address (VPS smoke 4, 2026-12-04).
check "world.address is a private address (LAN, tailnet or loopback)" \
    bash -c "[[ '$(config_value '.server.world.address')' =~ ^(10|127|192\.168|172\.(1[6-9]|2[0-9]|3[01])|100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7]))\. ]]"
check "$panel launcher owns the processes (spire.launcher_start)" \
    test "$(config_value '.spire.launcher_start')" = "true"
check "launcher runs the login server" \
    test "$(config_value '."web-admin".launcher.runLoginserver')" = "true"
check "queryserv uses the game database host" \
    test "$(config_value '.server.qsdatabase.host')" = "$(config_value '.server.database.host')"
check "eqemu has no passwordless sudo but the parallax-switch rule (the panel and quests run as eqemu)" \
    bash -c "$(declare -f eqemu_sudo_ok); sudo -l -U eqemu 2>/dev/null | eqemu_sudo_ok"
check "chat server (UCS) host is the server's LAN address" \
    test "$(config_value '.server.ucs.host')" = "$(config_value '.server.world.address')"
check "bin/ holds the server binaries the panel launches" \
    test -x "$SERVER_DIR/bin/world"
check "tools convert and backup need are installed (zstd, jq, nc)" \
    bash -c "command -v zstd && command -v jq && command -v nc"

echo "== services"
check "mariadb active" systemctl is-active --quiet mariadb
check "$panel active and enabled" bash -c "systemctl is-active --quiet $panel && systemctl is-enabled --quiet $panel"
if [ "$panel" = dais ]; then
    # Required (coordinator 2026-11-11): the Dais's release repository is EQEmu/spire; an auto-update brings stock Spire back.
    check "the Dais never auto-updates (spire.disable_auto_updates)" jq -e '.spire.disable_auto_updates == true' "$CONFIG"
    check "stock Spire is gone (no spire binary, no spire.service)" \
        bash -c "! test -e $SERVER_DIR/spire && ! test -e /etc/systemd/system/spire.service"
    # Dais 1.0.2: the game in its own unit (a panel restart or update leaves players on), started by the Dais's watchdog
    check "the game runs in eqemu-game.service (active; static, not enabled)" \
        bash -c "systemctl is-active --quiet eqemu-game && test \"\$(systemctl is-enabled eqemu-game)\" != enabled"
fi
check "$panel HTTP answers on :3000" curl -fsS -o /dev/null http://127.0.0.1:3000/
check "$panel launcher process running" pgrep -u eqemu -f "eqemu-server:launcher start"
for process in loginserver world ucs queryserv; do
    check "$process running" pgrep -u eqemu -x "$process"
done
check "at least $min_zones zone processes running" test "$(zone_count)" -ge "$min_zones"

echo "== wiring"
check "login server listening for RoF2 (udp 5999)" bash -c "ss -lnu | grep -q ':5999 '"
check "world connected to the local login server" world_log_has "Connected to Loginserver \[127.0.0.1:5998\]"
check "world console answers the panel's zone-list query" console_lists_zones
check "world registered in login_world_servers" \
    bash -c "mysql -N -e \"select 1 from login_world_servers where short_name='$(config_value '.server.world.shortname')'\" '$(config_value '.server.database.db')' | grep -q 1"

echo "== features (solo/classic switches)"
db="$(config_value '.server.database.db')"
mode="$(cat /home/eqemu/parallax-features 2>/dev/null)"
mercs=false spawn_limit=0; [ "$mode" = solo ] && mercs=true spawn_limit=71
rule() { mysql -N "$db" -e "select rule_value from rule_values where ruleset_id=1 and rule_name='$1'" 2>/dev/null; }
check "feature mode recorded (set with: parallax-eqemu features)" bash -c "[[ '$mode' =~ ^(solo|classic)$ ]]"
for table in bot_data merc_types tool_gearup_armor_sets tool_game_objects; do
    check "$table table installed" test "$(mysql -N "$db" -e "select count(*) from information_schema.tables where table_schema='$db' and table_name='$table'")" = 1
done
check "crash reporting off (Analytics:CrashReporting = false)" test "$(rule Analytics:CrashReporting)" = "false"
check "tutorial button off (World:EnableTutorialButton = false)" test "$(rule World:EnableTutorialButton)" = "false"
if ! door_rows=$(mysql -N "$db" -e "select count(*) from tool_game_objects"); then
    check "read #door catalog" false
elif [[ "$door_rows" = 0 ]]; then
    echo "WARN  #door object picker is empty"
else
    check "#door catalog rows ($door_rows)" test "$door_rows" -gt 0
fi
check "Bots:SpawnLimit = $spawn_limit ($mode)" test "$(rule Bots:SpawnLimit)" = "$spawn_limit"
check "Mercs:AllowMercs = $mercs ($mode)" test "$(rule Mercs:AllowMercs)" = "$mercs"

echo "== $failures failure(s)"
exit "$failures"
