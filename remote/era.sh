#!/usr/bin/env bash
# Apply the era pack and set the era (and optionally the Throne switch). Run as root.
# Env: ERA=0-6 (required), THRONE=on|off (optional), FORCE=1 (skip the players check),
#      SWITCHES="category=era|on|off ..." (optional; categories not named keep their stored state),
#      PARCELS=on|off (optional; the parcels switch, parallax_server.parcels; unset keeps the stored state, NULL = on),
#      BOATS=on|off (optional; the boats switch, parallax_server.boats; unset keeps the stored state, NULL = off),
#      BANNERS=on|off (optional; the guild banners switch, parallax_server.banners; unset keeps it, NULL = off),
#      GD_POM_CASTLE=on|off (optional; persisted; unset keeps state, NULL = off),
#      HOTT=on|off (optional; Target of Target for every character, parallax_server.hott; unset keeps it, NULL = on),
#      GUILDBANK=on|off (optional; guild bank in PoK, parallax_server.guildbank; unset keeps it, NULL = off),
#      PERSONALTRIBUTE=on|off (optional; personal tribute open early, parallax_server.personaltribute; unset keeps it,
#      NULL = off),
#      PARCELBANK=on|off (optional; parcel merchant at every bank, parallax_server.parcelbank; unset keeps it, NULL = untouched;
#      placed only while the parcels switch is on too),
#      AA_SWITCHES="name=on|off ..." (optional; AA switches, parallax_aa_switches; names not given keep theirs),
#      MERCS_A="root=on|off hiring_pok=on|off autonomy=on|off ..." (optional; the Mercs A switches, parallax_server;
#      names not given keep theirs, NULL = off),
#      SPECB="drakkin=on|off|default berserker=... froglok=on|off|era froglok_home=pok|gukta|era
#             switch_off_chars=keep|lock research_vendor=on|off woodelf_beastlord=on|off|default
#             froglok_monk=on|off|default beastlord=on|off|default" (optional; spec B switches, the rest stay as stored),
#      ERA_NO_LAUNCHER=1 (no launcher stop/start and no players check: a proof folder), AUDIT_SCRIPT (tests).
# Exit: 0 applied; 2 refused (pllx-power.lock held, Zone:StateSavingOnShutdown not false, audit pack checks or precheck, ...), nothing changed;
#       3 players online, nothing changed;
#       4 era and pack applied and the server running, but the audit layer refused at its apply (its precheck again,
#         after the pack SQL) or failed; it is left unrecorded and the next era run retries it (stop and recover);
#       other: failed after the stop (server stopped, record unchanged).
set -euo pipefail
PKG="${PKG:-/opt/parallax-eqemu}"
# shellcheck source=remote/lib.sh
. "${LIB:-$PKG/remote/lib.sh}"
PACK="${PACK:-$PKG/content/era}"
AUDIT="${AUDIT_SCRIPT:-$PKG/remote/audit_layer.sh}"

[[ "${ERA:-}" =~ ^[0-6]$ ]] || { echo "ERA must be 0-6, not '${ERA:-}'"; exit 2; }
case "${THRONE:-}" in ""|on|off) ;; *) echo "THRONE must be on or off"; exit 2 ;; esac
case "${PARCELS:-}" in ""|on|off) ;; *) echo "PARCELS must be on or off; nothing changed"; exit 2 ;; esac
case "${BOATS:-}" in ""|on|off) ;; *) echo "BOATS must be on or off; nothing changed"; exit 2 ;; esac
case "${BANNERS:-}" in ""|on|off) ;; *) echo "BANNERS must be on or off; nothing changed"; exit 2 ;; esac
case "${GD_POM_CASTLE:-}" in ""|on|off) ;; *) echo "GD_POM_CASTLE must be on or off; nothing changed"; exit 2 ;; esac
case "${HOTT:-}" in ""|on|off) ;; *) echo "HOTT must be on or off; nothing changed"; exit 2 ;; esac
case "${GUILDBANK:-}" in ""|on|off) ;; *) echo "GUILDBANK must be on or off; nothing changed"; exit 2 ;; esac
case "${PERSONALTRIBUTE:-}" in ""|on|off) ;; *) echo "PERSONALTRIBUTE must be on or off; nothing changed"; exit 2 ;; esac
case "${PARCELBANK:-}" in ""|on|off) ;; *) echo "PARCELBANK must be on or off; nothing changed"; exit 2 ;; esac
[[ "${SWITCHES:-}" =~ ^([a-z-]+=(era|on|off))?(\ [a-z-]+=(era|on|off))*$ ]] \
    || { echo "SWITCHES must be category=era|on|off separated by spaces, not '${SWITCHES:-}'; nothing changed"
         exit 2; }
# The switch registry the Dais reads (eradata/switchreg.py): built now, so a bad switches.json refuses before anything
# changes; reloaded last.
sr_error="$(mktemp)"
if ! sr_sql="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.switchreg registry-sql 2>"$sr_error")"; then
    echo "$(tail -n 1 "$sr_error"); nothing changed"
    rm -f "$sr_error"
    exit 2
fi
rm -f "$sr_error"
# Built now, so an unknown category refuses before anything changes; applied after layer (c).
switch_error="$(mktemp)"
if ! switch_sql="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.items switch-sql "${SWITCHES:-}" \
        2>"$switch_error")"; then
    echo "$(tail -n 1 "$switch_error"); nothing changed"
    rm -f "$switch_error"
    exit 2
fi
rm -f "$switch_error"
# The merchant-row kinds once more at the end (items.late_switch_sql; spellvendors and berserkerkit, owner 2026-11-29):
# spec B and other steps re-add their merchant rows after the switch pass.
if ! late_switch_sql="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.items late-switch-sql)"; then
    echo "items late-switch-sql failed; nothing changed"; exit 2
fi
# Translocators (parallax_eqemu/eradata/translocators.py; owner 2026-11-22): one script per translocator npc id and the
# six translocators the audit did not put in the translocator category; the category rows go with the switch stream.
if ! tl_categories="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.translocators category-sql)"; then
    echo "translocators category-sql failed; nothing changed"; exit 2
fi
# Tomes and scrolls for era-locked spells (parallax_eqemu/eradata/lockedtomes.py; owner 2026-11-26): in the unobtainable
# category every run, so the switches hide their merchant rows; off only after its undo.
if ! lt_categories="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.lockedtomes category-sql)"; then
    echo "lockedtomes category-sql failed; nothing changed"; exit 2
fi
# Drop- and quest-only spells off the merchants (parallax_eqemu/eradata/spellvendors.py; owner 2026-11-29): their scrolls
# in the unobtainable category as kind 'merchant' every run, so the switches hide their merchant rows only (their
# drops, research and quests stay); off only after its undo.
if ! sv_categories="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.spellvendors category-sql)"; then
    echo "spellvendors category-sql failed; nothing changed"; exit 2
fi
# Berserker items at every era in PoK and the starting cities (parallax_eqemu/eradata/berserkerkit.py; owner 2026-11-29):
# the Throwing Knife row on Kurlond Axebringer, then the items in era-neutral as kind 'berserkerkit'; off after undo.
if ! bk_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.berserkerkit apply-sql)"; then
    echo "berserkerkit apply-sql failed; nothing changed"; exit 2
fi
# The disputed later-dated spells and disciplines (parallax_eqemu/eradata/spellunlock.py; owner 2026-11-27): their
# scroll/tome items and merchant rows, the revamped-zone Zephyrs pointed at our classic zones, then each spell open at
# its learned level after the pack's lock (a travel spell only where its destination is open at the era); off after undo.
if ! su_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.spellunlock apply-sql "$ERA")"; then
    echo "spellunlock apply-sql failed; nothing changed"; exit 2
fi
# The parcels' money item 99990 (parallax_eqemu/eradata/parcelmoney.py; coordinator 2026-12-03): the engine's
# PARCEL_MONEY_ITEM_ID, missing from the SoM-based editions; vanilla .72's row on every edition at every era, off after undo.
if ! pm_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.parcelmoney apply-sql)"; then
    echo "parcelmoney apply-sql failed; nothing changed"; exit 2
fi
[ -f "$PACK/pack.json" ] || { echo "no era pack at $PACK; nothing changed"; exit 2; }
version="$(jq -r .version "$PACK/pack.json")"
[[ "$version" =~ ^era-pack-v[0-9]+$ ]] || { echo "bad pack version '$version'; nothing changed"; exit 2; }
db="$(server_db)"
# The Dais's power lock for the whole run (coordinator 2026-11-11, from the Dais .81 prove): an era run and a Dais
# restart or scheduled restart never overlap. Inherited when tob_move.sh runs this script.
power_lock_take || exit 2

# A missing table or row means no record; any other failure means the record could not be read.
record_error="$(mktemp)"
edition="" hardening=""
if record="$(mysql -N "$db" -e "SELECT edition, era, hardening_version FROM parallax_server WHERE id = 1" \
        2>"$record_error")"; then
    IFS=$'\t' read -r edition _recorded_era hardening <<< "$record" || true
elif ! grep -q "ERROR 1146" "$record_error"; then
    echo "could not read the era record; nothing changed ($(tail -n 1 "$record_error"))"
    rm -f "$record_error"
    exit 2
fi
rm -f "$record_error"
case "${edition:-}" in
    classic-pop|parallax-ldon) ;;
    vanilla) echo "vanilla servers have no era dial; nothing changed"; exit 2 ;;
    *) echo "no era record on this server; run convert first; nothing changed"; exit 2 ;;
esac
apply_pack=0
[ "${hardening:-}" = "$version" ] || apply_pack=1
PACK_FILES="hardening.sql cleanup.sql tags.sql categories.sql combos.sql spells.sql"
for file in $PACK_FILES; do
    if [ "$apply_pack" = 1 ] && [ ! -f "$PACK/$file" ]; then echo "pack lacks $file; nothing changed"; exit 2; fi
done
combo_count() {  # a failed or non-numeric query prints nothing useful: treat as zero
    local count
    count="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_era_combos" 2>/dev/null)" || count=0
    [[ "$count" =~ ^[0-9]+$ ]] || count=0
    echo "$count"
}
if [ "$apply_pack" = 0 ] && [ "$(combo_count)" -le 0 ]; then
    echo "parallax_era_combos is empty; applying the era would remove every race and class; nothing changed"
    exit 2
fi

# A server already on this pack version does not load its files again; if the pack carries a spell lock the
# server never loaded (a pack built before it, same version), setting the era would claim a lock that is not there.
pack_spells="$(jq -r '.spell_eras // 0' "$PACK/pack.json")"
if [ "$apply_pack" = 0 ] && [[ "$pack_spells" =~ ^[0-9]+$ ]] && [ "$pack_spells" -gt 0 ]; then
    loaded="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_spell_eras" 2>/dev/null)" || loaded=0
    [[ "$loaded" =~ ^[0-9]+$ ]] || loaded=0
    if [ "$loaded" -eq 0 ]; then
        echo "the spell lock in pack $version is not loaded here; give the pack a new version; nothing changed"
        exit 2
    fi
fi
# With state saving on, zones reload saved spawns by id without the era filter, so the purge below would not hold.
state_saving="$(mysql -N "$db" -e "SELECT rule_value FROM rule_values WHERE ruleset_id = 1 AND rule_name = 'Zone:StateSavingOnShutdown'" 2>/dev/null)" || state_saving=""
if [ "$state_saving" != false ]; then
    echo "Zone:StateSavingOnShutdown is '${state_saving:-unset}', not false; zones would reload saved spawns past the era" \
         "(run pop_settings.sql to set it); nothing changed"
    exit 2
fi
# The layer's pack checks (its files, its quest list, its gzip files) come before any change: a defect of the pack stops
# the whole run, so the era and pack never apply without their layer for it (coordinator 2026-11-10, v9 proof run 2).
MODE=check PACK="$PACK" EDITION="$edition" SERVER_DIR="$SERVER_DIR" SERVER_USER="$SERVER_USER" bash "$AUDIT" \
    || { echo "audit layer pack refused (above); nothing changed"; exit 2; }
mysql "$db" < "$PKG/remote/era_schema.sql"  # idempotent; the audit precheck reads parallax_audit_layer
# Resolve the install calendar zone before generating SQL or stopping the game.
export PARALLAX_TIME_ZONE
PARALLAX_TIME_ZONE="$(mysql -N "$db" -e "SELECT IF(time_zone IS NULL, '', IF(time_zone = '', '<invalid-empty>', time_zone)) FROM parallax_server WHERE id = 1")"
PYTHONPATH="$PKG" python3 -c 'import os; from parallax_eqemu.timezone import validate_zone; validate_zone(os.environ.get("PARALLAX_TIME_ZONE") or None)'
if [ -n "$PARALLAX_TIME_ZONE" ] && [ "${ERA_NO_LAUNCHER:-0}" != 1 ]; then
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.timezone preflight --database "$db" --server-dir "$SERVER_DIR"
fi

# A refused layer (rows differ, another layer recorded) stops the run before any change (coordinator 2026-11-10):
# only era_schema.sql (CREATE TABLE IF NOT EXISTS) has run. The apply below prechecks again after the pack SQL.
audit_state=""
precheck=0
MODE=precheck PACK="$PACK" EDITION="$edition" SERVER_DIR="$SERVER_DIR" SERVER_USER="$SERVER_USER" bash "$AUDIT" \
    || precheck=$?
case "$precheck" in
    0) ;;
    2) echo "audit layer refused (above); nothing changed"; exit 2 ;;
    *) echo "audit layer precheck failed (above); nothing changed"; exit 2 ;;
esac
# v9.1 tradeskills step (parallax_eqemu/eradata/tradeskills.py): built and checked now, so bad data or an items table
# without the restored rows' columns refuses before any change. Restore half before the pack files, apply half last.
TRADESKILLS_DIR="${TRADESKILLS_DIR:-$PKG/parallax_eqemu/eradata/tradeskills_data}"
tradeskills() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.tradeskills "$@" --dir "$TRADESKILLS_DIR"; }
tradeskills_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'tradeskills'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
ts_restore="" ts_apply=""
if [ "$tradeskills_off" = 0 ]; then
    ts_error="$(mktemp)"
    if ! ts_restore="$(tradeskills restore-sql 2>"$ts_error")" \
            || ! ts_apply="$(tradeskills apply-sql --era "$ERA" 2>"$ts_error")" \
            || ! ts_columns="$(tradeskills columns-check-sql 2>"$ts_error")"; then
        echo "$(tail -n 1 "$ts_error"); nothing changed"
        rm -f "$ts_error"
        exit 2
    fi
    rm -f "$ts_error"
    if [ "$(mysql -N "$db" -e "$ts_columns")" != 1 ]; then
        echo "the items table lacks columns of the restored tradeskill items (vanilla rows); nothing changed"
        exit 2
    fi
fi
# v9.2 npc flags from vanilla and the parcels switch (parallax_eqemu/eradata/npcflags.py): same two halves.
NPCFLAGS_DIR="${NPCFLAGS_DIR:-$PKG/parallax_eqemu/eradata/npcflags_data}"
npcflags() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.npcflags "$@" --dir "$NPCFLAGS_DIR"; }
npcflags_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'npcflags'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
nf_restore="" nf_apply=""
if [ "$npcflags_off" = 0 ]; then
    nf_error="$(mktemp)"
    if ! nf_restore="$(npcflags restore-sql 2>"$nf_error")" || ! nf_apply="$(npcflags apply-sql 2>"$nf_error")"; then
        echo "$(tail -n 1 "$nf_error"); nothing changed"
        rm -f "$nf_error"
        exit 2
    fi
    rm -f "$nf_error"
fi
# Spec B (parallax_eqemu/eradata/specb.py, specb_quests.py): restore half, combos half before layer C, apply half last.
SPECB_DIR="${SPECB_DIR:-$PKG/parallax_eqemu/eradata/specb_data}"
specb() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.specb "$@"; }
specb_quests() {
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.specb_quests "$1" --quests "$SERVER_DIR/quests" \
        --backup "$SERVER_DIR/parallax-backups/specb-quests"
}
specb_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'specb'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
sb_error="$(mktemp)"
if ! sb_switches="$(specb switches-sql "${SPECB:-}" 2>"$sb_error")"; then
    echo "$(tail -n 1 "$sb_error"); nothing changed"
    rm -f "$sb_error"
    exit 2
fi
sb_restore="" sb_combos="" sb_apply=""
if [ "$specb_off" = 0 ]; then
    if ! sb_restore="$(specb restore-sql 2>"$sb_error")" \
            || ! sb_combos="$(specb combos-sql --era "$ERA" --dir "$SPECB_DIR" 2>"$sb_error")" \
            || ! sb_apply="$(specb apply-sql --era "$ERA" --dir "$SPECB_DIR" 2>"$sb_error")"; then
        echo "$(tail -n 1 "$sb_error"); nothing changed"
        rm -f "$sb_error"
        exit 2
    fi
fi
rm -f "$sb_error"
# Stacks to 1,000 (parallax_eqemu/eradata/stacks.py; owner go 2026-11-14): restore half after spec B's, apply half last.
stacks() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.stacks "$@"; }
stacks_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'stacks'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
st_restore="" st_apply=""
if [ "$stacks_off" = 0 ]; then
    st_restore="$(stacks restore-sql)" && st_apply="$(stacks apply-sql)" \
        || { echo "stacks: could not build its SQL; nothing changed"; exit 2; }
fi
# Starting light (parallax_eqemu/eradata/startlight.py; owner 2026-11-15): A Worn Candle in RANGE for every new
# character, the lantern row hidden; STARTLIGHT="light=candle|lantern" stores the switch (candle by default).
startlight() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.startlight "$@"; }
startlight_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'startlight'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
sl_error="$(mktemp)"
if ! sl_switch="$(startlight switch-sql ${STARTLIGHT:-} 2>"$sl_error")"; then
    echo "$(tail -n 1 "$sl_error"); nothing changed"
    rm -f "$sl_error"
    exit 2
fi
sl_restore="" sl_apply=""
if [ "$startlight_off" = 0 ]; then
    if ! sl_restore="$(startlight restore-sql 2>"$sl_error")" || ! sl_apply="$(startlight apply-sql 2>"$sl_error")"; then
        echo "$(tail -n 1 "$sl_error"); nothing changed"
        rm -f "$sl_error"
        exit 2
    fi
fi
rm -f "$sl_error"
# Era lock (parallax_eqemu/eradata/eralock.py; owner 2026-11-19): rows past LDoN gated like vanilla (the PoK Crescent
# Reach stone). Always on: restore half before the pack, apply half after it.
eralock() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.eralock "$@"; }
# Spawn dedupe (parallax_eqemu/eradata/dedupe.py; 2026-11-20): vanilla-only leftover spawn points on the template's own,
# hidden in the approved zones. Always on, like the era lock.
dedupe() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.dedupe "$@"; }
# Lift close timers (parallax_eqemu/eradata/lifts.py; 2026-11-20). Always on, like the era lock.
lifts() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.lifts "$@"; }
# Client door splits (parallax_eqemu/eradata/doorsplit.py; 2026-11-25): a ToB-only copy where ToB draws a door at
# another height. Always on, like the lift timers.
doorsplit() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.doorsplit "$@"; }
# The spells only .71/.73 had (parallax_eqemu/eradata/spellprune.py; 2026-11-25): every run, off only after its undo.
spellprune() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.spellprune "$@"; }
# p2002/SoM leftover NPCs (parallax_eqemu/eradata/somleftovers.py; 2026-11-26): every run, off only after its undo.
somleftovers() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.somleftovers "$@"; }
gdcastle() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.gdcastle "$@"; }
el_error="$(mktemp)"
if ! el_restore="$(eralock restore-sql 2>"$el_error")" || ! el_apply="$(eralock apply-sql 2>"$el_error")" \
        || ! dd_restore="$(dedupe restore-sql 2>"$el_error")" || ! dd_apply="$(dedupe apply-sql 2>"$el_error")" \
        || ! lf_restore="$(lifts restore-sql 2>"$el_error")" || ! lf_apply="$(lifts apply-sql 2>"$el_error")" \
        || ! gc_restore="$(gdcastle restore-sql 2>"$el_error")" || ! gc_apply="$(gdcastle apply-sql 2>"$el_error")" \
        || ! ds_restore="$(doorsplit restore-sql 2>"$el_error")" || ! ds_apply="$(doorsplit apply-sql 2>"$el_error")" \
        || ! sp_restore="$(spellprune restore-sql 2>"$el_error")" || ! sp_apply="$(spellprune apply-sql 2>"$el_error")" \
        || ! sl_restore_npcs="$(somleftovers restore-sql 2>"$el_error")" \
        || ! sl_apply_npcs="$(somleftovers apply-sql 2>"$el_error")"; then
    echo "$(tail -n 1 "$el_error"); nothing changed"
    rm -f "$el_error"
    exit 2
fi
rm -f "$el_error"
# Ornament switches (parallax_eqemu/eradata/ornaments.py; owner 2026-11-14): all off by default; ORNAMENTS="name=on|off"
# stores switches; restore half before the pack, apply half and the NPC script after it.
ornaments() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.ornaments "$@"; }
ornaments_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'ornaments'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
or_error="$(mktemp)"
if ! or_switches="$(ornaments switches-sql ${ORNAMENTS:-} 2>"$or_error")"; then
    echo "$(tail -n 1 "$or_error"); nothing changed"
    rm -f "$or_error"
    exit 2
fi
or_restore="" or_apply=""
if [ "$ornaments_off" = 0 ]; then
    if ! or_restore="$(ornaments restore-sql 2>"$or_error")" || ! or_apply="$(ornaments apply-sql 2>"$or_error")"; then
        echo "$(tail -n 1 "$or_error"); nothing changed"
        rm -f "$or_error"
        exit 2
    fi
fi
rm -f "$or_error"
# Holiday events (parallax_eqemu/eradata/events.py, events_quests.py; owner 2026-11-14): vanilla's event rows added once,
# the content flags from the calendar; apply half last. No restore half (rows stay, flags are the calendar's).
EVENTS_DIR="${EVENTS_DIR:-$PKG/parallax_eqemu/eradata/events_data}"
events() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.events "$@"; }
events_quests() {
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.events_quests "$1" --quests "$SERVER_DIR/quests" \
        --backup "$SERVER_DIR/parallax-backups/events-quests"
}
# Opt-in per server (owner 2026-11-14: nothing new on a live server without a go): it runs only once
# `bin/parallax-eqemu events --host H allow` put it in parallax_steps_on, and not while undone (parallax_steps_off).
events_off="$(mysql -N "$db" -e "SELECT (SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'events') = 0 OR (SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'events') > 0")" \
    || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
ev_apply=""
if [ "$events_off" = 0 ]; then
    ev_error="$(mktemp)"
    if ! ev_apply="$(events apply-sql --dir "$EVENTS_DIR" 2>"$ev_error")"; then
        echo "$(tail -n 1 "$ev_error"); nothing changed"
        rm -f "$ev_error"
        exit 2
    fi
    rm -f "$ev_error"
fi
# Parked custom holidays have their own explicit opt-in, independently of events.
openworld_holidays() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.openworld_holidays "$@"; }
holidays_quests() {
    openworld_holidays quests "$1" --quests "$SERVER_DIR/quests" \
        --backup "$SERVER_DIR/parallax-backups/openworld-holidays" \
        --legacy-backup "$SERVER_DIR/parallax-backups/events-quests"
}
holidays_off="$(mysql -N "$db" -e "SELECT NOT EXISTS(SELECT 1 FROM parallax_steps_on WHERE step='openworld_holidays') OR EXISTS(SELECT 1 FROM parallax_steps_off WHERE step='openworld_holidays')")" \
    || { echo "could not read holiday opt-in; nothing changed"; exit 2; }
holidays_apply="" holidays_undo="" holidays_cleanup=0
if [ "$holidays_off" = 0 ]; then
    holidays_apply="$(openworld_holidays apply-sql)" || exit 2
else
    holidays_cleanup="$(mysql -N "$db" -e "$(openworld_holidays installed-sql)")" \
        || { echo "could not read holiday installation evidence; nothing changed"; exit 2; }
    case "$holidays_cleanup" in
        0) ;;  # Never installed: no cleanup stream, files or steps_off mark.
        1)
            holiday_held="$(mysql -N "$db" -e "$(openworld_holidays held-sql)")" \
                || { echo "could not check held holiday items; nothing changed"; exit 2; }
            if [ -n "$holiday_held" ]; then
                echo "refusing holiday cleanup: an owned holiday item is held; nothing changed"
                exit 2
            fi
            holidays_undo="$(openworld_holidays undo-sql)" || exit 2 ;;
        *) echo "invalid holiday installation evidence; nothing changed"; exit 2 ;;
    esac
fi
# Revamps (parallax_eqemu/eradata/revamps.py, revamps_quests.py; owner 2026-11-15, option 1): the 2003 LDoN versions of
# citymist, droga, nurga, sirens and griegsend, vanilla's version-1 rows added once; version-0 zone rows at the zones'
# own eras (restore half before the pack, apply half after it). Opt-in like events.
REVAMPS_DIR="${REVAMPS_DIR:-$PKG/parallax_eqemu/eradata/revamps_data}"
revamps() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.revamps "$@"; }
revamps_quests() {
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.revamps_quests "$1" --quests "$SERVER_DIR/quests" \
        --backup "$SERVER_DIR/parallax-backups/revamps-quests" --data "$REVAMPS_DIR/quests.json"
}
revamps_off="$(mysql -N "$db" -e "SELECT (SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'revamps') = 0 OR (SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'revamps') > 0")" \
    || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
rv_apply=""
rv_restore=""
if [ "$revamps_off" = 0 ]; then
    rv_error="$(mktemp)"
    if ! rv_restore="$(revamps restore-sql 2>"$rv_error")" || ! rv_apply="$(revamps apply-sql --dir "$REVAMPS_DIR" 2>"$rv_error")"; then
        echo "$(tail -n 1 "$rv_error"); nothing changed"
        rm -f "$rv_error"
        exit 2
    fi
    rm -f "$rv_error"
fi
# LDoN adventures (parallax_eqemu/eradata/ldon.py; owner option (a), 2026-11-17): the whole adventure system, vanilla's
# rows added once, every dungeon zone row at 6 (restore half before the pack, apply half after it). Opt-in like revamps.
LDON_DIR="${LDON_DIR:-$PKG/parallax_eqemu/eradata/ldon_data}"
ldon() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.ldon "$@"; }
ldon_off="$(mysql -N "$db" -e "SELECT (SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'ldon') = 0 OR (SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'ldon') > 0")" \
    || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
ld_apply=""
ld_restore=""
if [ "$ldon_off" = 0 ]; then
    ld_error="$(mktemp)"
    if ! ld_restore="$(ldon restore-sql 2>"$ld_error")" || ! ld_apply="$(ldon apply-sql --dir "$LDON_DIR" 2>"$ld_error")"; then
        echo "$(tail -n 1 "$ld_error"); nothing changed"
        rm -f "$ld_error"
        exit 2
    fi
    rm -f "$ld_error"
fi
# The East Commons tome camp (parallax_eqemu/eradata/commons.py; 2026-11-18): vanilla's rows added once at 6, no zone
# rows (apply half only, after the pack). Opt-in like ldon.
COMMONS_DIR="${COMMONS_DIR:-$PKG/parallax_eqemu/eradata/commons_data}"
commons() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.commons "$@"; }
commons_off="$(mysql -N "$db" -e "SELECT (SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'commons') = 0 OR (SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'commons') > 0")" \
    || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
cm_apply=""
if [ "$commons_off" = 0 ]; then
    cm_error="$(mktemp)"
    if ! cm_apply="$(commons apply-sql --dir "$COMMONS_DIR" 2>"$cm_error")"; then
        echo "$(tail -n 1 "$cm_error"); nothing changed"
        rm -f "$cm_error"
        exit 2
    fi
    rm -f "$cm_error"
fi
# Fellowships (parallax_eqemu/eradata/fellowships.py; 2026-11-20): Fellow_Wyllie + the insignia + the rule (opt-in), and
# the aura-kits child: on with fellowships (owner 2026-11-20), off only after its own undo. Apply halves only.
FELLOWSHIPS_DIR="${FELLOWSHIPS_DIR:-$PKG/parallax_eqemu/eradata/fellowships_data}"
step_off() { mysql -N "$db" -e "SELECT (SELECT COUNT(*) FROM parallax_steps_on WHERE step = '$1') = 0 OR (SELECT COUNT(*) FROM parallax_steps_off WHERE step = '$1') > 0"; }
fellowships_off="$(step_off fellowships)" || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
# Real elevators (parallax_eqemu/eradata/elevators.py; owner ruling 2026-11-22: core zone function, standard build):
# parallax_lifts rows on every run where the engine is a lifts build, unless undone (engineering rollback). Set or
# removed before the lifts apply half, which reads them.
ev_engine="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.elevators engine --server-dir "$SERVER_DIR")" \
    || { echo "could not read the server's build; nothing changed"; exit 2; }
ev_undone="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'elevators'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
if [ "$ev_engine" = yes ] && [ "$ev_undone" = 0 ]; then elevators_off=0; else elevators_off=1; fi
if [ "$elevators_off" = 0 ]; then ev_lifts_cmd=apply-sql; else ev_lifts_cmd=off-sql; fi
if ! ev_lifts="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.elevators "$ev_lifts_cmd")"; then
    echo "elevators $ev_lifts_cmd failed; nothing changed"; exit 2
fi
# Boats across zones (parallax_eqemu/eradata/boats.py; owner GO 2026-11-21): parallax_boat_routes for ToB's boats build,
# opt-in (`bin/parallax-eqemu boats --host H allow`); an enabled route's old ship spawns are hidden. Restore half before
# the pack (every run), rows + hides after it while allowed, rows removed otherwise.
boats_off="$(step_off boats)" || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
if [ "$boats_off" = 0 ]; then bt_cmd=apply-sql; else bt_cmd=off-sql; fi
if ! bt_restore="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.boats restore-sql)" \
        || ! bt_after="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.boats "$bt_cmd" \
            $([ "$bt_cmd" = apply-sql ] && echo --era "$ERA"))"; then
    echo "boats $bt_cmd failed; nothing changed"; exit 2
fi
# Guild banners (parallax_eqemu/eradata/banners.py; owner GO 2026-11-28): the zones a banner may be planted in and the
# rule Guild:BannersEnabled from the banners switch, under the PoK guild hall; rows and
# rule removed/false otherwise. Applied after the switch is stored. The engine's parallax_guild_banners is never touched.
banners_off="$(step_off banners)" || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
bn_on="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.banners apply-sql)"
bn_off="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.banners off-sql)"
# Mercs A (parallax_eqemu/eradata/mercs_a.py; plan tasks 1.2/1.9): the mercs_a switches written as the engine rules
# MercsA:SystemOn/HiringPoK/RolePolicy (root dominates; root false while Spells:MaxTotalSlotsNPC < 63) and Tessa in PoK
# with her script while the step and the root are on; opt-in (`bin/parallax-eqemu mercs-a --host H allow`), all false
# and no Tessa otherwise. Applied after the switches are stored. The engine's contracts/operations/bots/kit are never touched.
mercs_a_off="$(step_off mercs_a)" || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
case "${MERCS_STEP:-}" in
    on) mercs_a_off=0 ;;
    off) mercs_a_off=1 ;;
    "") ;;
    *) echo "MERCS_STEP must be on or off"; exit 2 ;;
esac
if [ "$mercs_a_off" = 0 ]; then
    [ "$(cat "$SERVER_DIR/PARALLAX_BUILD")" = "9886996ab1ec10b7fdb3f3edf50f40e6cfc5ec4792b3db411b872b8c171fb638" ] || { echo "Mercs requires the matching public engine"; exit 2; }
elif [ -n "${MERCS_A:-}" ]; then
    echo "Enable the mercs_a step before setting its switches"; exit 2
fi
if [ "$mercs_a_off" = 0 ]; then ma_cmd=apply-sql; else ma_cmd=off-sql; fi
ma_after="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.mercs_a "$ma_cmd")" \
    || { echo "mercs_a $ma_cmd failed; nothing changed"; exit 2; }
kits_off="$(mysql -N "$db" -e "SELECT COUNT(*) > 0 FROM parallax_steps_off WHERE step = 'fellowship_kits'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
[ "$fellowships_off" = 0 ] || kits_off=1
fw_apply="" fk_apply=""
fw_error="$(mktemp)"
if [ "$fellowships_off" = 0 ] && ! fw_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.fellowships apply-sql --dir "$FELLOWSHIPS_DIR" 2>"$fw_error")"; then
    echo "$(tail -n 1 "$fw_error"); nothing changed"; rm -f "$fw_error"; exit 2
fi
if [ "$kits_off" = 0 ] && ! fk_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.fellowship_kits apply-sql --dir "$FELLOWSHIPS_DIR" 2>"$fw_error")"; then
    echo "$(tail -n 1 "$fw_error"); nothing changed"; rm -f "$fw_error"; exit 2
fi
rm -f "$fw_error"
# Pets repair (parallax_eqemu/eradata/pets.py; 2026-11-20): the pet-power variant NPCs ours lacks, from vanilla, added
# once (apply half only, after the pack). Opt-in like commons.
PETS_DIR="${PETS_DIR:-$PKG/parallax_eqemu/eradata/pets_data}"
pets() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.pets "$@"; }
pets_off="$(mysql -N "$db" -e "SELECT (SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'pets') = 0 OR (SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'pets') > 0")" \
    || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
pt_apply=""
if [ "$pets_off" = 0 ]; then
    pt_error="$(mktemp)"
    if ! pt_apply="$(pets apply-sql --dir "$PETS_DIR" 2>"$pt_error")"; then
        echo "$(tail -n 1 "$pt_error"); nothing changed"
        rm -f "$pt_error"
        exit 2
    fi
    rm -f "$pt_error"
fi
# Nedaria's Landing (parallax_eqemu/eradata/nedaria.py; owner GO 2026-11-06): vanilla's rows added once, its zone row
# at 6 (restore half before the pack, apply half after it). Opt-in like ldon.
NEDARIA_DIR="${NEDARIA_DIR:-$PKG/parallax_eqemu/eradata/nedaria_data}"
nedaria() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.nedaria "$@"; }
nedaria_off="$(mysql -N "$db" -e "SELECT (SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'nedaria') = 0 OR (SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'nedaria') > 0")" \
    || { echo "could not read parallax_steps_on/off; nothing changed"; exit 2; }
nd_apply=""
nd_restore=""
if [ "$nedaria_off" = 0 ]; then
    nd_error="$(mktemp)"
    if ! nd_restore="$(nedaria restore-sql 2>"$nd_error")" || ! nd_apply="$(nedaria apply-sql --dir "$NEDARIA_DIR" 2>"$nd_error")"; then
        echo "$(tail -n 1 "$nd_error"); nothing changed"
        rm -f "$nd_error"
        exit 2
    fi
    rm -f "$nd_error"
fi
# Target of Target for every character (parallax_eqemu/eradata/hott.py; owner 2026-11-23): both states' SQL now
if ! hott_on="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.hott on-sql)" \
    || ! hott_off="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.hott off-sql)"; then
    echo "hott sql failed; nothing changed"; exit 2
fi
# Guild bank in PoK (parallax_eqemu/eradata/guildbank.py; owner 2026-11-30): both states' SQL now
if ! gb_on="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.guildbank on-sql)" \
    || ! gb_off="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.guildbank off-sql)"; then
    echo "guildbank sql failed; nothing changed"; exit 2
fi
# Personal tribute open early (parallax_eqemu/eradata/personaltribute.py; owner 2026-12-01): both states' SQL now
if ! pt_on="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.personaltribute on-sql)" \
    || ! pt_off="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.personaltribute off-sql)"; then
    echo "personaltribute sql failed; nothing changed"; exit 2
fi
# Parcel merchant at every bank (parallax_eqemu/eradata/parcelbank.py; owner design 2026-12-03): both states' SQL now
if ! pb_on="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.parcelbank on-sql)" \
    || ! pb_off="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.parcelbank off-sql)"; then
    echo "parcelbank sql failed; nothing changed"; exit 2
fi
# the state this run applies: the switch asked for, else the stored one, and parcels likewise. Never set (NULL) and
# not asked for = untouched: no preflight and no rows, so it can't block an unrelated era run (coordinator ruling on
# codex-review-parcels3 finding 1). Once set, the refusal (review codex-review-parcels-20261204T024944Z): rows at its
# keys it does not own, a changed bank anchor (on) or an edited owned row (off) stop the run here, before anything
# changes. Each stream checks again as its first statement.
pb_value=""; case "${PARCELBANK:-}" in on) pb_value=1 ;; off) pb_value=0 ;; esac
pc_value=""; case "${PARCELS:-}" in on) pc_value=1 ;; off) pc_value=0 ;; esac
pb_state="$(mysql -N "$db" -e "$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.parcelbank state-sql "${pb_value:--}" "${pc_value:--}")")" \
    || { echo "could not read the parcelbank state; nothing changed"; exit 2; }
case "$pb_state" in on|off|untouched) ;; *) echo "could not read the parcelbank state (got '$pb_state'); nothing changed"; exit 2 ;; esac
if [ "$pb_state" != untouched ]; then
    pb_conflicts="$(mysql -N "$db" -e "$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.parcelbank conflicts-sql "$pb_state")")" \
        || { echo "could not read the parcelbank conflicts; nothing changed"; exit 2; }
    if [ "$pb_conflicts" != 0 ]; then
        echo "parcelbank $pb_state refused: ${pb_conflicts:-unreadable} conflicting rows (foreign rows at its ids or list, a changed bank spawn, or an edited row to remove); nothing changed"
        exit 2
    fi
fi
pb_switch=""
[ -n "$pb_value" ] && pb_switch="$(printf 'UPDATE parallax_server SET parcelbank = %s WHERE id = 1;' "$pb_value")"
# AA switches (parallax_eqemu/eradata/aaswitch.py; owner 2026-11-23): names checked now, applied after the stop
if [ -n "${AA_SWITCHES:-}" ] && ! PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.aaswitch parse "$AA_SWITCHES"; then
    echo "AA_SWITCHES not valid (above); nothing changed"; exit 2
fi
if [ -n "${MERCS_A:-}" ] && ! PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.mercs_a parse "$MERCS_A"; then
    echo "MERCS_A not valid (above); nothing changed"; exit 2
fi
# AA era fixes (parallax_eqemu/eradata/aafix.py; owner 2026-11-23): Hastened Turn Undead to PoP, Channeling Focus and
# Ayonae's Tutelage added, Subtlety/Deftness classes, the Drakkin breaths Drakkin only. On unless undone.
aafix_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'aafix'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
af_apply=""
if [ "$aafix_off" = 0 ] && ! af_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.aafix apply-sql)"; then
    echo "aafix apply-sql failed; nothing changed"; exit 2
fi
# Classic movement from TAKP (parallax_eqemu/eradata/movement.py; coordinator GO 2026-11-23): TAKP's grids and roam
# boxes on our still spawn points. On unless undone; applied after the eralock and dedupe applies, which rewrite spawns.
MOVEMENT_DIR="${MOVEMENT_DIR:-$PKG/parallax_eqemu/eradata/movement_data}"
movement_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'movement'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
mv_apply=""
if [ "$movement_off" = 0 ] && ! mv_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.movement apply-sql \
        --dir "$MOVEMENT_DIR")"; then
    echo "movement apply-sql failed; nothing changed"; exit 2
fi
# Pet NPC repoint (parallax_eqemu/eradata/petfix.py; coordinator GO 2026-11-24): vanilla's NPCs for the pets rows whose
# npc ids hold other NPCs, at our ids; the Resupply Agent's list. On unless undone; applied after the pets import, whose
# spell sets our copies use.
PETFIX_DIR="${PETFIX_DIR:-$PKG/parallax_eqemu/eradata/pets_data}"
petfix_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'petfix'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
pf_apply=""
if [ "$petfix_off" = 0 ] && ! pf_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.petfix apply-sql \
        --dir "$PETFIX_DIR")"; then
    echo "petfix apply-sql failed; nothing changed"; exit 2
fi
# NPC fixes (parallax_eqemu/eradata/npcfix.py; owner 2026-11-28): vanilla's titles where ours are blank, two PoK
# guildmasters' spots. On unless undone; applied late, after the pets/petfix halves.
npcfix_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'npcfix'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
nx_apply=""
if [ "$npcfix_off" = 0 ] && ! nx_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.npcfix apply-sql)"; then
    echo "npcfix apply-sql failed; nothing changed"; exit 2
fi
# Racial faction mods for Froglok and Drakkin from vanilla (parallax_eqemu/eradata/racefactions.py; owner 2026-11-14).
RACEFACTIONS_DIR="${RACEFACTIONS_DIR:-$PKG/parallax_eqemu/eradata/racefactions_data}"
racefactions() { PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.racefactions "$@" --dir "$RACEFACTIONS_DIR"; }
racefactions_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'racefactions'")" \
    || { echo "could not read parallax_steps_off; nothing changed"; exit 2; }
rf_restore="" rf_apply=""
if [ "$racefactions_off" = 0 ]; then
    rf_error="$(mktemp)"
    if ! rf_restore="$(racefactions restore-sql 2>"$rf_error")" || ! rf_apply="$(racefactions apply-sql 2>"$rf_error")"; then
        echo "$(tail -n 1 "$rf_error"); nothing changed"
        rm -f "$rf_error"
        exit 2
    fi
    rm -f "$rf_error"
fi
if [ "${FORCE:-0}" != 1 ] && [ "${ERA_NO_LAUNCHER:-0}" != 1 ]; then
    online="$(players_online_now)"
    if [ "$online" != 0 ]; then
        echo "$online player(s) online; ask them to log out or use --force"
        exit 3
    fi
fi

gmtools_off="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'gmtools'")" \
    || { echo "could not read gmtools off state; nothing changed"; exit 2; }
gmtools_apply=""
if [ "$gmtools_off" = 0 ] && ! gmtools_apply="$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.gmtools apply-sql)"; then
    echo "gmtools generator failed; nothing changed"; exit 2
fi

apply() {  # one SQL stream, one transaction
    { echo "START TRANSACTION;"; cat; echo "COMMIT;"; } | mysql "$db"
}

PYTHONPATH="$PKG" python3 -m parallax_eqemu.hotzones_era preflight --server-dir "$SERVER_DIR" --database "$db" || exit 2
log "somleftovers database precheck"
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.somleftovers precheck-sql | mysql "$db"

log "somleftovers quest precheck"
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.somleftovers_quests precheck \
    --quests "$SERVER_DIR/quests" --backup "$SERVER_DIR/parallax-backups/somleftovers-quests" --database "$db"

[ "${ERA_NO_LAUNCHER:-0}" = 1 ] || launcher_stop
if [ -n "$PARALLAX_TIME_ZONE" ] && [ "${ERA_NO_LAUNCHER:-0}" != 1 ]; then
    log "time zone apply"
    if ! PYTHONPATH="$PKG" python3 -m parallax_eqemu.timezone apply --database "$db" --server-dir "$SERVER_DIR"; then
        launcher_start
        echo "time-zone application failed; game restarted; inspect applied status and original-state ledger"
        exit 1
    fi
fi
log "purge saved zone spawns"
echo "DELETE FROM zone_state_spawns;" | apply
if [ "$tradeskills_off" = 0 ]; then
    log "tradeskills restore"
    printf '%s\n' "$ts_restore" | apply
else
    log "tradeskills off (undone; \`bin/parallax-eqemu tradeskills allow\` turns it back on)"
fi
if [ "$npcflags_off" = 0 ]; then
    log "npcflags restore"
    printf '%s\n' "$nf_restore" | apply
else
    log "npcflags off (undone; \`bin/parallax-eqemu npcflags allow\` turns it back on)"
fi
if [ "$racefactions_off" = 0 ]; then
    log "racefactions restore"
    printf '%s\n' "$rf_restore" | apply
else
    log "racefactions off (undone; \`bin/parallax-eqemu racefactions allow\` turns it back on)"
fi
if [ "$specb_off" = 0 ]; then
    log "specb restore"
    printf '%s\n' "$sb_restore" | apply
    specb_quests restore
else
    log "specb off (undone; \`bin/parallax-eqemu specb allow\` turns it back on)"
fi
if [ "$stacks_off" = 0 ]; then
    log "stacks restore"
    printf '%s\n' "$st_restore" | apply
else
    log "stacks off (undone; \`bin/parallax-eqemu stacks allow\` turns it back on)"
fi
log "eralock restore"
printf '%s\n' "$el_restore" | apply
log "dedupe restore"
printf '%s\n' "$dd_restore" | apply
log "boats restore"
printf '%s\n' "$bt_restore" | apply
log "lifts restore"
printf '%s\n' "$lf_restore" | apply
log "GD castle restore"
printf '%s\n' "$gc_restore" | apply
log "doorsplit restore"
printf '%s\n' "$ds_restore" | apply
log "spellprune restore"
printf '%s\n' "$sp_restore" | apply
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.somleftovers_quests restore \
    --quests "$SERVER_DIR/quests" --backup "$SERVER_DIR/parallax-backups/somleftovers-quests" --database "$db"
log "somleftovers restore"
printf '%s\n' "$sl_restore_npcs" | apply
if [ "$startlight_off" = 0 ]; then
    log "startlight restore"
    printf '%s\n' "$sl_restore" | apply
else
    log "startlight off (undone; \`bin/parallax-eqemu startlight allow\` turns it back on)"
fi
if [ "$ornaments_off" = 0 ]; then
    log "ornaments restore"
    printf '%s\n' "$or_restore" | apply
else
    log "ornaments off (undone; \`bin/parallax-eqemu ornaments allow\` turns it back on)"
fi
if [ "$revamps_off" = 0 ]; then
    log "revamps restore"
    printf '%s\n' "$rv_restore" | apply
else
    log "revamps off (not allowed on this server, or undone; \`bin/parallax-eqemu revamps --host H allow\` turns it on)"
fi
if [ "$ldon_off" = 0 ]; then
    log "ldon restore"
    printf '%s\n' "$ld_restore" | apply
else
    log "ldon off (not allowed on this server, or undone; \`bin/parallax-eqemu ldon --host H allow\` turns it on)"
fi
if [ "$nedaria_off" = 0 ]; then
    log "nedaria restore"
    printf '%s\n' "$nd_restore" | apply
else
    log "nedaria off (not allowed on this server, or undone; \`bin/parallax-eqemu nedaria --host H allow\` turns it on)"
fi
if [ "$apply_pack" = 1 ]; then
    for file in $PACK_FILES; do
        log "apply $file ($version)"
        apply < "$PACK/$file"
    done
    if [ "$(combo_count)" -le 0 ]; then
        echo "parallax_era_combos is empty after the pack; era not set; server left stopped"
        exit 1
    fi
fi
# The pack files above may touch rows the layer needs, so it prechecks again here; a refusal or failure must not leave
# the server down: the rest of the era applies, the launcher starts, and the layer stays unrecorded for the next run.
log "audit layer"
applied=0
MODE=apply PACK="$PACK" EDITION="$edition" SERVER_DIR="$SERVER_DIR" SERVER_USER="$SERVER_USER" bash "$AUDIT" \
    || applied=$?
case "$applied" in 0) ;; 2) audit_state=refused ;; *) audit_state=failed ;; esac
if [ -n "$sb_switches" ]; then
    log "specb switches ${SPECB}"
    printf '%s\n' "$sb_switches" | apply
fi
if [ -n "$sl_switch" ]; then
    log "startlight switch ${STARTLIGHT}"
    printf '%s\n' "$sl_switch" | apply
fi
if [ -n "$or_switches" ]; then
    log "ornament switches ${ORNAMENTS}"
    printf '%s\n' "$or_switches" | apply
fi
if [ "$specb_off" = 0 ]; then
    log "specb combos"
    printf '%s\n' "$sb_combos" | apply
fi
log "era $ERA"
PYTHONPATH="$PKG" python3 -m parallax_eqemu.era layer-c --era "$ERA" | apply
# revamps before the category switches (they tag its loot rows by item like any other) and before stacks (it raises
# its items); after the pack, which reloads the item eras and tag originals the step adds to
if [ "$revamps_off" = 0 ]; then
    log "revamps apply"
    printf '%s\n' "$rv_apply" | apply
    revamps_quests apply
fi
if [ "$ldon_off" = 0 ]; then
    log "ldon apply"
    printf '%s\n' "$ld_apply" | apply
fi
if [ "$nedaria_off" = 0 ]; then
    log "nedaria apply"
    printf '%s\n' "$nd_apply" | apply
fi
if [ "$commons_off" = 0 ]; then
    log "commons apply"
    printf '%s\n' "$cm_apply" | apply
else
    log "commons off (not allowed on this server, or undone; \`bin/parallax-eqemu commons --host H allow\` turns it on)"
fi
if [ "$pets_off" = 0 ]; then
    log "pets apply"
    printf '%s\n' "$pt_apply" | apply
else
    log "pets off (not allowed on this server, or undone; \`bin/parallax-eqemu pets --host H allow\` turns it on)"
fi
if [ "$petfix_off" = 0 ]; then
    log "petfix apply"
    printf '%s\n' "$pf_apply" | apply
else
    log "petfix off (undone; \`bin/parallax-eqemu petfix allow\` turns it back on)"
fi
if [ "$npcfix_off" = 0 ]; then
    log "npcfix apply"
    printf '%s\n' "$nx_apply" | apply
else
    log "npcfix off (undone; \`bin/parallax-eqemu npcfix allow\` turns it back on)"
fi
if [ "$fellowships_off" = 0 ]; then
    log "fellowships apply"
    printf '%s\n' "$fw_apply" | apply
    if [ "$kits_off" = 0 ]; then
        log "fellowship_kits apply"
        printf '%s\n' "$fk_apply" | apply
    fi
else
    log "fellowships off (not allowed on this server, or undone; \`bin/parallax-eqemu fellowships --host H allow\` turns it on)"
fi
fw_state=off; [ "$fellowships_off" = 0 ] && fw_state=on   # Randall_of_the_Fellows' script (PoK) only while the step is on
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.fellowships_quest quest --quests "$SERVER_DIR/quests" --state "$fw_state"
if [ "$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'spellunlock'")" = 0 ]; then
    log "spellunlock: the disputed spells and discs open, their scrolls and tomes sold"
    printf '%s\n' "$su_apply" | apply
else
    log "spellunlock off (undone; \`bin/parallax-eqemu spellunlock --host H allow\` turns it on)"
fi
if [ "$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'parcelmoney'")" = 0 ]; then
    log "parcelmoney: the parcels' money item 99990 in place"
    printf '%s\n' "$pm_apply" | apply
else
    log "parcelmoney off (undone; \`bin/parallax-eqemu parcelmoney --host H allow\` turns it on)"
fi
log "translocators: the six extra translocator category rows"
printf '%s\n' "$tl_categories" | apply
if [ "$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'lockedtomes'")" = 0 ]; then
    log "lockedtomes: the era-locked tomes in the unobtainable category"
    printf '%s\n' "$lt_categories" | apply
else
    log "lockedtomes off (undone; \`bin/parallax-eqemu lockedtomes --host H allow\` turns it on)"
fi
if [ "$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'spellvendors'")" = 0 ]; then
    log "spellvendors: drop- and quest-only spells off the merchants"
    printf '%s\n' "$sv_categories" | apply
else
    log "spellvendors off (undone; \`bin/parallax-eqemu spellvendors --host H allow\` turns it on)"
fi
if [ "$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'berserkerkit'")" = 0 ]; then
    log "berserkerkit: Berserker items at every era in PoK and the starting cities"
    printf '%s\n' "$bk_apply" | apply
else
    log "berserkerkit off (undone; \`bin/parallax-eqemu berserkerkit --host H allow\` turns it on)"
fi
log "category switches ${SWITCHES:-as stored}"
printf '%s\n' "$switch_sql" | apply
# the Dais reads the translocator switch as parallax_server.translocators (registry server:translocators:1)
mysql "$db" -e "UPDATE parallax_server SET translocators = (SELECT COUNT(*) FROM parallax_switches WHERE category = 'translocator' AND state = 'off') = 0 WHERE id = 1"
log "translocators quests"
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.translocators apply --quests "$SERVER_DIR/quests" \
    --backup "$SERVER_DIR/parallax-backups/translocators-quests"
if [ -n "${THRONE:-}" ]; then
    log "Throne of Heroes $THRONE"
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.era throne-sql "$THRONE" | apply
    throne_value=0; [ "$THRONE" = on ] && throne_value=1
    mysql "$db" -e "UPDATE parallax_server SET throne = $throne_value WHERE id = 1"
fi
if [ "$tradeskills_off" = 0 ]; then
    log "tradeskills era $ERA"
    printf '%s\n' "$ts_apply" | apply
fi
# Parcels and the bank parcel merchants (parcelbank.py): one transaction holds the parcels switch write, the
# parcelbank switch write (each when asked) and the rows; on only while both are on. It runs before npcflags apply,
# which reads the parcels switch: a failure here leaves both switches and all rows as they were. If npcflags apply
# fails after it, the switches and bank merchants are written but the rule/flags are not: verify_era's npcflags
# check names it, and a rerun of the same era run finishes it (codex-review-parcels2 finding 5).
[ -n "${PARCELS:-}" ] && log "parcels switch $PARCELS"
log "parcel merchant at every bank: $pb_state${PARCELBANK:+ (switch $PARCELBANK)}"
pc_switch=""
[ -n "$pc_value" ] && pc_switch="$(printf 'UPDATE parallax_server SET parcels = %s WHERE id = 1;' "$pc_value")"
pb_stream=""; case "$pb_state" in on) pb_stream="$pb_on" ;; off) pb_stream="$pb_off" ;; esac   # untouched: none
if [ -n "$pc_switch$pb_switch$pb_stream" ] \
    && ! { for line in "$pc_switch" "$pb_switch" "$pb_stream"; do if [ -n "$line" ]; then printf '%s\n' "$line"; fi; done; } | apply; then
    echo "parcels/parcelbank $pb_state failed and was rolled back (both switches unchanged); see above"; exit 1
fi
if [ "$npcflags_off" = 0 ]; then
    log "npcflags apply"
    printf '%s\n' "$nf_apply" | apply
fi
if [ "$racefactions_off" = 0 ]; then
    log "racefactions apply"
    printf '%s\n' "$rf_apply" | apply
fi
if [ "$aafix_off" = 0 ]; then
    log "aafix apply"
    printf '%s\n' "$af_apply" | apply
else
    log "aafix off (undone; \`bin/parallax-eqemu aafix allow\` turns it back on)"
fi
if [ "$specb_off" = 0 ]; then
    log "specb apply"
    printf '%s\n' "$sb_apply" | apply
    specb_quests apply
fi
if [ "$fellowships_off" = 0 ]; then
    # after the category switches and spec B, which hide TSS items on lists (fellowships.py open_sql)
    log "fellowships open"
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.fellowships open-sql | apply
fi
log "eralock apply"
printf '%s\n' "$el_apply" | apply
log "dedupe apply"
printf '%s\n' "$dd_apply" | apply
# day/night controller files (parallax_eqemu/eradata/daynight.py; 2026-11-24): its NPC rows come with the dedupe fills
# its spawn entry windows as this server has them after the SQL above (split groups' ids differ between servers)
dn_windows="$(mktemp)"
mysql -N --batch "$db" -e "$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.daynight windows-sql)" > "$dn_windows"
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.daynight apply-files --quests "$SERVER_DIR/quests" \
    --windows-tsv "$dn_windows" | sed 's/^/[parallax] /'
rm -f "$dn_windows"
# check_turn_in hand-ins in the 2-argument form our items.lua takes (parallax_eqemu/eradata/questfix.py; 2026-11-24)
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.questfix apply --quests "$SERVER_DIR/quests" \
    --backup "$SERVER_DIR/parallax-backups/questfix" | sed 's/^/[parallax] /'
if [ "$movement_off" = 0 ]; then
    log "movement apply"
    printf '%s\n' "$mv_apply" | apply
else
    log "movement off (undone; \`bin/parallax-eqemu movement allow\` turns it back on)"
fi
if [ "$boats_off" = 0 ]; then
    log "boats apply"
else
    log "boats off (not allowed on this server, or undone; \`bin/parallax-eqemu boats --host H allow\` turns it on; needs ToB's boats build)"
fi
if [ -n "${BOATS:-}" ]; then
    log "boats switch $BOATS"
    boats_value=0; [ "$BOATS" = on ] && boats_value=1
    mysql "$db" -e "UPDATE parallax_server SET boats = $boats_value WHERE id = 1"
fi
if [ -n "${HOTT:-}" ]; then
    log "Target of Target switch $HOTT"
    hott_value=0; [ "$HOTT" = on ] && hott_value=1
    mysql "$db" -e "UPDATE parallax_server SET hott = $hott_value WHERE id = 1"
fi
# the server is stopped here, so the grants land in no zone's loaded profile
hott_state="$(mysql -N "$db" -e "SELECT IF(COALESCE(hott, 1) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
log "Target of Target for every character: ${hott_state:-on}"
if [ "${hott_state:-on}" = off ]; then printf '%s\n' "$hott_off" | apply; else printf '%s\n' "$hott_on" | apply; fi
# Preserve a previously disabled legacy banner step when upgrading a hall that was already on.
if [ "$banners_off" != 0 ]; then
    mysql "$db" -e "UPDATE parallax_server SET banners=0 WHERE id=1 AND guildbank=1 AND banners=1
        AND EXISTS (SELECT 1 FROM parallax_switch_registry WHERE id='banners' AND kind='step')"
fi
if [ -n "${GUILDBANK:-}" ]; then
    log "guild bank switch $GUILDBANK"
    gb_value=0; [ "$GUILDBANK" = on ] && gb_value=1
    mysql "$db" -e "UPDATE parallax_server SET banners = IF($gb_value = 1 AND COALESCE(guildbank,0) = 0, COALESCE(banners,1), banners), guildbank = $gb_value WHERE id = 1"
fi
gb_state="$(mysql -N "$db" -e "SELECT IF(COALESCE(guildbank, 0) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
log "guild bank in Plane of Knowledge: ${gb_state:-off}"
if [ "${gb_state:-off}" = on ]; then printf '%s\n' "$gb_on" | apply; else printf '%s\n' "$gb_off" | apply; fi
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.guildbank quests --quests "$SERVER_DIR/quests" --state "${gb_state:-off}"
# the guild vault (guildhall) always up like PoK while the guild bank switch is on (owner 2026-12-01)
log "guild vault static zone: ${gb_state:-off}"
PYTHONPATH="$PKG" python3 -m parallax_eqemu.server_config vault-zone --file "$CONFIG" --state "${gb_state:-off}"
if [ -n "${PERSONALTRIBUTE:-}" ]; then
    log "personal tribute switch $PERSONALTRIBUTE"
    pt_value=0; [ "$PERSONALTRIBUTE" = on ] && pt_value=1
    mysql "$db" -e "UPDATE parallax_server SET personaltribute = $pt_value WHERE id = 1"
fi
pt_state="$(mysql -N "$db" -e "SELECT IF(COALESCE(personaltribute, 0) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
log "personal tribute open early: ${pt_state:-off}"
if [ "${pt_state:-off}" = on ]; then printf '%s\n' "$pt_on" | apply; else printf '%s\n' "$pt_off" | apply; fi
if [ -n "${AA_SWITCHES:-}" ]; then
    log "AA switches $AA_SWITCHES"
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.aaswitch write-sql "$AA_SWITCHES" | apply
fi
aa_states="$(mysql -N "$db" -e "$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.aaswitch states-sql)")"
log "AA switches apply (stored: ${aa_states:-none, every switch at its default}), level cap at Character:MaxLevel"
{ PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.aaswitch uncap-sql
  PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.aaswitch apply-sql "$aa_states"
  PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.aaswitch cap-sql; } | apply
aa_inert="$(mysql -N "$db" -e "$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.aaswitch held-sql "$aa_states")" | wc -l)"
if [ "${aa_inert:-0}" -gt 0 ]; then
    log "AA switches: $aa_inert owned AA(s) inert while their switch is off (\`aa-switch ... on\` brings them back)"
fi
printf '%s\n' "$bt_after" | apply
if [ -n "${BANNERS:-}" ]; then
    log "guild banners switch $BANNERS"
    banners_value=0; [ "$BANNERS" = on ] && banners_value=1
    mysql "$db" -e "UPDATE parallax_server SET banners = $banners_value WHERE id = 1"
fi
bn_state=off
# Retain existing prepared rows on legacy allowed installs. A new hall needs no separate allow step.
if [ "$gb_state" = on ] || [ "$banners_off" = 0 ]; then
    bn_after=$bn_on
    bn_state="$(mysql -N "$db" -e "SELECT IF(COALESCE(guildbank,0) = 1 AND COALESCE(banners, 0) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
    log "guild banners apply (switch $bn_state)"
else
    bn_after=$bn_off
    log "guild banners off (guild hall off)"
fi
printf '%s\n' "$bn_after" | apply
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.banners quest --quests "$SERVER_DIR/quests" --state "$bn_state"
case "${MERCS_STEP:-}" in
    on) printf "%s\n" "DELETE FROM parallax_steps_off WHERE step='mercs_a';" "INSERT IGNORE INTO parallax_steps_on (step) VALUES ('mercs_a');" | apply ;;
    off) printf "%s\n" "DELETE FROM parallax_steps_on WHERE step='mercs_a';" "INSERT IGNORE INTO parallax_steps_off (step) VALUES ('mercs_a');" | apply ;;
esac
if [ -n "${MERCS_A:-}" ]; then
    log "mercs a switches $MERCS_A"
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.mercs_a switch-sql "$MERCS_A" | apply
fi
if [ "$mercs_a_off" = 0 ]; then
    log "mercs a apply ($(mysql -N "$db" -e "$(PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.mercs_a status-sql)" | tr '\t' ' '))"
else
    log "mercs a off (not allowed on this server, or undone; \`bin/parallax-eqemu mercs-a --host H allow\` turns it on)"
fi
printf '%s\n' "$ma_after" | apply
ma_state=off      # Tessa's script (PoK) only while the step and the root switch are on
[ "$mercs_a_off" = 0 ] && [ "$(mysql -N "$db" -e "SELECT COALESCE(mercs_a, 0) FROM parallax_server WHERE id = 1")" = 1 ] && ma_state=on
PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.mercs_a quest --quests "$SERVER_DIR/quests" --state "$ma_state"
# the boat-only zones (erudsxing) are always-on only while the route ships sail (owner ruling 2026-11-22); the server
# is stopped here, so the launcher reads the list at its start below
# (Kunark: timorous, firiona, overthere while their routes sail, from era 1)
boats_sail="$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_boat_routes WHERE enabled = 1")"
sail_zones="$(mysql -N "$db" -e "SELECT COALESCE(GROUP_CONCAT(DISTINCT LOWER(zone)), '') FROM parallax_boat_routes WHERE enabled = 1")"
if [ "${boats_sail:-0}" -gt 0 ]; then boat_zones=on; else boat_zones=off; fi
log "boat-only zones always on: $boat_zones${sail_zones:+ (routes through $sail_zones)}"
PYTHONPATH="$PKG" python3 -m parallax_eqemu.server_config boat-zones --file "$CONFIG" --state "$boat_zones" \
    --sailing "${sail_zones:-}"
if [ "$elevators_off" = 0 ]; then
    log "elevators apply"
else
    if [ "$ev_undone" != 0 ]; then
        log "elevators off (undone, an engineering rollback; \`bin/parallax-eqemu elevators --host H allow\` clears it)"
    else
        log "elevators off (this server's engine is not a lifts build; on with ToB's lifts build)"
    fi
fi
printf '%s\n' "$ev_lifts" | apply
log "lifts apply"
printf '%s\n' "$lf_apply" | apply
log "doorsplit apply"
printf '%s\n' "$ds_apply" | apply
log "GD castle apply"
{ if [ -n "${GD_POM_CASTLE:-}" ]; then gdcastle state-sql "$GD_POM_CASTLE"; fi; printf '%s\n' "$gc_apply"; } | apply
if [ "$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'spellprune'")" = 0 ]; then
    log "spellprune apply"
    printf '%s\n' "$sp_apply" | apply
else
    log "spellprune off (undone; \`bin/parallax-eqemu spellprune --host H allow\` turns it on)"
fi
if [ "$startlight_off" = 0 ]; then
    log "startlight apply"
    printf '%s\n' "$sl_apply" | apply
fi
if [ "$ornaments_off" = 0 ]; then
    log "ornaments apply"
    printf '%s\n' "$or_apply" | apply
    epic="$(mysql -N "$db" -e "SELECT IF(COALESCE((SELECT state FROM parallax_ornament_switches WHERE name = 'epic_ornaments'), 0) = 1, 'on', 'off')")"
    ornaments quest --quests "$SERVER_DIR/quests" --state "${epic:-off}"
fi
# Migrate only the exact legacy owned manifest before events refreshes its ledger.
if [ "$holidays_off" = 0 ]; then
    log "openworld holidays apply (explicit opt-in)"
    printf '%s\n' "$holidays_apply" | apply
    holidays_quests apply
elif [ "$holidays_cleanup" = 1 ]; then
    # All refusal checks happened before launcher_stop; only exact owned legacy content is removed.
    printf '%s\n' "$holidays_undo" | apply
    holidays_quests restore
    log "openworld holidays off (separate opt-in; owned installation cleaned)"
else
    log "openworld holidays off (separate opt-in)"
fi
# events before stacks: the items it adds are raised by the stacks step like any other
if [ "$events_off" = 0 ]; then
    log "events apply"
    printf '%s\n' "$ev_apply" | apply
    events_quests apply
else
    log "events off (not allowed on this server, or undone; \`bin/parallax-eqemu events --host H allow\` turns it on)"
fi
if [ "$stacks_off" = 0 ]; then
    log "stacks apply"
    printf '%s\n' "$st_apply" | apply
fi
if [ "$gmtools_off" = 0 ]; then
    log "gmtools apply"
    printf '%s\n' "$gmtools_apply" | apply
else
    log "gmtools off (undone; parallax-eqemu gmtools allow turns it back on)"
fi
# Last content pass: no earlier pack/import/quest step can resurrect Gozer.
if [ "$(mysql -N "$db" -e "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'somleftovers'")" = 0 ]; then
    log "somleftovers apply"
    printf '%s\n' "$sl_apply_npcs" | apply
    PYTHONPATH="$PKG" python3 -m parallax_eqemu.eradata.somleftovers_quests apply \
        --quests "$SERVER_DIR/quests" --backup "$SERVER_DIR/parallax-backups/somleftovers-quests" --database "$db"
else
    log "somleftovers off (undone; \`bin/parallax-eqemu somleftovers --host H allow\` turns it on)"
fi
mysql "$db" -e "UPDATE parallax_server SET era = $ERA, pack_version = '$version', hardening_version = '$version' WHERE id = 1"
log "category switches for re-added merchant rows (spellvendors, berserkerkit)"
printf '%s\n' "$late_switch_sql" | apply
log "switch registry"
printf '%s\n' "$sr_sql" | apply
PYTHONPATH="$PKG" python3 -m parallax_eqemu.hotzones_teek apply --database "$db" --server "$SERVER_DIR"
# Refresh an explicitly installed read-only probe after all other quest owners.
PYTHONPATH="$PKG" python3 -m parallax_eqemu.hotzones_era apply --server-dir "$SERVER_DIR" --database "$db"
if [ "$edition" = parallax-ldon ]; then
    bash "$PKG/remote/pok_safe.sh" apply "$db"
fi
if [ "${ERA_NO_LAUNCHER:-0}" != 1 ]; then
    launcher_start
    wait_for_zone_count 1 300
    if [ -n "$PARALLAX_TIME_ZONE" ]; then
        PYTHONPATH="$PKG" python3 -m parallax_eqemu.timezone finalize --database "$db" --server-dir "$SERVER_DIR"
    fi
fi
if [ -n "$audit_state" ]; then
    running="the server is running"
    [ "${ERA_NO_LAUNCHER:-0}" != 1 ] || running="no launcher (ERA_NO_LAUNCHER=1)"
    echo "WARNING: era $ERA set and pack $version applied, but the audit layer was $audit_state (above) and is not" \
         "recorded; $running; fix the cause and run era again to apply the layer"
    exit 4
fi
mysql "$db" -e "REPLACE INTO parallax_parity_rollout (id,at) VALUES (1,UTC_TIMESTAMP())"
log "era $ERA applied with $version"
