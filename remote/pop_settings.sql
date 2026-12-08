-- PoP-template settings (the era is set by era.sh). Safe to run more than once.
INSERT INTO rule_values (ruleset_id, rule_name, rule_value, notes) VALUES
  (1, 'World:ExpansionSettings', '524287', 'parallax-eqemu: every client feature unlocked'),
  (1, 'Zone:StateSavingOnShutdown', 'false', 'parallax-eqemu: restored NPCs skip quest spawns (theatre, chest)'),
  (1, 'Analytics:CrashReporting', 'false', 'parallax-eqemu: crash data stays on this server'),
  (1, 'World:EnableTutorialButton', 'false', 'parallax-eqemu: no Tutorial button (owner)')
ON DUPLICATE KEY UPDATE rule_value = VALUES(rule_value), notes = VALUES(notes);
-- Keep in step with settings.POP_STATIC_ZONES.
UPDATE zone SET idle_when_empty = 0 WHERE short_name IN ('mischiefplane', 'poknowledge', 'bazaar', 'potranquility', 'cshome');
UPDATE logsys_categories SET log_to_file = 1
  WHERE log_category_description IN ('Error', 'Warning', 'Info', 'QuestErrors', 'Pathing');
