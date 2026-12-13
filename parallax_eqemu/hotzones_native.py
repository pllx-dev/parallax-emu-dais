"""Read-only native SQL/process projection for one root-bound installation."""
from datetime import datetime,timezone
from decimal import Decimal
from parallax_eqemu.hotzones_engine import observe,rule_bits,_instant
from parallax_eqemu.hotzones_projection import catalog
from parallax_eqemu.hotzones_db import ATOMIC_TABLES
from parallax_eqemu.hotzones_backend import Refused


class NativeState:
    def __init__(self,repository,config,census,*,allowed_host,package,observer_ready,clock=None):
        self.repository,self.sql,self.config=repository,repository.sql,config
        self.census,self.allowed_host,self.package,self.observer_ready=census,allowed_host,package,observer_ready
        self.clock=clock or (lambda:datetime.now(timezone.utc))

    def instance_version(self,number):
        rows=self.sql.execute("SELECT JSON_OBJECT('zone_id',zone,'version',version) FROM instance_list WHERE id=?",(number,))
        return rows[0] if len(rows)==1 else None

    def __call__(self):
        desired=self.repository.desired();runtime=self.repository.runtime();now=self.clock()
        if runtime['install_id']!=self.config['install_id']:raise ValueError('root binding/install mismatch')
        server=self.sql.execute("SELECT JSON_OBJECT('era',era,'buttons',COALESCE(dais_buttons,0)) FROM parallax_server WHERE id=1")
        if len(server)!=1:raise ValueError('missing install record')
        era=server[0]['era'];buttons=server[0]['buttons']==1
        zones=self.sql.execute("SELECT JSON_OBJECT('zone_id',zoneidnumber,'version',version,'short_name',short_name,'long_name',long_name,'expansion',expansion,'min_expansion',min_expansion,'max_expansion',max_expansion,'content_flags',COALESCE(content_flags,''),'content_flags_disabled',COALESCE(content_flags_disabled,''),'hotzone',hotzone) FROM zone ORDER BY zoneidnumber,version")
        flags={r['name']:r['enabled']==1 for r in self.sql.execute("SELECT JSON_OBJECT('name',flag_name,'enabled',enabled) FROM content_flags")}
        eligible,_=catalog(zones,flags,era,desired['zone_ids']);names={z['short_name']:z['zone_id'] for z in eligible}
        selected=sorted(set(desired['zone_ids'])&set(names.values())) if desired['enabled'] else []
        default=self.sql.execute("SELECT JSON_ARRAY(ruleset_id) FROM rule_sets WHERE BINARY name=BINARY ?",('default',))
        if len(default)!=1 or type(default[0][0]) is not int or default[0][0]<0:raise ValueError('ambiguous native default ruleset')
        default=default[0][0]
        events=self.repository.owned_events();rules=self.repository.owned_rules();owned_rules={r['ruleset_id']:r for r in rules}
        probes=self.sql.execute("SELECT JSON_ARRAY(value) FROM data_buckets WHERE `key` LIKE ? ESCAPE '=' AND expires>? AND account_id=0 AND character_id=0 AND npc_id=0 AND bot_id=0 AND zone_id=0 AND instance_id=0",('parallax=_hz=_probe=_'+runtime['install_id']+'=_%',int(now.timestamp())))
        after=max(_instant(t) for t in (runtime['observation_after_utc'],runtime['started_at_utc'],'1970-01-01T00:00:00Z') if t)
        # The census is captured after the reads above; judge it against a clock reading taken after it, or its
        # age is negative and every real-clock read stays unknown (readiness r1 on .74, 29 Nov).
        census=self.census.capture()
        observed=observe(census,[r[0] for r in probes],now=self.clock(),after=after,selected_zone_ids=selected)
        # A memory-only flag has no database row to claim as a source. Only
        # actual hot flags covered by our retained event ledger are owned.
        all_names={z['short_name']:z['zone_id'] for z in zones if z['version']==0}
        covered={all_names[n] for e in events if e['phase'] in ('active','expired')
                 for n in e['expected']['event_data'].split(',') if n in all_names}
        native_conflict=observed['state']=='observed' and bool(set(observed['zone_ids'])-covered)
        foreign=[]
        for z in zones:
            if z['hotzone']:
                foreign.append(dict(kind='persistent_zone',zone_id=z['zone_id'],version=z['version'],hotzone=True,conflict=True,reason='unowned_persistent_hotzone',description='Existing persistent database hot-zone flag'))
        ledger={e['event_id']:e for e in events}
        for event in self.sql.execute("SELECT JSON_OBJECT('id',id,'event_type',event_type,'event_data',event_data,'description',description) FROM server_scheduled_events WHERE deleted_at IS NULL AND event_type IN ('hot_zone_activate','rule_change','content_flag_change') ORDER BY id"):
            record=ledger.get(event['id'])
            if record is not None and self.repository.row('server_scheduled_events',{'id':event['id']})==record['expected']:continue
            numbers=sorted({names[n] for n in (event['event_data'] or '').split(',') if n in names})
            foreign.append(dict(kind='scheduler_event',id=event['id'],event_type=event['event_type'],zone_ids=numbers,conflict=True,reason='foreign_owned_event' if record else 'unowned_scheduler_event',description='External managed scheduler event'))
        native=self.sql.execute("SELECT JSON_OBJECT('ruleset_id',ruleset_id,'rule_value',rule_value) FROM rule_values WHERE rule_name=? ORDER BY ruleset_id",('Zone:HotZoneBonus',))
        current=self.repository.row('rule_values',{'ruleset_id':default,'rule_name':'Zone:HotZoneBonus'})
        baseline=current['rule_value'] if current else '0.75'
        for record in native:
            number=record['ruleset_id'];owned=owned_rules.get(number)
            edited=owned is not None and self.repository.row('rule_values',{'ruleset_id':number,'rule_name':'Zone:HotZoneBonus'})!=owned['expected']
            if number!=default or edited:
                foreign.append(dict(kind='rule_value',ruleset_id=number,rule_name='Zone:HotZoneBonus',rule_value=record['rule_value'],conflict=True,reason='foreign_rule_edit' if edited else 'non_default_rule_override',description='External or modified native HotZoneBonus rule'))
        if default in owned_rules and current is None:
            foreign.append(dict(kind='rule_value',ruleset_id=default,rule_name='Zone:HotZoneBonus',rule_value='',conflict=True,reason='foreign_rule_edit',description='Owned native rule was removed'))
        if observed['state']=='observed' and any(rule_bits(p['raw_value'])!=rule_bits(baseline) for p in observed['raw_rules']):
            foreign.append(dict(kind='rule_value',ruleset_id=default,rule_name='Zone:HotZoneBonus',rule_value=baseline,conflict=True,reason='native_rule_mismatch',description='Native memory differs from the default rule baseline'))
        original=owned_rules.get(default,{}).get('original_effective',baseline)
        percent=Decimal(original)*100;original_percent=int(percent) if percent==percent.to_integral_value() and 0<=percent<=200 else None
        ownership=dict(events=events,rules=rules,default_ruleset=default,baseline_raw=baseline,original_bonus_percent=original_percent)
        ready=self.config['write_capability'] is True and self.observer_ready() is True
        if ready:
            try:self.repository._require_transactions(ATOMIC_TABLES)
            except Refused:ready=False
        return dict(native_conflict=native_conflict,eligible_zone_ids=[z['zone_id'] for z in eligible],install_id=runtime['install_id'],package=self.package(),desired=desired,runtime=runtime,zones=zones,flags=flags,era=era,observed=observed,foreign=foreign,ownership=ownership,buttons=buttons,
                    capability=ready,allowed_host=self.allowed_host() is True,
                    busy=runtime['phase'] not in ('off','applied','inactive_era','failed'))
