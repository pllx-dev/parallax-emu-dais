"""Recorded cshome GM tools; first originals survive repeats and era changes."""
import hashlib
import json
import sys
from pathlib import Path
from parallax_eqemu import sqlbind

DATA = Path(__file__).with_name('gmtools_data') / 'source.json'
KEYS = {'items': ('id',), 'npc_faction': ('id',), 'npc_types': ('id',),
        'spawngroup': ('id',), 'spawnentry': ('spawngroupID', 'npcID'),
        'spawn2': ('id',), 'merchantlist': ('merchantid', 'item')}


def load():
    return json.loads(DATA.read_text())


def _bound(statement, parameters=()):
    # Keep a value-free readable template for audit/era diagnostics.
    template = statement.replace('*/', '* /')
    return '/* gmtools SQL: ' + template + ' */\n' + sqlbind.bind(statement, tuple(parameters))


def _identity(table, row):
    return hashlib.sha256(json.dumps([table, [row[k] for k in KEYS[table]]]).encode()).hexdigest()


def _where(table, row, alias='t'):
    return ' AND '.join(f'{alias}.`{k}` <=> ?' for k in KEYS[table]), [row[k] for k in KEYS[table]]


def _exists(table, row, exact=False, original=False):
    where, parameters = _where(table, row)
    if exact:
        fields = sorted(row)
        where += ' AND ' + ' AND '.join(f'BINARY CONVERT(t.`{k}` USING utf8mb4) <=> BINARY ?' for k in fields)
        parameters += [row[k] for k in fields]
    name = 'parallax_gmtools_' + table if original else table
    return f'EXISTS (SELECT 1 FROM `{name}` t WHERE {where})', parameters


def _record(table, row):
    return 'EXISTS (SELECT 1 FROM parallax_gmtools_rows r WHERE r.row_id = ?)', [_identity(table, row)]


def _protected(table, row):
    return ("EXISTS (SELECT 1 FROM parallax_hand_edit_active WHERE table_name = ? AND k1 = ?)",
            [table, row[KEYS[table][0]]])


def _guard():
    lines = ['CREATE TEMPORARY TABLE parallax_gmtools_assert (valid TINYINT NOT NULL CHECK (valid = 1));']
    lines.append(_bound("INSERT INTO parallax_gmtools_assert SELECT NOT EXISTS (SELECT 1 FROM information_schema.tables WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN (" + ','.join('?' for _ in KEYS) + ") AND ENGINE <> 'InnoDB');", list(KEYS)))
    for table, rows in load().items():
        for row in rows:
            record, rp = _record(table, row)
            exact, ep = _exists(table, row, exact=True)
            hand, hp = _protected(table, row)
            # Existing items/faction rows are references, not overwritten by this step.
            untouched = ''
            up = []
            if table in ('items', 'npc_faction'):
                untouched = ' OR EXISTS (SELECT 1 FROM parallax_gmtools_rows WHERE row_id = ? AND original_exists = 1)'
                up = [_identity(table, row)]
                hand = '(' + hand + ' AND NOT ' + _exists(table, row)[0] + ')'
                hp += _exists(table, row)[1]
            lines.append(_bound('INSERT INTO parallax_gmtools_assert SELECT (NOT ' + record + ' OR ' + exact + untouched + ') AND NOT ' + hand + ';', rp + ep + up + hp))
    # Unknown occupants at reserved spawn IDs cannot be claimed on a first run.
    for table, field in (('spawngroup', 'name'), ('spawn2', 'zone'), ('npc_types', 'name')):
        for row in load()[table]:
            where, parameters = _where(table, row)
            lines.append(_bound('INSERT INTO parallax_gmtools_assert SELECT NOT EXISTS (SELECT 1 FROM `' + table + '` t WHERE ' + where + ' AND NOT (BINARY t.`' + field + '` <=> BINARY ?));', parameters + [row[field]]))
    # Native merchantlist has TWO unique keys: merchant+slot and merchant+item.
    # Reserved slots may contain another owned item, but never a foreign item.
    merchant_rows = load()['merchantlist']
    items = [row['item'] for row in merchant_rows]
    for row in merchant_rows:
        lines.append(_bound('INSERT INTO parallax_gmtools_assert SELECT NOT EXISTS (SELECT 1 FROM merchantlist WHERE merchantid=? AND slot=? AND item NOT IN (' + ','.join('?' for _ in items) + '));', [row['merchantid'], row['slot']] + items))
    lines.append('DROP TEMPORARY TABLE parallax_gmtools_assert;')
    return lines


def apply_sql():
    lines = _guard()
    for table in KEYS:  # references before their consumers
        writes = []
        for row in load()[table]:
            exists, ep = _exists(table, row)
            where, wp = _where(table, row)
            record, rp = _record(table, row)
            lines.append(_bound(f'INSERT IGNORE INTO parallax_gmtools_{table} SELECT t.* FROM `{table}` t WHERE {where} AND NOT {record};', wp + rp))
            lines.append(_bound('INSERT IGNORE INTO parallax_gmtools_rows (row_id, table_name, original_exists) SELECT ?, ?, ' + exists + ';', [_identity(table, row), table] + ep))
            columns = sorted(row)
            statement = f'INSERT {"IGNORE " if table in ("items", "npc_faction") else ""}INTO `{table}` (' + ','.join('`'+c+'`' for c in columns) + ') VALUES (' + ','.join('?' for _ in columns) + ')'
            if table not in ('items', 'npc_faction', 'merchantlist'):
                statement += ' ON DUPLICATE KEY UPDATE ' + ','.join('`'+c+'`=VALUES(`'+c+'`)' for c in columns if c not in KEYS[table])
            writes.append(_bound(statement + ';', [row[c] for c in columns]))
        if table == 'merchantlist':
            # Snapshot all originals before clearing owned items; plain INSERT
            # then refuses either unique-key race rather than claiming its row.
            for row in load()[table]:
                where, parameters = _where(table, row)
                lines.append(_bound('DELETE t FROM merchantlist t WHERE ' + where + ';', parameters))
        lines.extend(writes)
    return '\n'.join(lines) + '\n'


def undo_sql():
    lines = _guard()
    for table in reversed(KEYS):
        restores = []
        for row in load()[table]:
            where, wp = _where(table, row)
            record, rp = _record(table, row)
            if table in ('items', 'npc_faction'):
                record += ' AND EXISTS (SELECT 1 FROM parallax_gmtools_rows WHERE row_id = ? AND original_exists = 0)'
                rp += [_identity(table, row)]
            lines.append(_bound(f'DELETE t FROM `{table}` t WHERE {where} AND {record};', wp + rp))
            if table not in ('items', 'npc_faction'):
                restores.append(_bound(f'INSERT INTO `{table}` SELECT t.* FROM parallax_gmtools_{table} t WHERE {where} AND {record};', wp + rp))
        lines.extend(restores)
        lines.append(f'DELETE FROM parallax_gmtools_{table};')
    lines += ['DELETE FROM parallax_gmtools_rows;', "INSERT IGNORE INTO parallax_steps_off (step) VALUES ('gmtools');"]
    return '\n'.join(lines) + '\n'


def check_sql():
    statements = []
    for table, rows in load().items():
        for row in rows:
            exists, ep = _exists(table, row, exact=table not in ('items', 'npc_faction'))
            record, rp = _record(table, row)
            statements.append(_bound('SELECT NOT (' + exists + ' AND ' + record + ');', ep + rp))
    return '/* gmtools-check */\n' + '\n'.join(statements) + '\n'


def held_sql():
    from parallax_eqemu.eradata.tradeskills import _HOLDERS
    parts = []
    for row in load()['items']:
        for table, alias, owner, augments in _HOLDERS:
            slots = ','.join(f'{alias}.`{column}`' for column in ('item_id', *augments))
            parts.append(_bound(f"SELECT ?, ?, {alias}.`{owner}`, COUNT(*) FROM `{table}` {alias} WHERE ? IN ({slots}) AND EXISTS (SELECT 1 FROM parallax_gmtools_rows WHERE row_id = ? AND original_exists = 0) GROUP BY {alias}.`{owner}`;", [row['id'], table, row['id'], _identity('items', row)]))
    return '/* gmtools-held */\n' + '\n'.join(parts) + '\n'


def status_sql():
    return 'SELECT COUNT(*) AS recorded_rows FROM parallax_gmtools_rows;\n'


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    commands = {'apply-sql': apply_sql, 'undo-sql': undo_sql, 'check-sql': check_sql, 'status-sql': status_sql, 'held-sql': held_sql}
    if len(args) != 1 or args[0] not in commands:
        return 2
    sys.stdout.write(commands[args[0]]())
    return 0


if __name__ == '__main__':
    sys.exit(main())
