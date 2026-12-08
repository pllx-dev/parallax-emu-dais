"""Refresh only this install's recorded probe after other quest owners, before boot.

No configuration means no action. It never opts a server in, starts the worker,
changes desired settings, or treats SQL as a successful engine observation.
"""
import argparse,os,sys
from pathlib import Path
from parallax_eqemu import hotzones_config as binding,hotzones_install as installer,hotzones_observer as observer
from parallax_eqemu.hotzones_db import SQL,Repository


def prepare(server,database,config_path,systemd,repository,*,owner_uid=0):
    path=Path(config_path)
    if not path.exists() and not path.is_symlink():return 'skipped'
    config=binding.load(path,owner_uid=owner_uid)
    if Path(config['server_dir']).resolve()!=Path(server).resolve() or config['game_database']!=database:
        raise ValueError('hot-zone configuration belongs to another install')
    runtime=repository.runtime()
    if runtime['install_id']!=config['install_id'] or runtime['phase'] not in ('off','applied','inactive_era','failed'):
        raise ValueError('hot-zone operation pending or root binding mismatch')
    state=installer._private(config['state_dir'],owner_uid);targets=installer._targets(path,config,systemd)
    record=installer._record(state,targets,config['install_id']);installer._preflight(record,targets)
    if record['phase']!='installed':raise ValueError('hot-zone installer is incomplete')
    owned=observer._load(Path(config['server_dir']).resolve(),state,config['install_id'])
    observer._preflight(Path(config['server_dir']).resolve(),owned)
    return 'ready'


def apply(server,database,config_path,systemd,repository,*,owner_uid=0):
    if prepare(server,database,config_path,systemd,repository,owner_uid=owner_uid)=='skipped':return 'skipped'
    config=binding.load(config_path,owner_uid=owner_uid)
    installer.install(config_path,config,systemd,repository,owner_uid=owner_uid)
    return 'refreshed'


def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=('preflight','apply'))
    parser.add_argument('--server-dir',required=True);parser.add_argument('--database',required=True)
    parser.add_argument('--config',default=os.environ.get('HOTZONES_CONFIG','/etc/parallax-eqemu/hotzones.json'))
    parser.add_argument('--systemd-dir',default=os.environ.get('HOTZONES_SYSTEMD_DIR','/etc/systemd/system'));args=parser.parse_args(argv)
    try:
        action=prepare if args.action=='preflight' else apply
        result=action(args.server_dir,args.database,args.config,args.systemd_dir,Repository(SQL(args.database)))
        print('hotzones observer: '+result);return 0
    except (OSError,ValueError,RuntimeError,KeyError,TypeError):
        print('hotzones observer refused: root binding, operation or custody unavailable',file=sys.stderr);return 2


if __name__=='__main__':sys.exit(main())
