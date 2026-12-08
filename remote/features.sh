#!/usr/bin/env bash
# Install the bot, merc and #gearup tables if missing, then set the solo/classic switches.
# Run as root with env MODE=solo|classic. Safe to run again. Changes nothing unless every check passes.
set -euo pipefail
PKG="${PKG:-/opt/parallax-eqemu}"
# shellcheck source=remote/lib.sh
. "$PKG/remote/lib.sh"
ARTIFACTS="${ARTIFACTS:-$PKG/artifacts}"
MARKER="${MARKER:-/home/$SERVER_USER/parallax-features}"
db="$(server_db)"

# world turns Bots:Enabled back on at boot whenever bot tables exist, so the bot switch is the
# creation and spawn limits (EQEmu defaults when on, 0 when off). Mercs:AllowMercs is respected.
case "${MODE:-}" in
    solo) mercs=true spawn_limit=71 creation_limit=150 ;;
    classic) mercs=false spawn_limit=0 creation_limit=0 ;;
    *) echo "MODE must be solo or classic, not '${MODE:-}'"; exit 2 ;;
esac

table_exists() {
    test "$(mysql -N "$db" -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$db' AND table_name='$1'")" = 1
}

# EQEmu's bootstrap files start with DROP TABLE, so each runs only while its sentinel table is missing.
declare -a bootstrap=()
for pair in bot_data:bot_tables_bootstrap.sql merc_types:merc_tables_bootstrap.sql \
            tool_gearup_armor_sets:tool_gearup_armor_sets.sql; do
    table="${pair%%:*}" file="${pair#*:}"
    table_exists "$table" && continue
    if [ ! -s "$ARTIFACTS/$file" ]; then
        echo "$table is missing and $ARTIFACTS/$file was not staged; nothing changed"; exit 1
    fi
    bootstrap+=("$file")
done
if [[ " ${bootstrap[*]-} " == *" merc_tables_bootstrap.sql "* ]] && table_exists mercs \
    && [ "$(mysql -N "$db" -e "SELECT COUNT(*) FROM mercs")" != 0 ]; then
    echo "players have hired mercenaries but the merc tables are incomplete; the bootstrap would drop them; nothing changed"
    exit 1
fi

for file in "${bootstrap[@]}"; do
    log "load $file"
    mysql "$db" < "$ARTIFACTS/$file"
done

log "features: $MODE (Bots:SpawnLimit=$spawn_limit, Bots:CreationLimit=$creation_limit, Mercs:AllowMercs=$mercs)"
mysql "$db" -e "INSERT INTO rule_values (ruleset_id, rule_name, rule_value, notes) VALUES
  (1, 'Bots:Enabled', 'true', 'parallax-eqemu: always on while bot tables exist; see Bots:SpawnLimit'),
  (1, 'Bots:SpawnLimit', '$spawn_limit', 'parallax-eqemu: features $MODE'),
  (1, 'Bots:CreationLimit', '$creation_limit', 'parallax-eqemu: features $MODE'),
  (1, 'Mercs:AllowMercs', '$mercs', 'parallax-eqemu: features $MODE')
ON DUPLICATE KEY UPDATE rule_value = VALUES(rule_value), notes = VALUES(notes)"

if [ "${#bootstrap[@]}" -gt 0 ]; then
    # Brings the bootstrapped bot tables up to this engine's schema.
    su "$SERVER_USER" -c "cd $SERVER_DIR && ./bin/world database:updates --skip-backup" >/dev/null 2>&1 || true
fi
if table_exists parallax_server; then
    mysql "$db" -e "UPDATE parallax_server SET features = '$MODE' WHERE id = 1"
fi
echo "$MODE" > "$MARKER"
