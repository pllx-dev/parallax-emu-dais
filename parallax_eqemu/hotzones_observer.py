"""Recorded, byte-preserving controller-free encounter observer custody; no host/game commands."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

ASSETS=Path(__file__).with_name('hotzones_data')
STATE='hotzones-observer.json'
MODULE='quests/global/encounters/parallax_hotzones_probe.lua'
MARKER=b'PARALLAX HOTZONES OBSERVER'


def _sha(value):return hashlib.sha256(value).hexdigest()


def _read(path):
    if path.is_symlink():raise ValueError('observer target is a symlink')
    if not path.exists():return b''
    if not stat.S_ISREG(path.stat().st_mode):raise ValueError('observer target is not a regular file')
    return path.read_bytes()


def _path(server,rel):
    path=server/rel
    if path.is_symlink() or not path.resolve().is_relative_to(server):
        raise ValueError('observer target escapes its install')
    return path


def _atomic_write(path,data,mode=0o600):
    info=path.stat() if path.exists() else None
    fd,name=tempfile.mkstemp(prefix='.hotzones-',dir=path.parent)
    try:
        os.fchmod(fd,stat.S_IMODE(info.st_mode) if info else mode)
        if info:os.fchown(fd,info.st_uid,info.st_gid)
        out=os.fdopen(fd,'wb');fd=None
        with out:
            out.write(data);out.flush();os.fsync(out.fileno())
        os.replace(name,path)
        directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:
        if fd is not None:os.close(fd)
        if os.path.exists(name):os.unlink(name)


def _identity(server,state,install):
    if not isinstance(install,str) or re.fullmatch('[a-f0-9]{32}',install) is None:
        raise ValueError('invalid observer install identity')
    server=Path(server).resolve();state=Path(state)
    if not server.is_dir() or state.is_symlink():raise ValueError('invalid observer directories')
    return server,state


def _global(server):
    return _path(server,'quests/global/script_init.lua')

def _block(language,install):return (ASSETS/('global.'+language+'.in')).read_bytes().replace(b'@INSTALL@',install.encode())


def _save(state,record):_atomic_write(state/STATE,json.dumps(record,sort_keys=True).encode())


def _load(server,state,install):
    record=json.loads(_read(state/STATE))
    if (record.get('format')!=1 or record.get('feature')!='hotzones.observer' or record.get('install_id')!=install
            or record.get('server')!=str(server) or record.get('phase') not in ('prepared','installed')
            or record.get('global_rel') not in ('quests/global/script_init.lua',)
            or record.get('language')!=Path(record.get('global_rel','')).suffix[1:]):
        raise ValueError('observer custody does not match this install')
    if _global(server)!=_path(server,record['global_rel']):raise ValueError('observer global script was superseded')
    if str(_path(server,record['global_rel']).resolve())!=record.get('global_target') or str(_path(server,MODULE).resolve())!=record.get('module_target'):
        raise ValueError('observer directory target changed')
    return record


def _owned_global(current,block):
    if current.count(block)!=1 or current.count(MARKER)!=2:
        raise ValueError('owned observer block is missing or modified')


def _preflight(server,record):
    target=_path(server,record['global_rel']);current=_read(target);block=base64.b64decode(record['block'],validate=True)
    if record['phase']=='installed':_owned_global(current,block)
    elif block not in current and _sha(current)!=record['before_global']:
        raise ValueError('prepared observer global script changed')
    module=_path(server,MODULE)
    value=_read(module)
    allowed={record['module_sha']}
    if record['phase']=='prepared':allowed.add(record.get('before_module'))
    if (module.exists() and _sha(value) not in allowed) or (not module.exists() and record['phase']=='installed'):
        raise ValueError('owned observer module changed')
    return target,current,block,module


def _parents(server,target,state,record):
    missing=[];parent=target.parent
    while parent!=server and not parent.exists():missing.append(parent);parent=parent.parent
    for directory in reversed(missing):
        directory.mkdir();record['created_dirs'].append(str(directory.relative_to(server)));_save(state,record)


def install(server,state,install_id):
    server,state=_identity(server,state,install_id)
    target=_global(server);language=target.suffix[1:];block=_block(language,install_id)
    module=_path(server,MODULE);wanted=(ASSETS/'observer.lua').read_bytes().replace(b'@INSTALL@',install_id.encode())
    if (state/STATE).exists():
        record=_load(server,state,install_id);target,current,previous,module=_preflight(server,record)
        if record['phase']=='installed' and previous==block and _read(module)==wanted:return
        if record['phase']=='installed':
            if not record['module_created'] and _read(module)!=wanted:
                raise ValueError('cannot replace an unowned observer module')
            record.update(phase='prepared',previous_block=record['block'],before_global=_sha(current),before_module=_sha(_read(module)))
            record.update(block=base64.b64encode(block).decode(),module_sha=_sha(wanted));_save(state,record)
        elif record['block']!=base64.b64encode(block).decode() or record['module_sha']!=_sha(wanted):
            raise ValueError('prepared observer requires its original package')
    else:
        current=_read(target)
        if MARKER in current:raise ValueError('observer block has no custody record')
        if module.exists() and _read(module)!=wanted:raise ValueError('foreign observer module exists')
        record=dict(format=1,feature='hotzones.observer',install_id=install_id,server=str(server),phase='prepared',
                    language=language,global_rel=str(target.relative_to(server)),global_target=str(target.resolve()),module_target=str(module.resolve()),global_existed=target.exists(),before_global=_sha(current),
                    block=base64.b64encode(block).decode(),previous_block=None,module_created=not module.exists(),
                    module_sha=_sha(wanted),before_module=_sha(_read(module)),created_dirs=[])
        state.mkdir(parents=True,exist_ok=True);_save(state,record)
    target,current,block,module=_preflight(server,record)
    _parents(server,target,state,record)
    _parents(server,module,state,record)
    if _read(module)!=wanted:_atomic_write(module,wanted,0o644)
    if block not in current:
        previous=base64.b64decode(record['previous_block']) if record.get('previous_block') else None
        if previous:
            _owned_global(current,previous);current=current.replace(previous,block,1)
        else:current+=block
        _atomic_write(target,current,0o644)
    record['phase']='installed';_save(state,record)


def verify(server,state,install_id):
    try:
        server,state=_identity(server,state,install_id);record=_load(server,state,install_id)
        _preflight(server,record)
        return (record['phase']=='installed' and base64.b64decode(record['block'])==_block(record['language'],install_id)
                and record['module_sha']==_sha((ASSETS/'observer.lua').read_bytes().replace(b'@INSTALL@',install_id.encode())))
    except (OSError,ValueError,TypeError,KeyError):return False


def undo(server,state,install_id):
    server,state=_identity(server,state,install_id);record=_load(server,state,install_id)
    target,current,block,module=_preflight(server,record)
    if block in current:
        _owned_global(current,block);remaining=current.replace(block,b'',1)
        if not record['global_existed'] and not remaining:target.unlink()
        else:_atomic_write(target,remaining,0o644)
    elif record.get('previous_block'):
        previous=base64.b64decode(record['previous_block']);_owned_global(current,previous)
        _atomic_write(target,current.replace(previous,b'',1),0o644)
    if record['module_created'] and module.exists():module.unlink()
    for rel in reversed(record['created_dirs']):
        directory=_path(server,rel)
        try:directory.rmdir()
        except OSError:pass # Preserve any other owner's later files; no scans/deletions.
    (state/STATE).unlink()
