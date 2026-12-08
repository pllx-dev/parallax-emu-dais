#!/usr/bin/env bash
# Explicit desired setting or undo. Application uses the normal guarded era path.
set -euo pipefail
PKG="${PKG:-/opt/parallax-eqemu}"
. "${LIB:-$PKG/remote/lib.sh}"
db="$(server_db)"
mode="${MODE:-status}"
case "$mode" in status) ;; set|apply|undo) power_lock_take; [ "$(players_online_now)" = 0 ] || { echo 'REFUSED: need known zero players'; exit 2; } ;; *) echo 'MODE must be status, set, apply or undo'; exit 2 ;; esac
tz() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.timezone "$@" --database "$db" --server-dir "$SERVER_DIR"; }
case "$mode" in
    status) tz status ;;
    set) tz set --zone "${TIME_ZONE:?TIME_ZONE required (IANA or unset)}" ;;
    apply|undo)
        tz preflight
        bash "$PKG/remote/backup.sh"
        [ "$(players_online_now)" = 0 ] || { echo 'REFUSED: players arrived during backup'; exit 2; }
        launcher_stop
        trap 'launcher_start' EXIT
        tz "$mode"
        launcher_start
        trap - EXIT
        wait_for_zone_count 1 300
        tz finalize ;;
esac
