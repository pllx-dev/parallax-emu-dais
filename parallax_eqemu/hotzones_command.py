"""Root-only composition of the manual hot-zone contract and native adapters.

Dais routes through the existing isolated switch helper. Configuration is private
root state; neither actor labels nor argv may replace the authenticated caller.
"""
import argparse,json,os,re,subprocess,sys
from pathlib import Path
from types import SimpleNamespace
from parallax_eqemu import hotzones_config as binding,hotzones_install
import hashlib
from parallax_eqemu.hotzones_backend import Controller,Refused,TokenStore,guard_problem
from parallax_eqemu.hotzones_auth import Caller,DaisSession,SystemdDaisListener
from parallax_eqemu.hotzones_db import SQL,Repository,ATOMIC_TABLES
from parallax_eqemu.hotzones_journal import Journal
from parallax_eqemu.hotzones_local import PowerLease,WorldAPI,WorldListener
from parallax_eqemu.hotzones_native import NativeState
from parallax_eqemu.hotzones_provider import Provider
from parallax_eqemu.hotzones_worker import Worker
from parallax_eqemu.hotzones_world import ZoneProcessIdentity,WorldCensus
from parallax_eqemu.hotzones_contract import decode_request

from parallax_eqemu.hotzones_probe import GameProbe
from parallax_eqemu.timezone import desired, validate_zone

CONFIG=binding.CONFIG
SYSTEMD=Path('/etc/systemd/system')


def request(args):
    return decode_request(dict(format=1,enabled=args.enabled=='on',mode='manual',zone_ids=[] if args.zones=='' else [int(n) for n in args.zones.split(',')],bonus_percent=args.bonus_percent))


def parse(argv):
    p=argparse.ArgumentParser(prog='parallax-hotzones')
    p.add_argument('action',choices=('read','preview','confirm','worker'))
    p.add_argument('--config',type=Path,default=CONFIG);p.add_argument('--systemd-dir',type=Path,default=SYSTEMD)
    p.add_argument('--enabled',choices=('on','off'));p.add_argument('--zones');p.add_argument('--bonus-percent',type=int)
    p.add_argument('--confirm');p.add_argument('--json',action='store_true')
    a=p.parse_args(argv)
    if a.action in ('preview','confirm'):
        try:
            if a.enabled is None or a.zones is None or a.bonus_percent is None:raise ValueError()
            request(a)
        except (ValueError,TypeError):p.error('manual change requires valid --enabled, --zones and --bonus-percent')
        if a.action=='confirm' and (not isinstance(a.confirm,str) or re.fullmatch('[0-9a-f]{16}',a.confirm) is None):p.error('confirm requires its preview token')
        if a.action=='preview' and a.confirm is not None:p.error('preview does not take a confirm token')
    elif any(v is not None for v in (a.enabled,a.zones,a.bonus_percent,a.confirm)):p.error('read/worker take no change fields')
    return a


def local_install(config, repository):
    binding.game_binding(config)
    if Path(config['package_dir']).resolve() != Path(__file__).resolve().parents[1]:
        return False
    rows = repository.sql.execute("SELECT JSON_ARRAY(edition) FROM parallax_server WHERE id=1")
    return rows in ([['classic-pop']], [['parallax-ldon']]) and repository.runtime()['install_id'] == config['install_id']


def package_digest(package):
    digest = hashlib.sha256()
    for part in ('parallax_eqemu', 'parallax_emu', 'remote', 'content/era', 'bin/parallax-hotzones'):
        start = package / part
        for path in ([start] if start.is_file() else sorted(start.rglob('*'))):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
                digest.update(path.relative_to(package).as_posix().encode() + b'\0')
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def capability_status():
    try:
        config=binding.load(CONFIG)
        if config['write_capability'] is not True or not hotzones_install.verify(CONFIG,config,SYSTEMD):return False
        binding.game_binding(config)
        Repository(SQL(config['game_database']))._require_transactions(ATOMIC_TABLES)
        return local_install(config, Repository(SQL(config['game_database'])))
    except (OSError,ValueError,RuntimeError,TypeError,KeyError):return False


def backup_for(config,*,runner=None):
    binding.game_binding(config)
    backup_root=Path(config['state_dir'])/'backups'
    done=(runner or subprocess.run)(['bash',str(Path(config['package_dir'])/'remote/backup.sh')],
        env={**os.environ,'SERVER_DIR':config['server_dir'],'PKG':config['package_dir'],'BACKUP_ROOT':str(backup_root)},
        capture_output=True,text=True,check=False)
    paths=[line.split('=',1)[1] for line in done.stdout.splitlines() if line.startswith('BACKUP_DIR=')]
    if done.returncode or len(paths)!=1 or not Path(paths[0]).resolve().is_relative_to(backup_root.resolve()):
        raise RuntimeError('bound full backup failed; no desired-state mutation started')
    return paths[0]


def scheduler_zone(operator_zone):
    if operator_zone is not None:
        return validate_zone(operator_zone)
    try:
        zone = subprocess.check_output(
            ['timedatectl', 'show', '--property=Timezone', '--value'],
            text=True, timeout=5, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.SubprocessError):
        zone = ''
    if not zone:
        zone = os.environ.get('TZ', '').removeprefix(':')
    if not zone:
        zone = str(Path('/etc/localtime').resolve(strict=True).relative_to('/usr/share/zoneinfo'))
    return validate_zone(zone)


def compose(config,config_path,systemd,action):
    binding.game_binding(config)
    sql=SQL(config['game_database']);repository=Repository(sql)
    auth_repository=Repository(SQL(config['auth_database']))
    server=Path(config['server_dir']);package=Path(config['package_dir'])
    batch = None
    if binding.CONTAINER:
        probe = GameProbe(config['server_uid'], config['server_gid'])
        if config['dais_uid'] != config['server_uid']:
            raise ValueError('container service account mismatch')
        def listener():
            return probe.world(server, config['world_executable'], config['world_port'])
        def batch(pids):
            return probe.zones(server, config['zone_executable'], pids)
        def panel():
            return probe.dais(config['dais_unit'], config['dais_port'], config['dais_executable'])
    else:
        listener = WorldListener(server,config['world_executable'],config['server_uid'],config['world_port'])
        panel = SystemdDaisListener(config['dais_unit'],config['dais_port'],config['dais_executable'],config['dais_uid'])
    world=WorldAPI(config['world_port'], listener, server_dir=Path(config['server_dir']))
    def instance(number):
        rows=sql.execute("SELECT JSON_OBJECT('zone_id',zone,'version',version) FROM instance_list WHERE id=?",(number,))
        return rows[0] if len(rows)==1 else None
    census=WorldCensus(world.zones,ZoneProcessIdentity(config['zone_executable'],server,config['server_uid']),instance,batch=batch)
    fingerprint=lambda:package_digest(package)
    installed=lambda:hotzones_install.verify(config_path,config,systemd)
    allowed=lambda:local_install(config, repository)
    native=NativeState(repository,config,census,allowed_host=allowed,package=fingerprint,observer_ready=installed)
    session=DaisSession(config['dais_port'],auth_repository.admin_user,verify_listener=panel)
    caller=Caller(session,config['dais_uid'],stream=sys.stdin) if action in ('preview','confirm') else None
    lease=PowerLease(server/'pllx-power.lock',config['server_uid'],config['server_gid'])
    def backup():
        return backup_for(config)
    journal=Journal(sql,backup,package=fingerprint,fallback=Path(config['state_dir'])/'receipts')
    provider=Provider(repository,native,caller,world,journal,lease)
    controller=Controller(provider,TokenStore(Path(config['state_dir'])/'previews'))
    def guard(state):
        rows=sql.execute('SELECT JSON_ARRAY(actor) FROM parallax_hotzones_operations WHERE operation_id=?',(state['runtime']['operation_id'],))
        role=None
        if len(rows)==1:
            actor=rows[0][0]
            if actor=='os-root':role='admin'
            elif isinstance(actor,str) and re.fullmatch(r'dais-user-[1-9][0-9]*',actor):
                user=auth_repository.admin_user(int(actor[10:]))
                if user is not None and user['is_admin']==1:role='admin'
        return guard_problem(role=role,buttons=state['buttons'],capability=state['capability'],allowed_host=state['allowed_host'],players=world.players(),busy=False)
    def time_zone():
        # Host-local scheduler calendar; structured observations remain UTC.
        return scheduler_zone(desired(config['game_database']))
    worker=Worker(repository,native,world,journal,lease,guard,time_zone=time_zone)
    return SimpleNamespace(controller=controller,worker=worker)


def main(argv=None):
    args=parse(sys.argv[1:] if argv is None else argv)
    try:
        if os.geteuid()!=0:raise Refused('admin_required')
        sudo=os.environ.get('SUDO_UID')
        if sudo is not None and (args.action=='worker' or args.config!=CONFIG or args.systemd_dir!=SYSTEMD):raise Refused('admin_required')
        config=binding.load(args.config)
        if args.action=='worker' and config['write_capability'] is False:
            print(json.dumps(dict(format=1,state='disabled')));return 0
        app=compose(config,args.config,args.systemd_dir,args.action)
        if args.action=='read':result=app.controller.read()
        elif args.action=='preview':result=app.controller.preview(request(args))
        elif args.action=='confirm':result=app.controller.confirm(request(args),args.confirm)
        else:result=dict(format=1,state=app.worker.step())
        print(json.dumps(result,sort_keys=True))
        return 2 if result.get('result')=='refused' else 1 if result.get('result')=='failed' else 0
    except Refused as error:code=error.code
    except (OSError,ValueError,RuntimeError,KeyError,TypeError):code='feature_unavailable'
    if args.action=='confirm':
        result=Controller(None,None)._reply(request(args),'refused',code,None,None,'Request refused; refresh availability and preview.')
    else:result=dict(format=1,result='refused',code=code,message='Manual hot zones are unavailable or this request was refused.')
    print(json.dumps(result,sort_keys=True));return 2
