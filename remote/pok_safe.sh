#!/usr/bin/env bash
# Apply or undo the PoK safe point without stopping the game. The era runner calls the same step.
set -euo pipefail

if [ "$#" != 2 ] || { [ "$1" != apply ] && [ "$1" != undo ]; }; then
    echo "Usage: $0 apply|undo DATABASE" >&2
    exit 2
fi

{
    cat <<'SQL'
-- Plane of Knowledge safe point
CREATE TABLE IF NOT EXISTS parallax_pok_safe_original (
    zone_row_id INT UNSIGNED NOT NULL PRIMARY KEY,
    safe_x FLOAT NOT NULL,
    safe_y FLOAT NOT NULL,
    safe_z FLOAT NOT NULL,
    safe_heading FLOAT NOT NULL
) ENGINE=InnoDB;

START TRANSACTION;
-- Serialize apply and undo on the target row. The edition limits the step on fresh installs.
SET @pok_id = NULL;
SELECT z.id INTO @pok_id
FROM zone z JOIN parallax_server s ON s.id = 1 AND s.edition = 'parallax-ldon'
WHERE z.zoneidnumber = 202 AND z.short_name = 'poknowledge' AND z.version = 0
FOR UPDATE;
SQL

    if [ "$1" = apply ]; then
        cat <<'SQL'
INSERT INTO parallax_pok_safe_original (zone_row_id, safe_x, safe_y, safe_z, safe_heading)
SELECT id, safe_x, safe_y, safe_z, safe_heading FROM zone
WHERE id = @pok_id AND NOT EXISTS (SELECT 1 FROM parallax_steps_off WHERE step = 'pok_safe')
ON DUPLICATE KEY UPDATE zone_row_id = VALUES(zone_row_id);

-- Vanilla crescent door 37 (POKTELE500) uses the same 512-unit heading scale.
UPDATE zone
SET safe_x = -127, safe_y = 58, safe_z = -155.9, safe_heading = 126
WHERE id = @pok_id AND NOT EXISTS (SELECT 1 FROM parallax_steps_off WHERE step = 'pok_safe');
SQL
    else
        cat <<'SQL'
UPDATE zone z JOIN parallax_pok_safe_original b ON b.zone_row_id = z.id
SET z.safe_x = b.safe_x, z.safe_y = b.safe_y, z.safe_z = b.safe_z, z.safe_heading = b.safe_heading
WHERE z.id = @pok_id AND NOT EXISTS (SELECT 1 FROM parallax_steps_off WHERE step = 'pok_safe');

INSERT INTO parallax_steps_off (step)
SELECT 'pok_safe' WHERE @pok_id IS NOT NULL
ON DUPLICATE KEY UPDATE step = VALUES(step);
SQL
    fi
    echo 'COMMIT;'
} | mysql --database="$2"
