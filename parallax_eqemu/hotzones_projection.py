"""Manual catalog and public projection; database intent is never engine evidence."""
import re
from parallax_eqemu import hotzones_contract as wire
from parallax_eqemu.hotzones_backend import utc
from parallax_eqemu.hotzones_engine import _aware,_instant


def catalog(zones,flags,era,selected):
    if type(era) is not int or not 0<=era<=6:raise ValueError('invalid install era')
    known={};names=set();eligible=[];unavailable=[]
    for row in zones:
        if row['version']!=0:continue
        number,name=row['zone_id'],row['short_name']
        if (type(number) is not int or number<=0 or number in known or name in names
                or not isinstance(name,str) or re.fullmatch(r'[a-z][a-z0-9_]*',name,re.ASCII) is None):
            raise ValueError('ambiguous native zone identity')
        named={k:row[k] for k in ('zone_id','version','short_name','long_name')}
        reason=None
        if (row['expansion']>era or row['min_expansion']>era
                or (row['max_expansion']>=0 and row['max_expansion']<era)):
            reason='closed_era'
        elif (any(not flags.get(n,False) for n in row['content_flags'].split(',') if n)
              or any(flags.get(n,False) for n in row['content_flags_disabled'].split(',') if n)):
            reason='content_flag'
        known[number]=(named,reason,max(0,row['expansion'],row['min_expansion']));names.add(name)
        if reason is None:eligible.append(dict(named,eligible=True,reason=None))
    for number in selected:
        named,reason,required=known.get(number,({'zone_id':number,'version':0,'short_name':'zone_'+str(number),'long_name':'Unavailable zone '+str(number)},'unknown_zone',0))
        if reason:unavailable.append(dict(named,reason=reason,required_era=required,current_era=era))
    return sorted(eligible,key=lambda z:z['zone_id']),sorted(unavailable,key=lambda z:z['zone_id'])


def project(*,desired,runtime,zones,flags,era,observed,foreign,now,native_conflict=False):
    request=wire.decode_request({k:desired[k] for k in ('enabled','mode','zone_ids','bonus_percent')}|{'format':1})
    eligible,unavailable=catalog(zones,flags,era,request['zone_ids'])
    wanted=sorted(set(request['zone_ids'])&{z['zone_id'] for z in eligible}) if request['enabled'] else []
    try:
        age=(_aware(now)-_instant(observed['at_utc'])).total_seconds()
        fresh=(observed['state']=='observed' and observed['source']=='engine_probe' and 0<=age<=180)
    except (ValueError,KeyError,TypeError):fresh=False
    state='unknown';numbers=[];bonus=None;at=None;source=None
    if fresh:
        numbers=observed['zone_ids'];bonus=observed['bonus_percent'];at=observed['at_utc'];source='engine_probe'
        state='applying'
        if request['enabled'] and not wanted and not numbers:state='inactive_era'
        elif (request['enabled'] and numbers==[n for n in wanted if n not in observed.get('pending_zone_ids',[])]
              and (numbers or wanted) and bonus==request['bonus_percent']):
            state='active'
        elif not request['enabled'] and not numbers and runtime['phase']=='off':state='off'
    if runtime['phase'] in ('queued', 'rule_reload_pending'):
        state='applying'
    if native_conflict or any(row['conflict'] for row in foreign):state='conflict'
    elif runtime['phase']=='failed':state='failed'
    result=dict(format=1,capability='hotzones_manual',enabled=request['enabled'],mode='manual',era=era,revision=desired['revision'],
        desired={'zone_ids':request['zone_ids'],'bonus_percent':request['bonus_percent']},
        effective=dict(zone_ids=numbers,bonus_percent=bonus,state=state,observed_at_utc=at,observation_source=source),
        eligible_zones=eligible,unavailable_selected_zones=unavailable,foreign_sources=foreign,last_result=runtime['last_result'],
        next_change_at_utc=None,rotation_supported=False,policy=dict(wire.POLICY),observed_at_utc=utc(now))
    return wire.validate_reply('read',result)


def read_projection(state, now):
    return project(**{k:state[k] for k in ('desired','runtime','zones','flags','era','observed','foreign')},native_conflict=state.get('native_conflict',False),now=now)
