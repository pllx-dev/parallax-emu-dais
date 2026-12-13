"""Root provider boundary for the approved manual preview/confirm protocol.

The composition root supplies native SQL/census/session/host checks, a shared
power lease and a durable journal. Capability stays OFF until explicitly proven
and installed; an admin label or a matching desired value never grants success.
"""
from datetime import datetime,timezone
from parallax_eqemu.hotzones_backend import Refused,guard_problem
from parallax_eqemu.hotzones_projection import read_projection
from parallax_eqemu.hotzones_engine import _aware,_instant


class Provider:
    def __init__(self,repository,load,caller,world,journal,lease,*,clock=None):
        self.repository,self.load,self.caller=repository,load,caller
        self.world,self.journal,self.lease=world,journal,lease
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        self.principal={'id':'public'};self.pending={}

    def exclusive(self):return self.lease

    def authorize(self,request=None):
        try:self.principal=self.caller.current()
        except Refused as error:return error.code
        state=self.load()
        problem=guard_problem(role=self.principal.get('role'),buttons=state['buttons'],
            capability=state['capability'],allowed_host=state['allowed_host'],
            players=self.world.players(),busy=state['busy'])
        if problem:return problem
        if state.get('native_conflict',False):return 'foreign_conflict'
        observed=state['observed']
        try:fresh=(observed.get('state')=='observed' and observed.get('source')=='engine_probe'
                   and 0<=(_aware(self.clock())-_instant(observed.get('at_utc'))).total_seconds()<=180)
        except (ValueError,TypeError):fresh=False
        if not fresh and not (isinstance(request,dict) and request.get('enabled') is False):return 'feature_unavailable'
        return None

    def snapshot(self):
        state=self.load()
        read=read_projection(state,self.clock())
        return dict(install_id=state['install_id'],package=state['package'],principal=dict(self.principal),
                    read=read,ownership=state['ownership'])

    def begin(self,request,plan):
        actor=dict(self.principal)
        operation=self.journal.start(actor,request,plan)
        if not isinstance(operation,str) or not operation:raise Refused('apply_failed')
        self.pending[operation]={'actor':actor,'revision':plan['revision']}
        return operation

    def apply(self,operation,request):
        pending=self.pending.get(operation)
        if pending is None:raise Refused('apply_failed')
        problem=self.authorize(request)
        if problem:raise Refused(problem)
        if self.principal!=pending['actor']:raise Refused('admin_required')
        self.journal.backup(operation)
        # Backup can take time: recheck current role, install policy, world and
        # pending operations before the transaction's revision/receipt CAS.
        problem=self.authorize(request)
        if problem:raise Refused(problem)
        if self.principal!=pending['actor']:raise Refused('admin_required')
        state=self.load()
        if any(row['conflict'] for row in state['foreign']):raise Refused('foreign_conflict')
        self.repository.stage(pending['revision'],request,operation)
        return 'applying'

    def finish(self,reply):
        self.journal.finish(reply,dict(self.principal))
