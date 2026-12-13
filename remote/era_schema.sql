-- parallax-eqemu server record and era-pack tables. Safe to run more than once.
CREATE TABLE IF NOT EXISTS parallax_server (
  id TINYINT UNSIGNED NOT NULL DEFAULT 1 PRIMARY KEY,
  edition VARCHAR(32) NOT NULL,
  era TINYINT NULL,
  pack_version VARCHAR(32) NULL,
  hardening_version VARCHAR(32) NULL,
  features VARCHAR(16) NULL,
  throne TINYINT NULL,
  drakkin TINYINT NULL,
  berserker TINYINT NULL,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS parallax_era_combos (
  allocation_id INT NOT NULL,
  race INT NOT NULL,
  class INT NOT NULL,
  deity INT NOT NULL,
  start_zone INT NOT NULL,
  expansions_req INT NOT NULL DEFAULT 0,
  min_era TINYINT NOT NULL,
  PRIMARY KEY (race, class, deity, start_zone)
);
CREATE TABLE IF NOT EXISTS parallax_removed_rows (
  table_name VARCHAR(64) NOT NULL,
  row_key VARCHAR(255) NOT NULL,
  pack_version VARCHAR(32) NOT NULL,
  reason VARCHAR(255) NOT NULL,
  restore_sql MEDIUMTEXT NOT NULL,
  removed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (table_name, row_key)
);
CREATE TABLE IF NOT EXISTS parallax_item_eras (
  item_id INT NOT NULL PRIMARY KEY,
  era TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_tags (
  table_name VARCHAR(64) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL DEFAULT 0, k3 INT NOT NULL DEFAULT 0, k4 INT NOT NULL DEFAULT 0,
  k5 INT NOT NULL DEFAULT 0,
  min_expansion TINYINT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3, k4, k5)
);
CREATE TABLE IF NOT EXISTS parallax_tag_originals (
  table_name VARCHAR(64) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL DEFAULT 0, k3 INT NOT NULL DEFAULT 0, k4 INT NOT NULL DEFAULT 0,
  k5 INT NOT NULL DEFAULT 0,
  min_expansion TINYINT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3, k4, k5)
);
CREATE TABLE IF NOT EXISTS parallax_item_categories (
  kind VARCHAR(16) NOT NULL,
  id INT NOT NULL,
  category VARCHAR(32) NOT NULL,
  set_by VARCHAR(64) NOT NULL,
  applies TINYINT NOT NULL,
  PRIMARY KEY (kind, id)
);
CREATE TABLE IF NOT EXISTS parallax_switches (
  category VARCHAR(32) NOT NULL PRIMARY KEY,
  state VARCHAR(8) NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_switch_tags (
  table_name VARCHAR(64) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL DEFAULT 0, k3 INT NOT NULL DEFAULT 0, k4 INT NOT NULL DEFAULT 0,
  k5 INT NOT NULL DEFAULT 0,
  min_expansion TINYINT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3, k4, k5)
);
CREATE TABLE IF NOT EXISTS parallax_spell_eras (
  spell_id INT NOT NULL PRIMARY KEY,
  era TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_spell_originals (
  spell_id INT NOT NULL PRIMARY KEY,
  classes1 INT NOT NULL, classes2 INT NOT NULL, classes3 INT NOT NULL, classes4 INT NOT NULL,
  classes5 INT NOT NULL, classes6 INT NOT NULL, classes7 INT NOT NULL, classes8 INT NOT NULL,
  classes9 INT NOT NULL, classes10 INT NOT NULL, classes11 INT NOT NULL, classes12 INT NOT NULL,
  classes13 INT NOT NULL, classes14 INT NOT NULL, classes15 INT NOT NULL, classes16 INT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_teleport_originals (
  spell_id INT NOT NULL PRIMARY KEY,
  teleport_zone VARCHAR(64) NOT NULL,
  effect_base_value1 INT NOT NULL, effect_base_value2 INT NOT NULL,
  effect_base_value3 INT NOT NULL, effect_base_value4 INT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_zone_originals (
  short_name VARCHAR(32) NOT NULL,
  version INT NOT NULL,
  expansion TINYINT NOT NULL,
  PRIMARY KEY (short_name, version)
);
CREATE TABLE IF NOT EXISTS parallax_spell_overrides (
  spell_id INT NOT NULL,
  class TINYINT NOT NULL,
  level INT NOT NULL,
  PRIMARY KEY (spell_id, class)
);
CREATE TABLE IF NOT EXISTS parallax_audit_layer (
  layer VARCHAR(64) NOT NULL PRIMARY KEY,
  edition VARCHAR(32) NOT NULL,
  changes INT NOT NULL,
  applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS parallax_audit_undo (
  layer VARCHAR(64) NOT NULL,
  seq INT NOT NULL,
  undo_sql MEDIUMTEXT NOT NULL,
  PRIMARY KEY (layer, seq)
);
CREATE TABLE IF NOT EXISTS parallax_audit_keys (
  layer VARCHAR(64) NOT NULL,
  table_name VARCHAR(64) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL DEFAULT 0, k3 INT NOT NULL DEFAULT 0, k4 INT NOT NULL DEFAULT 0,
  k5 INT NOT NULL DEFAULT 0,
  PRIMARY KEY (layer, table_name, k1, k2, k3, k4, k5),
  KEY by_key (table_name, k1, k2, k3, k4, k5)
);
-- A layer undone on purpose: era runs do not apply it again until `audit-layer allow` clears the row.
CREATE TABLE IF NOT EXISTS parallax_audit_undone (
  layer VARCHAR(64) NOT NULL PRIMARY KEY,
  edition VARCHAR(32) NOT NULL,
  undone_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- v9.1. The Dais's hand edits (DDL from docs/superpowers/specs/2026-11-11-hand-edits-shape.md; the Dais runs the
-- same CREATE before its first write). The pack never writes a (table, key, column) with an active edit.
CREATE TABLE IF NOT EXISTS parallax_hand_edits (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  action_id CHAR(36) NOT NULL,
  zone VARCHAR(32) NULL, version INT UNSIGNED NULL,
  kind ENUM('row','file') NOT NULL,
  table_name VARCHAR(64) NULL,
  k1 BIGINT NOT NULL DEFAULT 0, k2 BIGINT NOT NULL DEFAULT 0, k3 BIGINT NOT NULL DEFAULT 0,
  k4 BIGINT NOT NULL DEFAULT 0, k5 BIGINT NOT NULL DEFAULT 0,
  row_key VARCHAR(255) NULL, column_name VARCHAR(64) NULL,
  old_value MEDIUMTEXT NULL, new_value MEDIUMTEXT NULL,
  path VARCHAR(512) NULL, old_sha256 CHAR(64) NULL, new_sha256 CHAR(64) NULL,
  who VARCHAR(100) NOT NULL, reason VARCHAR(255) NULL,
  at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  undone_by CHAR(36) NULL,
  KEY zone_version (zone, version), KEY action (action_id),
  KEY row_column (table_name, k1, k2, k3, k4, k5, column_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- Active: the newest row edit of each (table, key, column), when it is not undone.
CREATE OR REPLACE VIEW parallax_hand_edit_active AS
  SELECT h.table_name, h.k1, h.k2, h.k3, h.k4, h.k5, h.column_name FROM parallax_hand_edits h
  WHERE h.kind = 'row' AND h.table_name IS NOT NULL AND h.column_name IS NOT NULL AND h.undone_by IS NULL
    AND NOT EXISTS (SELECT 1 FROM parallax_hand_edits n WHERE n.kind = 'row' AND n.table_name = h.table_name
      AND n.k1 = h.k1 AND n.k2 = h.k2 AND n.k3 = h.k3 AND n.k4 = h.k4 AND n.k5 = h.k5
      AND n.column_name = h.column_name AND n.id > h.id);
-- v9.1 tradeskills step (parallax_eqemu/eradata/tradeskills.py): each recipe's enabled before the pack first wrote it,
-- the dead source rows hidden (min_expansion 99) with their value before, the items the pack added, and steps undone.
CREATE TABLE IF NOT EXISTS parallax_recipe_originals (
  id INT NOT NULL PRIMARY KEY,
  enabled TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_source_hides (
  table_name VARCHAR(64) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL DEFAULT 0, k3 INT NOT NULL DEFAULT 0, k4 INT NOT NULL DEFAULT 0,
  k5 INT NOT NULL DEFAULT 0,
  original TINYINT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3, k4, k5)
);
CREATE TABLE IF NOT EXISTS parallax_restored_items (
  item_id INT NOT NULL PRIMARY KEY,
  era TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_steps_off (
  step VARCHAR(32) NOT NULL PRIMARY KEY,
  at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- v9.1: classic research recipes the pack added (undo removes only these), and the Froglok switch (spec B).
CREATE TABLE IF NOT EXISTS parallax_restored_recipes (
  id INT NOT NULL PRIMARY KEY
);
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS froglok TINYINT NULL;
-- v9.1: each recipe container's bagtype before the pack put vanilla's back (the class research books: 5 -> 24-27).
CREATE TABLE IF NOT EXISTS parallax_bagtype_originals (
  item_id INT NOT NULL PRIMARY KEY,
  bagtype INT NOT NULL
);
-- v9.2 npc flags from vanilla and the parcels switch (parallax_eqemu/eradata/npcflags.py): vanilla .72's reference
-- (reloaded at every era run), each value's original before the step wrote it, the rule's original, the switch.
CREATE TABLE IF NOT EXISTS parallax_npc_vanilla_flags (
  npc_id INT NOT NULL,
  name VARBINARY(64) NOT NULL,
  column_name VARCHAR(32) NOT NULL,
  value INT NOT NULL,
  PRIMARY KEY (npc_id, column_name)
);
CREATE TABLE IF NOT EXISTS parallax_parcel_merchants (
  npc_id INT NOT NULL PRIMARY KEY,
  name VARBINARY(64) NOT NULL,
  zone VARBINARY(32) NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_npc_flag_originals (
  npc_id INT NOT NULL,
  column_name VARCHAR(32) NOT NULL,
  original INT NOT NULL,
  reason VARCHAR(32) NOT NULL,
  PRIMARY KEY (npc_id, column_name)
);
CREATE TABLE IF NOT EXISTS parallax_rule_originals (
  ruleset_id INT NOT NULL,
  rule_name VARCHAR(64) NOT NULL,
  original TEXT NULL,
  PRIMARY KEY (ruleset_id, rule_name)
);
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS parcels TINYINT NULL;
-- v9.2: parcel merchant zone exceptions (coordinator 2026-11-13): a same-name NPC in another zone, allowed or refused.
CREATE TABLE IF NOT EXISTS parallax_parcel_zone_exceptions (
  name VARBINARY(64) NOT NULL,
  zone VARBINARY(32) NOT NULL,
  allow TINYINT NOT NULL,
  reason VARCHAR(255) NOT NULL,
  PRIMARY KEY (name, zone)
);
-- racial faction mods for Froglok (r330) and Drakkin (r522) from vanilla (parallax_eqemu/eradata/racefactions.py;
-- owner 2026-11-14): vanilla .72's reference (reloaded at every era run) and each row the step added, under its id.
CREATE TABLE IF NOT EXISTS parallax_race_faction_vanilla (
  faction_id INT NOT NULL,
  faction_name VARBINARY(64) NOT NULL,
  mod_name VARCHAR(16) NOT NULL,
  value INT NOT NULL,
  PRIMARY KEY (faction_id, mod_name)
);
CREATE TABLE IF NOT EXISTS parallax_race_faction_added (
  faction_id INT NOT NULL,
  mod_name VARCHAR(16) NOT NULL,
  value INT NOT NULL,
  id INT UNSIGNED NULL,
  PRIMARY KEY (faction_id, mod_name),
  UNIQUE KEY (id)
);
-- spec B (parallax_eqemu/eradata/specb.py; owner build go 2026-11-14): the extra switches, each value the step
-- changed with its original, each row it added, and vanilla's Drakkin combos (reloaded every run).
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS froglok_home VARCHAR(8) NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS switch_off_chars VARCHAR(8) NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS research_vendor TINYINT NULL;
-- the 2014 anniversary combos (spec B; plan docs/superpowers/plans/2026-11-19-anniversary-combos-plan.md): 1 = on
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS woodelf_beastlord TINYINT NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS froglok_monk TINYINT NULL;
-- the Beastlord class switch (spec B, owner 2026-11-19): 1 = Beastlords early (every era); off/NULL = from Luclin
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS beastlord TINYINT NULL;
-- every race and class starts in PoK at its class GM (owner 2026-11-25, default off; specb-switch pok_all=on|off)
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS pok_all TINYINT NULL;
CREATE TABLE IF NOT EXISTS parallax_specb_originals (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL, k4 INT NOT NULL, k5 INT NOT NULL,
  column_name VARCHAR(32) NOT NULL,
  original INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3, k4, k5, column_name)
);
CREATE TABLE IF NOT EXISTS parallax_specb_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL, k4 INT NOT NULL, k5 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3, k4, k5)
);
CREATE TABLE IF NOT EXISTS parallax_specb_combos (
  allocation_id INT NOT NULL,
  race INT NOT NULL, class INT NOT NULL, deity INT NOT NULL, start_zone INT NOT NULL,
  expansions_req INT NOT NULL,
  PRIMARY KEY (race, class, deity, start_zone)
);
-- spec B: the PoK class spell merchant lists from .72 (reloaded every run; the leak check exempts its Berserker rows)
CREATE TABLE IF NOT EXISTS parallax_specb_merchant LIKE merchantlist;
ALTER TABLE parallax_specb_merchant ADD COLUMN IF NOT EXISTS era INT NOT NULL DEFAULT -1;
ALTER TABLE parallax_specb_merchant ADD COLUMN IF NOT EXISTS switch_name VARCHAR(16) NOT NULL DEFAULT '';
-- stacks to 1,000 (parallax_eqemu/eradata/stacks.py; owner go 2026-11-14): each raised item's original stack size.
CREATE TABLE IF NOT EXISTS parallax_stack_originals (
  item_id INT NOT NULL PRIMARY KEY,
  stacksize INT NOT NULL
);
-- holiday events (parallax_eqemu/eradata/events.py; owner 2026-11-14): the calendar (defaults inserted once, changed
-- with `bin/parallax-eqemu events set`), rows added from vanilla, each flag's value before the step, and every change.
CREATE TABLE IF NOT EXISTS parallax_events (
  name VARCHAR(32) NOT NULL PRIMARY KEY,
  flag VARCHAR(64) NOT NULL,
  start_md CHAR(5) NOT NULL,
  end_md CHAR(5) NOT NULL,
  mode ENUM('auto', 'on', 'off') NOT NULL DEFAULT 'auto'
);
CREATE TABLE IF NOT EXISTS parallax_events_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_events_originals (
  flag_name VARCHAR(64) NOT NULL PRIMARY KEY,
  original TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_events_log (
  id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  at DATETIME NOT NULL,
  name VARCHAR(32) NOT NULL,
  flag VARCHAR(64) NOT NULL,
  enabled TINYINT NOT NULL,
  why VARCHAR(64) NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_events_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
-- steps a server runs only once allowed (owner 2026-11-14: nothing new reaches a live server without a go): the
-- events step runs while its row is here and it has no parallax_steps_off row.
CREATE TABLE IF NOT EXISTS parallax_steps_on (
  step VARCHAR(32) NOT NULL PRIMARY KEY
);
-- ornament switches (parallax_eqemu/eradata/ornaments.py; owner 2026-11-14): switch states and the rows the step added.
CREATE TABLE IF NOT EXISTS parallax_ornament_switches (
  name VARCHAR(32) NOT NULL PRIMARY KEY,
  state TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_ornament_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
-- starting light (parallax_eqemu/eradata/startlight.py; owner 2026-11-15): the switch, the lantern row's value before
-- the step, and what the step added.
CREATE TABLE IF NOT EXISTS parallax_startlight (
  id TINYINT NOT NULL PRIMARY KEY,
  light VARCHAR(16) NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_startlight_originals (
  row_id INT NOT NULL PRIMARY KEY,
  min_expansion TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_startlight_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL,
  PRIMARY KEY (table_name, k1)
);
-- revamps (parallax_eqemu/eradata/revamps.py; owner 2026-11-15, option 1): the 2003 LDoN versions of five zones. The
-- rows added from vanilla, the data's keys (reloaded each run), and the version-0 zone rows' values before the step.
-- Opt-in like events: it runs while parallax_steps_on has 'revamps' and parallax_steps_off does not.
CREATE TABLE IF NOT EXISTS parallax_revamps_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_revamps_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_revamps_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- ldon (parallax_eqemu/eradata/ldon.py; owner option (a), 2026-11-17): the whole LDoN adventure system at era 6. The
-- rows added from vanilla, the data's keys (reloaded each run), and every dungeon zone row's values before the step
-- (zone.id is one row per zone version). Opt-in like revamps: it runs while parallax_steps_on has 'ldon' and
-- parallax_steps_off does not.
CREATE TABLE IF NOT EXISTS parallax_ldon_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_ldon_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_ldon_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- the ldon step's city Wayfarer agents (ldon.AGENTS_CONFIG, coordinator GO 2026-11-18): the rows added, the data's
-- keys; no zone rows (the cities are not gated), the originals table only for the shared engine's undo
CREATE TABLE IF NOT EXISTS parallax_ldon_agents_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_ldon_agents_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_ldon_agents_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- the server's own adventure recruiter spawns the ldon step raised to 6 (their min_expansion before it)
CREATE TABLE IF NOT EXISTS parallax_ldon_spawn_originals (
  spawn2_id INT NOT NULL PRIMARY KEY,
  min_expansion TINYINT NOT NULL
);
-- the switch registry the Dais reads (parallax_eqemu/eradata/switchreg.py, switches.json; DECISIONS 2026-11-18): every
-- opt-in step and content switch with its parent, description, era and where its state is read; reloaded every era run
CREATE TABLE IF NOT EXISTS parallax_switch_registry (
  id VARCHAR(48) NOT NULL PRIMARY KEY,
  parent VARCHAR(48) NULL,
  kind ENUM('step', 'switch', 'part') NOT NULL,
  label VARCHAR(64) NOT NULL,
  description VARCHAR(200) NOT NULL,
  era TINYINT NULL,
  state_source VARCHAR(96) NOT NULL,
  toggle VARCHAR(160) NOT NULL,
  sort SMALLINT NOT NULL,
  format SMALLINT NOT NULL
);
-- the optional display section (switchreg.py, owner 2026-11-23): an id prefix's label; NULL lists flat
ALTER TABLE parallax_switch_registry ADD COLUMN IF NOT EXISTS section VARCHAR(64) NULL;
-- commons (parallax_eqemu/eradata/commons.py; 2026-11-18): the East Commons tome camp at 6. The rows added from
-- vanilla and the data's keys; no zone rows (the originals table only for the shared engine's undo). Opt-in like ldon.
CREATE TABLE IF NOT EXISTS parallax_commons_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_commons_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_commons_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- nedaria (parallax_eqemu/eradata/nedaria.py; owner GO 2026-11-06): Nedaria's Landing at 6. The rows added from vanilla,
-- the data's keys, and the zone row's values before the step. Opt-in like ldon.
CREATE TABLE IF NOT EXISTS parallax_nedaria_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_nedaria_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_nedaria_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- every call of the Dais's local toggle (parallax_eqemu/switchctl.py, bin/parallax-switch; registry phase 2, 2026-11-18)
CREATE TABLE IF NOT EXISTS parallax_switch_log (
  id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  operation_id VARCHAR(64) NULL,
  who VARCHAR(32) NOT NULL,
  node_id VARCHAR(48) NOT NULL,
  state VARCHAR(8) NOT NULL,
  dry_run TINYINT NOT NULL,
  result VARCHAR(16) NOT NULL,
  message VARCHAR(500) NOT NULL,
  at DATETIME NOT NULL
);
-- era lock (parallax_eqemu/eradata/eralock.py; owner 2026-11-19): the values a gated door had before the gate
CREATE TABLE IF NOT EXISTS parallax_eralock_originals (
  door_id INT NOT NULL PRIMARY KEY,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- pets (parallax_eqemu/eradata/pets.py; 2026-11-20): the pet-power variant NPCs ours lacks, from vanilla. The rows
-- added and the data's keys; no zone rows (the originals table only for the shared engine's undo). Opt-in.
CREATE TABLE IF NOT EXISTS parallax_pets_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_pets_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_pets_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- fellowships (parallax_eqemu/eradata/fellowships.py; 2026-11-20): Fellow_Wyllie, the insignia row. Opt-in.
CREATE TABLE IF NOT EXISTS parallax_fellowships_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_fellowships_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_fellowships_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- fellowship_kits (parallax_eqemu/eradata/fellowships.py; 2026-11-20): the 71 aura kits. Opt-in child.
CREATE TABLE IF NOT EXISTS parallax_fellowship_kits_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_fellowship_kits_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_fellowship_kits_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- the Fellowships rule and insignia price before the step (fellowships.py): name 'rule' / 'price'
CREATE TABLE IF NOT EXISTS parallax_fellowships_values (
  name VARCHAR(16) NOT NULL PRIMARY KEY,
  value VARCHAR(64) NOT NULL
);
-- spawn dedupe (parallax_eqemu/eradata/dedupe.py; 2026-11-20): a hidden leftover spawn point's value before
CREATE TABLE IF NOT EXISTS parallax_dedupe_originals (
  spawn2_id INT NOT NULL PRIMARY KEY,
  min_expansion TINYINT NOT NULL
);
-- spawn dedupe merges (owner rules 2026-11-24): a template spawn point's values before the dedupe moved it to its
-- group copy (3500001+), gave it the leftover's grid or TAKP's timer
CREATE TABLE IF NOT EXISTS parallax_dedupe_templates (
  spawn2_id INT NOT NULL PRIMARY KEY,
  spawngroupID INT NOT NULL,
  respawntime INT NOT NULL,
  pathgrid INT NOT NULL
);
-- spawn dedupe owner picks (dedupe_data/overrides.json, 2026-11-24): a kept leftover's spawn condition before the
-- dedupe put it on one (kithicor's night undead on KithicorNight)
CREATE TABLE IF NOT EXISTS parallax_dedupe_conditions (
  spawn2_id INT NOT NULL PRIMARY KEY,
  _condition INT NOT NULL,
  cond_value INT NOT NULL
);
-- spawn dedupe timers (TAKP's respawntime/variance zone-wide, dedupe_data/timers.json, owner 2026-11-24): the values
-- before the step set them, and the wanted list the update and the check join
CREATE TABLE IF NOT EXISTS parallax_dedupe_timers (
  spawn2_id INT NOT NULL PRIMARY KEY,
  respawntime INT NOT NULL,
  variance INT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_dedupe_timer_wanted (
  spawn2_id INT NOT NULL PRIMARY KEY,
  respawntime INT NOT NULL,
  variance INT NOT NULL
);
-- spawn entry windows (quarm's day/night min_time/max_time, dedupe_data/windows.json, owner route B 2026-11-24): the
-- values before the step set them, and the wanted list the update and the check join
CREATE TABLE IF NOT EXISTS parallax_dedupe_windows (
  spawngroupID INT NOT NULL,
  npcID INT NOT NULL,
  min_time SMALLINT NOT NULL,
  max_time SMALLINT NOT NULL,
  PRIMARY KEY (spawngroupID, npcID)
);
CREATE TABLE IF NOT EXISTS parallax_dedupe_window_wanted (
  spawngroupID INT NOT NULL,
  npcID INT NOT NULL,
  name VARCHAR(64) NOT NULL,
  min_time SMALLINT NOT NULL,
  max_time SMALLINT NOT NULL,
  PRIMARY KEY (spawngroupID, npcID)
);
-- spawn dedupe fills (dedupe_data/fills.json, 2026-11-24): rows the step added (npc_types id; spawnentry group, npc)
CREATE TABLE IF NOT EXISTS parallax_dedupe_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL,
  k2 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2)
);
-- event knobs (parallax_eqemu/eradata/events.py SETTINGS; owner 2026-11-20): read by the event scripts when they run,
-- written by `events-set --host H <event> name=value`; defaults added once by the events step
CREATE TABLE IF NOT EXISTS parallax_event_settings (
  event VARCHAR(32) NOT NULL,
  name VARCHAR(48) NOT NULL,
  value VARCHAR(64) NOT NULL,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (event, name)
);
-- lift close timers (parallax_eqemu/eradata/lifts.py; 2026-11-20): a lift's close_timer_ms before
CREATE TABLE IF NOT EXISTS parallax_lift_originals (
  door_id INT NOT NULL PRIMARY KEY,
  close_timer_ms INT NOT NULL
);
-- the spells only .71/.73 had (parallax_eqemu/eradata/spellprune.py; 2026-11-25): each removed row, whole
CREATE TABLE IF NOT EXISTS parallax_spellprune_saved LIKE spells_new;
-- p2002/SoM leftover NPCs hidden (parallax_eqemu/eradata/somleftovers.py; 2026-11-26): each hidden spawn point's
-- min_expansion before
CREATE TABLE IF NOT EXISTS parallax_somleftovers_originals (
  spawn2_id INT NOT NULL PRIMARY KEY,
  min_expansion TINYINT NOT NULL
);
-- client door splits (parallax_eqemu/eradata/doorsplit.py; 2026-11-25): a source door's mask before, the copies added
CREATE TABLE IF NOT EXISTS parallax_doorsplit_originals (
  door_id INT NOT NULL PRIMARY KEY,
  client_version_mask BIGINT UNSIGNED NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_doorsplit_added (
  door_id INT NOT NULL PRIMARY KEY
);
-- real elevators (parallax_eqemu/eradata/elevators.py; ToB engine branch `lifts`, owner GO 2026-11-21): a listed lift
-- stays where it was sent (no close timer); its call buttons are found by the engine. The engine matches zone
-- case-insensitively. Rows only on servers that allowed the elevators step (ToB's lifts build).
CREATE TABLE IF NOT EXISTS parallax_lifts (
  zone varchar(32) NOT NULL,
  version smallint NOT NULL DEFAULT 0,
  lift_doorid smallint unsigned NOT NULL,
  travel_ms int unsigned NOT NULL DEFAULT 0,
  dwell_ms int unsigned NOT NULL DEFAULT 3000,
  return_home_ms int unsigned NOT NULL DEFAULT 0,
  enabled tinyint NOT NULL DEFAULT 1,
  PRIMARY KEY (zone, version, lift_doorid)
);
-- the floor a lift starts on at zone boot and the safety net's target (ToB lifts-heal, coordinator GO 2026-11-23); the
-- engine reads it only when present, so a table without it rests every lift at home
ALTER TABLE parallax_lifts ADD COLUMN IF NOT EXISTS rest_floor ENUM('home','away') NOT NULL DEFAULT 'home';
-- boats across zones (parallax_eqemu/eradata/boats.py; ToB's engine, owner GO 2026-11-21): one ship identity per route,
-- legs in travel order; rows only on servers that allowed the boats step (ToB's boats build)
CREATE TABLE IF NOT EXISTS parallax_boat_routes (
  route varchar(32) NOT NULL,
  leg tinyint unsigned NOT NULL,
  zone varchar(32) NOT NULL,
  version smallint NOT NULL DEFAULT 0,
  npc_type_id int unsigned NOT NULL,
  grid_id int unsigned NOT NULL,
  start_x float NOT NULL,
  start_y float NOT NULL,
  start_z float NOT NULL,
  start_heading float NOT NULL,
  exit_x float NULL,
  exit_y float NULL,
  exit_radius float NOT NULL DEFAULT 50,
  dock_wait_ms int unsigned NOT NULL DEFAULT 60000,
  leg_timeout_ms int unsigned NOT NULL DEFAULT 1800000,   -- ToB's engine: a leg not done by then is ended
  enabled tinyint NOT NULL DEFAULT 1,
  PRIMARY KEY (route, leg)
);
-- an enabled route's old ship spawn: its min_expansion before the boats step hid it (99)
CREATE TABLE IF NOT EXISTS parallax_boat_originals (
  spawn2_id INT NOT NULL PRIMARY KEY,
  min_expansion INT NOT NULL
);
-- a route ship's npc_types value before the boats step's RoF2 look (boats.SHIP_LOOK, owner bug 2026-11-26)
CREATE TABLE IF NOT EXISTS parallax_boat_npc_originals (
  npc_id INT NOT NULL,
  column_name VARCHAR(32) NOT NULL,
  value VARCHAR(32) NOT NULL,
  PRIMARY KEY (npc_id, column_name)
);
-- the translocator switch as the Dais reads it (server:translocators:1): era.sh mirrors parallax_switches' translocator
-- state here every run (translocators.py, owner 2026-11-22); the boats switch (server:boats:0; 1 = route ships sail)
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS translocators TINYINT NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS boats TINYINT NULL;
-- Guild banners: server settings for the guild banner engine.
-- RUNTIME STATE written by the engine, one row per guild: the era run never writes, truncates or undoes this table.
CREATE TABLE IF NOT EXISTS parallax_guild_banners (
  guild_id INT UNSIGNED NOT NULL PRIMARY KEY,
  zone_id INT UNSIGNED NOT NULL,
  instance_id INT UNSIGNED NOT NULL DEFAULT 0,
  x FLOAT NOT NULL, y FLOAT NOT NULL, z FLOAT NOT NULL, heading FLOAT NOT NULL DEFAULT 0,
  kit_id INT UNSIGNED NOT NULL DEFAULT 1,
  primary_pattern INT UNSIGNED NOT NULL DEFAULT 0,
  secondary_pattern INT UNSIGNED NOT NULL DEFAULT 0,
  tint1 INT UNSIGNED NOT NULL DEFAULT 0,
  tint2 INT UNSIGNED NOT NULL DEFAULT 0,
  planted_by INT UNSIGNED NOT NULL,
  planted_at INT UNSIGNED NOT NULL,
  expires_at INT UNSIGNED NOT NULL,
  KEY zone_instance (zone_id, instance_id)
);
-- the zones a banner may be planted in (content, owned by the banners step; the engine matches zone case-insensitively)
CREATE TABLE IF NOT EXISTS parallax_guild_banner_zones (
  zone varchar(32) NOT NULL,
  version smallint NOT NULL DEFAULT 0,
  enabled tinyint NOT NULL DEFAULT 1,
  PRIMARY KEY (zone, version)
);
-- the banners switch (server:banners:0; 1 = Guild:BannersEnabled true while the banners step is on)
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS banners TINYINT NULL;
-- the Mercs A switches (parallax_eqemu/eradata/mercs_a.py; NULL = off): the root and its two slice-1 children, written
-- as the engine rules MercsA:SystemOn / HiringPoK / RolePolicy while the mercs_a step is on (false otherwise)
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS mercs_a TINYINT NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS mercs_a_hiring_pok TINYINT NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS mercs_a_autonomy TINYINT NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS mercs_a_cleric TINYINT NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS mercs_a_auto_roles TINYINT NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS mercs_a_enchanter TINYINT NOT NULL DEFAULT 0;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS mercs_a_shaman TINYINT NOT NULL DEFAULT 0;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS mercs_a_rogue TINYINT NOT NULL DEFAULT 0;
-- Target of Target for every character (hott.py, owner 2026-11-23; server:hott:1, NULL = on): the switch, the highest
-- character id when it came on (characters above it got HoTT from Character:GrantHoTTOnCreate), and the characters it
-- granted HoTT to (only these lose it when the switch goes off)
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS hott TINYINT NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS hott_since INT UNSIGNED NULL;
-- guild bank in PoK (guildbank.py, owner 2026-11-30; server:guildbank:0, NULL = off): Guild:BankZones and its banker
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS guildbank TINYINT NULL;
-- personal tribute open early (personaltribute.py, owner 2026-12-01; NULL = off): the city and PoK tribute masters
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS personaltribute TINYINT NULL;
-- parcel merchant at every bank (parcelbank.py, owner design 2026-12-03; NULL = untouched until set explicitly, then
-- on only with parcels on)
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS parcelbank TINYINT NULL;
-- parcelbank's ledger: every row it created (npc_types/spawngroup: id, 0, name; spawnentry: group, npc, ''; spawn2: id,
-- group, zone; merchantlist: 3363000, slot, ''), and cshome Quartermaster's is_parcel_merchant before it first wrote it
CREATE TABLE IF NOT EXISTS parallax_parcelbank_owned (
  table_name VARBINARY(16) NOT NULL, k1 BIGINT NOT NULL, k2 BIGINT NOT NULL, ident VARBINARY(200) NOT NULL,
  PRIMARY KEY (table_name, k1, k2)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_parcelbank_originals (
  npc_id INT NOT NULL PRIMARY KEY, name VARBINARY(64) NOT NULL, original TINYINT NOT NULL
) ENGINE=InnoDB;
-- exact (binary) identities in a ledger made by an earlier definition too (codex-review-parcels3 finding 5)
ALTER TABLE parallax_parcelbank_owned MODIFY table_name VARBINARY(16) NOT NULL, MODIFY ident VARBINARY(200) NOT NULL;
ALTER TABLE parallax_parcelbank_originals MODIFY name VARBINARY(64) NOT NULL;
-- parcelbank's titles: each existing parcel merchant's lastname before it first titled it "Parcels" (NULL kept)
CREATE TABLE IF NOT EXISTS parallax_parcelbank_titles (
  npc_id INT NOT NULL PRIMARY KEY, name VARBINARY(64) NOT NULL, original VARBINARY(64) NULL
) ENGINE=InnoDB;
-- AA switches (aaswitch.py, owner 2026-11-23): one row per switched AA (no row: its default)
CREATE TABLE IF NOT EXISTS parallax_aa_switches (
  name VARCHAR(48) NOT NULL PRIMARY KEY,
  state TINYINT NOT NULL,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
-- the AA level cap (aaswitch.py): ranks above Character:MaxLevel hidden by the last era run, with their expansion
CREATE TABLE IF NOT EXISTS parallax_aa_levelcap (
  id INT NOT NULL PRIMARY KEY,
  expansion TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_hott_grants (
  id INT UNSIGNED NOT NULL PRIMARY KEY,
  granted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- classic movement from TAKP (parallax_eqemu/eradata/movement.py, coordinator GO 2026-11-23): what the step set, written
-- by its apply each run, so the verify check is a join (the data is too big for a mysql -e argument)
-- movement's map (2026-11-24, .73): each data group's anchor spawns + NPC names, and the server's id of that group
CREATE TABLE IF NOT EXISTS parallax_movement_anchors (
  group_id INT NOT NULL,
  spawn_id INT NOT NULL,
  npcs TEXT NOT NULL,
  PRIMARY KEY (group_id, spawn_id)
);
CREATE TABLE IF NOT EXISTS parallax_movement_groupmap (
  data_id INT NOT NULL PRIMARY KEY,
  server_id INT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_movement_spawns (
  spawn_id INT NOT NULL PRIMARY KEY,
  pathgrid INT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_movement_groups (
  id INT NOT NULL PRIMARY KEY,
  min_x FLOAT NOT NULL, max_x FLOAT NOT NULL, min_y FLOAT NOT NULL, max_y FLOAT NOT NULL,
  dist FLOAT NOT NULL, delay INT NOT NULL, mindelay INT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_movement_forks (
  spawn_id INT NOT NULL PRIMARY KEY,
  to_group INT NOT NULL
);
-- the stock values beside ours, so a later apply or undo can put back what an earlier data version set (2026-11-23)
ALTER TABLE parallax_movement_spawns ADD COLUMN IF NOT EXISTS stock INT NOT NULL DEFAULT 0;
ALTER TABLE parallax_movement_groups ADD COLUMN IF NOT EXISTS stock_min_x FLOAT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS stock_max_x FLOAT NOT NULL DEFAULT 0, ADD COLUMN IF NOT EXISTS stock_min_y FLOAT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS stock_max_y FLOAT NOT NULL DEFAULT 0, ADD COLUMN IF NOT EXISTS stock_dist FLOAT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS stock_delay INT NOT NULL DEFAULT 0, ADD COLUMN IF NOT EXISTS stock_mindelay INT NOT NULL DEFAULT 0;
ALTER TABLE parallax_movement_forks ADD COLUMN IF NOT EXISTS from_group INT NOT NULL DEFAULT 0;
-- pet NPC repoint (parallax_eqemu/eradata/petfix.py, coordinator GO 2026-11-24): the stock npcID of every pets row the
-- step repoints, written by its apply each run
CREATE TABLE IF NOT EXISTS parallax_petfix_originals (
  pet_id INT NOT NULL PRIMARY KEY,
  stock INT NOT NULL,
  npc INT NOT NULL
);
-- the Dais's content buttons on this server (owner 2026-11-24): NULL/0 off, 1 on; `parallax-eqemu dais-buttons`
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS dais_buttons TINYINT NULL;

-- TAKP-only Shralok camp members and dependencies (owner GO 2026-11-24).
-- Schema stays outside the era transaction; only this ledger authorizes undo deletes.
CREATE TABLE IF NOT EXISTS parallax_shraloks_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL,
  k2 INT NOT NULL DEFAULT 0,
  PRIMARY KEY (table_name, k1, k2)
) ENGINE=InnoDB;

-- GD PoM miniature: operator switch, NULL/OFF at every era; original gates retained.
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS gd_pom_castle TINYINT NULL;
CREATE TABLE IF NOT EXISTS parallax_gdcastle_originals (
  door_id INT NOT NULL PRIMARY KEY,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS parallax_gdcastle_point_originals (
  point_id INT NOT NULL PRIMARY KEY,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
) ENGINE=InnoDB;

-- Open-world holiday progress and flag custody; retain daily claims across undo/reinstall.
CREATE TABLE IF NOT EXISTS parallax_holiday_progress (
 character_id INT UNSIGNED NOT NULL,
 event_key VARCHAR(32) NOT NULL,
 stage INT NOT NULL DEFAULT 1,
 choice VARCHAR(32) NOT NULL DEFAULT '',
 claimed_day DATE NULL,
 PRIMARY KEY (character_id, event_key)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_holiday_flags (
 flag_name VARCHAR(75) NOT NULL PRIMARY KEY,
 created TINYINT NOT NULL,
 flag_id INT NULL
) ENGINE=InnoDB;

-- The successful era application timestamp is distinct from runtime/switch updates.
CREATE TABLE IF NOT EXISTS parallax_parity_rollout (
  id TINYINT UNSIGNED NOT NULL PRIMARY KEY,
  at DATETIME NOT NULL
) ENGINE=InnoDB;
-- Per-install desired zone; NULL leaves host unchanged. Applied status is server-owned UTC JSON.
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS time_zone VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL;
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS time_zone_applied JSON NULL;

-- Separate, opt-in holiday content custody. Empty schema is inert.
CREATE TABLE IF NOT EXISTS parallax_openworld_holidays_added (table_name VARCHAR(32) NOT NULL, k1 INT NOT NULL DEFAULT 0, k2 INT NOT NULL DEFAULT 0, k3 INT NOT NULL DEFAULT 0, PRIMARY KEY(table_name,k1,k2,k3)) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_openworld_holidays_keys (table_name VARCHAR(32) NOT NULL, k1 INT NOT NULL DEFAULT 0, k2 INT NOT NULL DEFAULT 0, k3 INT NOT NULL DEFAULT 0, PRIMARY KEY(table_name,k1,k2,k3)) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_holiday_flags (flag_name VARCHAR(75) NOT NULL PRIMARY KEY, created TINYINT NOT NULL, flag_id INT NULL) ENGINE=InnoDB;

-- Owner 26 Nov: per-install first originals, including row absence, for the cshome product step.
CREATE TABLE IF NOT EXISTS parallax_gmtools_rows (
 row_id CHAR(64) NOT NULL PRIMARY KEY, table_name VARCHAR(64) NOT NULL, original_exists TINYINT NOT NULL
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_gmtools_items LIKE items;
CREATE TABLE IF NOT EXISTS parallax_gmtools_npc_faction LIKE npc_faction;
CREATE TABLE IF NOT EXISTS parallax_gmtools_npc_types LIKE npc_types;
CREATE TABLE IF NOT EXISTS parallax_gmtools_spawngroup LIKE spawngroup;
CREATE TABLE IF NOT EXISTS parallax_gmtools_spawnentry LIKE spawnentry;
CREATE TABLE IF NOT EXISTS parallax_gmtools_spawn2 LIKE spawn2;
CREATE TABLE IF NOT EXISTS parallax_gmtools_merchantlist LIKE merchantlist;
-- berserkerkit step (parallax_eqemu/eradata/berserkerkit.py, owner 2026-11-29): the import engine's tables (the Throwing
-- Knife row on Kurlond Axebringer; no zones)
CREATE TABLE IF NOT EXISTS parallax_berserkerkit_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_berserkerkit_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_berserkerkit_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
-- parcelmoney step (parallax_eqemu/eradata/parcelmoney.py, coordinator 2026-12-03): the money item 99990, when this
-- step added it (undo removes only that)
CREATE TABLE IF NOT EXISTS parallax_parcelmoney_added (
  item_id INT NOT NULL PRIMARY KEY
);
-- spellunlock step (parallax_eqemu/eradata/spellunlock.py, owner 2026-11-27): the import engine's tables (rows added,
-- the data's keys, the zone originals it never uses: no zones) and the retargeted spells' values before the step
CREATE TABLE IF NOT EXISTS parallax_spellunlock_added (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_spellunlock_keys (
  table_name VARCHAR(32) NOT NULL,
  k1 INT NOT NULL, k2 INT NOT NULL, k3 INT NOT NULL,
  name VARCHAR(64) NULL,
  PRIMARY KEY (table_name, k1, k2, k3)
);
CREATE TABLE IF NOT EXISTS parallax_spellunlock_originals (
  zone_id INT NOT NULL PRIMARY KEY,
  short_name VARCHAR(32) NOT NULL,
  version TINYINT NOT NULL,
  min_expansion TINYINT NOT NULL,
  max_expansion TINYINT NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_spellunlock_spells (
  spell_id INT NOT NULL PRIMARY KEY,
  teleport_zone VARCHAR(64) NOT NULL,
  effect_base_value1 INT NOT NULL, effect_base_value2 INT NOT NULL,
  effect_base_value3 INT NOT NULL, effect_base_value4 INT NOT NULL
);
-- NPC fixes (parallax_eqemu/eradata/npcfix.py; owner 2026-11-28): the listed vanilla titles (reloaded every run), the
-- blank each title replaced, and each moved spawn column's value before the step
CREATE TABLE IF NOT EXISTS parallax_npcfix_keys (
  id INT NOT NULL PRIMARY KEY,
  name VARCHAR(64) NOT NULL,
  lastname VARCHAR(64) NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_npcfix_titles (
  id INT NOT NULL PRIMARY KEY,
  value VARCHAR(64) NOT NULL
);
CREATE TABLE IF NOT EXISTS parallax_npcfix_spots (
  spawn_id INT NOT NULL,
  column_name VARCHAR(16) NOT NULL,
  value VARCHAR(32) NOT NULL,
  PRIMARY KEY (spawn_id, column_name)
);
-- npcfix (owner correction 2026-11-29): vanilla's Mercenary titles, reloaded every run; one the step wrote goes back
CREATE TABLE IF NOT EXISTS parallax_npcfix_dropped (
  id INT NOT NULL PRIMARY KEY,
  name VARCHAR(64) NOT NULL,
  lastname VARCHAR(64) NOT NULL
);
-- npcfix (owner 2026-11-29 'spells yes'): a band vendor's title before the step made it the plain class title
CREATE TABLE IF NOT EXISTS parallax_npcfix_retitled (
  id INT NOT NULL PRIMARY KEY,
  value VARCHAR(64) NOT NULL
);

-- Manual hot zones: desired state is OFF; installer opt-in is separate.

ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS hotzones TINYINT NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS parallax_operation_log (
 id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
 event_id VARCHAR(128) NOT NULL UNIQUE,
 operation_id VARCHAR(64) NOT NULL,
 at DATETIME(6) NOT NULL,
 kind VARCHAR(48) NOT NULL,
 feature VARCHAR(128) NOT NULL,
 actor VARCHAR(128) NOT NULL,
 result VARCHAR(32) NOT NULL,
 summary VARCHAR(1024) NOT NULL,
 backup_path VARCHAR(512) NOT NULL,
 build_json TEXT NOT NULL,
 provenance VARCHAR(255) NOT NULL,
 change_json TEXT NOT NULL,
 INDEX operation_time (at), INDEX operation_parent (operation_id)
);
CREATE TABLE IF NOT EXISTS parallax_hotzones_config (
 id TINYINT PRIMARY KEY, mode VARCHAR(16) NOT NULL DEFAULT 'manual', zone_ids JSON NOT NULL,
 bonus_percent INT NOT NULL DEFAULT 75, revision BIGINT NOT NULL DEFAULT 0
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_hotzones_runtime (
 id TINYINT PRIMARY KEY, install_id CHAR(32) NOT NULL,
 operation_id VARCHAR(64) NULL, phase VARCHAR(32) NOT NULL DEFAULT 'off',
 observation_after_utc DATETIME(6) NULL,
 effective_json JSON NULL, last_result_json JSON NULL, restoring_rules_json JSON NULL
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_hotzones_operations (
 operation_id VARCHAR(64) PRIMARY KEY, revision BIGINT NOT NULL, request_json JSON NOT NULL,
 actor VARCHAR(128) NOT NULL, started_utc DATETIME(6) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_hotzones_rules (
 ruleset_id INT PRIMARY KEY, original_json JSON NULL, expected_json JSON NOT NULL, original_effective VARCHAR(128) NULL
) ENGINE=InnoDB;
ALTER TABLE parallax_hotzones_rules ADD COLUMN IF NOT EXISTS original_effective VARCHAR(128) NULL;
CREATE TABLE IF NOT EXISTS parallax_hotzones_events (
 event_id BIGINT PRIMARY KEY, operation_id VARCHAR(64) NOT NULL,
 phase VARCHAR(16) NOT NULL, expected_json JSON NOT NULL
) ENGINE=InnoDB;
-- Gozer deletion: full typed originals, owner GO 2026-11-30; no foreign rows claimed.
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_npc_faction LIKE npc_faction;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_npc_faction_entries LIKE npc_faction_entries;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_npc_emotes LIKE npc_emotes;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_lootdrop LIKE lootdrop;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_lootdrop_entries LIKE lootdrop_entries;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_loottable LIKE loottable;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_loottable_entries LIKE loottable_entries;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_merchantlist LIKE merchantlist;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_npc_types LIKE npc_types;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_spawngroup LIKE spawngroup;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_spawnentry LIKE spawnentry;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_spawn2 LIKE spawn2;
CREATE TABLE IF NOT EXISTS parallax_somleftovers_saved_parallax_somleftovers_originals LIKE parallax_somleftovers_originals;
