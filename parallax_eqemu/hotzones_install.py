"""Exact-file installer custody, OFF by default; never starts services here.

Schema history and saved choices survive undo. An enabled or still-owned native
hot-zone operation must finish its guarded OFF transition before file removal.
"""
import hashlib,json
from pathlib import Path
from parallax_eqemu import hotzones_config as binding,hotzones_observer as observer

LEDGER='hotzones-install.json'


def _private(path,uid,*,create=False):
    path=Path(path)
    if path.is_symlink() or path.resolve()!=path.absolute():raise ValueError('unsafe installer state path')
    if not path.exists() and create:path.mkdir(mode=0o700,parents=True)
    info=path.stat()
    if info.st_uid!=uid or info.st_mode&0o077:raise ValueError('installer state is not private')
    return path


def _targets(config_path,config,systemd):
    path=Path(config_path).absolute();unit=Path(systemd).absolute()
    for directory in (path.parent,unit):
        if directory.is_symlink() or directory.resolve()!=directory:raise ValueError('installer directory symlink')
    command='/usr/bin/python3 -I '+json.dumps(str(Path(config['package_dir'])/'bin/parallax-hotzones'))+' --config '+json.dumps(str(path))+' worker'
    service='[Unit]\nDescription=Parallax manual hot-zone reconciler\nAfter=network.target mariadb.service\n\n[Service]\nType=oneshot\nUser=root\nUMask=0077\nEnvironment=PYTHONDONTWRITEBYTECODE=1\nExecStart='+command+'\n'
    timer='[Unit]\nDescription=Observe Parallax manual hot-zone operations\n\n[Timer]\nOnBootSec=20s\nOnUnitActiveSec=15s\nUnit=parallax-hotzones.service\n\n[Install]\nWantedBy=timers.target\n'
    return {str(path):(json.dumps(config,sort_keys=True,indent=2)+'\n').encode(),str(unit/'parallax-hotzones.service'):service.encode(),str(unit/'parallax-hotzones.timer'):timer.encode()}


def _record(state,targets,install):
    p=state/LEDGER
    if p.exists():
        record=json.loads(observer._read(p))
        if record.get('install_id')!=install or record.get('files')!={k:hashlib.sha256(v).hexdigest() for k,v in targets.items()}:raise ValueError('installer custody changed')
        return record
    for name in targets:
        p=Path(name)
        if p.exists() or p.is_symlink():raise ValueError('installer target has another owner')
    return dict(format=1,install_id=install,phase='prepared',files={k:hashlib.sha256(v).hexdigest() for k,v in targets.items()})


def _preflight(record,targets):
    for name,data in targets.items():
        path=Path(name)
        if path.is_symlink() or (path.exists() and observer._read(path)!=data):raise ValueError('owned installer file changed')
        if record['phase']=='installed' and not path.exists():raise ValueError('owned installer file missing')


def install(config_path,config,systemd,repository,*,owner_uid=0):
    config=binding.validate(config);targets=_targets(config_path,config,systemd)
    state=Path(config['state_dir'])
    for directory in {Path(n).parent for n in targets}:
        info=directory.stat()
        if info.st_uid!=owner_uid or info.st_mode&0o022:raise ValueError('unsafe installer target directory')
    if state.exists():_private(state,owner_uid)
    elif state.is_symlink() or state.resolve()!=state.absolute():raise ValueError('unsafe installer state directory')
    record=_record(state,targets,config['install_id'])
    _preflight(record,targets)
    entry=Path(config['package_dir'])/'bin/parallax-hotzones'
    if entry.is_symlink() or not entry.is_file() or entry.stat().st_uid!=owner_uid or entry.stat().st_mode&0o022:raise ValueError('unsafe or missing worker entry')
    binding.game_binding(config)
    repository.bootstrap(config['install_id'])
    if repository.runtime()['install_id']!=config['install_id']:raise ValueError('wrong database install identity')
    state=_private(state,owner_uid,create=True);observer._atomic_write(state/LEDGER,json.dumps(record,sort_keys=True).encode())
    from parallax_eqemu.hotzones_teek import quests
    quests(config['server_dir'])
    observer.install(config['server_dir'],state,config['install_id'])
    for name,data in targets.items():
        path=Path(name)
        if not path.exists():observer._atomic_write(path,data,0o600 if path==Path(config_path).absolute() else 0o644)
    record['phase']='installed';observer._atomic_write(state/LEDGER,json.dumps(record,sort_keys=True).encode())


def verify(config_path,config,systemd,*,owner_uid=0):
    try:
        config=binding.validate(config);state=_private(config['state_dir'],owner_uid);targets=_targets(config_path,config,systemd)
        record=_record(state,targets,config['install_id']);_preflight(record,targets)
        entry=Path(config['package_dir'])/'bin/parallax-hotzones'
        if entry.is_symlink() or not entry.is_file() or entry.stat().st_uid!=owner_uid or entry.stat().st_mode&0o022:return False
        return record['phase']=='installed' and observer.verify(config['server_dir'],state,config['install_id']) and binding.load(config_path,owner_uid=owner_uid)==config
    except (OSError,ValueError,TypeError,KeyError):return False


def undo(config_path,config,systemd,repository,*,owner_uid=0):
    if repository.desired()['enabled']:raise ValueError('disable and observe hot zones before installer undo')
    if repository.owned_events() or repository.owned_rules():raise ValueError('owned native state must be restored first')
    config=binding.validate(config);state=_private(config['state_dir'],owner_uid);targets=_targets(config_path,config,systemd)
    record=_record(state,targets,config['install_id']);_preflight(record,targets)
    if not observer.verify(config['server_dir'],state,config['install_id']):raise ValueError('observer custody changed')
    observer.undo(config['server_dir'],state,config['install_id'])
    for name in targets:Path(name).unlink()
    record['phase']='removed';observer._atomic_write(state/LEDGER,json.dumps(record,sort_keys=True).encode())


def switch(config_path,systemd,repository,on,*,owner_uid=0):
    """The switch (writer 2026-11-30): write_capability in the root binding, re-recorded in custody so verify and the
    Dais capability follow it. OFF waits until hot zones are disabled (like undo). The binding is written before the
    ledger: a crash between them fails verify, which reads as capability off."""
    config=binding.load(config_path,owner_uid=owner_uid)
    if not verify(config_path,config,systemd,owner_uid=owner_uid):raise ValueError('hot zones are not installed, or custody changed')
    if config['write_capability'] is on:return config
    if not on and repository.desired()['enabled']:raise ValueError('disable and observe hot zones before switching off')
    new=binding.validate(dict(config,write_capability=bool(on)))
    state=_private(config['state_dir'],owner_uid)
    record=_record(state,_targets(config_path,config,systemd),config['install_id'])
    targets=_targets(config_path,new,systemd);path=Path(config_path).absolute()
    observer._atomic_write(path,targets[str(path)],0o600)
    record['files']={k:hashlib.sha256(v).hexdigest() for k,v in targets.items()}
    observer._atomic_write(state/LEDGER,json.dumps(record,sort_keys=True).encode())
    return new
