"""Native scheduler payloads and conservative observations of actual zone memory.

The provider must supply a fresh world census and buckets from our installed
probe hook. Database zone.hotzone and desired settings are never observations.
"""
from datetime import datetime,timedelta,timezone
from decimal import Decimal,InvalidOperation
import math
import re
import struct
from zoneinfo import ZoneInfo


def _aware(value):
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('an aware timestamp is required')
    return value.astimezone(timezone.utc)


def past_calendar(now,zone,suffix):
    """Yesterday at12:01 avoids native zero-as-current fields and DST folds."""
    if suffix not in ('start','end'):
        raise ValueError('invalid calendar side')
    day=_aware(now).astimezone(ZoneInfo(zone)).date()-timedelta(days=1)
    return {name+'_'+suffix:value for name,value in
            (('year',day.year),('month',day.month),('day',day.day),('hour',12),('minute',1))}


def activation(zones,now,zone):
    if not isinstance(zones,list) or not zones:
        raise ValueError('activation requires selected zones')
    numbers=set();names=set();ordered=[]
    for entry in zones:
        number,name=entry.get('zone_id'),entry.get('short_name')
        if (type(number) is not int or number<=0 or number in numbers or not isinstance(name,str)
                or re.fullmatch('[a-z][a-z0-9_]*',name,re.ASCII) is None or name in names):
            raise ValueError('invalid selected native zone')
        numbers.add(number);names.add(name);ordered.append((number,name))
    return dict(past_calendar(now,zone,'start'),event_type='hot_zone_activate',
                event_data=','.join(name for _,name in sorted(ordered)))


def _instant(value):
    if not isinstance(value,str):raise ValueError('missing timestamp')
    return _aware(datetime.fromisoformat(value.replace('Z','+00:00')))


def rule_bits(value):
    """Native RuleR storage is float32; never round/clamp a saved original."""
    try:
        if not isinstance(value,str):raise ValueError('invalid rule value')
        number=float(Decimal(value))
        if not math.isfinite(number):raise ValueError('nonfinite rule value')
        bits=struct.pack('!f',number)
        if not math.isfinite(struct.unpack('!f',bits)[0]):raise ValueError('nonfinite native rule')
        return bits.hex()
    except (ValueError,OverflowError,InvalidOperation,struct.error):
        raise ValueError('invalid finite native rule value') from None


def _probe(value):
    if not isinstance(value,str) or len(value)>512:
        raise ValueError('invalid probe')
    parts=value.split('|')
    if len(parts)!=10 or parts[0]!='v1' or any(re.fullmatch('[0-9]+',v,re.ASCII) is None for v in parts[1:9]):
        raise ValueError('invalid probe')
    epoch,pid,tick,zone,instance,version,hot,ruleset=map(int,parts[1:9])
    bits=rule_bits(parts[9]);raw=Decimal(parts[9]);percent=raw*100
    if pid<=0 or tick<=0 or zone<=0 or hot not in (0,1):
        raise ValueError('unsupported engine state')
    return {'identity':(pid,tick,zone,instance,version),'at':datetime.fromtimestamp(epoch,timezone.utc),
            'zone':zone,'hot':hot,'ruleset':ruleset,'raw_value':parts[9],'bits':bits,
            'bonus_percent':int(percent) if percent==percent.to_integral_value() and 0<=percent<=200 else None}


def observe(census,probes,*,now,after,selected_zone_ids):
    """Unknown until every loaded instance and selected zone has fresh evidence.

    A selected but unloaded zone is pending (pending_zone_ids): it gets the flag
    from the native scheduler when it boots. A partial flag transition, a
    booting process, reused PID or missing observer never becomes applied.
    """
    unknown={'state':'unknown','source':None,'at_utc':None,'zone_ids':[],
             'bonus_percent':None,'rulesets':[],'raw_rules':[],'pending_zone_ids':[]}
    try:
        now,after=_aware(now),_aware(after)
        captured=_instant(census['at_utc'])
        if not 0<=(now-captured).total_seconds()<=15 or captured<after:
            return unknown
        processes=census['processes']
        if not isinstance(processes,list) or not processes or not isinstance(probes,list):
            return unknown
        parsed=[_probe(value) for value in probes]
        selected=set(selected_zone_ids)
        if any(type(number) is not int or number<=0 for number in selected):return unknown
        matched=[];identities=set();pids=set()
        for process in processes:
            fields=('pid','start_tick','zone_id','instance_id','version')
            if (not isinstance(process,dict) or any(type(process.get(key)) is not int for key in fields)
                    or process.get('booting') is not False):
                return unknown
            identity=tuple(process[key] for key in fields)
            if (identity[0]<=0 or identity[1]<=0 or identity[2]<=0 or min(identity[3:])<0
                    or identity in identities or identity[0] in pids):return unknown
            identities.add(identity);pids.add(identity[0])
            values=[value for value in parsed if value['identity']==identity]
            if len(values)!=1:return unknown
            value=values[0]
            if not 0<=(now-value['at']).total_seconds()<=180 or value['at']<after:return unknown
            matched.append(value)
        flags={}
        for value in matched:flags.setdefault(value['zone'],set()).add(value['hot'])
        bonuses={value['bonus_percent'] for value in matched}
        if len(bonuses)!=1 or any(len(value)!=1 for value in flags.values()):return unknown
        instant=min([captured]+[value['at'] for value in matched])
        return {'state':'observed','source':'engine_probe','at_utc':instant.isoformat().replace('+00:00','Z'),
                'zone_ids':sorted(zone for zone,values in flags.items() if values=={1}),
                'bonus_percent':bonuses.pop(),'rulesets':sorted({value['ruleset'] for value in matched}),
                'raw_rules':[dict(pid=value['identity'][0],start_tick=value['identity'][1],configured_ruleset=value['ruleset'],raw_value=value['raw_value'],bits=value['bits']) for value in matched],
                'pending_zone_ids':sorted(selected-{value['zone'] for value in matched})}
    except (ValueError,TypeError,KeyError,OverflowError,InvalidOperation):
        return unknown
