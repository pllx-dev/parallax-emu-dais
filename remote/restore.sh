#!/usr/bin/env bash
# Restore a backup made by backup.sh. Run as root with env BACKUP_DIR. A float fix that belongs to another dump is
# refused before anything stops; a backup without one restores with a warning (FLOAT values rounded).
# Env: PKG, LIB (tests).
set -euo pipefail
PKG="${PKG:-/opt/parallax-eqemu}"
# shellcheck source=remote/lib.sh
. "${LIB:-$PKG/remote/lib.sh}"
# shellcheck source=remote/floatfix_lib.sh
. "$PKG/remote/floatfix_lib.sh"
case "$BACKUP_DIR" in *-incomplete) echo "$BACKUP_DIR is an incomplete backup; nothing changed"; exit 2 ;; esac
for need in database.name database.sql.zst files.tar.zst; do
    [ -f "$BACKUP_DIR/$need" ] || { echo "$BACKUP_DIR lacks $need: not a backup; nothing changed"; exit 2; }
done
dump="$BACKUP_DIR/database.sql.zst" fix="$BACKUP_DIR/database.floatfix.sql.zst"
paired=0
float_fix_check "$dump" "$fix" || paired=$?
[ "$paired" != 1 ] || { echo "float fix belongs to another dump ($fix); nothing changed"; exit 2; }
launcher_stop || true
db="$(cat "$BACKUP_DIR/database.name")"
mysql -e "DROP DATABASE IF EXISTS \`$db\`; CREATE DATABASE \`$db\`"
zstd -dc "$dump" | mysql "$db"
float_fix_apply "$db" "$dump" "$fix"
if [ "${CALENDAR_BACKUP:-0}" = 1 ]; then
    rm -rf "$SERVER_DIR/parallax-backups/events-quests"
fi
rm -rf "$SERVER_DIR/quests" "$SERVER_DIR/maps"
zstd -dc "$BACKUP_DIR/files.tar.zst" | tar -xf - -C "$SERVER_DIR"
chown -R "$SERVER_USER:$SERVER_USER" "$SERVER_DIR/quests" "$SERVER_DIR/maps" "$CONFIG"
launcher_start
wait_for_zone_count 1 300
log "restored from $BACKUP_DIR"
