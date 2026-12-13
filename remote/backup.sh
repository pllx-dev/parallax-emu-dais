#!/usr/bin/env bash
# Full backup of an EQEmu server. Run as root. Prints BACKUP_DIR=<path>.
# The database is mysqldump plus a float fix (remote/floatfix_lib.sh): the dump rounds FLOAT columns to 6
# significant digits, the fix restores them, guarded on the dumped values so a restore stays one snapshot even
# though the server keeps running between the two.
# Env: PKG, LIB (tests), BACKUP_ROOT (default /home/$SERVER_USER/parallax-backups), ZSTD_LEVEL (default 3) and
# ZSTD_THREADS (default 2): light, since a backup runs beside live servers (pve1 reset under all-core zstd, 2026-11-11).
set -euo pipefail
PKG="${PKG:-/opt/parallax-eqemu}"
# shellcheck source=remote/lib.sh
. "${LIB:-$PKG/remote/lib.sh}"
# shellcheck source=remote/floatfix_lib.sh
. "$PKG/remote/floatfix_lib.sh"
zstd_level="${ZSTD_LEVEL:-3}" zstd_threads="${ZSTD_THREADS:-2}"
if [[ ! "$zstd_level" =~ ^[0-9]{1,2}$ || ! "$zstd_threads" =~ ^[0-9]{1,2}$ ]]; then
    echo "ZSTD_LEVEL '$zstd_level' / ZSTD_THREADS '$zstd_threads' must be numbers; nothing written"
    exit 2
fi
backup_root="${BACKUP_ROOT:-/home/$SERVER_USER/parallax-backups}"
keep="${INSTALL_BACKUP_KEEP:-0}"
[[ "$keep" =~ ^[0-9]+$ ]] || { echo "INSTALL_BACKUP_KEEP must be nonnegative; nothing written"; exit 2; }
retention() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.backup_retention --root "$backup_root" --database "$(server_db)" --keep "$keep" "$@"; }
case "${1:-}" in
    --list|--dry-run)
        [ -d "$backup_root" ] || exit 0
        retention --list
        exit $? ;;
    '') ;;
    *) echo "usage: backup.sh [--list|--dry-run]"; exit 2 ;;
esac
[ ! -L "$backup_root" ] || { echo "backup root is a symlink; nothing written"; exit 2; }
mkdir -p "$backup_root"
# Separate from the backup folder; previews do not create or modify it.
exec 8>>"$backup_root.lock"
flock -x 8
# Atomic unique allocation also avoids a repeated local hour at the DST fall-back.
dir="$(mktemp -d "$backup_root/$(date +%Y%m%d-%H%M%S)-XXXXXX")"
printf 'created_at_utc=%s\nsource_zone=%s\nlocal_offset=%s\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    "$(timedatectl show --property=Timezone --value 2>/dev/null || echo unknown)" \
    "$(date +%:z)" > "$dir/CLOCK.txt"
# A step that fails leaves the folder renamed *-incomplete, so nothing takes it for a backup.
incomplete() {
    mv "$dir" "$dir-incomplete"
    echo "backup failed: $1; the partial folder is $dir-incomplete (not a backup)"
    exit 1
}
db="$(server_db)"
mysqldump --single-transaction --routines --triggers "$db" | zstd -q "-$zstd_level" "-T$zstd_threads" -o "$dir/database.sql.zst" \
    || incomplete "mysqldump of $db"
float_fix_make "$db" "$dir/database.sql.zst" "$dir/database.floatfix.sql.zst" 2>&1 || incomplete "the float fix"
echo "$db" > "$dir/database.name"
files=(quests maps eqemu_config.json)
if [ "${CALENDAR_BACKUP:-0}" = 1 ]; then
    [ ! -d "$SERVER_DIR/parallax-backups/events-quests" ] || files+=(parallax-backups/events-quests)
fi
[ -f "$SERVER_DIR/login.json" ] && files+=(login.json)
tar -C "$SERVER_DIR" -cf - "${files[@]}" | zstd -q "-$zstd_level" "-T$zstd_threads" -o "$dir/files.tar.zst" || incomplete "the files tar"
printf '%s\n' "database.sql.zst is mysqldump (FLOAT columns rounded to 6 significant digits);" \
    "database.floatfix.sql.zst carries them exactly. Its UPDATEs apply only where a row still holds the dumped value," \
    "so rows changed between the dump and the fix keep the dump's value; restore.sh prints rows matched of rows." \
    > "$dir/LABEL.txt"
# Read every compressed stream and the archive before declaring the backup usable.
zstd -dc "$dir/database.sql.zst" > /dev/null || incomplete "database verification"
zstd -dc "$dir/database.floatfix.sql.zst" > /dev/null || incomplete "float fix verification"
zstd -dc "$dir/files.tar.zst" | tar -tf - > /dev/null || incomplete "archive verification"
float_fix_check "$dir/database.sql.zst" "$dir/database.floatfix.sql.zst" || incomplete "float fix binding"
retention --current "$dir" --mark --keep 0 || incomplete "ownership receipt"
chmod -R go-rwx "$dir"
# A reference lookup or cleanup failure must not lose a usable new backup.
retention --current "$dir" || log "WARNING: backup retained; pruning skipped or incomplete"
echo "BACKUP_DIR=$dir"
