"""Typed durable receipts before backups or desired-state mutations."""
from datetime import datetime,timezone
import json,os,secrets
from pathlib import Path
from parallax_eqemu.hotzones_backend import utc
from parallax_eqemu.hotzones_db import DatabaseUnavailable
from parallax_eqemu.hotzones_observer import _atomic_write
from parallax_eqemu.hotzones_contract import decode_request


class Journal:
    def __init__(self,sql,backup,*,package,clock=None,fallback=None):
        self.sql,self.make_backup,self.package=sql,backup,package
        self.fallback=Path(fallback).absolute() if fallback is not None else None
        self.clock=clock or (lambda:datetime.now(timezone.utc))

    def _write(self,operation,actor,kind,result,message,*,change=None,backup=''):
        values=(secrets.token_hex(16),operation,kind,'extras.hotzones',actor,result,message,backup,
                json.dumps({'package':self.package()},sort_keys=True),'root-hotzones',json.dumps(change or {},sort_keys=True))
        try:self.sql.execute('INSERT INTO parallax_operation_log (event_id,operation_id,at,kind,feature,actor,result,summary,backup_path,build_json,provenance,change_json) VALUES (?,?,UTC_TIMESTAMP(6),?,?,?,?,?,?,?,?,?)',values)
        except DatabaseUnavailable:
            if self.fallback is not None:
                parent=self.fallback
                if parent.is_symlink() or parent.resolve()!=parent:raise ValueError('unsafe receipt fallback') from None
                parent.mkdir(mode=0o700,parents=True,exist_ok=True);info=parent.stat()
                if info.st_uid!=os.geteuid() or info.st_mode&0o077:raise ValueError('unsafe receipt fallback ownership') from None
                fields=('event_id','operation_id','kind','feature','actor','result','summary','backup_path','build_json','provenance','change_json')
                entry=dict(zip(fields,values),at_utc=utc(self.clock()))
                _atomic_write(parent/(values[0]+'.json'),(json.dumps(entry,sort_keys=True)+'\n').encode())
            raise

    def start(self,actor,request,plan):
        request=decode_request(request)
        if actor.get('role')!='admin' or not isinstance(actor.get('actor'),str) or not actor['actor']:raise ValueError('missing authorized actor')
        operation=secrets.token_hex(16)
        self._write(operation,actor['actor'],'begin','started','Manual hot-zone change accepted',change={'request':request,'plan':plan})
        return operation

    def _actor(self,operation):
        rows=self.sql.execute("SELECT JSON_ARRAY(actor) FROM parallax_operation_log WHERE operation_id=? AND feature='extras.hotzones' AND result='started'",(operation,))
        if len(rows)!=1:raise ValueError('missing unique durable operation receipt')
        return rows[0][0]

    def backup(self,operation):
        actor=self._actor(operation);path=self.make_backup()
        if not isinstance(path,str) or not Path(path).is_absolute():raise ValueError('backup failed')
        self._write(operation,actor,'backup','ok','Full backup completed',backup=path)
        return path

    def finish(self,reply,actor):
        operation=reply['operation_id'];name=self._actor(operation) if operation else actor.get('actor','unattributed')
        self._write(operation or secrets.token_hex(16),name,'finish',reply['result'],reply['message'],change=reply)
        if operation:
            last=dict(operation_id=operation,result=reply['result'],code=reply['code'],at_utc=utc(self.clock()),message=reply['message'])
            self.sql.execute('UPDATE parallax_hotzones_runtime SET last_result_json=? WHERE id=1 AND operation_id=?',(json.dumps(last,sort_keys=True),operation))
