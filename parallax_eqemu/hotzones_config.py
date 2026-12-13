"""Private per-install root binding; no credentials or client-supplied identity."""
import json,os,re,stat
from pathlib import Path
from parallax_eqemu.hotzones_db import identifier

CONTAINER = Path('/.dockerenv').exists() or Path('/usr/local/lib/parallax/parallax_unitd.py').is_file()
CONFIG = Path('/opt/parallax-hotzones/hotzones.json' if CONTAINER else '/etc/parallax-eqemu/hotzones.json')
STATE_DIR = '/opt/parallax-hotzones/state' if CONTAINER else '/var/lib/parallax-eqemu/hotzones'

PATHS=('server_dir','package_dir','state_dir','dais_executable','world_executable','zone_executable')
IDS=('dais_uid','server_uid','server_gid')
FIELDS={'format','install_id','game_database','auth_database','dais_unit','world_port','dais_port','write_capability',*PATHS,*IDS}


def validate(value):
    if (not isinstance(value,dict) or set(value)!=FIELDS or type(value['format']) is not int or value['format']!=1
            or not isinstance(value['install_id'],str) or re.fullmatch('[0-9a-f]{32}',value['install_id']) is None
            or type(value['write_capability']) is not bool):raise ValueError('invalid hot-zone root binding')
    for name in PATHS:
        p=value[name]
        if (not isinstance(p,str) or '\x00' in p or not Path(p).is_absolute()
                or '..' in Path(p).parts or str(Path(p))!=p):raise ValueError('invalid installed path')
    for name in IDS:
        if type(value[name]) is not int or value[name]<0:raise ValueError('invalid installed account')
    if value['dais_uid']==0 or value['server_uid']==0:raise ValueError('server accounts must be unprivileged')
    for name in ('world_port','dais_port'):
        if type(value[name]) is not int or not 1<=value[name]<=65535:raise ValueError('invalid local endpoint')
    for name in ('game_database','auth_database'):identifier(value[name])
    if not isinstance(value['dais_unit'],str) or re.fullmatch(r'[A-Za-z0-9_-]+[.]service',value['dais_unit']) is None:raise ValueError('invalid Dais unit')
    return dict(value)


def _object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('duplicate root binding field')
        result[key]=value
    return result


def load(path,*,owner_uid=0):
    p=Path(path).absolute();parent=p.parent;info=parent.stat()
    if parent.resolve()!=parent or info.st_uid!=owner_uid or info.st_mode&0o022:raise ValueError('unsafe root binding directory')
    try:fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    except OSError:raise ValueError('unavailable root binding file') from None
    with os.fdopen(fd,'rb') as handle:
        info=os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=owner_uid or info.st_mode&0o077:raise ValueError('unsafe root binding file')
        body=handle.read(16385)
    if len(body)>16384:raise ValueError('oversized root binding')
    return validate(json.loads(body,object_pairs_hook=_object))



def game_binding(config):
    """Reject cross-install/remote content before SQL or backup work."""
    server=json.loads((Path(config['server_dir'])/'eqemu_config.json').read_text())['server']
    database=server['database']
    if (database.get('db')!=config['game_database']
            or database.get('host') not in (None,'','localhost','127.0.0.1','::1')
            or str(database.get('port',3306))!='3306'):
        raise ValueError('root binding does not match the local game database')
    content=server.get('content_database')
    # The engine uses a content DB only when its host is set; a section with neither host nor db is unused.
    if content and (content.get('host') or content.get('db')) and (content.get('db')!=config['game_database'] or content.get('host') not in (None,'','localhost','127.0.0.1','::1')):
        raise ValueError('split or remote content database is unsupported')
