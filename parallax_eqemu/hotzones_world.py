"""Read native world census with strict local installation/process identity.

The root provider supplies the verified world listener and instance lookup. This
adapter never writes SQL, reloads rules or sends an arbitrary console command.
"""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import socket
import time
from parallax_eqemu.hotzones_engine import _aware


class ZoneListConsole:
    COMMAND=b'api get_zone_list\r\n'

    def _valid_reply(self,value):
        return isinstance(value,dict) and isinstance(value.get('data'),list)

    def __init__(self, port, verify_listener, *, connect=socket.create_connection):
        if type(port) is not int or not 1<=port<=65535:
            raise ValueError('invalid local world port')
        self.port,self.verify_listener,self.connect=port,verify_listener,connect

    def __call__(self):
        try:
            listener=self.verify_listener()
            if not isinstance(listener,str) or not listener:return None
            with self.connect(('127.0.0.1',self.port),timeout=3) as connection:
                connection.sendall(self.COMMAND)
                source=b'';deadline=time.monotonic()+6
                while len(source)<1024*1024 and time.monotonic()<deadline:
                    connection.settimeout(min(3,max(0.01,deadline-time.monotonic())))
                    chunk=connection.recv(min(8192,1024*1024-len(source)))
                    if not chunk:return None
                    source+=chunk
                    if len(source)>1024*1024:return None
                    start=source.find(b'{')
                    if start<0:continue
                    try:value,_=json.JSONDecoder().raw_decode(source[start:].decode('utf-8'))
                    except (ValueError,UnicodeError):continue
                    if not self._valid_reply(value):return None
                    return value if self.verify_listener()==listener else None
            return None
        except (OSError,ValueError,TypeError,RuntimeError):
            return None


class ZoneProcessIdentity:
    def __init__(self, executable, server_dir, uid, *, proc=Path('/proc')):
        if (not Path(executable).is_absolute() or not Path(server_dir).is_absolute()
                or type(uid) is not int or uid<0):
            raise ValueError('invalid installed zone identity')
        self.executable,self.server_dir,self.uid=Path(executable).resolve(),Path(server_dir).resolve(),uid
        self.proc=Path(proc)

    def _start(self, pid):
        text=(self.proc/str(pid)/'stat').read_text()
        if int(text.split(' ',1)[0])!=pid:raise ValueError('process identity changed')
        value=int(text.rsplit(')',1)[1].split()[19])
        if value<=0:raise ValueError('invalid process start')
        return value

    def __call__(self, pid):
        if type(pid) is not int or pid<=0:return None
        try:
            directory=self.proc/str(pid);before=self._start(pid)
            if os.readlink(directory/'exe')!=str(self.executable):return None
            if os.readlink(directory/'cwd')!=str(self.server_dir):return None
            rows=[line.split() for line in (directory/'status').read_text().splitlines() if line.startswith('Uid:')]
            if len(rows)!=1 or len(rows[0])!=5 or any(int(uid)!=self.uid for uid in rows[0][1:]):return None
            return before if self._start(pid)==before else None
        except (OSError,ValueError,IndexError):
            return None


class WorldCensus:
    def __init__(self, read_world, process_identity, instance_version, *, clock=None, batch=None):
        self.batch = batch
        self.read_world,self.process_identity,self.instance_version=read_world,process_identity,instance_version
        self.clock=clock or (lambda:datetime.now(timezone.utc))

    def _rows(self, reply):
        if not isinstance(reply,dict) or not isinstance(reply.get('data'),list):
            raise ValueError('unreadable native zone list')
        rows=[];pids=set();instances=set()
        for entry in reply['data']:
            numeric=('zone_os_pid','zone_id','instance_id','number_players')
            if (not isinstance(entry,dict) or any(type(entry.get(name)) is not int or entry[name]<0 for name in numeric)
                    or entry.get('booting_up') is not False):raise ValueError('unsettled world census')
            pid,zone,instance=entry['zone_os_pid'],entry['zone_id'],entry['instance_id']
            if zone==0:
                if instance or entry['number_players']:raise ValueError('nonempty idle process')
                continue
            if pid<=0 or pid in pids or (zone,instance) in instances:raise ValueError('ambiguous process')
            pids.add(pid);instances.add((zone,instance));rows.append((pid,zone,instance))
        return sorted(rows)

    def _ticks(self, rows):
        pids = [row[0] for row in rows]
        ticks = self.batch(pids) if self.batch else [self.process_identity(pid) for pid in pids]
        if len(ticks) != len(pids):
            raise ValueError('incomplete zone process identities')
        return ticks

    def capture(self):
        try:
            started=_aware(self.clock());rows=self._rows(self.read_world());processes=[]
            ticks = self._ticks(rows)
            for (pid,zone,instance), tick in zip(rows, ticks):
                if type(tick) is not int or tick<=0:return None
                version=0
                if instance:
                    record=self.instance_version(instance)
                    if (not isinstance(record,dict) or record.get('zone_id')!=zone
                            or type(record.get('version')) is not int or record['version']<0):return None
                    version=record['version']
                processes.append({'pid':pid,'start_tick':tick,'zone_id':zone,'instance_id':instance,'version':version,'booting':False})
            if self._rows(self.read_world())!=rows:return None
            if self._ticks(rows) != ticks:return None
            if not 0<=(_aware(self.clock())-started).total_seconds()<=15:return None
            return {'at_utc':started.isoformat().replace('+00:00','Z'),'processes':processes}
        except (OSError,ValueError,TypeError,RuntimeError,KeyError):
            return None
