"""Desired/applied install time zone, with an exact host/file ownership ledger."""
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from parallax_emu.sql import prepared

UNITS = ('eqemu-game.service', 'eqemu-login.service', 'spire.service')
DROPIN = '90-parallax-time-zone.conf'


def validate_zone(zone):
    if zone is None:
        return None
    if not isinstance(zone, str) or not re.fullmatch(r'[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*', zone) or zone == 'Local':
        raise ValueError('time zone must be an installed IANA name or NULL')
    try:
        ZoneInfo(zone)
    except ZoneInfoNotFoundError:
        raise ValueError('unknown IANA time zone') from None
    return zone


def calendar_day_sql(zone, instant=None):
    validate_zone(zone)
    if zone is None:
        return "DATE_FORMAT(CURDATE(), '%m-%d')"
    instant = instant or datetime.now(timezone.utc)
    offset = instant.astimezone(ZoneInfo(zone)).strftime('%z')
    offset = offset[:3] + ':' + offset[3:]
    return f"DATE_FORMAT(CONVERT_TZ(UTC_TIMESTAMP(), '+00:00', '{offset}'), '%m-%d')"


def status(zone, result):
    return {'zone': zone, 'at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'), 'result': result}


def run(args):
    done = subprocess.run(args, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError('time-zone host command failed: ' + args[0])
    return done.stdout.strip()


def atomic_write(path, text, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.parallax-tz-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class Manager:
    def __init__(self, state, units_dir, owner, command=run, units=UNITS):
        self.state = Path(state)
        self.units_dir = Path(units_dir)
        self.owner = owner
        self.command = command
        self.units = units

    def current(self):
        return validate_zone(self.command(['timedatectl', 'show', '--property=Timezone', '--value']))

    def read(self):
        if self.state.is_symlink():
            raise ValueError('time-zone ledger must not be a symlink')
        if not self.state.exists():
            return None
        state = json.loads(self.state.read_text())
        if state['owner'] != self.owner:
            raise ValueError('host time zone belongs to another install')
        return state

    def save(self, state):
        atomic_write(self.state, json.dumps(state, indent=2) + '\n')

    def owned(self, state):
        if self.current() not in (state['last_zone'], state['original_zone']):
            raise ValueError('host zone changed outside this step; preserved')
        for name, contents in state['files'].items():
            path = Path(name)
            if path.is_symlink() or (path.exists() and path.read_text() not in contents):
                raise ValueError('time-zone drop-in changed outside this step; preserved')

    def apply(self, zone):
        validate_zone(zone)
        if zone is None:
            return status(self.current(), 'unset')
        state = self.read()
        if state:
            self.owned(state)
        else:
            original = self.current()
            state = {'version': 1, 'owner': self.owner, 'original_zone': original,
                     'last_zone': original, 'files': {}}
        files = []
        for unit in self.units:
            if self.command(['systemctl', 'show', unit, '--property=LoadState', '--value']) != 'loaded':
                continue
            path = self.units_dir / (unit + '.d') / DROPIN
            if str(path) not in state['files'] and (path.exists() or path.is_symlink()):
                raise ValueError('pre-existing time-zone drop-in is not ours; preserved')
            files.append(path)
        text = '# Managed by Parallax install time-zone step.\n[Service]\nEnvironment="TZ=' + zone + '"\n'
        for path in files:
            history = state['files'].setdefault(str(path), [])
            if text not in history:
                history.append(text)
        state['last_zone'] = zone
        self.save(state)  # before every host or systemd write, including partial failures
        self.command(['timedatectl', 'set-timezone', zone])
        for path in files:
            atomic_write(path, text, 0o644)
        self.command(['systemctl', 'daemon-reload'])
        if self.current() != zone:
            raise RuntimeError('host did not apply requested time zone')
        return status(zone, 'applied')

    def undo(self):
        state = self.read()
        if state is None:
            return status(self.current(), 'unset')
        self.owned(state)
        self.command(['timedatectl', 'set-timezone', state['original_zone']])
        for name in state['files']:
            path = Path(name)
            if path.exists():
                path.unlink()  # exact paths recorded before creation; contents checked above
        self.command(['systemctl', 'daemon-reload'])
        self.state.unlink()
        return status(self.current(), 'undone')

    def verify(self, zone):
        validate_zone(zone)
        if zone is None:
            return True
        state = self.read()
        if state is None or self.current() != zone:
            return False
        try:
            self.owned(state)
        except ValueError:
            return False
        for name in state['files']:
            unit = Path(name).parent.name.removesuffix('.d')
            environment = shlex.split(self.command(['systemctl', 'show', unit, '--property=Environment', '--value']))
            if 'TZ=' + zone not in environment:
                return False
            pid = self.command(['systemctl', 'show', unit, '--property=MainPID', '--value'])
            if not pid.isdigit():
                return False
            if pid != '0':
                try:
                    data = Path('/proc') / pid / 'environ'
                    if ('TZ=' + zone).encode() not in data.read_bytes().split(b'\0'):
                        return False
                except OSError:
                    return False
        expected = 'Environment="TZ=' + zone + '"\n'
        return state['last_zone'] == zone and all(Path(name).is_file() and
               Path(name).read_text().endswith(expected) for name in state['files'])


def label_logs(server_dir, zone):
    """PID-specific engine log strings are already local; retain their source zone."""
    logs = Path(server_dir)/'logs'
    if not logs.is_dir():
        return
    path = logs/'parallax-time-zone-sources.json'
    data = json.loads(path.read_text()) if path.exists() else {'version': 1, 'owner': server_dir, 'files': {}}
    if path.is_symlink() or data.get('owner') != server_dir:
        raise ValueError('foreign log timezone metadata; preserved')
    at = status(zone, 'observed')['at']
    for file in logs.rglob('*.log'):
        if file.is_file() and not file.is_symlink() and re.search(r'_[0-9]+\.log$', file.name):
            data['files'].setdefault(str(file.relative_to(logs)), {'source_zone': zone, 'first_observed_at_utc': at})
    atomic_write(path, json.dumps(data, indent=2) + '\n', 0o644)


def database_query(database, sql):
    if not re.fullmatch(r'[A-Za-z0-9_]+', database):
        raise ValueError('invalid database name')
    result = subprocess.run(['mysql', '--batch', '--skip-column-names', database],
                            input=sql, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('time-zone database operation failed; details withheld')
    return result.stdout.strip()


def desired(database):
    value = database_query(database, 'SELECT time_zone FROM parallax_server WHERE id = 1;')
    if value == 'NULL':
        return None
    return validate_zone(value)


def applied_matches(database, zone):
    raw = database_query(database, 'SELECT time_zone_applied FROM parallax_server WHERE id = 1;')
    try:
        record = json.loads(raw)
    except ValueError:
        return False
    return isinstance(record, dict) and record.get('zone') == zone and record.get('result') == 'applied' and \
        isinstance(record.get('at'), str) and record['at'].endswith('Z')


def write_status(database, result):
    database_query(database, prepared('UPDATE parallax_server SET time_zone_applied = ? WHERE id = 1',
                                   [json.dumps(result)]))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('preflight', 'apply', 'undo', 'verify', 'env', 'set', 'status', 'finalize'))
    parser.add_argument('--database', required=True)
    parser.add_argument('--zone')
    parser.add_argument('--server-dir', default='/home/eqemu/server')
    parser.add_argument('--state', default='/var/lib/parallax-eqemu/time-zone.json')
    parser.add_argument('--units-dir', default='/etc/systemd/system')
    args = parser.parse_args(argv)
    manager = Manager(args.state, args.units_dir, args.server_dir)
    if args.mode == 'set':
        value = None if args.zone == 'unset' else args.zone
        validate_zone(value)
        sql = ('UPDATE parallax_server SET time_zone = NULL WHERE id = 1;' if value is None else
               prepared('UPDATE parallax_server SET time_zone = ? WHERE id = 1', [value]))
        database_query(args.database, sql)
        print('desired time zone: ' + (value or 'unset (host unchanged)'))
        return 0
    zone = None if args.mode == 'undo' else desired(args.database)
    if args.mode == 'status':
        print(database_query(args.database, 'SELECT time_zone, time_zone_applied FROM parallax_server WHERE id = 1;'))
    elif args.mode == 'preflight':
        state = manager.read() if zone else None
        if state:
            manager.owned(state)
        print('time zone: ' + (zone or 'unset (host unchanged)'))
    elif args.mode == 'env':
        print(zone or '')
    elif args.mode in ('verify', 'finalize'):
        if not manager.verify(zone) or (zone is not None and not applied_matches(args.database, zone)):
            print('FAIL time-zone OS/drop-in state differs from desired')
            return 1
        if args.mode == 'finalize':
            label_logs(args.server_dir, manager.current())
        print('PASS time-zone OS/drop-in state; source_zone=' + manager.current())
    else:
        try:
            label_logs(args.server_dir, manager.current())
            result = manager.undo() if args.mode == 'undo' else manager.apply(zone)
        except (ValueError, RuntimeError, OSError):
            write_status(args.database, status(manager.current(), 'failed'))
            raise
        if args.mode == 'undo':
            database_query(args.database, 'UPDATE parallax_server SET time_zone = NULL WHERE id = 1;')
        write_status(args.database, result)
        print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
