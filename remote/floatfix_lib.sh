#!/usr/bin/env bash
# Float fixes for stored dumps (parallax_eqemu/floatfix.py; design 2026-10-24-float-exact-backups). Sourced by
# tob_move.sh, backup.sh and restore.sh. A fix is compressed like its file name says (.gz, .zst, else plain).

_float_fix_cat() { case "$1" in *.gz) gzip -dc "$1" ;; *.zst) zstd -q -dc "$1" ;; *) cat "$1" ;; esac; }

# float_fix_make DB DUMP OUT: the fix for DUMP as stored, its sha256 in the header.
float_fix_make() {
    local db="$1" dump="$2" out="$3" plain
    plain="$(mktemp)"
    if ! PYTHONPATH="${PKG:-/opt/parallax-eqemu}" python3 -m parallax_eqemu.floatfix make --db "$db" --dump "$dump" \
            > "$plain"; then
        rm -f "$plain"
        return 1
    fi
    case "$out" in
        *.gz) gzip -c "$plain" > "$out" ;;
        *.zst) zstd -q -c "$plain" > "$out" ;;
        *) cat "$plain" > "$out" ;;
    esac || { rm -f "$plain" "$out"; return 1; }
    rm -f "$plain"
}

# float_fix_check DUMP FIX: 0 the pair belongs together; 3 no FIX; 1 FIX names another dump (or is no fix).
float_fix_check() {
    local dump="$1" fix="$2" want have
    [ -f "$fix" ] || return 3
    want="$(sha256sum "$dump" | cut -d' ' -f1)"
    have="$( (_float_fix_cat "$fix" || true) | head -n 1 | sed -n 's/^-- parallax-floatfix v1 dump-sha256 //p')"
    [ -n "$have" ] && [ "$have" = "$want" ] || return 1
}

# float_fix_apply DB DUMP FIX: after DUMP is loaded into DB. No FIX: a warning (an older backup). A FIX of another
# dump: refused, exit 2, nothing loaded.
float_fix_apply() {
    local db="$1" dump="$2" fix="$3" status=0 out
    float_fix_check "$dump" "$fix" || status=$?
    if [ "$status" = 3 ]; then
        echo "WARNING: no float fix with this dump; FLOAT values restore rounded to 6 significant digits"
        return 0
    fi
    if [ "$status" != 0 ]; then
        echo "float fix belongs to another dump ($fix); not loaded"
        return 2
    fi
    out="$(_float_fix_cat "$fix" | mysql -N "$db")" || return 1
    grep "floatfix rows matched" <<< "$out" | tr '\t' ' '
}
