"""Conservative retention for verified full backups made by remote/backup.sh."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

RECEIPT = 'INSTALLER_BACKUP.json'
PAYLOAD = ('database.sql.zst', 'database.floatfix.sql.zst', 'files.tar.zst', 'database.name')
NAME = re.compile(r'[0-9]{8}-[0-9]{6}-[A-Za-z0-9]{6}')


def write_receipt(path, *, created_ns=None):
    """Called only after backup.sh has verified all streams and the floatfix binding."""
    path = Path(path)
    if path.is_symlink() or not NAME.fullmatch(path.name):
        raise ValueError('Not an installer backup directory')
    files = {}
    for name in PAYLOAD:
        file = path / name
        if file.is_symlink() or not file.is_file():
            raise ValueError('Backup payload is not a regular file')
        with file.open('rb') as handle:
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
        info = file.stat()
        files[name] = dict(sha256=digest, size=info.st_size, mtime_ns=info.st_mtime_ns)
    receipt = dict(owner='parallax-installer-backup-v1', name=path.name,
                   created_ns=time.time_ns() if created_ns is None else created_ns, files=files,
                   pending_receipt=os.environ.get('INSTALL_BACKUP_PENDING_RECEIPT') == '1')
    _save_receipt(path, receipt)


def _save_receipt(path, receipt):
    temporary = path / (RECEIPT + '.tmp')
    with temporary.open('x') as handle:
        os.chmod(temporary, 0o600)
        json.dump(receipt, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.rename(path / RECEIPT)


def _receipt(path):
    if path.is_symlink() or not path.is_dir() or not NAME.fullmatch(path.name):
        return None
    try:
        marker = path / RECEIPT
        if marker.is_symlink():
            return None
        receipt = json.loads(marker.read_text())
        if (receipt['owner'] != 'parallax-installer-backup-v1' or receipt['name'] != path.name
                or type(receipt['created_ns']) is not int or receipt['created_ns'] < 0
                or set(receipt['files']) != set(PAYLOAD)):
            return None
        for name in PAYLOAD:
            file = path / name
            if file.is_symlink() or not file.is_file():
                return None
            info, saved = file.stat(), receipt['files'][name]
            if (info.st_size != saved['size'] or info.st_mtime_ns != saved['mtime_ns']
                    or not re.fullmatch('[a-f0-9]{64}', saved['sha256'])):
                return None
        return receipt
    except (OSError, ValueError, KeyError, TypeError):
        return None


def release_pending(path):
    path = Path(path)
    receipt = _receipt(path)
    if receipt is None:
        raise ValueError('Cannot acknowledge an invalid backup receipt')
    receipt['pending_receipt'] = False
    _save_receipt(path, receipt)


def journal_references(database):
    """Protect every retained journal reference, including failed/interrupted operations."""
    if not re.fullmatch(r'[A-Za-z0-9_]+', database):
        raise ValueError('Invalid backup database name')
    def select(sql):
        done = subprocess.run(['mysql', '--batch', '--skip-column-names', database],
                              input=sql, text=True, capture_output=True)
        if done.returncode:
            raise RuntimeError('Backup reference lookup failed; pruning skipped')
        return done.stdout.strip()
    exists = select("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE() "
                    "AND table_name='parallax_operation_log';")
    if exists == '0':
        return []
    if exists != '1':
        raise RuntimeError('Backup journal discovery was ambiguous; pruning skipped')
    return select("SELECT DISTINCT backup_path FROM parallax_operation_log WHERE backup_path <> ''; ").splitlines()


def prune(root, *, keep, current=None, references=(), dry_run=False):
    """Caller holds the backup-root lock; actual deletion requires the verified new backup."""
    if keep is None or keep == 0:
        return []
    if type(keep) is not int or keep < 0:
        raise ValueError('Backup keep must be a nonnegative integer or None')
    root = Path(root)
    if root.is_symlink():
        raise ValueError('Backup root must not be a symlink')
    entries = [(receipt['created_ns'], path.name, path) for path in root.iterdir()
               if (receipt := _receipt(path)) is not None]
    ordered = [entry[2] for entry in sorted(entries, reverse=True)]
    current = Path(current) if current is not None else None
    if not dry_run and (current not in ordered or current.parent != root):
        raise ValueError('Pruning requires a verified new backup in this root')
    protected = set(ordered[:keep]) | {current}
    protected.update(path for path in ordered if _receipt(path).get('pending_receipt', False))
    for path in ordered:
        if any(Path(reference) == path or path in Path(reference).parents for reference in references):
            protected.add(path)
    removed = []
    for path in reversed(ordered):
        if path in protected or _receipt(path) is None:
            continue
        if not dry_run:
            shutil.rmtree(path)
        print(f'{"Would remove" if dry_run else "Removed"} installer backup: {path}')
        removed.append(path)
    return removed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--current')
    parser.add_argument('--keep', type=int, default=0)
    parser.add_argument('--database', required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--mark', action='store_true')
    modes.add_argument('--release', action='store_true')
    parser.add_argument('--list', '--dry-run', dest='dry_run', action='store_true')
    args = parser.parse_args(argv)
    if args.keep < 0 or ((args.mark or args.release) and (not args.current or args.dry_run)):
        parser.error('invalid keep/mark options')
    # Reuse backup.sh's inherited lock; standalone previews never create a lock.
    lock = Path(str(args.root) + '.lock')
    try:
        inherited = os.fstat(8)
        held = lock.stat()
        inherited_lock = (inherited.st_dev, inherited.st_ino) == (held.st_dev, held.st_ino)
    except OSError:
        inherited_lock = False
    if not inherited_lock and (not args.dry_run or lock.exists()):
        with lock.open('r' if args.dry_run else 'a') as handle:
            fcntl.flock(handle, fcntl.LOCK_SH if args.dry_run else fcntl.LOCK_EX)
            return _execute(args)
    return _execute(args)


def _execute(args):
    if args.release:
        release_pending(args.current)
        return 0
    if args.mark:
        write_receipt(args.current)
    if args.keep == 0:
        return 0
    references = journal_references(args.database)
    extra = json.loads(os.environ.get('INSTALL_BACKUP_REFERENCES', '[]'))
    if not isinstance(extra, list) or not all(isinstance(value, str) for value in extra):
        raise ValueError('Invalid fallback receipt references; pruning skipped')
    # backup.sh holds the root lock, including across verification and receipt creation.
    prune(args.root, keep=args.keep, current=args.current, references=references + extra, dry_run=args.dry_run)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError):
        print('Backup retention failed; retained backups need inspection; no retry attempted.', file=sys.stderr)
        raise SystemExit(1)
