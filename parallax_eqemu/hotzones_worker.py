"""Advance at most one native mutation; a reload ACK never certifies applied."""
from datetime import datetime,timedelta,timezone
from parallax_eqemu.hotzones_engine import _aware,_instant,activation,past_calendar,rule_bits


class Worker:
    def __init__(self,repository,load,world,journal,lease,guard,*,clock=None,time_zone):
        self.repository,self.load,self.world,self.journal=repository,load,world,journal
        self.lease,self.guard,self.time_zone=lease,guard,time_zone
        self.clock=clock or (lambda:datetime.now(timezone.utc))

    def _fresh(self,state):
        observed=state['observed'];runtime=state['runtime']
        try:
            at=_instant(observed['at_utc']);after=_instant(runtime.get('observation_after_utc') or runtime['started_at_utc'])
            return (observed['state']=='observed' and observed['source']=='engine_probe'
                    and after<=at and 0<=(_aware(self.clock())-at).total_seconds()<=180)
        except (ValueError,TypeError,KeyError):return False

    def _reload(self,operation):
        if self.world.reload_rules() is True:return 'rules_reload_pending'
        self.repository.complete(operation,'failed')
        self.journal.finish(dict(operation_id=operation,result='failed',code='apply_failed',message='Rules reload acknowledgement failed; inspect retained ownership before another operation.'),{})
        return 'failed'

    def _complete(self,state,phase,pending=()):
        operation=state['runtime']['operation_id']
        message='Native engine observation confirms '+phase+'.'
        if pending:
            zones={z['zone_id']:z for z in state['zones'] if z['version']==0}
            names=', '.join('%s (%d)'%(zones[n].get('long_name') or zones[n]['short_name'],n) for n in pending)
            message+=' Not running now, so the bonus applies when the zone starts: '+names+'.'
        if state['runtime']['phase']!=phase:
            self.repository.complete(operation,phase)
        elif ((state['runtime'].get('last_result') or {}).get('message'))==message:
            return 'applied'
        # the receipt follows a chosen zone starting and stopping (the Dais card shows this message)
        self.journal.finish(dict(operation_id=operation,result='applied',code=None,message=message),{})
        return 'applied'

    def _stale(self,state,running):
        """A chosen zone booted after apply in a process whose scheduler already ran the event never turns hot
        (zone_event_scheduler.cpp: an active event is not re-applied; a sleeping process keeps it). Recheck once
        after the zone's first scheduler minute, then expire the event so the replace path issues a new one."""
        runtime=state['runtime']
        try:barrier=_instant(runtime.get('observation_after_utc'))
        except (ValueError,TypeError):barrier=None
        if barrier is not None and 0<=(_aware(self.clock())-barrier).total_seconds()<=60:
            e=[e for e in state['ownership']['events'] if e['phase']=='active'][0]
            self.repository.patch_event(e['event_id'],e['expected'],past_calendar(_aware(self.clock()),self.time_zone(),'end'),'expired')
            return 'expiring'
        self.repository.recheck(runtime['operation_id'])
        return 'rechecking'

    def _await(self,state,label):
        runtime=state['runtime']
        try:
            barrier=runtime.get('observation_after_utc')
            deadline=(_instant(barrier)+timedelta(seconds=60)) if barrier else _instant(runtime['started_at_utc'])+timedelta(seconds=180)
        except (ValueError,TypeError,KeyError):return label
        if _aware(self.clock())<=deadline:return label
        operation=runtime['operation_id']
        self.repository.complete(operation,'failed')
        self.journal.finish(dict(operation_id=operation,result='failed',code='apply_failed',message='Native observation timed out; exact ownership retained for inspection or a fresh OFF request.'),{})
        return 'failed'

    def step(self):
        with self.lease:
            state=self.load()
            if state['capability'] is not True:return 'disabled'
            self.repository.publish_bulletin(state, self.clock())
            runtime=state['runtime'];operation=runtime['operation_id']
            if not operation:return 'idle'
            if runtime['phase']=='failed':return 'failed'
            problem=self.guard(state)
            if problem:return problem
            if state.get('native_conflict',False) or any(row['conflict'] for row in state['foreign']):return 'foreign_conflict'
            owned=state['ownership'];desired=state['desired'];observed=state['observed'];now=_aware(self.clock())
            wanted=sorted(set(desired['zone_ids'])&set(state['eligible_zone_ids'])) if desired['enabled'] else []
            zones={z['zone_id']:z for z in state['zones'] if z['version']==0};names=','.join(zones[n]['short_name'] for n in wanted)
            active=[e for e in owned['events'] if e['phase']=='active'];expired=[e for e in owned['events'] if e['phase']=='expired']
            correct=(len(active)==1 and bool(wanted) and active[0]['expected']['event_data']==names
                     and rule_bits(owned['baseline_raw'])==rule_bits(str(desired['bonus_percent']/100)))
            if active and not correct:
                e=active[0];self.repository.patch_event(e['event_id'],e['expected'],past_calendar(now,self.time_zone(),'end'),'expired')
                return 'expiring'
            if not self._fresh(state):
                # after apply, a booting zone or a process without its first probe is not a failure
                if runtime['phase'] in ('applied','off','inactive_era'):return 'await_observation'
                return self._await(state,'await_observation')
            if expired:
                # Every loaded instance is probed; none may remain hot before
                # retiring an expired owned event. Unowned sources already block.
                if observed['zone_ids']:return self._await(state,'await_clear')
                e=expired[0];self.repository.patch_event(e['event_id'],e['expected'],{'deleted_at':now.strftime('%Y-%m-%d %H:%M:%S.%f')},'retired')
                return 'retiring'
            if not desired['enabled']:
                if observed['zone_ids']:return 'foreign_conflict'
                if runtime['restoring_rules'] is not None:
                    self.repository.acknowledge_rule_restore(operation,observed,now=now,default_ruleset=owned['default_ruleset'])
                    self._complete(state,'off')
                    return 'restored'
                if owned['rules']:
                    self.repository.restore_rules(operation)
                    return self._reload(operation)
                return self._complete(state,'off')
            if not wanted:
                if observed['zone_ids']:return self._await(state,'await_clear')
                return self._complete(state,'inactive_era')
            if any(rule_bits(p['raw_value'])!=rule_bits(str(desired['bonus_percent']/100)) for p in observed['raw_rules']):
                self.repository.write_rules(operation,[owned['default_ruleset']],desired['bonus_percent'],baselines={owned['default_ruleset']:owned['baseline_raw']})
                return self._reload(operation)
            if not active:
                if observed['zone_ids']:return 'foreign_conflict'
                values=activation([zones[n] for n in wanted],now,self.time_zone());values['description']='Parallax manual hot zones '+operation
                self.repository.create_event(operation,values)
                return 'activating'
            pending=[n for n in wanted if n in observed.get('pending_zone_ids',[])]
            running=[n for n in wanted if n not in pending]
            if observed['zone_ids']!=running:
                if runtime['phase']=='applied' and set(observed['zone_ids'])<set(running):return self._stale(state,running)
                return self._await(state,'await_observation')
            return self._complete(state,'applied',pending)
