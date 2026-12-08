#!/usr/bin/env bash
# Create the parallax tables and record this server's edition. Run as root with env EDITION.
set -euo pipefail
PKG="${PKG:-/opt/parallax-eqemu}"
# shellcheck source=remote/lib.sh
. "$PKG/remote/lib.sh"
MARKER="${MARKER:-/home/$SERVER_USER/parallax-features}"
case "${EDITION:-}" in
    vanilla|classic-pop|parallax-ldon) ;;
    *) echo "EDITION must be vanilla, classic-pop or parallax-ldon"; exit 2 ;;
esac
features="$(cat "$MARKER" 2>/dev/null || true)"
case "$features" in solo|classic) ;; *) features="" ;; esac
db="$(server_db)"
if [ "$EDITION" = vanilla ]; then
    # no copies LIKE a game table on a vanilla server: they would keep the vanilla shape after a template replaced
    # the table (VPS smoke 6); applying an edition makes them (coordinator 2026-12-05)
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.era_schema vanilla "$PKG/remote/era_schema.sql" | mysql "$db"
else
    mysql "$db" < "$PKG/remote/era_schema.sql"
fi
value="NULL"; [ -n "$features" ] && value="'$features'"
mysql "$db" -e "INSERT INTO parallax_server (id, edition, features) VALUES (1, '$EDITION', $value)
ON DUPLICATE KEY UPDATE edition = VALUES(edition)"
log "edition $EDITION recorded"
