#!/usr/bin/env bash
# Era checks for a PoP-template server with an era record. Run as root. Exit code = number of failures.
set -u
PKG="${PKG:-/opt/parallax-eqemu}"
SERVER_DIR="${SERVER_DIR:-/home/eqemu/server}"
CONFIG="$SERVER_DIR/eqemu_config.json"
PACK="${PACK:-$PKG/content/era}"
DB="$(jq -r '.server.database.db' "$CONFIG")"
tz_read_ok=1
if ! PARALLAX_TIME_ZONE="$(mysql -N "$DB" -e "SELECT IF(time_zone IS NULL, '', IF(time_zone = '', '<invalid-empty>', time_zone)) FROM parallax_server WHERE id = 1" 2>/dev/null)"; then tz_read_ok=0; fi
export PARALLAX_TIME_ZONE

failures=0

check() {
    local description="$1"; shift
    if "$@" >/dev/null 2>&1; then echo "PASS  $description"; else echo "FAIL  $description"; failures=$((failures + 1)); fi
}
sql() { mysql -N "$DB" -e "$1" 2>/dev/null; }
# Statements over 128 KiB cannot be one exec argument (MAX_ARG_STRLEN): send those on stdin.
sql_in() { mysql -N "$DB" 2>/dev/null; }
py() { PYTHONPATH="$PKG" python3 -m "$@"; }
pack() { jq -r "$1" "$PACK/pack.json"; }
is_count() { [[ "${1:-}" =~ ^[0-9]+$ ]]; }
count_is() { is_count "$1" && [[ "$1" = "$2" ]]; }

IFS=$'\t' read -r edition era_now pack_now hardening_now throne_now \
    < <(sql "SELECT edition, era, pack_version, hardening_version, throne FROM parallax_server WHERE id = 1")
version="$(pack .version)"
echo "== era (${edition:-no record}, era ${era_now:-?}, ${pack_now:-no pack})"
check "era recorded" bash -c "[[ '${era_now:-}' =~ ^[0-6]$ ]]"
check "pack $version applied (record: ${pack_now:-none}, hardening: ${hardening_now:-none})" \
    bash -c '[[ "$1" =~ ^era-pack-v[0-9]+$ && "$2" = "$1" && "$3" = "$1" ]]' _ "$version" "${pack_now:-}" "${hardening_now:-}"
if [[ "${era_now:-}" =~ ^[0-6]$ ]]; then
    rules_out="$(py parallax_eqemu.era rules --era "$era_now" 2>/dev/null)"; rules_status=$?
    rule_lines=0
    while IFS=$'\t' read -r name value; do
        [[ -n "$name" ]] || continue
        rule_lines=$((rule_lines + 1))
        check "$name = $value" test "$(sql "select rule_value from rule_values where ruleset_id=1 and rule_name='$name'")" = "$value"
    done <<< "$rules_out"
    check "rules for era $era_now available" test "$rules_status" -eq 0 -a "$rule_lines" -ge 4
    # a bot's own mask beats the rule (bot_data.expansion_bitmask from bots 9055; bot_settings ExpansionBitmask before)
    bots_differ="$(py parallax_eqemu.era bots-differ-sql --era "$era_now" 2>/dev/null | mysql -N "$DB" 2>/dev/null | tail -1)"
    check "every bot's own expansion mask matches the era (${bots_differ:-?} differ)" count_is "$bots_differ" 0
    have_combos="$(sql "select count(*) from char_create_combinations")"
    want_combos="$(sql "select count(*) from parallax_era_combos where min_era <= $era_now")"
    check "character creation offers only this era's races and classes (${have_combos:-?} of ${want_combos:-?})" \
        bash -c '[[ "$1" =~ ^[0-9]+$ && "$1" -gt 0 && "$1" = "$2" ]]' _ "$have_combos" "$want_combos"
    check "no combination outside the pack" test "$(sql "select count(*) from char_create_combinations c
        left join parallax_era_combos p using (race, class, deity, start_zone) where p.race is null or p.min_era > $era_now")" = 0
    # a start row is "later" when its race/class has combos but none open at this era (spec B: Froglok home PoK
    # hides the Rathe Mountains combos while the PoK combos of the same race/class are open)
    check "no start zone for a later race or class is visible" test "$(sql "select count(*) from start_zones s
        where exists (select 1 from parallax_era_combos p where p.race = s.player_race and p.class = s.player_class)
        and not exists (select 1 from parallax_era_combos o where o.race = s.player_race and o.class = s.player_class and o.min_era <= $era_now)
        and not s.min_expansion > $era_now")" = 0
else
    check "rules for era ${era_now:-?} available" false
    check "character creation offers only this era's races and classes (no era recorded)" false
fi

echo "== hardening"
# the one exception: the PoK start hub below PoP (owner 2026-11-25), only while spec B recorded it
# and the guild vault (guildhall 345 version 0) while the guild bank switch is on (owner 2026-12-01)
check "no zone bypasses the expansion check (but the PoK hub spec B recorded)" test "$(sql "select count(*) from zone z
    where z.bypass_expansion_check = 1 and not exists (select 1 from parallax_specb_originals o where
    o.table_name = 'zone' AND o.k1 = z.id AND o.column_name = 'bypass_expansion_check')
    and not (z.zoneidnumber = 345 and z.short_name = 'guildhall' and z.version = 0
             and (select coalesce(max(guildbank), 0) from parallax_server where id = 1) = 1)")" = 0
keep="$(pack '.spell_keep | map(tostring) | join(",")')"
check "no travel spell targets a zone past LDoN (accepted: ${keep:-none})" test "$(sql "select count(*) from spells_new s
    join zone z on z.short_name = s.teleport_zone and z.version = 0
    where z.expansion > 6 and s.id not in (${keep:-0})")" = 0
throne_rows="$(sql "select count(*) from spells_new where id in (9177, 24075) and teleport_zone = 'poknowledge'")"
check "Throne of Heroes lands in PoK (${throne_rows:-?} of 2 spells)" count_is "$throne_rows" 2
check "Throne of Heroes switch matches the record (${throne_now:-unset})" \
    test "$(sql "select enabled from aa_ability where id = 511")" = "${throne_now:-unset}"

echo "== install time zone"
check "time-zone desired setting is readable" test "$tz_read_ok" = 1
if [ -n "$PARALLAX_TIME_ZONE" ] && [ "${ERA_NO_LAUNCHER:-0}" != 1 ]; then
    check "time-zone OS/service drop-ins match desired (source zone $PARALLAX_TIME_ZONE)" py parallax_eqemu.timezone verify --database "$DB" --server-dir "$SERVER_DIR"
else
    echo "PASS  time-zone unset (host unchanged), or isolated content proof without host application"
fi

echo "== tags and leaks"
# Between a v9.1 package push and its first era run these queries read tables only era_schema.sql creates (era.sh loads
# it): say so instead of "?" (coordinator 2026-11-12). The checks still FAIL until the era run.
v91_tables="$(sql "select count(*) from information_schema.tables where table_schema = database() and table_name in
    ('parallax_source_hides', 'parallax_hand_edit_active', 'parallax_restored_recipes')")"
unloaded=""
[ "$v91_tables" = 3 ] || unloaded="schema not loaded: the era run loads era_schema.sql"
found() { if [ -n "$1" ]; then echo "found $1${2:+ $2}"; else echo "${unloaded:-found ?}"; fi; }
# keys the recorded audit layer touched keep vanilla's own min_expansion: out of these two checks (Task 12 ruling C)
read -r matched expected < <(sql "$(py parallax_eqemu.eradata.items tag-check-sql --audit-keys)")
check "every tag in the pack is set ($(pack .tag_rows) rows${unloaded:+; $unloaded})" \
    test "${matched:-x}|${expected:-y}" = "$(pack .tag_rows)|$(pack .tag_rows)"
stale_now="$(sql "$(py parallax_eqemu.eradata.items stale-sql --audit-keys)")"
check "no stale era tags ($(found "${stale_now:-}"))" count_is "${stale_now:-}" 0
switch_now="$(sql "$(py parallax_eqemu.eradata.items switch-check-sql)")"
check "every category switch matches its state ($(found "${switch_now:-}" "out of place"))" count_is "${switch_now:-}" 0
check "no item later than LDoN obtainable in an era zone" test "$(sql "$(py parallax_eqemu.eradata.items leak-sql --specb)")" = 0

echo "== tradeskills (v9.1)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'tradeskills'")" = 1 ]; then
    echo "NOTE  tradeskills step is off (undone; \`bin/parallax-eqemu tradeskills allow\` turns it back on)"
elif [[ "${era_now:-}" =~ ^[0-6]$ ]]; then
    ts_now="$(sql "$(py parallax_eqemu.eradata.tradeskills check-sql --era "$era_now")")"
    check "tradeskills at era $era_now: listed and later recipes off, dead fishing/forage/ground rows hidden, restored items present, recipe containers at vanilla bagtype ($(found "${ts_now:-}" problems))" \
        count_is "${ts_now:-}" 0
fi

echo "== npc flags and parcels (v9.2)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'npcflags'")" = 1 ]; then
    echo "NOTE  npcflags step is off (undone; \`bin/parallax-eqemu npcflags allow\` turns it back on)"
else
    parcels_state="$(sql "SELECT IF(COALESCE(parcels, 1) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
    nf_now="$(sql "$(py parallax_eqemu.eradata.npcflags check-sql)")"
    check "npc flags from vanilla .72 filled; parcels switch ${parcels_state:-?}: rule and parcel merchants match ($(found "${nf_now:-}" problems))" \
        count_is "${nf_now:-}" 0
    report="$(sql "$(py parallax_eqemu.eradata.npcflags parcels-report-sql)")"
    if [ -n "$report" ]; then
        echo "NOTE  parcels ${parcels_state:-?}: of $(grep -c . <<< "$report") vanilla parcel merchants, $(grep -c $'\tid+name$' <<< "$report") by id+name, $(grep -c $'\tname+zone ' <<< "$report") by name+zone; missing: $(awk -F'\t' '$3 ~ /^missing/ && !seen[$2]++ {printf "%s%s", sep, $2; sep = ", "}' <<< "$report")"
        awk -F'\t' '$3 ~ /exception/ && !seen[$2]++ {print "NOTE  parcels exception: " $2 " " $3}' <<< "$report"
    fi
fi

echo "== AA era fixes (Hastened Turn Undead, Channeling Focus, Ayonae's Tutelage, classes, Drakkin breaths)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'aafix'")" = 1 ]; then
    echo "NOTE  aafix step is off (undone; \`bin/parallax-eqemu aafix allow\` turns it back on)"
else
    af_now="$(sql "$(py parallax_eqemu.eradata.aafix check-sql)")"
    check "aafix: AA era fixes in place ($(found "${af_now:-}" problems))" count_is "${af_now:-}" 0
fi
echo "== classic movement from TAKP (grids and roam boxes on our still spawn points)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'movement'")" = 1 ]; then
    echo "NOTE  movement step is off (undone; \`bin/parallax-eqemu movement allow\` turns it back on)"
elif [ "$(sql "SELECT /* movement-map */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_movement_groupmap'")" != 1 ]; then
    echo "NOTE  movement's group map not built yet (2026-11-24; the next era run builds it and checks the step)"
else
    mv_now="$(sql "$(py parallax_eqemu.eradata.movement check-sql)")"
    check "movement: TAKP's grids and roam boxes on our spawn points ($(found "${mv_now:-}" problems))" count_is "${mv_now:-}" 0
fi
echo "== pet NPCs (every pets row on the NPC it names; vanilla's pets at our ids, the Resupply Agent's list)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'gmtools'")" = 1 ]; then
    echo "NOTE  gmtools step off (undone; allow enables next era run)"
else
    gm_check_ok=1
    gm_checks="$(py parallax_eqemu.eradata.gmtools check-sql | mysql -N "$DB" 2>/dev/null)" || gm_check_ok=0
    gm_check() { [ "$gm_check_ok" = 1 ] && [ -n "$gm_checks" ] && ! printf '%s\n' "$gm_checks" | grep -qv '^0$'; }
    check "gmtools: cshome dummies, faction and Gebrarar merchant recorded and correct" gm_check
fi
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'petfix'")" = 1 ]; then
    echo "NOTE  petfix step is off (undone; \`bin/parallax-eqemu petfix allow\` turns it back on); pets rows on another NPC: $(sql "$(py parallax_eqemu.eradata.petfix names-sql)")"
else
    pf_names="$(sql "$(py parallax_eqemu.eradata.petfix names-sql)")"
    check "every pets row points at the NPC it expects (vanilla's name) ($(found "${pf_names:-}" rows))" count_is "${pf_names:-}" 0
    pf_now="$(sql "$(py parallax_eqemu.eradata.petfix check-sql)")"
    check "petfix: pet NPCs and the Resupply Agent's list in place ($(found "${pf_now:-}" problems))" count_is "${pf_now:-}" 0
fi
echo "== NPC fixes (vanilla titles where ours were blank; Elwysaie and Legilwan's spots)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'npcfix'")" = 1 ]; then
    echo "NOTE  npcfix step is off (undone; \`bin/parallax-eqemu npcfix allow\` turns it back on)"
else
    nx_now="$(sql "$(py parallax_eqemu.eradata.npcfix check-sql)")"
    check "npcfix: the listed titles and the two spots in place ($(found "${nx_now:-}" problems))" count_is "${nx_now:-}" 0
fi
echo "== racial faction mods (Froglok, Drakkin)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'racefactions'")" = 1 ]; then
    echo "NOTE  racefactions step is off (undone; \`bin/parallax-eqemu racefactions allow\` turns it back on)"
else
    rf_now="$(sql "$(py parallax_eqemu.eradata.racefactions check-sql)")"
    check "racial faction mods from vanilla .72 (Froglok r330, Drakkin r522) present ($(found "${rf_now:-}" problems))" \
        count_is "${rf_now:-}" 0
    skipped="$(sql "$(py parallax_eqemu.eradata.racefactions report-sql)")"
    if [ -n "$skipped" ]; then
        echo "NOTE  racefactions: $(grep -c . <<< "$skipped") vanilla row(s) not added (faction missing or renamed in ours): $(awk -F'\t' '{printf "%s%s %s (%s) %s", sep, $1, $2, $3, $4; sep = "; "}' <<< "$skipped")"
    fi
fi

echo "== spec B (Drakkin, Berserker, Froglok switches)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'specb'")" = 1 ]; then
    echo "NOTE  specb step is off (undone; \`bin/parallax-eqemu specb allow\` turns it back on)"
elif [[ "${era_now:-}" =~ ^[0-6]$ ]]; then
    sb_now="$(sql "$(py parallax_eqemu.eradata.specb check-sql --era "$era_now")")"
    check "spec B switches in place: character creation, start rows ($(found "${sb_now:-}" problems))" \
        count_is "${sb_now:-}" 0
    gm_files="$(PYTHONPATH="$PKG" python3 -c 'import json, sys; print(" ".join(s["gm_name"] + ".pl" for s in json.load(open(sys.argv[1]))["classes"].values()))' "$PKG/parallax_eqemu/eradata/specb_data/pok_starts.json" 2>/dev/null)"
    gm_patched=0 gm_present=0
    for f in $gm_files; do
        [ -f "$SERVER_DIR/quests/poknowledge/$f" ] && gm_present=$((gm_present + 1))
        grep -q "parallax PoK recruit note" "$SERVER_DIR/quests/poknowledge/$f" 2>/dev/null && gm_patched=$((gm_patched + 1))
    done
    if [ "$gm_present" = 0 ]; then
        echo "NOTE  PoK GM scripts not in this quest tree (no poknowledge GM .pl files); the note hand-ins are not checked"
    else
        check "PoK GMs take the recruit note: the hand-in in each class GM's script (found $gm_patched of 16)" \
            count_is "$gm_patched" 16
    fi
    magi="$(PYTHONPATH="$PKG" python3 -c 'from parallax_eqemu.eradata import specb_quests as q; print(" ".join(q.MAGI))' 2>/dev/null)"
    magi_patched=0 magi_present=0
    for f in $magi; do
        [ -f "$SERVER_DIR/quests/$f" ] && magi_present=$((magi_present + 1))
        grep -q "parallax PoK port" "$SERVER_DIR/quests/$f" 2>/dev/null && magi_patched=$((magi_patched + 1))
    done
    if [ "$magi_present" = 0 ]; then
        echo "NOTE  camp magus scripts not in this quest tree; the PoK port is not checked"
    else
        check "the camp magi offer PoK: the port in each magus script (found $magi_patched of $magi_present)" \
            count_is "$magi_patched" "$magi_present"
    fi
    sb_state="$(sql "$(py parallax_eqemu.eradata.specb status-sql)" | awk -F'\t' '$1 == "switches" {print $2}')"
    echo "NOTE  spec B: ${sb_state:-switches unread}"
fi

echo "== stacks to 1000"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'stacks'")" = 1 ]; then
    echo "NOTE  stacks step is off (undone; \`bin/parallax-eqemu stacks allow\` turns it back on)"
else
    st_now="$(sql "$(py parallax_eqemu.eradata.stacks check-sql)")"
    st_count="$(sql "$(py parallax_eqemu.eradata.stacks counts-sql)")"
    check "stacks to 1000: the owner's categories raised (${st_count:-?} items; $(found "${st_now:-}" problems))" \
        count_is "${st_now:-}" 0
fi

echo "== era lock (rows past LDoN gated like vanilla)"
# applied = its table holds the originals an era run recorded (the schema makes the table before the first apply)
if [ "$(sql "SELECT /* eralock-ran */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_eralock_originals'")" != 1 ] \
        || [ "$(sql "SELECT /* eralock-applied */ COUNT(*) > 0 FROM parallax_eralock_originals")" != 1 ]; then
    echo "NOTE  era lock not applied yet (the next era run applies it)"
else
    el_now="$(sql "$(py parallax_eqemu.eradata.eralock check-sql)")"
    check "rows past LDoN are gated like vanilla: the PoK Crescent Reach stone (found ${el_now:-?})" count_is "${el_now:-}" 0
fi
echo "== spawn dedupe (approved zones: leftovers hidden, merges, grids; TAKP timers zone-wide; listed spawn conditions; quarm day/night windows)"
if [ "$(sql "SELECT /* dedupe-ran */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name IN ('parallax_dedupe_originals', 'parallax_dedupe_templates', 'parallax_dedupe_timer_wanted', 'parallax_dedupe_window_wanted')")" != 4 ] \
        || [ "$(sql "SELECT /* dedupe-applied */ COUNT(*) > 0 FROM parallax_dedupe_originals")" != 1 ]; then
    echo "NOTE  spawn dedupe not applied yet (the next era run applies it)"
else
    dd_now="$(sql "$(py parallax_eqemu.eradata.dedupe check-sql)")"
    check "spawn dedupe: every approved pair's action is in place (found ${dd_now:-?})" count_is "${dd_now:-}" 0
fi
echo "== lift close timers (the real lifts: travel / speed + dwell)"
if [ "$(sql "SELECT /* lifts-ran */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_lift_originals'")" != 1 ] \
        || [ "$(sql "SELECT /* lifts-applied */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_lifts'")" != 1 ] \
        || [ "$(sql "SELECT /* lifts-applied */ (SELECT COUNT(*) FROM parallax_lift_originals) + (SELECT COUNT(*) FROM parallax_lifts) > 0")" != 1 ]; then
    echo "NOTE  lift timers not applied yet (the next era run applies them)"
else
    lf_now="$(sql "$(py parallax_eqemu.eradata.lifts check-sql)")"
    check "lift timers: every lift at its timer, real elevators left out (found ${lf_now:-?})" count_is "${lf_now:-}" 0
fi
echo "== client door splits (a ToB-only copy where ToB draws a door at another height)"
if [ "$(sql "SELECT /* doorsplit-ran */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_doorsplit_added'")" != 1 ]; then
    echo "NOTE  door splits not applied yet (the next era run applies them)"
else
    ds_now="$(sql "$(py parallax_eqemu.eradata.doorsplit check-sql)")"
    check "door splits: each source door off ToB, its ToB copy in place (found ${ds_now:-?})" count_is "${ds_now:-}" 0
fi
echo "== Great Divide PoM castle (operator switch; off by default)"
if [ "$(sql "SELECT /* gdcastle-ran */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_gdcastle_originals'")" != 1 ]; then
    echo "NOTE  GD castle switch not applied yet (the next era run applies it)"
else
    gc_now="$(sql "$(py parallax_eqemu.eradata.gdcastle check-sql)")"
    check "GD PoM castle matches operator switch; ToV excluded (found ${gc_now:-?})" count_is "${gc_now:-}" 0
fi
echo "== spells only .71/.73 had (45999-49999, used by nothing)"
if [ "$(sql "SELECT /* spellprune-ran */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_spellprune_saved'")" != 1 ]; then
    echo "NOTE  spell prune not applied yet (the next era run applies it)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'spellprune'")" != 0 ]; then
    echo "NOTE  spell prune undone on this server (allow turns it on)"
else
    sp_now="$(sql "$(py parallax_eqemu.eradata.spellprune check-sql)")"
    check "spell prune: none of the listed unused spells left (found ${sp_now:-?})" count_is "${sp_now:-}" 0
fi
echo "== p2002/SoM leftover NPCs (somleftovers_data/hide.json: no script uses them, no zone calls for them)"
if [ "$(sql "SELECT /* somleftovers-ran */ COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_somleftovers_originals'")" != 1 ]; then
    echo "NOTE  somleftovers not applied yet (the next era run applies it)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'somleftovers'")" != 0 ]; then
    echo "NOTE  somleftovers undone on this server (allow turns it on)"
else
    so_now="$(sql "$(py parallax_eqemu.eradata.somleftovers check-sql)")"
    check "no p2002/SoM leftover NPC visible (Gozer deleted) (Gozer the Gatekeeper, the Butcherblock Shuttle, ...; found ${so_now:-?})" count_is "${so_now:-}" 0
    so_shared="$(sql "$(py parallax_eqemu.eradata.somleftovers shared-sql)")"
    [ "${so_shared:-0}" = 0 ] || echo "NOTE  somleftovers: ${so_shared} shared group(s) preserved; Gozer entries removed, other NPCs retained"
fi
echo "== tomes and scrolls for era-locked spells (lockedtomes_data/tomes.json: off the merchants, the spells stay locked)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'lockedtomes'")" != 0 ]; then
    echo "NOTE  lockedtomes undone on this server (allow turns it on)"
elif [ "$(sql "SELECT /* lockedtomes-ran */ COUNT(*) FROM parallax_item_categories WHERE set_by = 'lockedtomes-step'")" = 0 ]; then
    echo "NOTE  lockedtomes not applied yet (the next era run applies it)"
else
    lt_now="$(sql "$(py parallax_eqemu.eradata.lockedtomes check-sql)")"
    check "no tome or scroll for an era-locked spell sold (the Natimbi ports; the others while spellunlock is off; found ${lt_now:-?})" count_is "${lt_now:-}" 0
fi
echo "== drop- and quest-only spells off the merchants (spellvendors_data/spells.json: earned like vanilla)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'spellvendors'")" != 0 ]; then
    echo "NOTE  spellvendors undone on this server (allow turns it on)"
elif [ "$(sql "SELECT /* spellvendors-ran */ COUNT(*) FROM parallax_item_categories WHERE set_by = 'spellvendors-step'")" = 0 ]; then
    echo "NOTE  spellvendors not applied yet (the next era run applies it)"
else
    sv_now="$(sql "$(py parallax_eqemu.eradata.spellvendors check-sql)")"
    check "no drop- or quest-only spell sold (the Velious class spells, the LDoN adventure spells, ...; found ${sv_now:-?})" count_is "${sv_now:-}" 0
fi
echo "== Berserker items at every era in PoK and the starting cities (berserkerkit_data: owner 2026-11-29)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'berserkerkit'")" != 0 ]; then
    echo "NOTE  berserkerkit undone on this server (allow turns it on)"
elif [ "$(sql "SELECT /* berserkerkit-ran */ COUNT(*) FROM parallax_item_categories WHERE set_by = 'berserkerkit-step'")" = 0 ]; then
    echo "NOTE  berserkerkit not applied yet (the next era run applies it)"
else
    bk_now="$(sql "$(py parallax_eqemu.eradata.berserkerkit check-sql)")"
    check "every Berserker item sold in PoK and the starting cities at this era, the Throwing Knife on Kurlond (found ${bk_now:-?})" count_is "${bk_now:-}" 0
fi
echo "== disputed spells and discs (spellunlock_data: open at their level, travel by destination, scrolls and tomes sold)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'spellunlock'")" != 0 ]; then
    echo "NOTE  spellunlock undone on this server (allow turns it on)"
elif [ "$(sql "SELECT /* spellunlock-ran */ IF((SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'parallax_spellunlock_keys') = 0, 0, (SELECT COUNT(*) FROM parallax_spellunlock_keys))")" = 0 ]; then
    echo "NOTE  spellunlock not applied yet (the next era run applies it)"
elif [[ "${era_now:-}" =~ ^[0-6]$ ]]; then
    su_now="$(sql "$(py parallax_eqemu.eradata.spellunlock check-sql "$era_now")")"
    check "spellunlock: the 48 spells and 17 discs at their level (travel only where its destination is open), each sold, none of the closed ones (found ${su_now:-?})" count_is "${su_now:-}" 0
fi
echo "== the parcels' money item (parcelmoney: 99990, the engine's PARCEL_MONEY_ITEM_ID)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'parcelmoney'")" != 0 ]; then
    echo "NOTE  parcelmoney undone on this server (allow turns it on); coin parcels cannot work"
else
    pm_now="$(sql "$(py parallax_eqemu.eradata.parcelmoney check-sql)")"
    check "parcelmoney: item 99990 Money exists; nothing sells, drops or gives it; no player holds it as an item (found ${pm_now:-?})" count_is "${pm_now:-}" 0
fi
echo "== spawns in loadable zones"
# a spawn in a zone with no zone row never loads (Brother Gribbit in 'gukta', coordinator 2026-11-23); vanilla has none
orphan_spawns="$(sql "SELECT CONCAT(COUNT(*), IF(COUNT(*), CONCAT(' ', GROUP_CONCAT(DISTINCT s.zone ORDER BY s.zone)), '')) FROM spawn2 s WHERE NOT EXISTS (SELECT 1 FROM zone z WHERE z.short_name = s.zone)")"
check "every spawn point is in a zone with a zone row (found ${orphan_spawns:-?})" count_is "${orphan_spawns:-}" 0
# spec B's guildmasters and merchants stand still, and any spec B spawn walks a grid of its own zone (Brother Gribbit
# walked rathemtn's grid 14, copied from vanilla's row; coordinator 2026-11-23)
roaming="$(sql "SELECT CONCAT(COUNT(*), IF(COUNT(*), CONCAT(' ', GROUP_CONCAT(DISTINCT s.id ORDER BY s.id)), '')) FROM parallax_specb_added a JOIN spawn2 s ON s.id = a.k1 WHERE a.table_name = 'spawn2' AND s.pathgrid <> 0 AND (EXISTS (SELECT 1 FROM spawnentry e JOIN npc_types n ON n.id = e.npcID WHERE e.spawngroupID = s.spawngroupID AND (n.class BETWEEN 20 AND 35 OR n.class IN (40, 41, 61))) OR NOT EXISTS (SELECT 1 FROM grid g JOIN zone z ON z.zoneidnumber = g.zoneid WHERE g.id = s.pathgrid AND z.short_name = s.zone))")"
check "spec B's guildmasters and merchants stand still; its other spawns walk a grid of their zone (found ${roaming:-?})" count_is "${roaming:-}" 0
echo "== translocators (one script per npc id, all 18 in the switch)"
tl_now="$(sql "$(py parallax_eqemu.eradata.translocators check-sql)")"
check "translocators: all 18 in the translocator category, spawns where their scripts land players (found ${tl_now:-?})" \
    count_is "${tl_now:-}" 0
tl_files="$(py parallax_eqemu.eradata.translocators missing --quests "$SERVER_DIR/quests" | cut -d' ' -f1)"
check "translocators: their scripts and module in place (missing ${tl_files:-?})" count_is "${tl_files:-}" 0
tl_state="$(sql "SELECT COALESCE((SELECT state FROM parallax_switches WHERE category = 'translocator'), 'on')")"
tl_up="$(sql "SELECT COUNT(*) FROM spawn2 s JOIN spawnentry se ON se.spawngroupID = s.spawngroupID JOIN parallax_item_categories c ON c.kind = 'npc' AND c.id = se.npcID AND c.category = 'translocator' WHERE s.min_expansion <> 99")"
if [ "$tl_state" = off ]; then
    check "translocator switch off: no translocator spawn up (found ${tl_up:-?})" count_is "${tl_up:-}" 0
else
    check "translocator switch $tl_state: all 18 translocator spawns up (found ${tl_up:-?})" test "${tl_up:-}" = 18
fi
echo "== Target of Target for every character (player UI switch, HoTT leadership ability)"
hott_state="$(sql "SELECT IF(COALESCE(hott, 1) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
hott_now="$(sql "$(py parallax_eqemu.eradata.hott check-sql "${hott_state:-on}")")"
check "hott: Target of Target switch ${hott_state:-on}, rule and grants match ($(found "${hott_now:-}" problems))" \
    count_is "${hott_now:-}" 0
echo "== Guild bank in Plane of Knowledge (player UI switch: Guild:BankZones and the PoK door-64 guild hall)"
gb_state="$(sql "SELECT IF(COALESCE(guildbank, 0) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
gb_now="$(sql "$(py parallax_eqemu.eradata.guildbank check-sql "${gb_state:-off}")")"
check "guildbank: switch ${gb_state:-off}, rule, guild hall and vault NPCs, vault zone, door, desks and bookcases, porter stones and guild tributes match ($(found "${gb_now:-}" problems))" \
    count_is "${gb_now:-}" 0
echo "== Personal tribute open early (Dais switch: the city and PoK tribute masters)"
pt_state="$(sql "SELECT IF(COALESCE(personaltribute, 0) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
pt_now="$(sql "$(py parallax_eqemu.eradata.personaltribute check-sql "${pt_state:-off}")")"
check "personaltribute: switch ${pt_state:-off}, tribute masters and benefit items match ($(found "${pt_now:-}" problems))" \
    count_is "${pt_now:-}" 0
# parcel merchant at every bank: never set = untouched (nothing to check). The state read and both commands of the
# check pipeline must succeed, or it fails (codex-review-parcels3 finding 3).
if pb_state="$(sql "$(py parallax_eqemu.eradata.parcelbank state-sql)")" && [[ "$pb_state" =~ ^(on|off|untouched)$ ]]; then
    if [ "$pb_state" = untouched ]; then
        echo "NOTE  parcelbank untouched: the switch was never set, so no era run placed bank parcel merchants"
    else
        pb_now="$(set -o pipefail; py parallax_eqemu.eradata.parcelbank check-sql "$pb_state" | sql_in)" || pb_now=""
        check "parcelbank: switch $pb_state (with parcels), the bank parcel merchants and cshome's Quartermaster match ($(found "$pb_now" problems))" \
            count_is "$pb_now" 0
    fi
else
    check "parcelbank: switch state readable (got '${pb_state:-nothing}')" false
fi
echo "== AA switches (later AAs, granted AAs, player UI)"
aa_states="$(sql "$(py parallax_eqemu.eradata.aaswitch states-sql)")"
aa_now="$(sql "$(py parallax_eqemu.eradata.aaswitch check-sql "${aa_states:-}")")"
check "aaswitch: every switched AA as its switch says ($(found "${aa_now:-}" problems))" count_is "${aa_now:-}" 0
aa_cap="$(sql "$(py parallax_eqemu.eradata.aaswitch cap-check-sql)")"
check "aaswitch: no AA rank above Character:MaxLevel is sent (found ${aa_cap:-?})" count_is "${aa_cap:-}" 0
# Add-on packages installed by the private tooling (PoM expeditions, the ToV run) check themselves here when
# their checks are shipped; the public package has none.
if [ -f "$PKG/remote/verify_addons.sh" ]; then
    # shellcheck source=remote/verify_addons.sh
    . "$PKG/remote/verify_addons.sh"
fi
echo "== boats across zones (parallax_boat_routes, ToB's boats build)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'boats'")" != 1 ]; then
    echo "NOTE  boats step is not allowed on this server (\`bin/parallax-eqemu boats --host H allow\` turns it on; needs ToB's boats build)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'boats'")" = 1 ]; then
    echo "NOTE  boats step is off (undone; \`bin/parallax-eqemu boats allow\` turns it back on)"
else
    bt_now="$(sql "$(py parallax_eqemu.eradata.boats check-sql)")"
    check "boats: every route leg in place, old ship spawns hidden, grids present (found ${bt_now:-?})" \
        count_is "${bt_now:-}" 0
fi
echo "== guild banners (parallax_guild_banner_zones, rule Guild:BannersEnabled; ToB's guild-banners build)"
bn_quest="$SERVER_DIR/quests/poknowledge/Herald_Tamsin.lua"
bn_switch=off
if [ "$gb_state" != on ] && { [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'banners'")" != 1 ] \
        || [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'banners'")" = 1 ]; }; then
    echo "NOTE  guild hall and banner placement are off"
    bn_now="$(sql "$(py parallax_eqemu.eradata.banners off-check-sql)")"
    check "banners off: no banner zones, the rule not on, neither NPC (found ${bn_now:-?})" count_is "${bn_now:-}" 0
else
    bn_now="$(sql "$(py parallax_eqemu.eradata.banners check-sql)")"
    bn_switch="$(sql "SELECT IF(COALESCE(guildbank,0) = 1 AND COALESCE(banners, 0) = 1, 'on', 'off') FROM parallax_server WHERE id = 1")"
    bn_state="$(sql "$(py parallax_eqemu.eradata.banners status-sql)" | tr '\t' ' ')"
    check "banners: the listed zones in place, the rule as the switch says, both PoK spawns follow the switch (${bn_state:-?}; found ${bn_now:-?})" \
        count_is "${bn_now:-}" 0
    case "$bn_state" in *"rule unset"*)
        echo "NOTE  banners: the rule Guild:BannersEnabled is absent (an engine without the guild-banners build drops it as orphaned at world start; the next era run on the banners build writes it)" ;; esac
fi
case "$bn_switch" in
    on) check "banners: herald quest installed" grep -q '^-- parallax banners:' "$bn_quest" ;;
    off) check "banners: installer herald quest absent" test ! -e "$bn_quest" ;;
    *) check "banners: readable saved switch" false ;;
esac
echo "== mercs a (Tessa in PoK, rules MercsA:SystemOn/HiringPoK/RolePolicy from the mercs_a switches; default OFF)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'mercs_a'")" != 1 ] \
        || [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'mercs_a'")" = 1 ]; then
    echo "NOTE  mercs_a step is not allowed on this server, or undone (\`bin/parallax-eqemu mercs-a --host H allow\` turns it on)"
    if ! ma_now="$(mysql -N "$DB" -e "$(py parallax_eqemu.eradata.mercs_a off-check-sql)" 2>&1)"; then
        printf 'Mercs A check SQL error: %s\n' "$ma_now"
        ma_now=""
    fi
    check "mercs a off: no MercsA rule on, no Tessa rows (found ${ma_now:-?})" count_is "${ma_now:-}" 0
else
    ma_query=check-sql
    if [[ "$(cat "$SERVER_DIR/PARALLAX_BUILD" 2>/dev/null)" = b8f69abe3acf5533280a46ebf64782dca96682fb97d1dae623ddef9456538c9e ]]; then
        ma_query=barter-check-sql
    elif [[ "$(cat "$SERVER_DIR/PARALLAX_BUILD" 2>/dev/null)" = 96337de24b0e9242bb41ab749bb5b165cd42c63f23e3c570a83decf3710d796b ]]; then
        ma_query=build2-check-sql
    fi
    if ! ma_now="$(mysql -N "$DB" -e "$(py parallax_eqemu.eradata.mercs_a "$ma_query")" 2>&1)"; then
        printf 'Mercs A check SQL error: %s\n' "$ma_now"
        ma_now=""
    fi
    ma_state="$(sql "$(py parallax_eqemu.eradata.mercs_a status-sql)" | tr '\t' ' ')"
    check "mercs a: the rules as the switches say, Tessa in PoK only with the root on, enough NPC buff slots for the root (${ma_state:-?}; found ${ma_now:-?})" \
        count_is "${ma_now:-}" 0
    case "$ma_state" in "mercs_a on"*"npc_slots "[0-5][0-9]" "*|"mercs_a on"*"npc_slots "6[0-2]" "*|"mercs_a on"*"npc_slots default"*)
        echo "NOTE  mercs a: the root is on but Spells:MaxTotalSlotsNPC is under 63, so MercsA:SystemOn stays false (a bot's buff array would overflow); raise the rule, then rerun the era" ;; esac
    ma_schema="$(sql "$(py parallax_eqemu.eradata.mercs_a runtime-schema-sql)")"
    if [ "${ma_schema:-0}" = 4 ]; then
        ma_runtime="$(sql "$(py parallax_eqemu.eradata.mercs_a runtime-check-sql)")"
        check "mercs a runtime: contracts, managed bots and issued kits agree (found ${ma_runtime:-?})" \
            count_is "${ma_runtime:-}" 0
    else
        case "$ma_state" in "mercs_a on"*)
            check "mercs a runtime schema: the root is on but the engine's Mercs tables are not all here (${ma_schema:-?} of 4; a Mercs A engine build creates them)" \
                count_is "${ma_schema:-0}" 4 ;;
        *) echo "NOTE  mercs a runtime schema not in place (${ma_schema:-?} of 4): nothing to check while the root is off" ;; esac
    fi
fi
echo "== real elevators (parallax_lifts, ToB's lifts build)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'elevators'")" = 1 ]; then
    echo "NOTE  elevators step is off (undone, an engineering rollback; \`bin/parallax-eqemu elevators allow\` clears it)"
elif [ "$(py parallax_eqemu.eradata.elevators engine --server-dir "$SERVER_DIR")" != yes ]; then
    echo "NOTE  elevators waits for ToB's lifts build on this server (standard build; no rows on this engine)"
else
    ev_lifts_now="$(sql "$(py parallax_eqemu.eradata.elevators check-sql)")"
    check "elevators: every lift row in place, none of their doors on a close timer (found ${ev_lifts_now:-?})" \
        count_is "${ev_lifts_now:-}" 0
fi
echo "== starting light"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'startlight'")" = 1 ]; then
    echo "NOTE  startlight step is off (undone; \`bin/parallax-eqemu startlight allow\` turns it back on)"
else
    sl_now="$(sql "$(py parallax_eqemu.eradata.startlight check-sql)")"
    check "starting light as switched: candle in range for every new character, lantern row hidden ($(found "${sl_now:-}" problems))" \
        count_is "${sl_now:-}" 0
    echo "NOTE  startlight: $(sql "$(py parallax_eqemu.eradata.startlight status-sql)")"
fi

echo "== ornament switches"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'ornaments'")" = 1 ]; then
    echo "NOTE  ornaments step is off (undone; \`bin/parallax-eqemu ornaments allow\` turns it back on)"
else
    or_now="$(sql "$(py parallax_eqemu.eradata.ornaments check-sql)")"
    check "ornament switches in place: epic ornament NPC and items as switched ($(found "${or_now:-}" problems))" \
        count_is "${or_now:-}" 0
    echo "NOTE  ornaments: $(sql "$(py parallax_eqemu.eradata.ornaments status-sql)")"
fi

echo "== holiday events"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'events'")" != 1 ]; then
    echo "NOTE  events step is not allowed on this server (\`bin/parallax-eqemu events --host H allow\` turns it on)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'events'")" = 1 ]; then
    echo "NOTE  events step is off (undone; \`bin/parallax-eqemu events allow\` turns it back on)"
else
    ev_now="$(sql "$(py parallax_eqemu.eradata.events check-sql)")"
    check "holiday events: vanilla's event rows present, each flag as its calendar says ($(found "${ev_now:-}" problems))" \
        count_is "${ev_now:-}" 0
    sql "$(py parallax_eqemu.eradata.events status-sql)" \
        | awk -F'\t' '{printf "NOTE  event %s (%s): mode %s, window %s, flag %s%s\n", $1, $2, $3, $4, ($5 == "1" ? "ON" : ($5 == "0" ? "off" : $5)), ($5 != $6 && $5 != "missing" ? " (hand edit)" : "")}'
fi

echo "== openworld holidays (independent opt-in)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step='openworld_holidays'")" != 1 ] || \
   [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step='openworld_holidays'")" != 0 ]; then
    echo "NOTE  openworld holidays OFF (parked; separate explicit opt-in required)"
else
    holiday_now="$(sql "$(py parallax_eqemu.eradata.openworld_holidays check-sql)")"
    check "openworld holidays: owned rows and calendar" count_is "${holiday_now:-}" 0
fi

echo "== revamps (2003 LDoN versions of five zones)"
rv_allowed=1
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'revamps'")" != 1 ]; then
    rv_allowed=0
    echo "NOTE  revamps step is not allowed on this server (\`bin/parallax-eqemu revamps --host H allow\` turns it on)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'revamps'")" = 1 ]; then
    rv_allowed=0
    echo "NOTE  revamps step is off (undone; \`bin/parallax-eqemu revamps allow\` turns it back on)"
else
    rv_now="$(sql "$(py parallax_eqemu.eradata.revamps check-sql)")"
    check "revamps: vanilla's version-1 rows present, version-0 zone rows at their eras ($(found "${rv_now:-}" problems))" \
        count_is "${rv_now:-}" 0
    sql "$(py parallax_eqemu.eradata.revamps status-sql)" | awk -F'\t' '{printf "NOTE  revamps %s: %s\n", $1, $2}'
fi
# FindZone sends players to a zone version by the era (world_content_service.cpp:292): none may hold no spawn point.
# A FAIL once the step is allowed; a NOTE before (live servers at era 6 had these routes before the step existed).
if [[ "${era_now:-}" =~ ^[0-6]$ ]]; then
    empty_routes="$(sql "$(py parallax_eqemu.eradata.revamps empty-routes-sql --era "$era_now")")"
    empty_count="$(printf '%s' "$empty_routes" | grep -c . || true)"
    if [ "$rv_allowed" = 1 ]; then
        check "no player route at era $era_now into a zone version without spawn points (found ${empty_count})" \
            count_is "$empty_count" 0
    fi
    while IFS=$'\t' read -r zone zversion instance; do
        [ -n "$zone" ] || continue
        echo "NOTE  empty route: $zone version $zversion (instance $instance) has no spawn points at era $era_now"
    done <<< "$empty_routes"
fi

echo "== ldon (the LDoN adventure system at era 6)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'ldon'")" != 1 ]; then
    echo "NOTE  ldon step is not allowed on this server (\`bin/parallax-eqemu ldon --host H allow\` turns it on)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'ldon'")" = 1 ]; then
    echo "NOTE  ldon step is off (undone; \`bin/parallax-eqemu ldon allow\` turns it back on)"
else
    ld_now="$(sql "$(py parallax_eqemu.eradata.ldon check-sql)")"
    check "ldon: vanilla's adventure rows present, the dungeon zone rows at 6 ($(found "${ld_now:-}" problems))" \
        count_is "${ld_now:-}" 0
    ld_checks="$(sql "$(py parallax_eqemu.eradata.ldon checks-sql)")"
    check "ldon-checks answered" test -n "$ld_checks"
    while IFS=$'\t' read -r name count; do
        [ -n "$name" ] || continue
        check "ldon-checks $name $count" count_is "$count" 0
    done <<< "$ld_checks"
fi

echo "== commons (the East Commons tome camp at era 6)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'commons'")" != 1 ]; then
    echo "NOTE  commons step is not allowed on this server (\`bin/parallax-eqemu commons --host H allow\` turns it on)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'commons'")" = 1 ]; then
    echo "NOTE  commons step is off (undone; \`bin/parallax-eqemu commons allow\` turns it back on)"
else
    cm_now="$(sql "$(py parallax_eqemu.eradata.commons check-sql)")"
    check "commons: vanilla's tome camp rows present ($(found "${cm_now:-}" problems))" count_is "${cm_now:-}" 0
    cm_checks="$(sql "$(py parallax_eqemu.eradata.commons checks-sql)")"
    check "commons-checks answered" test -n "$cm_checks"
    while IFS=$'\t' read -r name count; do
        [ -n "$name" ] || continue
        check "commons-checks $name $count" count_is "$count" 0
    done <<< "$cm_checks"
fi
echo "== nedaria (Nedaria's Landing at era 6)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'nedaria'")" != 1 ]; then
    echo "NOTE  nedaria step is not allowed on this server (\`bin/parallax-eqemu nedaria --host H allow\` turns it on)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'nedaria'")" = 1 ]; then
    echo "NOTE  nedaria step is off (undone; \`bin/parallax-eqemu nedaria allow\` turns it back on)"
else
    nd_now="$(sql "$(py parallax_eqemu.eradata.nedaria check-sql)")"
    check "nedaria: vanilla's rows present, the zone row at 6 ($(found "${nd_now:-}" problems))" count_is "${nd_now:-}" 0
    nd_checks="$(sql "$(py parallax_eqemu.eradata.nedaria checks-sql)")"
    check "nedaria-checks answered" test -n "$nd_checks"
    while IFS=$'\t' read -r name count; do
        [ -n "$name" ] || continue
        check "nedaria-checks $name $count" count_is "$count" 0
    done <<< "$nd_checks"
fi
echo "== pets (the pet-power variant NPCs, from vanilla)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'pets'")" != 1 ]; then
    echo "NOTE  pets step is not allowed on this server (\`bin/parallax-eqemu pets --host H allow\` turns it on)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'pets'")" = 1 ]; then
    echo "NOTE  pets step is off (undone; \`bin/parallax-eqemu pets allow\` turns it back on)"
else
    pt_now="$(sql "$(py parallax_eqemu.eradata.pets check-sql)")"
    check "pets: vanilla's pet npcs present ($(found "${pt_now:-}" problems))" count_is "${pt_now:-}" 0
    pt_checks="$(sql "$(py parallax_eqemu.eradata.pets checks-sql)")"
    check "pets-checks answered" test -n "$pt_checks"
    while IFS=$'\t' read -r name count; do
        [ -n "$name" ] || continue
        check "pets-checks $name $count" count_is "$count" 0
    done <<< "$pt_checks"
fi
echo "== fellowships (campfires: Fellow_Byllie with the insignia, Randall_of_the_Fellows, Wyllie retired, the rule; the aura-kits child)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_on WHERE step = 'fellowships'")" != 1 ]; then
    echo "NOTE  fellowships step is not allowed on this server (\`bin/parallax-eqemu fellowships --host H allow\` turns it on)"
elif [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'fellowships'")" = 1 ]; then
    echo "NOTE  fellowships step is off (undone; \`bin/parallax-eqemu fellowships allow\` turns it back on)"
else
    fw_now="$(sql "$(py parallax_eqemu.eradata.fellowships check-sql)")"
    check "fellowships: vanilla's rows present ($(found "${fw_now:-}" problems))" count_is "${fw_now:-}" 0
    fw_checks="$(sql "$(py parallax_eqemu.eradata.fellowships checks-sql)")"
    check "fellowships-checks answered" test -n "$fw_checks"
    while IFS=$'\t' read -r name count; do
        [ -n "$name" ] || continue
        check "fellowships-checks $name $count" count_is "$count" 0
    done <<< "$fw_checks"
    if [ "$(sql "SELECT COUNT(*) FROM parallax_steps_off WHERE step = 'fellowship_kits'")" != 1 ]; then
        fk_checks="$(sql "$(py parallax_eqemu.eradata.fellowship_kits checks-sql)")"
        while IFS=$'\t' read -r name count; do
            [ -n "$name" ] || continue
            check "fellowship-kits-checks $name $count" count_is "$count" 0
        done <<< "$fk_checks"
    else
        echo "NOTE  fellowship_kits (aura kits) off (undone; \`bin/parallax-eqemu fellowship-kits --host H allow\` turns them back on)"
    fi
fi
echo "== switch registry (what the Dais reads)"
if [ "$(sql "SELECT COUNT(*) FROM parallax_switch_registry")" = "" ] || \
        [ "$(sql "SELECT COUNT(*) FROM parallax_switch_registry")" = 0 ]; then
    echo "NOTE  switch registry not loaded yet (the next era run loads it)"
else
    # display data for the Dais: never a FAIL (a package ahead of the table must not stop a ToB swap, 2026-11-18)
    sr_now="$(sql "$(py parallax_eqemu.eradata.switchreg check-sql)")"
    if [ "${sr_now:-}" = 0 ]; then
        echo "PASS  switch registry as shipped in the package (found 0 problems)"
    else
        echo "NOTE  switch registry differs from the package (the next era run reloads it; found ${sr_now:-?})"
    fi
fi
check "Franklin Teek in PoK matches the hotzones switch" py parallax_eqemu.hotzones_teek verify --database "$DB" --server "$SERVER_DIR"
echo "== saved spawns"
check "zone state saving off (saved spawns would skip the era filter)" \
    test "$(sql "select rule_value from rule_values where ruleset_id=1 and rule_name='Zone:StateSavingOnShutdown'")" = "false"
check "no saved zone spawns (zone_state_spawns is empty)" test "$(sql "select count(*) from zone_state_spawns")" = 0

echo "== spells and zones"
if [[ "${era_now:-}" =~ ^[0-6]$ ]]; then
    locked_now="$(sql "$(py parallax_eqemu.eradata.spelleras check-sql "$era_now" --specb)")"
    check "no spell past era $era_now is learnable (found ${locked_now:-?})" count_is "${locked_now:-}" 0
    changed_now="$(sql "$(py parallax_eqemu.eradata.spelleras restored-sql "$era_now")")"
    check "spells up to era $era_now keep their template levels (found ${changed_now:-?} changed)" \
        count_is "${changed_now:-}" 0
fi
zones_now="$(sql "$(py parallax_eqemu.eradata.zoneeras check-sql "$PACK")")"
check "every corrected zone is at its era (found ${zones_now:-?} wrong)" count_is "${zones_now:-}" 0

echo "== cleanup"
read -r present saved < <(sql "$(cat "$PACK/cleanup_check.sql")")
check "approved removals are gone and saved ($(pack .removed_rows))" \
    test "${present:-x}|${saved:-y}" = "0|$(pack .removed_rows)"
broken_now="$(sql "$(py parallax_eqemu.eradata.lint broken-count-sql)")"
check "broken references are only the $(pack .lint_kept) kept in review (found ${broken_now:-?})" \
    count_is "$broken_now" "$(pack .lint_kept)"

echo "== source-of-truth zones"
kept_hidden="$(sql "$(py parallax_eqemu.eradata.kept count-sql --era "${era_now:-0}" --file "$PACK/source-of-truth.json")")"
check "rows our source-of-truth zones keep are live at this era (found ${kept_hidden:-?} hidden; approved: $(py parallax_eqemu.eradata.kept approved --file "$PACK/source-of-truth.json"))" \
    count_is "${kept_hidden:-}" 0

echo "== zones a player can enter"
gm_file="$PACK/gm-only-zones.json"
gm_count="$(sql "$(py parallax_eqemu.eradata.gmzones count-sql --era "${era_now:-0}" --file "$gm_file")")"
check "no zone live at this era is GM-only (found ${gm_count:-?}; approved: $(py parallax_eqemu.eradata.gmzones approved --file "$gm_file"))" \
    count_is "${gm_count:-}" 0
while read -r zone; do
    [ -n "$zone" ] || continue
    echo "KNOWN FAIL  $zone is GM-only at this era: $(py parallax_eqemu.eradata.gmzones reason --zone "$zone" --file "$gm_file")"
done < <(sql "$(py parallax_eqemu.eradata.gmzones known-sql --era "${era_now:-0}" --file "$gm_file")")

echo "== $failures failure(s)"
exit "$failures"
