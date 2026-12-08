#!/usr/bin/env bash
# The audit layer of the era pack (project C): precheck, apply or undo, on a server or a proof folder. Run as root.
# Env: MODE=check|precheck|apply|undo|allow, PACK (pack dir), SERVER_DIR, SERVER_USER (default eqemu), EDITION (else the
#      record), LAYER (undo and allow only: a layer id other than the pack's, e.g. one an older pack applied; PACK not
#      needed), AUDIT_LAYER=skip (a server not built like .73/.71; until the LDoN database v2).
# Undo marks the layer undone (parallax_audit_undone), so later era runs do not apply it again; MODE=allow clears the
# mark, and the next era run applies the layer.
# Exit: 0 done / nothing to do / already applied / undone, not applied again; 2 refused, nothing changed; other:
#       failed (a failed apply puts the quest files back and records nothing).
# Apply order: precheck, quest backup (every listed file that exists), quest files, then the SQL in one transaction.
set -euo pipefail   # loops and tests use if, never a bare `a && b` as a loop body's last command
SERVER_DIR="${SERVER_DIR:-/home/eqemu/server}"
SERVER_USER="${SERVER_USER:-eqemu}"
MODE="${MODE:?}"
case "$MODE" in check|precheck|apply|undo|allow) ;; *) echo "MODE must be check, precheck, apply, undo or allow"; exit 2 ;; esac
db="$(jq -r '.server.database.db' "$SERVER_DIR/eqemu_config.json")"
quests="$SERVER_DIR/quests"
backups="$SERVER_DIR/parallax-backups"
if [ "${AUDIT_LAYER:-}" = skip ]; then echo "warning: audit layer skipped (AUDIT_LAYER=skip)"; exit 0; fi

query() {  # one statement; a database error is a failure, never an empty answer
    mysql -N --quick --skip-force "$db" -e "$1"
}
check_list() {  # quest list lines: a known action and one zone folder level (or <zone>/encounters, or global/spells,
              # where EQEmu reads encounter and spell scripts), nothing that climbs out; a file name may hold a comma
              # (an NPC's name, as EQEmu looks it up: hohonorb/Edium,_Guardian_of_Marr.lua), a folder may not
    local action path
    while IFS=$'\t' read -r action path; do
        [[ "$action" =~ ^(add|replace|remove|patch)$ \
           && "$path" =~ ^([A-Za-z0-9_.#\ -]+(/encounters)?|global/spells)/[A-Za-z0-9_.#,\ -]+$ \
           && "$path" != *..* ]] || { echo "refusing quest list line '$action $path'; nothing changed"; return 1; }
    done < "$1"
}
restore_files() {  # every listed path back to the backup: files that existed return, files that did not are removed,
                  # and so are the zone folders the layer made, when empty
    local action path folder
    while IFS=$'\t' read -r action path; do
        rm -f "$quests/$path" || return 1
    done < "$1"
    tar -xf "$2" -C "$quests" || return 1
    if [ -f "$3" ]; then
        while IFS= read -r folder; do
            if [ -d "$quests/$folder" ] && [ -z "$(ls -A "$quests/$folder")" ]; then rmdir "$quests/$folder" || return 1; fi
        done < "$3"
    fi
}
restore_or_say() {
    restore_files "$saved_list" "$backup" "$new_folders" && return 0
    echo "audit layer $layer: putting the quest files back FAILED; restore them by hand from $backup (list $saved_list)"
    exit 1
}
apply_files() {  # remove, then extract; each written file, and each zone folder the layer made, go to the server
                # user (a folder that was there keeps its owner and group: undo would not put them back)
    local action path
    while IFS=$'\t' read -r action path; do
        if [ "$action" = remove ]; then rm -f "$quests/$path" || return 1; fi
    done < "$list"
    tar -xf "$PACK/audit-$edition-quests.tar" -C "$quests" --no-same-owner || return 1
    while IFS=$'\t' read -r action path; do
        if [ "$action" = remove ]; then continue; fi
        if grep -qxF -- "${path%/*}" "$new_folders"; then chown "$SERVER_USER": "$quests/${path%/*}" || return 1; fi
        chown "$SERVER_USER": "$quests/$path" || return 1
    done < "$list"
}

if [ -n "${EDITION:-}" ]; then
    edition="$EDITION"
elif ! edition="$(query "SELECT edition FROM parallax_server WHERE id = 1")"; then
    echo "could not read the edition from parallax_server"
    exit 1
fi
[[ "$edition" =~ ^(classic-pop|parallax-ldon)$ ]] || { echo "no edition with an audit layer ('$edition')"; exit 0; }
if [[ "$MODE" =~ ^(undo|allow)$ ]] && [ -n "${LAYER:-}" ]; then
    layer="$LAYER"
else
    [ -z "${LAYER:-}" ] || { echo "LAYER is only for MODE=undo or allow; nothing changed"; exit 2; }
    PACK="${PACK:?}"
    layer="$(jq -r --arg e "$edition" '.audit[$e].layer // ""' "$PACK/pack.json")"
    [ -n "$layer" ] || { echo "pack has no audit layer for $edition"; exit 0; }
fi
[[ "$layer" =~ ^audit-$edition-[0-9a-f]{12}$ ]] || { echo "bad layer id '$layer' for $edition; nothing changed"; exit 2; }
list="${PACK:+$PACK/audit-$edition-quests.txt}"
pack_checks() {  # the pack itself: its layer files, its quest list, its gzip files (MODE=check runs these alone)
    local file
    for file in "audit-$edition.sql.gz" "audit-$edition-precheck.sql.gz" "audit-$edition-quests.txt" \
                "audit-$edition-quests.tar"; do
        [ -f "$PACK/$file" ] || { echo "pack lacks $file; nothing changed"; return 2; }
    done
    check_list "$list" || return 2
    for file in "audit-$edition.sql.gz" "audit-$edition-precheck.sql.gz"; do
        gzip -t "$PACK/$file" 2>/dev/null || { echo "pack file $file is damaged; nothing changed"; return 2; }
    done
}
if [ "$MODE" = check ]; then   # era.sh runs this before any change: a defect of the pack stops the whole era run
    pack_checks || exit 2
    echo "audit layer pack checks passed"
    exit 0
fi
backup="$backups/$layer-quests.tar"
saved_list="$backups/$layer-quests.txt"
new_folders="$backups/$layer-new-folders.txt"
if ! recorded="$(query "SELECT COUNT(*) FROM parallax_audit_layer WHERE layer = '$layer'")"; then
    echo "could not read parallax_audit_layer; nothing changed"
    exit 1
fi
if ! undone="$(query "SELECT COUNT(*) FROM parallax_audit_undone WHERE layer = '$layer'")"; then
    echo "could not read parallax_audit_undone; nothing changed"
    exit 1
fi

if [ "$MODE" = allow ]; then
    [ "$undone" != 0 ] || { echo "audit layer $layer is not marked undone; nothing to do"; exit 0; }
    query "DELETE FROM parallax_audit_undone WHERE layer = '$layer'"
    echo "audit layer $layer may be applied again: the next era run applies it"
    exit 0
fi
if [ "$MODE" = undo ]; then
    if [ "$recorded" = 0 ]; then
        if [ "$undone" != 0 ]; then echo "audit layer $layer already undone; nothing to undo"; exit 0; fi
        echo "audit layer $layer is not applied; nothing to undo"
        exit 0
    fi
    [ -f "$backup" ] && [ -f "$saved_list" ] || { echo "no quest backup for $layer in $backups; nothing changed"; exit 1; }
    check_list "$saved_list" || exit 2
    # Task 10c: an npc_types undo line naming fewer columns than the table (v5's 24) would reset the others to their
    # defaults; refuse until repair-undo has made every such line whole (a column is two backticks in the list)
    if ! partial="$(query "SELECT COUNT(*) FROM parallax_audit_undo WHERE layer = '$layer' AND undo_sql LIKE \
'REPLACE INTO npc_types (%' AND (LENGTH(SUBSTRING_INDEX(undo_sql, ') VALUES (', 1)) - LENGTH(REPLACE(\
SUBSTRING_INDEX(undo_sql, ') VALUES (', 1), '\`', ''))) DIV 2 <> (SELECT COUNT(*) FROM information_schema.COLUMNS \
WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'npc_types')")"; then
        echo "could not read parallax_audit_undo; nothing changed"
        exit 1
    fi
    if [ "$partial" != 0 ]; then
        echo "audit layer $layer: $partial stored npc_types undo lines are not whole rows; run" \
             "bin/parallax-eqemu audit-layer --host <server> repair-undo --layer $layer first; nothing changed"
        exit 2
    fi
    { echo "START TRANSACTION;"
      mysql -N -r --quick --skip-force "$db" -e "SELECT undo_sql FROM parallax_audit_undo WHERE layer = '$layer' ORDER BY seq DESC"
      echo "DELETE FROM parallax_audit_keys WHERE layer = '$layer';"
      echo "DELETE FROM parallax_audit_undo WHERE layer = '$layer';"
      echo "DELETE FROM parallax_audit_layer WHERE layer = '$layer';"
      echo "REPLACE INTO parallax_audit_undone (layer, edition) VALUES ('$layer', '$edition');"
      echo "COMMIT;"; } | mysql --skip-force "$db"   # an option file's `force` must not run past an error to COMMIT
    restore_or_say
    echo "audit layer $layer undone"
    exit 0
fi

pack_checks || exit 2
if [ "$recorded" != 0 ]; then echo "audit layer $layer already applied"; exit 0; fi
if [ "$undone" != 0 ]; then
    echo "audit layer $layer was undone on this server; not applied again (to apply it again:" \
         "bin/parallax-eqemu audit-layer --host <server> allow, then era)"
    exit 0
fi
if ! other="$(query "SELECT layer FROM parallax_audit_layer WHERE edition = '$edition' AND layer <> '$layer' LIMIT 1")"; then
    echo "could not read parallax_audit_layer; nothing changed"
    exit 1
fi
if [ -n "$other" ]; then
    echo "audit layer $other is recorded for $edition; undo layer $other first (MODE=undo LAYER=$other); nothing changed"
    exit 2
fi
differ="$(gzip -dc "$PACK/audit-$edition-precheck.sql.gz" | mysql -N --quick "$db" | awk '{s += $1} END {print s + 0}')"
if [ "$differ" != 0 ]; then
    echo "audit layer precheck: $differ rows differ from the audit snapshot; nothing changed"
    exit 2
fi
if [ "$MODE" = precheck ]; then echo "audit layer precheck passed"; exit 0; fi

mkdir -p "$backups"
existing=()
: > "$new_folders"
while IFS=$'\t' read -r _action path; do
    if [ -f "$quests/$path" ]; then existing+=("$path"); fi
    if [ ! -d "$quests/${path%/*}" ]; then echo "${path%/*}" >> "$new_folders"; fi
done < "$list"
backed_up=0   # tar's own fatal status is 2, which era.sh would read as "refused"
if [ "${#existing[@]}" -gt 0 ]; then
    tar -cf "$backup" -C "$quests" -- "${existing[@]}" || backed_up=$?
else
    tar -cf "$backup" -C "$quests" --files-from /dev/null || backed_up=$?
fi
if [ "$backed_up" != 0 ]; then echo "audit layer $layer: quest backup failed (tar exit $backed_up); nothing changed"; exit 1; fi
cp "$list" "$saved_list"
if ! apply_files; then
    restore_or_say
    echo "audit layer $layer: quest files failed; put back, nothing recorded"
    exit 1
fi
# set -e does not reach inside an if condition: a failed decompress must exit the group itself, so no COMMIT follows
if ! { echo "START TRANSACTION;"; gzip -dc "$PACK/audit-$edition.sql.gz" || exit 1; echo "COMMIT;"; } \
        | mysql "$db"; then
    restore_or_say
    echo "audit layer $layer: SQL failed (rolled back); quest files put back, nothing recorded"
    exit 1
fi
echo "audit layer $layer applied"
