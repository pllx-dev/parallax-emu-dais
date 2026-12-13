"""Root-local locks and verified, fixed-command world API adapters."""
import fcntl
import os
from pathlib import Path
import re
import socket
import stat
from parallax_eqemu.hotzones_backend import Refused
from parallax_eqemu.hotzones_world import ZoneListConsole,ZoneProcessIdentity


class PowerLease:
    def __init__(self,path,uid,gid,*,inherit_fd=9):
        self.path,self.uid,self.gid,self.inherit_fd=Path(path),uid,gid,inherit_fd
        self.fd,self.depth=None,0

    def __enter__(self):
        if self.depth:
            self.depth+=1
            return self
        try:
            if self.path.is_symlink():raise ValueError('symlink lock')
            fd=os.open(self.path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o664)
            self.fd=fd
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):raise ValueError('not a regular lock')
            os.fchown(fd,self.uid,self.gid);os.fchmod(fd,0o664)
            if self.inherit_fd is not None:
                try:
                    inherited=os.fstat(self.inherit_fd)
                    if (inherited.st_dev,inherited.st_ino)==(info.st_dev,info.st_ino):
                        self.fd=os.dup(self.inherit_fd);os.close(fd)
                except OSError:pass
            fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.depth=1
            return self
        except (OSError,ValueError):
            if self.fd is not None:os.close(self.fd);self.fd=None
            raise Refused('operation_busy') from None

    def __exit__(self,*_):
        self.depth-=1
        if not self.depth:
            # Closing a duplicate retains the parent's inherited open-file lock.
            # LOCK_UN would release it for the still-running era parent too.
            os.close(self.fd);self.fd=None


def listening_sockets(proc,pid,port):
    """Only IPv4 listeners can authorize a connection to127.0.0.1.

    An IPv6-only listener must not vouch for another process's IPv4 listener.
    Supported local control endpoints must bind IPv4 explicitly.
    """
    process=Path(proc)/str(pid);owned=set()
    for entry in (process/'fd').iterdir():
        try:
            match=re.fullmatch(r'socket:\[(\d+)\]',os.readlink(entry))
            if match:owned.add(match[1])
        except FileNotFoundError:continue
    return sorted(owned & loopback_inodes(proc,port))


def loopback_inodes(proc,port):
    listeners=set()
    for line in (Path(proc)/'net/tcp').read_text().splitlines()[1:]:
        fields=line.split();address,number=fields[1].split(':')
        if address in ('0100007F','00000000') and int(number,16)==port and fields[3]=='0A':listeners.add(fields[9])
    return listeners


class WorldListener:
    def __init__(self,server_dir,executable,uid,port,*,proc=Path('/proc')):
        if type(port) is not int or not 1<=port<=65535:raise ValueError('invalid local port')
        self.proc,self.port=Path(proc),port
        self.identity=ZoneProcessIdentity(executable,server_dir,uid,proc=self.proc)

    def __call__(self):
        try:
            matches=[]
            for process in self.proc.iterdir():
                if not process.name.isdecimal():continue
                pid=int(process.name);tick=self.identity(pid)
                if tick is None:continue
                sockets=listening_sockets(self.proc,pid,self.port)
                if sockets and self.identity(pid)==tick:matches.append(f'{pid}:{tick}:'+','.join(sockets))
            return matches[0] if len(matches)==1 else None
        except (OSError,ValueError,IndexError):return None


class _Clients(ZoneListConsole):
    COMMAND=b'api get_client_list\r\n'

    def _valid_reply(self,value):
        return (isinstance(value,dict) and value.get('method')=='get_client_list' and not value.get('error')
                and (value.get('data') is None or isinstance(value['data'],list)))


class _Rules(ZoneListConsole):
    COMMAND=b'api reload 24\r\n'

    def _valid_reply(self,value):
        return (isinstance(value,dict) and value.get('method')=='reload' and not value.get('error')
                and value.get('data')=={'message':'Reloading [Rules] globally'})


class WorldAPI:
    def __init__(self,port,verify_listener,*,connect=socket.create_connection):
        self.zones=ZoneListConsole(port,verify_listener,connect=connect)
        self.clients=_Clients(port,verify_listener,connect=connect)
        self.rules=_Rules(port,verify_listener,connect=connect)

    def players(self):
        response=self.clients()
        if response is None:return None
        rows=response['data'] or []
        if any(not isinstance(row,dict) or (row.get('name') is not None and not isinstance(row['name'],str)) for row in rows):return None
        return sum(bool(row.get('name')) for row in rows)

    def reload_rules(self):
        return self.rules() is not None # Queue ACK only; actual memory must still be observed.
