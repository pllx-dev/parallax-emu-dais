"""TAKP-only Shralok camp members: dedupe companion, owner GO 2026-11-24.

Own free IDs and an added-key ledger; never overwrite a preexisting row. Dedupe restores
camp groups before removing these rows. Loot/faction groups are copied with translated
references; existing item and faction_list IDs were compared by name during extraction.
"""
import json
import os
import re
from parallax_eqemu import sqlsafe

KEYS = {'npc_faction': ('id',), 'npc_faction_entries': ('npc_faction_id', 'faction_id'),
        'loottable': ('id',), 'lootdrop': ('id',), 'loottable_entries': ('loottable_id', 'lootdrop_id'),
        'lootdrop_entries': ('lootdrop_id', 'item_id'), 'npc_types': ('id',)}
LEDGER = 'parallax_shraloks_added'
# SQL FLOAT columns require tolerance for their stored binary rounding.
FLOATS = {'npc_types': {'size', 'runspeed', 'walkspeed', 'spellscale', 'healscale'},
          'loottable_entries': {'probability'}, 'lootdrop_entries': {'chance', 'disabled_chance'}}
NUMBER = re.compile(r'-?\d+(\.\d+)?(e-?\d+)?')


def _value(value):
    return value if isinstance(value, str) and NUMBER.fullmatch(value) else sqlsafe.value(value)


def load(directory):
    path = os.path.join(directory, 'shraloks.json')
    if 'kithicor' in {z.strip() for z in os.environ.get('DEDUPE_ZONES_OFF', '').split(',')} or not os.path.exists(path):
        return {}
    with open(path) as handle:
        return json.load(handle)['tables']


def apply_sql(directory):
    lines = []
    for table, keys in KEYS.items():
        for row in load(directory).get(table, []):
            columns = sorted(row)
            k1, k2 = row[keys[0]], row[keys[1]] if len(keys) > 1 else 0
            free = ' AND '.join(f'`{k}` = {_value(row[k])}' for k in keys)
            lines.append(f"INSERT IGNORE INTO {LEDGER} (table_name, k1, k2) SELECT '{table}', {k1}, {k2} "
                         f'FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM {table} WHERE {free});')
            lines.append(f"INSERT INTO {table} ({', '.join('`'+c+'`' for c in columns)}) SELECT "
                         f"{', '.join(_value(row[c]) for c in columns)} FROM DUAL WHERE NOT EXISTS "
                         f'(SELECT 1 FROM {table} WHERE {free});')
    return '\n'.join(lines) + '\n'


def restore_sql():
    lines = []
    for table, keys in reversed(list(KEYS.items())):
        join = ' AND '.join(f'a.k{i+1} = t.`{k}`' for i,k in enumerate(keys))
        lines.append(f"DELETE t FROM {table} t JOIN {LEDGER} a ON a.table_name = '{table}' AND {join};")
    lines.append(f'DELETE FROM {LEDGER};')
    return '\n'.join(lines) + '\n'


def check_parts(directory):
    parts = []
    for table, rows in load(directory).items():
        for row in rows:
            predicates = []
            for c, v in sorted(row.items()):
                expected = _value(v)
                if c in FLOATS.get(table, set()) and v is not None:
                    predicates.append(f'ABS(n.`{c}` - {expected}) <= 0.000001 * GREATEST(1, ABS({expected}))')
                else:
                    predicates.append(f'n.`{c}` <=> {expected}')
            match = ' AND '.join(predicates)
            # Explicit id predicate is also useful in verify output and query planning.
            if 'id' in row:
                match = f"n.id = {row['id']} AND " + match
            parts.append(f'(SELECT NOT EXISTS (SELECT 1 FROM {table} n WHERE {match}))')
    return parts
