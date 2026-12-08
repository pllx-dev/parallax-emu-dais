"""Owner-approved Gozer removal; native typed snapshots preserve every deleted column."""
from parallax_eqemu import sqlbind

NAMES = ('#Gozer_The_Gatekeeper', 'Gozer_The_Gatekeeper')
PREFIX = 'parallax_somleftovers_saved_'
# Parent-first restore order; all identifiers are fixed, never supplied by the operator.
KEYS = {
    'npc_faction': ('id',), 'npc_faction_entries': ('npc_faction_id','faction_id'),
    'npc_emotes': ('id',), 'lootdrop': ('id',), 'lootdrop_entries': ('lootdrop_id','item_id'),
    'loottable': ('id',), 'loottable_entries': ('loottable_id','lootdrop_id'),
    'merchantlist': ('merchantid','slot'), 'npc_types': ('id',), 'spawngroup': ('id',),
    'spawnentry': ('spawngroupID','npcID'), 'spawn2': ('id',),
    'parallax_somleftovers_originals': ('spawn2_id',),
}


def _bound(statement, parameters=()):
    return '/* somleftovers SQL: '+statement.replace('/*','/ *').replace('*/','* /')+' */\n'+sqlbind.bind(statement, parameters)


def _join(table, left='t', right='b'):
    return ' AND '.join(f'{left}.`{field}` <=> {right}.`{field}`' for field in KEYS[table])


def schema_sql():
    return ''.join(f'CREATE TABLE IF NOT EXISTS {PREFIX}{table} LIKE {table};\n' for table in KEYS)


def named(alias='n'):
    return f'{alias}.name IN (?,?)'


def _guard():
    lines=['/* somleftovers full-row guard: refuse schema/engine drift and conflicting occupants */',
           'CREATE TEMPORARY TABLE sl_assert (valid TINYINT NOT NULL CHECK (valid = 1));',
           'SET SESSION group_concat_max_len = 1048576;']
    for table in KEYS:
        backup=PREFIX+table
        lines.append(_bound("INSERT INTO sl_assert SELECT COUNT(*)=2 AND SUM(ENGINE='InnoDB')=2 FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name IN (?,?);",(table,backup)))
        # A change in either direction is a schema mismatch, before any data modification.
        lines.append(_bound("INSERT INTO sl_assert SELECT NOT EXISTS (SELECT 1 FROM information_schema.columns a LEFT JOIN information_schema.columns b ON b.table_schema=a.table_schema AND b.table_name=? AND b.ordinal_position=a.ordinal_position AND BINARY b.column_name=BINARY a.column_name AND BINARY b.column_type=BINARY a.column_type AND b.is_nullable=a.is_nullable AND (b.character_set_name <=> a.character_set_name) AND (b.collation_name <=> a.collation_name) WHERE a.table_schema=DATABASE() AND a.table_name=? AND b.column_name IS NULL) AND (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name=?)=(SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name=?);",(backup,table,table,backup)))
        # Compare native numbers directly and strings byte-for-byte; no JSON/float serialization.
        lines.append(_bound("SELECT GROUP_CONCAT(IF(data_type IN ('char','varchar','tinytext','text','mediumtext','longtext','binary','varbinary','tinyblob','blob','mediumblob','longblob','enum','set'), CONCAT('BINARY t.`',REPLACE(column_name,'`','``'),'` <=> BINARY b.`',REPLACE(column_name,'`','``'),'`'), CONCAT('t.`',REPLACE(column_name,'`','``'),'` <=> b.`',REPLACE(column_name,'`','``'),'`')) ORDER BY ordinal_position SEPARATOR ' AND ') INTO @sl_equal FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name=?;",(table,)))
        start=f'INSERT INTO sl_assert SELECT NOT EXISTS (SELECT 1 FROM `{table}` t JOIN `{backup}` b ON {_join(table)} WHERE NOT ('
        lines += ["SET @sl_guard = CONCAT("+sqlbind._expression(start)+", @sl_equal, '));');",
                  'PREPARE sl_guard FROM @sl_guard;', 'EXECUTE sl_guard;', 'DEALLOCATE PREPARE sl_guard;']
    lines.append('DROP TEMPORARY TABLE sl_assert;')
    return lines


def precheck_sql():
    return "/* somleftovers precheck */\n" + "\n".join(_guard()) + "\n"


def _predicates():
    n=PREFIX+'npc_types';g=PREFIX+'spawngroup'
    predicates={
        'npc_types': (named('t'),NAMES),
        'spawngroup': (f'EXISTS (SELECT 1 FROM spawnentry e WHERE e.spawngroupID=t.id AND e.npcID IN (SELECT id FROM {n})) AND NOT EXISTS (SELECT 1 FROM spawnentry x WHERE x.spawngroupID=t.id AND x.npcID NOT IN (SELECT id FROM {n}))',()),
        'spawnentry': (f't.npcID IN (SELECT id FROM {n})',()),
        'spawn2': (f't.spawngroupID IN (SELECT id FROM {g})',()),
        'parallax_somleftovers_originals': (f'EXISTS (SELECT 1 FROM spawn2 s JOIN {PREFIX}spawnentry e ON e.spawngroupID=s.spawngroupID WHERE s.id=t.spawn2_id)',()),
    }
    for table,column in (('loottable','loottable_id'),('npc_faction','npc_faction_id')):
        predicate=f't.id<>0 AND t.id IN (SELECT {column} FROM {n}) AND NOT EXISTS (SELECT 1 FROM npc_types n WHERE n.{column}=t.id AND n.id NOT IN (SELECT id FROM {n}))'
        if table=='loottable':predicate+=' AND NOT EXISTS (SELECT 1 FROM global_loot x WHERE x.loottable_id=t.id)'
        predicates[table]=(predicate,())
    predicates['npc_faction_entries']=(f't.npc_faction_id IN (SELECT id FROM {PREFIX}npc_faction)',())
    predicates['loottable_entries']=(f't.loottable_id IN (SELECT id FROM {PREFIX}loottable)',())
    predicates['lootdrop']=(f't.id<>0 AND t.id IN (SELECT lootdrop_id FROM {PREFIX}loottable_entries) AND NOT EXISTS (SELECT 1 FROM loottable_entries x WHERE x.lootdrop_id=t.id AND x.loottable_id NOT IN (SELECT id FROM {PREFIX}loottable))',())
    predicates['lootdrop_entries']=(f't.lootdrop_id IN (SELECT id FROM {PREFIX}lootdrop)',())
    for table,key,column in (('merchantlist','merchantid','merchant_id'),('npc_emotes','emoteid','emoteid')):
        predicates[table]=(f't.{key}<>0 AND t.{key} IN (SELECT {column} FROM {n}) AND NOT EXISTS (SELECT 1 FROM npc_types n WHERE n.{column}=t.{key} AND n.id NOT IN (SELECT id FROM {n}))',())
    return predicates


def apply_sql():
    lines=_guard();predicates=_predicates()
    capture=('npc_types','spawngroup','spawnentry','spawn2','parallax_somleftovers_originals',
             'npc_faction','npc_faction_entries','npc_emotes','loottable','loottable_entries',
             'lootdrop','lootdrop_entries','merchantlist')
    for table in capture:
        predicate,values=predicates[table]
        lines.append(_bound(f'INSERT INTO {PREFIX}{table} SELECT t.* FROM {table} t WHERE {predicate} AND NOT EXISTS (SELECT 1 FROM {PREFIX}{table} b WHERE {_join(table)});',values))
    for table in reversed(KEYS):
        lines.append(_bound(f'DELETE FROM {table} WHERE EXISTS (SELECT 1 FROM {PREFIX}{table} b WHERE {_join(table,table)});'))
    return '\n'.join(lines)+'\n'


def restore_sql():
    lines=_guard()
    for table in KEYS:
        lines.append(_bound(f'INSERT INTO {table} SELECT b.* FROM {PREFIX}{table} b WHERE NOT EXISTS (SELECT 1 FROM {table} t WHERE {_join(table)});'))
    lines += [_bound(f'DELETE FROM {PREFIX}{table};') for table in reversed(KEYS)]
    return '\n'.join(lines)+'\n'


def check_part():
    # Return a bound SELECT separately when needed; the parent composes the complete check.
    return "(SELECT COUNT(*) FROM npc_types n WHERE n.name IN (?,?))"


def shared_sql():
    return f'SELECT COUNT(DISTINCT e.spawngroupID) FROM {PREFIX}spawnentry e WHERE EXISTS (SELECT 1 FROM spawnentry x WHERE x.spawngroupID=e.spawngroupID AND x.npcID NOT IN (SELECT id FROM {PREFIX}npc_types));\n'
