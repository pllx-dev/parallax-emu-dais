"""Versioned wire codec for manual hot zones; no host/database side effects."""
from datetime import datetime
import re

CODES = {'admin_required','feature_unavailable','buttons_off','players_online','players_unknown',
         'operation_busy','invalid_request','invalid_zone','ineligible_zone','invalid_bonus',
         'foreign_conflict','stale_preview','apply_failed'}
STATES = {'off','applying','active','inactive_era','conflict','failed','unknown'}
POLICY = {'write_role':'admin','requires_zero_players':True,'requires_content_buttons':True,
          'bonus_min':0,'bonus_max':200,'bonus_step':1}


def _require(condition):
    if not condition:
        raise ValueError('invalid manual hot-zones v1 contract')


def _text(value):
    _require(isinstance(value,str) and bool(value))


def _boolean(value):
    _require(type(value) is bool)


def _integer(value, low=0, high=2**32-1):
    _require(type(value) is int and low<=value<=high)


def _percent(value):
    _integer(value,0,200)


def _utc(value):
    _text(value)
    _require(value.endswith('Z'))
    try:
        parsed=datetime.fromisoformat(value[:-1]+'+00:00')
    except ValueError:
        raise ValueError('invalid UTC contract instant') from None
    _require(parsed.utcoffset().total_seconds()==0)


def _object(value, schema):
    _require(isinstance(value,dict) and set(value)==set(schema))
    for key,check in schema.items():check(value[key])


def _nullable(check):
    def validate(value):
        if value is not None:check(value)
    return validate


def _enum(choices):
    def validate(value):
        _require(isinstance(value,str) and value in choices)
    return validate


def _array(check):
    def validate(value):
        _require(isinstance(value,list))
        for item in value:check(item)
    return validate


def _zone_ids(value):
    _array(lambda v:_integer(v,1))(value)
    _require(value==sorted(set(value)))


def decode_request(value):
    """Strict request boundary, canonicalized without allowing role/SQL fields."""
    _object(value,{'format':lambda v:_require(type(v) is int and v==1),'enabled':_boolean,
                   'mode':_enum({'manual'}),'zone_ids':_array(lambda v:_integer(v,1)),
                   'bonus_percent':_percent})
    _require(len(value['zone_ids'])==len(set(value['zone_ids'])))
    _require(not value['enabled'] or bool(value['zone_ids']))
    return dict(value,zone_ids=sorted(value['zone_ids']))


def _canonical_request(value):
    _require(decode_request(value)==value)


def _effective(value):
    _object(value,{'zone_ids':_zone_ids,'bonus_percent':_nullable(_percent),'state':_enum(STATES),
                   'observed_at_utc':_nullable(_utc),'observation_source':_nullable(_text)})
    if value['state']=='active':
        # zone_ids may be empty: a chosen zone that is not running yet is active from its boot (2026-11-30)
        _require(value['bonus_percent'] is not None and
                 value['observed_at_utc'] is not None and value['observation_source'] is not None)


def _named_zone(value, extras):
    _object(value,dict({'zone_id':lambda v:_integer(v,1),'version':_integer,
                        'short_name':_text,'long_name':_text},**extras))


def _notice(value):
    _object(value,{'code':_text,'message':_text,'zone_ids':_zone_ids})


def _change(value):
    _require(isinstance(value,dict) and 'kind' in value)
    kind=value['kind']
    if kind=='zone_ids':
        _object(value,{'kind':_enum({'zone_ids'}),'before':_zone_ids,'after':_zone_ids,
                       'added':_zone_ids,'removed':_zone_ids})
        _require(value['added']==sorted(set(value['after'])-set(value['before'])))
        _require(value['removed']==sorted(set(value['before'])-set(value['after'])))
    else:
        _require(kind in ('enabled','bonus_percent'))
        check=_boolean if kind=='enabled' else _percent
        _object(value,{'kind':_enum({kind}),'before':check,'after':check})


def _foreign(value):
    _require(isinstance(value,dict) and 'kind' in value)
    common={'kind':_enum({'scheduler_event','rule_value','persistent_zone'}),
            'conflict':_boolean,'reason':_text,'description':_text}
    variants={'scheduler_event':{'id':lambda v:_integer(v,1),'event_type':_text,'zone_ids':_zone_ids},
              'rule_value':{'ruleset_id':_integer,'rule_name':_text,'rule_value':_text},
              'persistent_zone':{'zone_id':lambda v:_integer(v,1),'version':_integer,'hotzone':_boolean}}
    _require(isinstance(value['kind'],str) and value['kind'] in variants)
    _object(value,dict(common,**variants[value['kind']]))


def _last_result(value):
    _object(value,{'operation_id':_nullable(_text),'result':_enum({'applying','applied','refused','failed'}),
                   'code':_nullable(_enum(CODES)),'at_utc':_utc,'message':_text})


def _policy(value):
    _object(value,{'write_role':_enum({'admin'}),'requires_zero_players':_boolean,
                   'requires_content_buttons':_boolean,'bonus_min':_percent,'bonus_max':_percent,'bonus_step':_integer})
    _require(value==POLICY)


def validate_reply(kind, value):
    """Validate complete normative envelopes; never infer engine success from intent."""
    schemas={
      'preview':{'format':_integer,'result':_enum({'preview'}),'request':_canonical_request,
        'revision':_integer,'fingerprint':_text,'changes':_array(_change),
        'affected_zones':_array(lambda v:_named_zone(v,{'action':_enum({'activate','deactivate','unchanged'})})),
        'refresh':lambda v:_object(v,{'engine_scheduler':_boolean,'rules_reload':_boolean,
          'zone_repopulation':_boolean,'zone_restart':lambda x:_require(x is False),
          'game_restart':lambda x:_require(x is False),'settle_timeout_seconds':lambda x:_integer(x,1)}),
        'warnings':_array(_notice),'conflicts':_array(_notice),'preview_token':_text,
        'created_at_utc':_utc,'expires_at_utc':_utc},
      'confirm':{'format':_integer,'result':_enum({'applying','applied','refused','failed'}),
        'code':_nullable(_enum(CODES)),'operation_id':_nullable(_text),'revision':_integer,
        'request':_canonical_request,'effective':_effective,'message':_text},
      'read':{'format':_integer,'capability':_enum({'hotzones_manual'}),'enabled':_boolean,
        'mode':_enum({'manual'}),'era':lambda v:_integer(v,0,6),'revision':_integer,
        'desired':lambda v:_object(v,{'zone_ids':_zone_ids,'bonus_percent':_percent}),
        'effective':_effective,'eligible_zones':_array(lambda v:_named_zone(v,{'eligible':_boolean,'reason':_nullable(_text)})),
        'unavailable_selected_zones':_array(lambda v:_named_zone(v,{'reason':_text,'required_era':_integer,'current_era':lambda x:_integer(x,0,6)})),
        'foreign_sources':_array(_foreign),'last_result':_nullable(_last_result),
        'next_change_at_utc':lambda v:_require(v is None),'rotation_supported':lambda v:_require(v is False),
        'policy':_policy,'observed_at_utc':_utc}}
    _require(kind in schemas)
    _object(value,schemas[kind]);_require(value['format']==1)
    if kind=='preview':
        _require(re.fullmatch('[a-f0-9]{64}',value['fingerprint']) is not None)
        _require(re.fullmatch('[a-f0-9]{16}',value['preview_token']) is not None)
        start=datetime.fromisoformat(value['created_at_utc'].replace('Z','+00:00'))
        end=datetime.fromisoformat(value['expires_at_utc'].replace('Z','+00:00'))
        _require((end-start).total_seconds()==300)
        changes={row['kind']:row for row in value['changes']}
        _require(len(changes)==len(value['changes']) and set(changes)=={'enabled','zone_ids','bonus_percent'})
        for field in changes:
            _require(changes[field]['after']==value['request'][field])
    if kind=='confirm':
        ok=value['result'] in ('applying','applied')
        _require((value['code'] is None) if ok else value['code'] in CODES)
        if value['result']=='applied':_require(value['effective']['state'] in ('active','off','inactive_era'))
    return value
