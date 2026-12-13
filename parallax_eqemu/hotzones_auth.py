"""Recheck the current Dais session, then read the current admin role.

The bearer token stays in stdin/memory/loopback headers. Actor hints never grant
permission. Revocation is delegated to Dais's own current /me middleware rather
than duplicating its signing keys, password versions or timestamp semantics.
"""
import json
import re
import os
from pathlib import Path
import subprocess
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from parallax_eqemu.hotzones_backend import Refused
from parallax_eqemu.hotzones_local import listening_sockets, loopback_inodes

MAX_INPUT = 16384
MAX_RESPONSE = 65536
TOKEN = re.compile(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', re.ASCII)


def _token(value):
    if not isinstance(value, str) or len(value) > MAX_INPUT or TOKEN.fullmatch(value) is None:
        raise Refused('admin_required')
    return value


def _unique_object(pairs):
    value={}
    for name,item in pairs:
        if name in value:raise ValueError('ambiguous JSON object')
        value[name]=item
    return value


def read_session(stream):
    try:
        body = stream.read(MAX_INPUT + 1)
        if len(body) > MAX_INPUT:
            raise ValueError('oversized session envelope')
        value = json.loads(body,object_pairs_hook=_unique_object)
        if not isinstance(value, dict) or set(value) != {'session_jwt'}:
            raise ValueError('invalid session envelope')
        return _token(value['session_jwt'])
    except (ValueError, TypeError, OSError, RecursionError):
        raise Refused('admin_required') from None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

    def http_error_302(self, req, fp, code, msg, headers):
        raise HTTPError(req.full_url if req is not None else 'http://127.0.0.1/', code,
                        'authorization redirect refused', headers, fp)

    http_error_301 = http_error_302
    http_error_303 = http_error_302
    http_error_307 = http_error_302
    http_error_308 = http_error_302


class DaisSession:
    def __init__(self, port, load_user, *, opener=None, verify_listener=None):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('invalid local Dais port')
        self.url = f'http://127.0.0.1:{port}/api/v1/me'
        self.load_user = load_user
        self.verify_listener = verify_listener
        self.opener = opener or build_opener(ProxyHandler({}), NoRedirect())

    def _listener(self):
        try:
            value = self.verify_listener() if callable(self.verify_listener) else None
        except (OSError, ValueError, RuntimeError):
            raise Refused('feature_unavailable') from None
        if not isinstance(value, str) or not value:
            raise Refused('feature_unavailable')
        return value

    def authorize(self, session):
        session = _token(session)
        listener = self._listener()
        request = Request(self.url, headers={'Authorization':'Bearer ' + session,
                                            'Accept':'application/json'}, method='GET')
        try:
            with self.opener.open(request, timeout=5) as reply:
                if getattr(reply, 'status', None) != 200:
                    raise Refused('admin_required')
                body = reply.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise Refused('admin_required')
            value = json.loads(body,object_pairs_hook=_unique_object)
            if self._listener() != listener:
                raise Refused('feature_unavailable')
            number = value.get('id') if isinstance(value, dict) else None
            if type(number) is not int or not 1 <= number <= 2**32 - 1:
                raise Refused('admin_required')
        except Refused:
            raise
        except HTTPError:
            raise Refused('admin_required') from None
        except (URLError, OSError):
            raise Refused('feature_unavailable') from None
        except (ValueError, TypeError, RecursionError):
            raise Refused('admin_required') from None
        try:
            row = self.load_user(number)
        except (OSError, ValueError, RuntimeError):
            raise Refused('feature_unavailable') from None
        if (not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] != number
                or type(row.get('is_admin')) not in (bool, int) or row['is_admin'] != 1
                or row.get('deleted_at') is not None):
            raise Refused('admin_required')
        return {'id':number, 'role':'admin', 'actor':f'dais-user-{number}'}


class SystemdDaisListener:
    """Bind loopback authentication to the installed service's process/socket.

    A random process occupying the same TCP port while Dais is down must not
    become an authentication authority. Paths/unit/UID come from root config.
    """
    def __init__(self, unit, port, executable, uid, *, proc=Path('/proc'), runner=subprocess.run):
        if (not isinstance(unit, str) or re.fullmatch(r'[A-Za-z0-9_-]+[.]service', unit) is None
                or type(port) is not int or not 1 <= port <= 65535 or type(uid) is not int or uid < 0):
            raise ValueError('invalid Dais service identity')
        self.unit, self.port, self.executable, self.uid = unit, port, Path(executable).resolve(), uid
        self.proc, self.runner = Path(proc), runner

    def _process(self, pid):
        path = self.proc / str(pid)
        fields = (path/'stat').read_text().rsplit(')', 1)[1].split()
        return int(fields[1]), int(fields[2]), int(fields[19])

    def _verify_process(self, pid):
        path = self.proc / str(pid)
        uids = [line.split()[1:] for line in (path/'status').read_text().splitlines()
                if line.startswith('Uid:')]
        if uids != [[str(self.uid)] * 4] or os.readlink(path/'exe') != str(self.executable):
            raise ValueError('service identity mismatch')

    def _container_snapshot(self):
        done = self.runner(['systemctl','show','--property=MainPID','--value',self.unit],
                           capture_output=True, text=True, check=False, timeout=5)
        main = int(done.stdout.strip())
        if done.returncode or main <= 0:
            return None
        self._verify_process(main)
        _, group, start = self._process(main)
        sockets = loopback_inodes(self.proc, self.port)
        if len(sockets) != 1 or group <= 0 or start <= 0:
            return None
        owners = []
        for path in self.proc.iterdir():
            if not path.name.isdecimal():
                continue
            pid = int(path.name)
            try:
                parent, pgid, tick = self._process(pid)
            except FileNotFoundError:
                continue
            if pid != main and parent != main:
                continue
            matched = listening_sockets(self.proc, pid, self.port)
            if not matched:
                continue
            self._verify_process(pid)
            if pgid != group or tick < start or set(matched) != sockets:
                return None
            owners.append(f'{main}:{start}:{group}:{pid}:{tick}:{matched[0]}')
        return owners[0] if len(owners) == 1 else None

    def container(self):
        """Pin both supervisor and serving process across the session check."""
        try:
            first = self._container_snapshot()
            return first if first and first == self._container_snapshot() else None
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return None

    def __call__(self):
        try:
            done = self.runner(['systemctl','show','--property=MainPID','--value',self.unit],
                               capture_output=True, text=True, check=False, timeout=5)
            if done.returncode:
                return None
            pid = int(done.stdout.strip())
            if pid <= 0:
                return None
            process = self.proc / str(pid)
            if os.readlink(process/'exe') != str(self.executable):
                return None
            uids = [line.split() for line in (process/'status').read_text().splitlines() if line.startswith('Uid:')]
            if len(uids) != 1 or int(uids[0][2]) != self.uid:
                return None
            start = (process/'stat').read_text().rsplit(')',1)[1].split()[19]
            matched = listening_sockets(self.proc,pid,self.port)
            return f'{pid}:{start}:' + ','.join(matched) if matched else None
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return None


_UNSET=object()


class Caller:
    """OS caller identity precedes session validation; actor labels grant nothing.

    Production uses real euid/SUDO_UID; optional arguments permit fixture tests.
    The installed sudoers entry must use env_reset, no SETENV and exact argv.
    """
    def __init__(self, session, dais_uid, *, euid=_UNSET, sudo_uid=_UNSET, stream=None):
        self.session,self.token,self.direct=session,None,False
        euid=os.geteuid() if euid is _UNSET else euid
        sudo_uid=os.environ.get('SUDO_UID') if sudo_uid is _UNSET else sudo_uid
        if type(euid) is not int or euid!=0:
            raise Refused('admin_required')
        if sudo_uid is None:
            self.direct=True
            return
        if (type(dais_uid) is not int or dais_uid<=0 or not isinstance(sudo_uid,str)
                or sudo_uid!=str(dais_uid) or stream is None or session is None):
            raise Refused('admin_required')
        self.token=read_session(stream)

    def current(self):
        if self.direct:
            return {'id':'os:root','role':'admin','actor':'os-root'}
        return self.session.authorize(self.token)
