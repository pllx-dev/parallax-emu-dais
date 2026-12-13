"""Manual planning and preview ownership; adapters must supply authoritative guards.

This module installs no capability and performs no game/database writes. The token
ledger is private server state. Engine transitions are immutable commands for the
future guarded executor, never inferred from a database hotzone flag.
"""
from contextlib import contextmanager
import copy
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
from parallax_eqemu import hotzones_contract as wire


class Refused(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError('an aware instant is required')
    return value.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def fingerprint(context):
    if not context.get('install_id') or not context.get('package'):
        raise ValueError('stable install/package binding is required')
    material = copy.deepcopy(context)
    projection = material['read']
    projection.pop('observed_at_utc', None)
    projection['effective'].pop('observed_at_utc', None)
    return hashlib.sha256(json.dumps(material, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _catalog(projection):
    result = {}
    for zone in projection['eligible_zones']:
        number = zone['zone_id']
        if number in result or zone['version'] != 0:
            raise Refused('invalid_zone')
        result[number] = zone
    for zone in projection['unavailable_selected_zones']:
        if zone['zone_id'] not in result:
            result[zone['zone_id']] = dict(zone, eligible=False)
    return result


def preview(context, request, now, token):
    try:
        request = wire.decode_request(request)
    except ValueError as error:
        raise Refused('invalid_request') from error
    current = context['read']
    if any(source['conflict'] for source in current['foreign_sources']):
        raise Refused('foreign_conflict')
    zones = _catalog(current)
    for number in request['zone_ids']:
        if number not in zones:
            raise Refused('invalid_zone')
        if request['enabled'] and not zones[number]['eligible']:
            raise Refused('ineligible_zone')
    wanted = set(request['zone_ids']) if request['enabled'] else set()
    active = set(current['effective']['zone_ids'])
    affected = []
    for number in sorted(wanted | active):
        if number not in zones:
            raise Refused('invalid_zone')
        zone = zones[number]
        affected.append(dict({k:zone[k] for k in ('zone_id','version','short_name','long_name')},
                             action='activate' if number in wanted else 'deactivate'))
    before = current['desired']
    changes = [{'kind':'enabled','before':current['enabled'],'after':request['enabled']},
               {'kind':'zone_ids','before':before['zone_ids'],'after':request['zone_ids'],
                'added':sorted(set(request['zone_ids']) - set(before['zone_ids'])),
                'removed':sorted(set(before['zone_ids']) - set(request['zone_ids']))},
               {'kind':'bonus_percent','before':before['bonus_percent'],'after':request['bonus_percent']}]
    target_bonus = request['bonus_percent'] if request['enabled'] else context['ownership']['original_bonus_percent']
    reply = dict(format=1, result='preview', request=request, revision=current['revision'],
                 fingerprint=fingerprint(context), changes=changes, affected_zones=affected,
                 refresh=dict(engine_scheduler=True, rules_reload=target_bonus != current['effective']['bonus_percent'],
                              zone_repopulation=False, zone_restart=False, game_restart=False, settle_timeout_seconds=180),
                 warnings=[], conflicts=[], preview_token=token, created_at_utc=utc(now),
                 expires_at_utc=utc(now + timedelta(seconds=300)))
    return wire.validate_reply('preview', reply)


class TokenStore:
    """Atomic, private, single-use ledger; tokens bind host/package/era/context.

    The supplied context MUST contain a stable install/host identity as well as
    its package, read projection and owned row fingerprints. The root adapter
    holds the common power lock around its recheck, consume and apply sequence.
    """
    def __init__(self, path, *, owner_uid=0):
        self.path, self.owner_uid = Path(path).absolute(), owner_uid

    def _open(self, path, flags):
        try:
            fd = os.open(path, flags | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise ValueError('preview ledger is unavailable') from error
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != self.owner_uid or info.st_mode & 0o077:
            os.close(fd)
            raise ValueError('preview ledger ownership is unsafe')
        return fd

    @contextmanager
    def _locked(self):
        parent = self.path.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = parent.stat()
        if parent.resolve() != parent or info.st_uid != self.owner_uid or info.st_mode & 0o077:
            raise ValueError('preview directory ownership is unsafe')
        fd = self._open(str(self.path) + '.lock', os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _read(self):
        try:
            fd = self._open(self.path, os.O_RDONLY)
        except ValueError:
            if not self.path.exists() and not self.path.is_symlink():
                return {}
            raise
        with os.fdopen(fd) as handle:
            result = json.load(handle)
        if not isinstance(result, dict):
            raise ValueError('preview ledger has an invalid format')
        return result

    def _save(self, value):
        fd, name = tempfile.mkstemp(prefix='.hotzones-preview-', dir=self.path.parent)
        try:
            with os.fdopen(fd, 'w') as handle:
                json.dump(value, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def issue(self, context, request, now):
        canonical = wire.decode_request(request)
        token = secrets.token_hex(8)
        # Validate before issuing a token, including era and foreign-source policy.
        plan = preview(context, canonical, now, token)
        key = hashlib.sha256(token.encode()).hexdigest()
        with self._locked():
            entries = {k:v for k,v in self._read().items() if v['expires_at_utc'] > utc(now)}
            if len(entries) >= 256 or key in entries:
                raise Refused('operation_busy')
            entries[key] = dict(fingerprint=plan['fingerprint'], request=canonical,
                                created_at_utc=plan['created_at_utc'], expires_at_utc=plan['expires_at_utc'])
            self._save(entries)
        return token

    def consume(self, token, context, request, now):
        if not isinstance(token, str) or len(token) != 16 or any(c not in '0123456789abcdef' for c in token):
            raise Refused('stale_preview')
        canonical = wire.decode_request(request)
        key = hashlib.sha256(token.encode()).hexdigest()
        with self._locked():
            entries = self._read()
            entry = entries.pop(key, None)
            # Consume even on changed/expired state. A mutation is never retried.
            self._save(entries)
        if (entry is None or not entry['created_at_utc'] <= utc(now) < entry['expires_at_utc']
                or entry['request'] != canonical or entry['fingerprint'] != fingerprint(context)):
            raise Refused('stale_preview')
        return canonical


def transition(desired, owned, observed, *, now):
    """One next safe command; old scheduler payloads are never changed in place."""
    desired = wire.decode_request(dict(format=1, mode='manual', **desired))
    wanted = set(desired['zone_ids']) if desired['enabled'] else set()
    events = owned['events']
    active = [e for e in events if not e['expired']]
    old = [e for e in events if e['expired']]
    correct = len(active) == 1 and set(active[0]['zone_ids']) == wanted and desired['enabled'] and owned['rule_percent'] == desired['bonus_percent']
    if active and not correct:
        return {'phase':'expire', 'expire_ids':sorted(e['id'] for e in active)}
    try:
        if not isinstance(observed.get('at_utc'), str):
            raise ValueError('missing engine observation')
        instant = datetime.fromisoformat(observed['at_utc'].replace('Z', '+00:00'))
        age = (now - instant).total_seconds()
        after = datetime.fromisoformat(owned.get('observation_after_utc', '1970-01-01T00:00:00Z').replace('Z', '+00:00'))
        fresh = observed['source'] == 'engine_probe' and instant >= after and 0 <= age <= 180
    except (KeyError, TypeError, ValueError):
        fresh = False
    if not fresh:
        return {'phase':'await_observation'}
    observed_zones = set(observed['zone_ids'])
    if old:
        if observed_zones & {z for e in old for z in e['zone_ids']}:
            return {'phase':'await_clear'}
        return {'phase':'retire', 'retire_ids':sorted(e['id'] for e in old)}
    if observed['bonus_percent'] != owned['rule_percent']:
        if not desired['enabled'] and not observed_zones and observed['bonus_percent'] == owned['original_bonus_percent']:
            return {'phase':'applied'}
        if owned.get('rule_pending'):
            return {'phase':'await_observation'}
        raise Refused('foreign_conflict')
    if not desired['enabled']:
        if observed_zones:
            raise Refused('foreign_conflict')
        if observed['bonus_percent'] != owned['original_bonus_percent']:
            return {'phase':'restore_rule', 'bonus_percent':owned['original_bonus_percent']}
        return {'phase':'applied'}
    if owned['rule_percent'] != desired['bonus_percent']:
        return {'phase':'set_rule', 'bonus_percent':desired['bonus_percent']}
    if not active:
        if observed_zones:
            raise Refused('foreign_conflict')
        return {'phase':'activate', 'zone_ids':sorted(wanted)}
    if observed_zones != wanted:
        return {'phase':'await_observation'}
    return {'phase':'applied'}


def guard_problem(*, role, buttons, capability, allowed_host, players, busy):
    """Authoritative adapter values only; user/receipt metadata grants no role."""
    if role != 'admin':
        return 'admin_required'
    if capability is not True or allowed_host is not True:
        return 'feature_unavailable'
    if buttons is not True:
        return 'buttons_off'
    if type(players) is not int or players < 0:
        return 'players_unknown'
    if players != 0:
        return 'players_online'
    if busy is not False:
        return 'operation_busy'
    return None


class Controller:
    """Guarded protocol core; no production adapter/capability is installed yet.

    Provider.exclusive is the common power/era lock, authorize re-reads real admin
    authorization, buttons, allowed host, player count and any pending operation.
    begin must durably persist a typed receipt before apply can mutate anything.
    apply records desired state/ownership and queues or advances the native state
    machine; snapshot exposes actual engine observations separately from intent.
    """
    def __init__(self, provider, store, *, clock=None):
        self.provider, self.store = provider, store
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def read(self):
        return wire.validate_reply('read', self.provider.snapshot()['read'])

    def preview(self, request):
        try:request=wire.decode_request(request)
        except ValueError:raise Refused('invalid_request') from None
        with self.provider.exclusive():
            problem = self.provider.authorize(request)
            if problem:
                raise Refused(problem)
            context = self.provider.snapshot()
            now = self.clock()
            token = self.store.issue(context, request, now)
            return preview(context, request, now, token)

    def _reply(self, request, result, code, operation, context, message):
        public = context['read'] if context is not None else {
            'revision':0, 'effective':{'zone_ids':[], 'bonus_percent':None,
                'state':'unknown', 'observed_at_utc':None, 'observation_source':None}}
        return wire.validate_reply('confirm', dict(format=1, result=result, code=code,
            operation_id=operation, revision=public['revision'], request=request,
            effective=public['effective'], message=message))

    def _observed_applied(self, request, context, started):
        effective = context['read']['effective']
        wanted = request['zone_ids'] if request['enabled'] else []
        expected_state = 'active' if request['enabled'] else 'off'
        if (effective['zone_ids'] != wanted or effective['state'] != expected_state
                or effective['observation_source'] != 'engine_probe'
                or not effective['observed_at_utc']):
            return False
        instant = datetime.fromisoformat(effective['observed_at_utc'].replace('Z', '+00:00'))
        age = (self.clock() - instant).total_seconds()
        return (instant >= started and 0 <= age <= 180 and
                (not request['enabled'] or effective['bonus_percent'] == request['bonus_percent']))

    def confirm(self, request, token):
        try:
            request = wire.decode_request(request)
        except ValueError as error:
            raise Refused('invalid_request') from error
        context, operation = None, None
        with self.provider.exclusive():
            try:
                problem = self.provider.authorize(request)
                context = self.provider.snapshot()
                if problem:
                    raise Refused(problem)
                started = self.clock()
                self.store.consume(token, context, request, started)
                plan = preview(context, request, started, token)
                operation = self.provider.begin(request, plan)
                if not isinstance(operation, str) or not operation:
                    raise ValueError('operation receipt was not persisted')
                result = self.provider.apply(operation, request)
                if result == 'applying':
                    # stage() committed revision + 1 under the lease. The worker
                    # cannot observe it until we release that lease. Never use a
                    # pre-change sample as evidence or wait for a second census.
                    context = {'read': {'revision': plan['revision'] + 1, 'effective': {
                        'state': 'applying', 'zone_ids': [], 'bonus_percent': None,
                        'observed_at_utc': None, 'observation_source': None}}}
                elif result == 'applied':
                    context = self.provider.snapshot()
                else:
                    raise ValueError('invalid application state')
                if result == 'applied' and not self._observed_applied(request, context, started):
                    raise ValueError('actual engine observation does not establish success')
                reply = self._reply(request, result, None, operation, context,
                    'Applying hot zones. Engine observation can take several minutes.' if result == 'applying' else 'Engine observation confirms the requested state.')
            except Refused as error:
                reply = self._reply(request, 'refused', error.code, operation, context,
                                    'Request refused; refresh the preview before retrying.')
            except (OSError, ValueError, RuntimeError):
                reply = self._reply(request, 'failed', 'apply_failed', operation, context,
                                    'Operation failed; inspect its receipt before another change.')
            try:
                self.provider.finish(reply)
            except (OSError, ValueError, RuntimeError):
                reply = self._reply(request, 'failed', 'apply_failed', operation, context,
                                    'Operation journal incomplete; inspect the retained operation state.')
            return reply
