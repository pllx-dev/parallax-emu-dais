"""Independently opted-in Classic holidays; shared calendar, separate custody."""
import json
import os
from pathlib import Path

DATA = Path(__file__).with_name('openworld_holidays_data')/'catalog.json'
CONTENT = DATA.parent/'lua_modules'
ACHIEVEMENTS = dict(zip(('bristlebane','erollisi','brewday','feast','newyear'),
                       ('A Little Mischief','Messages of Affection','A Toast to Friends','A Place at the Table','A Fresh Start')))
BEGIN = '-- BEGIN PARALLAX OPENWORLD HOLIDAYS\n'
END = '-- END PARALLAX OPENWORLD HOLIDAYS\n'
HOOK = BEGIN + '''local pllx_holiday_death = event_death_complete
function event_death_complete(e)
    if pllx_holiday_death then pllx_holiday_death(e) end
    require("openworld_holidays").death(e)
end
''' + END


def catalog():
    data = json.loads(DATA.read_text())
    for event in data.values():
        event['items'] = {int(k):v for k,v in event['items'].items()}
    return data


def tables():
    from parallax_eqemu.eradata.frostfell_tasks import TASK_COLUMNS, ACT_COLUMNS
    result = {}
    for key,event in catalog().items():
        block = {}
        def add(table, row):
            target = block.setdefault(table, dict(columns=list(row),rows=[]))
            if list(row) != target['columns']:raise ValueError('inconsistent holiday row shape')
            target['rows'].append(list(row.values()))
        for item_id,item in event['items'].items():
            component=item['kind'] in ('component','supply');firework=item['kind']=='firework'
            add('items',dict(id=item_id,Name=item['name'],lore=item['name'],itemclass=0,itemtype=item.get('itemtype',11),
                            icon=item.get('icon',1133),idfile='IT63',slots=0,classes=65535,races=65535,nodrop=0 if component else 1,
                            norent=1,stackable=0 if firework else 1,stacksize=1 if firework else 20,price=0,
                            clickeffect=item.get('effect',-1),clicktype=3 if firework else 0,clicklevel=0,clicklevel2=0,
                            maxcharges=1 if firework else 0,casttime=0,casttime_=15 if item.get("itemtype") in (14,15) else 0,reqlevel=0,reclevel=0))
        for actor in event['actors']:
            actor_id=actor['id'];name=actor['name'].replace(' ','_')
            add('npc_types',dict(id=actor_id,name=name,lastname='Parallax Festival',level=5,race=11,**{'class':41 if actor['role']==-1 else 1},
                                 bodytype=1,hp=1000,gender=0,size=4,npc_faction_id=0,loottable_id=0,merchant_id=event.get('merchant',0) if actor['role']==-1 else 0,
                                 qglobal=0,mindmg=0,maxdmg=0,assistradius=0,aggroradius=0))
            add('spawngroup',dict(id=actor_id,name=name))
            add('spawnentry',dict(spawngroupID=actor_id,npcID=actor_id,chance=100))
            add('spawn2',dict(id=actor_id,spawngroupID=actor_id,zone=actor['zone'],version=0,x=actor['xyz'][0],y=actor['xyz'][1],z=actor['xyz'][2],
                             heading=actor['heading'],respawntime=60,variance=0,pathgrid=0,_condition=0,cond_value=1,
                             min_expansion=actor['min_era'],max_expansion=-1,content_flags='parallax_'+key,content_flags_disabled=''))
        if event.get('merchant'):
            add('merchantlist',dict(merchantid=event['merchant'],slot=1,item=event['ingredients'][1],faction_required=-2000,level_required=0,min_expansion=-1,max_expansion=-1,content_flags='parallax_'+key,content_flags_disabled=''))
        # None activities are advanced only by our authorized callback, never an automatic stale hail/loot event.
        values=[event['task'],0,0,0,event['title'],event['lore']+'. Ask the festival host for instructions.',
                'A modest daily celebration', '',0,0,0,0,0,1,event['achievement'],event['task'],0,1]
        add('tasks',dict(zip(TASK_COLUMNS,values)))
        descriptions=(['Prepare the festival ingredients at the host'] if event['ingredients'] else [])+[
            'Deliver the '+str(n)+' parcel to '+next(a['name'] for a in event['actors'] if a['id']==npc) for n,npc in enumerate(event['recipients'],1)]+['Return to either festival host for the daily reward']
        for n,text in enumerate(descriptions):
            add('task_activities',dict(zip(ACT_COLUMNS,[event['task'],n,n-1 if n else -1,n,0,'Festival friends',0,1,text,'','','','',-1,0,0])))
        result[key]=block
    return result


def _lua(value):
    if isinstance(value,dict):return '{'+','.join('['+_lua(k)+']='+_lua(v) for k,v in value.items())+'}'
    if isinstance(value,list):return '{'+','.join(map(_lua,value))+'}'
    if isinstance(value,str):return json.dumps(value,ensure_ascii=True)
    if isinstance(value,bool):return 'true' if value else 'false'
    return str(value)


def files():
    result={f'lua_modules/{p.name}':p.read_text() for p in CONTENT.glob('*.lua')}
    result['lua_modules/openworld_holidays_catalog.lua']='return '+_lua(catalog())+'\n'
    for key,event in catalog().items():
        for a in event['actors']:
            result[a['zone']+'/'+a['name'].replace(' ','_')+'.lua']=(
                'local H=require("openworld_holidays")\n'
                f'function event_say(e) H.say(e,"{key}",{a["id"]}) end\n'
                f'function event_trade(e) H.trade(e,"{key}",{a["id"]}) end\n')
    return result


def _path(quests, rel):
    return Path(quests).parent/rel if rel.startswith('lua_modules/') else Path(quests)/rel


def apply_files(quests, backup):
    wanted=files();backup=Path(backup)/'openworld_holidays';gp=Path(quests)/'global/global_npc.lua'
    current=gp.read_bytes().decode('utf8') if gp.exists() else ''
    if BEGIN in current and HOOK not in current:raise ValueError('holiday managed callback was edited')
    # Check the complete file set before writing any file.
    for rel,text in wanted.items():
        path=_path(quests,rel)
        if path.exists() and path.read_bytes().decode('utf8')!=text:raise ValueError('another owner or edit at '+rel)
    report=[]
    for rel,text in wanted.items():
        path=_path(quests,rel)
        if not path.exists():
            path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text);path.chmod(0o644)
            if os.geteuid()==0:stat=path.parent.stat();os.chown(path,stat.st_uid,stat.st_gid)
            marker=backup/(rel+'.added');marker.parent.mkdir(parents=True,exist_ok=True);marker.write_text('owned\n');report.append('added '+rel)
    if HOOK not in current:
        gp.parent.mkdir(parents=True,exist_ok=True)
        if not gp.exists():backup.mkdir(parents=True,exist_ok=True);(backup/'global_npc.added').write_text('owned\n')
        gp.write_text(current+('\n' if current and not current.endswith('\n') else '')+HOOK)
        # Existing EOF is preserved separately; remove only our appended exact bytes.
        (backup/'global_suffix.json').write_text(json.dumps(dict(separator='\n' if current and not current.endswith('\n') else '')))
        report.append('patched global/global_npc.lua')
    return report


def restore_files(quests, backup):
    backup=Path(backup)/'openworld_holidays';report=[]
    for rel,text in files().items():
        marker=backup/(rel+'.added');path=_path(quests,rel)
        if not marker.exists():continue
        if path.exists() and path.read_bytes().decode('utf8') in (text, text.replace("step='openworld_holidays'", "step='events'")):path.unlink();report.append('removed '+rel)
        elif path.exists():report.append('left alone (edited) '+rel)
        marker.unlink()
    gp=Path(quests)/'global/global_npc.lua';suffix=backup/'global_suffix.json'
    if suffix.exists() and gp.exists():
        text=gp.read_bytes().decode('utf8');sep=json.loads(suffix.read_text())['separator']
        if sep+HOOK in text:gp.write_text(text.replace(sep+HOOK,'',1));suffix.unlink();report.append('restored global callback')
        else:report.append('left alone (edited) global callback')
        if (backup/'global_npc.added').exists() and gp.exists() and gp.read_bytes().decode('utf8')=='':gp.unlink()
    return report


def install_sql():
    """Name-keyed flag custody; keep claim/progress history across undo/reinstall."""
    lines=["""CREATE TABLE IF NOT EXISTS parallax_holiday_progress (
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
) ENGINE=InnoDB;"""]
    for key in catalog():
        flag='parallax_'+key
        lines.extend([
            f"INSERT IGNORE INTO parallax_holiday_flags(flag_name,created) SELECT '{flag}', NOT EXISTS(SELECT 1 FROM content_flags WHERE flag_name='{flag}');",
            f"INSERT INTO content_flags(flag_name,enabled) SELECT '{flag}',0 FROM DUAL WHERE NOT EXISTS(SELECT 1 FROM content_flags WHERE flag_name='{flag}');",
            f"UPDATE parallax_holiday_flags h JOIN content_flags f ON f.flag_name=h.flag_name SET h.flag_id=f.id WHERE h.flag_name='{flag}' AND h.flag_id IS NULL;"
        ])
    return '\n'.join(lines)+'\n'


def _flags_undo_sql():
    from parallax_eqemu.eradata import handedits
    return ("DELETE f FROM content_flags f JOIN parallax_holiday_flags own ON own.flag_id=f.id AND own.flag_name=f.flag_name "
            "WHERE own.created=1"+handedits.guard('content_flags',('id',),'enabled','f')+";\n"
            "DELETE own FROM parallax_holiday_flags own WHERE NOT EXISTS(SELECT 1 FROM content_flags f WHERE f.id=own.flag_id AND f.flag_name=own.flag_name);\n")


def collision_expressions():
    """Reserved manifest keys without an ownership record must never verify green.

    Existing table-presence checks already catch missing rows. Group the new key
    windows instead of emitting one subquery per row (MariaDB expression stack).
    """
    from collections import defaultdict
    from parallax_eqemu.eradata import events
    ranges=defaultdict(list)
    for event_tables in tables().values():
        for table,block in event_tables.items():
            key=events.ROW_KEYS[table][0]
            ranges[table].extend(int(row[block['columns'].index(key)]) for row in block['rows'])
    selectors=['(k.table_name=\''+table+'\' AND k.k1 BETWEEN '+str(min(values))+' AND '+str(max(values))+')'
               for table,values in sorted(ranges.items())]
    return ['(SELECT COUNT(*) FROM parallax_openworld_holidays_keys k WHERE ('+' OR '.join(selectors)+
            ') AND NOT EXISTS(SELECT 1 FROM parallax_openworld_holidays_added a WHERE a.table_name=k.table_name AND a.k1=k.k1 AND a.k2=k.k2 AND a.k3=k.k3))']


ADDED = 'parallax_openworld_holidays_added'
KEYS = 'parallax_openworld_holidays_keys'


def schema_sql():
    return ''.join(f"CREATE TABLE IF NOT EXISTS {name} (table_name VARCHAR(32) NOT NULL, k1 INT NOT NULL DEFAULT 0, k2 INT NOT NULL DEFAULT 0, k3 INT NOT NULL DEFAULT 0, PRIMARY KEY(table_name,k1,k2,k3)) ENGINE=InnoDB;\n" for name in (ADDED, KEYS)) + 'CREATE TABLE IF NOT EXISTS parallax_holiday_flags (flag_name VARCHAR(75) NOT NULL PRIMARY KEY, created TINYINT NOT NULL, flag_id INT NULL) ENGINE=InnoDB;\n'


def legacy_selector(alias='a'):
    """Exact manifest keys only: never acquire somebody else's reserved-range rows."""
    from collections import defaultdict
    from parallax_eqemu.eradata import events
    keys = defaultdict(set)
    for block in tables().values():
        for table, rows in block.items():
            for row in rows['rows']:
                keys[table].add(events._padded(events._key(table, rows['columns'], row)))
    return '('+' OR '.join(f"({alias}.table_name='{table}' AND ({alias}.k1,{alias}.k2,{alias}.k3) IN (" + ','.join('('+key+')' for key in sorted(values))+'))' for table,values in sorted(keys.items()))+')'


def adopt_sql():
    selector=legacy_selector()
    return (f"INSERT IGNORE INTO {ADDED} SELECT a.* FROM parallax_events_added a WHERE {selector};\n"
            f"DELETE a FROM parallax_events_added a WHERE {selector};\n"
            f"DELETE a FROM parallax_events_keys a WHERE {selector};\n")


def apply_sql():
    from parallax_eqemu.eradata import events
    data=tables()
    lines=[schema_sql(),install_sql(),adopt_sql()]
    lines+=events._calendar_sql(events.DEFAULT_CALENDAR[3:])+events._keys_sql(data,KEYS)
    for block in data.values():lines+=events._rows_sql(block,ADDED)
    return '\n'.join(lines)+'\n'+events.flags_sql()


def check_sql():
    from parallax_eqemu.eradata import events
    data=tables()
    # Reuse the same row-presence/calendar checks with separate custody and scope.
    sql=events.check_sql(data).replace('parallax_events_keys',KEYS)
    base=", ".join("'"+e.name+"'" for e in events.DEFAULT_CALENDAR[:3])
    sql=sql.replace(f'e.name IN ({base})',f'e.name NOT IN ({base})')
    return sql.rstrip().removesuffix(';')+' + '+' + '.join(collision_expressions())+';\n'


def held_sql():
    from parallax_eqemu.eradata import events
    # Read-only legacy ownership union also protects undo before adoption.
    union=f"(SELECT * FROM {ADDED} UNION SELECT a.* FROM parallax_events_added a WHERE {legacy_selector()})"
    return events.held_sql().replace('parallax_events_added r',union+' r')


def undo_sql():
    from parallax_eqemu.eradata import events
    names=", ".join("'"+key+"'" for key in catalog())
    flags=", ".join("'parallax_"+key+"'" for key in catalog())
    lines=[schema_sql(),adopt_sql()]+events._undo_rows_sql(ADDED)
    lines += [f"UPDATE content_flags f JOIN parallax_events_originals o ON o.flag_name=f.flag_name SET f.enabled=o.original WHERE f.flag_name IN ({flags}){events._FLAG_GUARD};",
              f"DELETE FROM parallax_events_originals WHERE flag_name IN ({flags});",
              _flags_undo_sql(),f"DELETE FROM parallax_events WHERE name IN ({names});",
              f"DELETE FROM parallax_event_settings WHERE event IN ({names});",
              f"DELETE FROM {ADDED};",f"DELETE FROM {KEYS};",
              "INSERT IGNORE INTO parallax_steps_off (step) VALUES ('openworld_holidays');"]
    return '\n'.join(lines)+'\n'


def installed_sql():
    """Read-only evidence that this server has an owned or previously opted-in install."""
    parts=[f"EXISTS(SELECT 1 FROM {table})" for table in (ADDED,KEYS,'parallax_holiday_flags')]
    parts += [f"EXISTS(SELECT 1 FROM {table} a WHERE {legacy_selector()})" for table in ('parallax_events_added','parallax_events_keys')]
    parts.append("EXISTS(SELECT 1 FROM parallax_steps_on WHERE step='openworld_holidays')")
    return "SELECT /* openworld-holidays-installed */ "+' OR '.join(parts)+';\n'


def status_sql():
    return "SELECT table_name,COUNT(*) FROM parallax_openworld_holidays_added GROUP BY table_name;\n"


def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=('apply-sql','check-sql','undo-sql','held-sql','status-sql','installed-sql','quests'))
    parser.add_argument('action',nargs='?',choices=('apply','restore'))
    parser.add_argument('--quests');parser.add_argument('--backup');parser.add_argument('--legacy-backup')
    args=parser.parse_args()
    if args.command=='quests':
        if not args.quests or not args.backup or not args.action:parser.error('quests needs action, --quests and --backup')
        if args.legacy_backup:print('\n'.join(restore_files(args.quests,args.legacy_backup)))
        print('\n'.join((apply_files if args.action=='apply' else restore_files)(args.quests,args.backup)))
    else:print(globals()[args.command.replace('-','_')](),end='')


if __name__=='__main__':main()
