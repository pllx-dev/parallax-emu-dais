#!/usr/bin/env bash
# PoP-locked checks. Run as root on the server. Exit code = number of failures.
set -u
SERVER_DIR="${SERVER_DIR:-/home/eqemu/server}"
WAIT_SECONDS="${WAIT_SECONDS:-180}"
CONFIG="$SERVER_DIR/eqemu_config.json"
DB="$(jq -r '.server.database.db' "$CONFIG")"
QUESTS="$SERVER_DIR/quests/mischiefplane"
failures=0

check() {
    local description="$1"; shift
    if "$@" >/dev/null 2>&1; then echo "PASS  $description"; else echo "FAIL  $description"; failures=$((failures + 1)); fi
}
sql() { mysql -N "$DB" -e "$1" 2>/dev/null; }
rule() { sql "select rule_value from rule_values where ruleset_id=1 and rule_name='$1'"; }
zone_pid() { pgrep -u eqemu -f "bin/zone mischiefplane" | head -1; }
zone_log() { local p; p="$(zone_pid)"; [ -n "$p" ] && ls "$SERVER_DIR"/logs/zone/mischiefplane*_"$p".log 2>/dev/null; }

for _ in $(seq 1 "$((WAIT_SECONDS / 5))"); do [ -n "$(zone_log)" ] && break; sleep 5; done
for _ in $(seq 1 "$((WAIT_SECONDS / 5))"); do
    log_file="$(zone_log)"; [ -n "$log_file" ] && grep -q "quest ordered waypoint" "$log_file" && break; sleep 5
done
log_file="$(zone_log)"

echo "== era and zone settings"
check "all client features unlocked (World:ExpansionSettings = 524287)" test "$(rule World:ExpansionSettings)" = "524287"
check "zone state saving off" test "$(rule Zone:StateSavingOnShutdown)" = "false"
check "crash reporting off" test "$(rule Analytics:CrashReporting)" = "false"
check "tutorial button off" test "$(rule World:EnableTutorialButton)" = "false"
for zone in mischiefplane poknowledge bazaar potranquility cshome; do
    check "$zone stays awake when empty" test "$(sql "select idle_when_empty from zone where short_name='$zone' and version=0")" = "0"
    check "$zone is a static zone" bash -c "jq -r '.\"web-admin\".launcher.staticZones' '$CONFIG' | tr ',' '\n' | grep -qx $zone"
done

echo "== content"
check "theatre controller spawn exists (126604)" test "$(sql "select count(*) from spawnentry se join spawn2 s on s.spawngroupID=se.spawngroupID where se.npcID=126604 and s.zone='mischiefplane'")" -ge 1
check "forest chest spawn exists (126343)" test "$(sql "select count(*) from spawnentry se join spawn2 s on s.spawngroupID=se.spawngroupID where se.npcID=126343 and s.zone='mischiefplane'")" -ge 1
check "pristine gate spawns exist" test "$(sql "select count(*) from spawnentry se join spawn2 s on s.spawngroupID=se.spawngroupID join npc_types n on n.id=se.npcID where n.name='a_pristine_gate' and s.zone='mischiefplane'")" -ge 6
check "PoM theatre_control.lua installed (paired puppets)" bash -c "md5sum '$QUESTS/theatre_control.lua' | cut -c1-10 | grep -qx b68a76e231"
check "forest chest rotation installed (script_init loads foresttreasure)" grep -q 'load_encounter("foresttreasure")' "$QUESTS/script_init.lua"
check "gate script installed" test -s "$QUESTS/a_pristine_gate.lua"

echo "== behaviour"
check "mischiefplane zone process running" test -n "$(zone_pid)"
for zone in poknowledge bazaar potranquility cshome; do
    check "$zone zone process running" pgrep -u eqemu -f "bin/zone $zone"
done
check "no restored-NPC quest skips" test "$(grep -c 'skipping quest call' "${log_file:-/dev/null}")" = "0"
check "forest chest moved the halflings" grep -q "quest ordered waypoint" "${log_file:-/dev/null}"
check "no quest errors" test "$(grep -c -i 'QuestErrors' "${log_file:-/dev/null}")" = "0"
check "no MySQL errors other than duplicate command_subsettings" test "$(grep -h 'MySQL Error' "${log_file:-/dev/null}" | grep -v -c 'command_subsettings')" = "0"

echo "== $failures failure(s)"
exit "$failures"
