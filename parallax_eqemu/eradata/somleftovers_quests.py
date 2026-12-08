"""Exact-byte custody for Gozer quest files; never follow symlinks or overwrite drift."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import re
import subprocess
from parallax_eqemu import sqlbind
from parallax_eqemu.eradata import somleftovers
from parallax_eqemu.eradata.somleftovers_delete import NAMES


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _safe(root, relative):
    part=Path(relative)
    if part.is_absolute() or '..' in part.parts:
        raise ValueError('Unsafe Gozer quest path')
    path=Path(root)
    if path.is_symlink():
        raise ValueError('Gozer quest custody refuses symlinks')
    for item in part.parts:
        path=path/item
        if path.is_symlink():
            raise ValueError('Gozer quest custody refuses symlinks')
    return path


def _atomic(path, data, mode=0o600, owner=None):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.somleftovers-tmp')
    with temporary.open('xb') as handle:
        if owner is not None:os.fchown(handle.fileno(),*owner)
        os.fchmod(handle.fileno(),mode);handle.write(data);handle.flush();os.fsync(handle.fileno())
    temporary.replace(path)


def _manifest(backup):
    path=_safe(backup,'manifest.json')
    if not path.exists():return {}
    entries=json.loads(path.read_text())
    if not isinstance(entries,dict):raise ValueError('Invalid Gozer script manifest')
    for name,record in entries.items():
        _safe(backup,Path('files')/name)
        data=_safe(backup,Path('files')/name).read_bytes()
        if _sha(data)!=record['sha256']:raise ValueError('Gozer script backup checksum mismatch')
    return entries


def _unchanged(root, entries):
    for name,record in entries.items():
        path=_safe(root,name)
        if path.exists() and (_sha(path.read_bytes())!=record['sha256'] or path.stat().st_mode&0o777!=record['mode'] or path.stat().st_uid!=record['uid'] or path.stat().st_gid!=record['gid']):
            raise ValueError('Gozer script changed since custody; nothing overwritten')


def candidates(root, entries):
    root=Path(root);paths=set()
    for path in root.rglob('*'):
        if path.suffix.lower() in ('.lua','.pl') and path.stem.casefold() in {name.casefold() for name in NAMES}:
            paths.add(path)
    for entry in entries:
        if entry['name'].casefold() not in {name.casefold() for name in NAMES}:continue
        for zone in set(entry['zones'])|{'global'}:
            directory=_safe(root,zone)
            versions=[directory]+list(directory.glob('v*'))
            for folder in versions:
                for suffix in ('.lua','.pl'):
                    path=folder/(str(int(entry['npc_id']))+suffix)
                    if path.exists() or path.is_symlink():paths.add(path)
    return sorted(_safe(root,p.relative_to(root)) for p in paths)


def precheck(root, backup, entries=None):
    records=_manifest(backup);_unchanged(root,records)
    for path in candidates(root,entries if entries is not None else somleftovers.load_data()['delete']):
        if not path.is_file():raise ValueError('Gozer quest is not a regular file')
    return records


def apply(root, backup, entries=None):
    root,backup=Path(root),Path(backup)
    entries=entries if entries is not None else somleftovers.load_data()['delete']
    records=precheck(root,backup,entries)
    paths=candidates(root,entries)
    if not paths:return 0
    for path in paths:
        name=str(path.relative_to(root));data=path.read_bytes()
        if name not in records:
            saved=_safe(backup,Path('files')/name)
            if saved.exists():
                if saved.read_bytes()!=data:raise ValueError('Unrecorded Gozer backup differs; inspection needed')
            else:_atomic(saved,data)
            info=path.stat()
            records[name]={'sha256':_sha(data),'mode':info.st_mode&0o777,'uid':info.st_uid,'gid':info.st_gid}
    _atomic(_safe(backup,'manifest.json'),json.dumps(records,sort_keys=True).encode())
    _unchanged(root,records)
    for path in paths:path.unlink()
    return len(paths)


def restore(root, backup):
    root,backup=Path(root),Path(backup)
    records=_manifest(backup);_unchanged(root,records)
    for name,record in records.items():
        path=_safe(root,name);saved=_safe(backup,Path('files')/name)
        if not path.exists():_atomic(path,saved.read_bytes(),record['mode'],(record['uid'],record['gid']))
    # Remove only recorded backup files; foreign files in this folder remain untouched.
    for name in records:_safe(backup,Path('files')/name).unlink()
    manifest=_safe(backup,'manifest.json')
    if manifest.exists():manifest.unlink()
    return len(records)


def database_entries(database):
    if not re.fullmatch(r'[A-Za-z0-9_]+',database):raise ValueError('Invalid Gozer database')
    statements=[]
    for prefix in ('','parallax_somleftovers_saved_'):
        zone = 'COALESCE(s.zone,l.zone)' if prefix else 's.zone'
        shared = ' LEFT JOIN spawn2 l ON l.spawngroupID=e.spawngroupID' if prefix else ''
        statements.append(sqlbind.bind(f"SELECT JSON_OBJECT('npc_id',n.id,'name',n.name,'zone',{zone}) FROM {prefix}npc_types n LEFT JOIN {prefix}spawnentry e ON e.npcID=n.id LEFT JOIN {prefix}spawn2 s ON s.spawngroupID=e.spawngroupID{shared} WHERE n.name IN (?,?);",NAMES))
    done=subprocess.run(['mysql','--batch','--raw','--skip-column-names',database],input='\n'.join(statements),text=True,capture_output=True)
    if done.returncode:raise ValueError('Gozer script identity lookup failed')
    entries={}
    for line in done.stdout.splitlines():
        row=json.loads(line);entry=entries.setdefault(row['npc_id'],dict(npc_id=row['npc_id'],name=row['name'],zones=[]))
        if row['zone'] is not None and row['zone'] not in entry['zones']:entry['zones'].append(row['zone'])
    return list(entries.values())


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('precheck','apply','restore'))
    parser.add_argument('--quests',required=True);parser.add_argument('--backup',required=True)
    parser.add_argument('--database',required=True)
    args=parser.parse_args(argv)
    try:
        if args.action=='restore':restore(args.quests,args.backup)
        else:globals()[args.action](args.quests,args.backup,database_entries(args.database))
    except (OSError,ValueError,KeyError,TypeError):
        print('Gozer quest custody refused; inspect files and retained backups before retrying.',file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':raise SystemExit(main())
