"""Prepared SQL, revision CAS and exact event ownership for manual hot zones."""
from decimal import Decimal
import json
import re
import secrets
import subprocess
from parallax_eqemu import hotzones_contract as wire, sqlbind
from parallax_eqemu.hotzones_backend import Refused
from parallax_eqemu.hotzones_engine import rule_bits, _aware, _instant

ATOMIC_TABLES=('parallax_server','parallax_hotzones_config','parallax_hotzones_runtime','parallax_hotzones_operations','parallax_hotzones_rules','parallax_hotzones_events','parallax_operation_log','rule_values','server_scheduled_events')

SCHEMA = '''
ALTER TABLE parallax_server ADD COLUMN IF NOT EXISTS hotzones TINYINT NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS parallax_hotzones_config (
 id TINYINT PRIMARY KEY, mode VARCHAR(16) NOT NULL DEFAULT 'manual', zone_ids JSON NOT NULL,
 bonus_percent INT NOT NULL DEFAULT 75, revision BIGINT NOT NULL DEFAULT 0
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_hotzones_runtime (
 id TINYINT PRIMARY KEY, install_id CHAR(32) NOT NULL,
 operation_id VARCHAR(64) NULL, phase VARCHAR(32) NOT NULL DEFAULT 'off',
 observation_after_utc DATETIME(6) NULL,
 effective_json JSON NULL, last_result_json JSON NULL, restoring_rules_json JSON NULL
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_hotzones_operations (
 operation_id VARCHAR(64) PRIMARY KEY, revision BIGINT NOT NULL, request_json JSON NOT NULL,
 actor VARCHAR(128) NOT NULL, started_utc DATETIME(6) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS parallax_hotzones_rules (
 ruleset_id INT PRIMARY KEY, original_json JSON NULL, expected_json JSON NOT NULL, original_effective VARCHAR(128) NULL
) ENGINE=InnoDB;
ALTER TABLE parallax_hotzones_rules ADD COLUMN IF NOT EXISTS original_effective VARCHAR(128) NULL;
CREATE TABLE IF NOT EXISTS parallax_hotzones_events (
 event_id BIGINT PRIMARY KEY, operation_id VARCHAR(64) NOT NULL,
 phase VARCHAR(16) NOT NULL, expected_json JSON NOT NULL
) ENGINE=InnoDB;
'''


class DatabaseUnavailable(RuntimeError):
    def __init__(self, message='database operation failed (private details withheld)', *, reason='operation'):
        self.reason=reason
        super().__init__(message)


def identifier(value):
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9_]+',value,re.ASCII) is None:
        raise ValueError('unsupported database identifier')
    return '`' + value + '`'


class SQL:
    def __init__(self, database, *, socket=None, runner=subprocess.run):
        identifier(database)
        self.database, self.runner = database, runner
        self.command = ['mysql']
        if socket is None:self.command.append('--protocol=socket')
        if socket is not None:
            if not isinstance(socket, str) or not socket.startswith('/') or '\x00' in socket:
                raise ValueError('invalid local database socket')
            self.command += ['--no-defaults','--protocol=socket','--socket=' + socket,'-u','root']
        self.command += ['--batch','--skip-column-names','--raw','--skip-reconnect',
                         '--default-character-set=utf8mb4', database]

    def raw(self, source):
        # Only bootstrap constants use raw SQL; all operation values are bound.
        try:
            result = self.runner(self.command, input="SET NAMES utf8mb4; SET time_zone = '+00:00';\n" + source,
                                 capture_output=True, text=True, timeout=30, check=False)
            if result.returncode:
                raise DatabaseUnavailable(reason='command_failed')
            return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        except subprocess.TimeoutExpired:
            raise DatabaseUnavailable(reason='timeout') from None
        except OSError:
            raise DatabaseUnavailable(reason='unavailable') from None
        except subprocess.SubprocessError:
            raise DatabaseUnavailable(reason='transport') from None
        except ValueError:
            raise DatabaseUnavailable(reason='invalid_response') from None

    def execute(self, statement, parameters=()):
        return self.raw(sqlbind.bind(statement, parameters))

    def transaction(self, statements):
        source = ['START TRANSACTION;',
                  'CREATE TEMPORARY TABLE hotzones_assert (valid TINYINT NOT NULL CHECK (valid = 1));']
        source += [sqlbind.bind(statement, parameters) for statement,parameters in statements]
        source += ['DROP TEMPORARY TABLE hotzones_assert;','COMMIT;']
        return self.raw('\n'.join(source))


class Repository:
    def __init__(self, sql):
        self.sql = sql

    def bootstrap(self,install_id=None):
        if install_id is not None and (not isinstance(install_id,str) or re.fullmatch('[0-9a-f]{32}',install_id) is None):raise ValueError('invalid install identity')
        from parallax_eqemu.hotzones_teek import SCHEMA as player_schema
        self.sql.raw(SCHEMA + player_schema)
        self.sql.execute('INSERT IGNORE INTO parallax_hotzones_config (id,zone_ids) VALUES (1,?)',('[]',))
        self.sql.execute('INSERT IGNORE INTO parallax_hotzones_runtime (id,install_id) VALUES (1,?)',(install_id or secrets.token_hex(16),))

    def publish_bulletin(self, state, now):
        from parallax_eqemu.hotzones_projection import read_projection
        from parallax_eqemu.hotzones_teek import publish, reconcile_spawn
        reconcile_spawn(self.sql)
        publish(self.sql, read_projection(state, now), now)

    def desired(self):
        rows = self.sql.execute("SELECT JSON_OBJECT('enabled',s.hotzones,'mode',c.mode,'zone_ids',JSON_EXTRACT(c.zone_ids,'$'),'bonus_percent',c.bonus_percent,'revision',c.revision) FROM parallax_hotzones_config c JOIN parallax_server s ON s.id=c.id WHERE c.id=1")
        if len(rows) != 1 or type(rows[0].get('enabled')) is not int or rows[0]['enabled'] not in (0,1):
            raise DatabaseUnavailable('missing or invalid hot-zone settings')
        value = rows[0]
        canonical = wire.decode_request(dict(format=1,enabled=bool(value['enabled']),mode=value['mode'],
                                             zone_ids=value['zone_ids'],bonus_percent=value['bonus_percent']))
        return dict(canonical,revision=value['revision'])

    def stage(self, revision, request, operation):
        request = wire.decode_request(request)
        if type(revision) is not int or revision < 0:
            raise Refused('stale_preview')
        self._require_transactions(('parallax_server','parallax_hotzones_config','parallax_hotzones_runtime','parallax_hotzones_operations'))
        if self.desired()['revision'] != revision:
            raise Refused('stale_preview')
        receipt = self.sql.execute("SELECT JSON_ARRAY(actor) FROM parallax_operation_log WHERE operation_id=? AND feature='extras.hotzones' AND result='started' LIMIT 1",(operation,))
        used = self.sql.execute('SELECT JSON_ARRAY(operation_id) FROM parallax_hotzones_operations WHERE operation_id=?',(operation,))
        if len(receipt) != 1 or used:
            raise Refused('apply_failed')
        statements = [
            ('SELECT JSON_ARRAY(revision) FROM parallax_hotzones_config WHERE id=1 FOR UPDATE',()),
            ('INSERT INTO hotzones_assert SELECT EXISTS (SELECT 1 FROM parallax_hotzones_config WHERE id=1 AND revision=?)',(revision,)),
            ("INSERT INTO hotzones_assert SELECT EXISTS (SELECT 1 FROM parallax_operation_log WHERE operation_id=? AND feature='extras.hotzones' AND result='started')",(operation,)),
            ('INSERT INTO parallax_hotzones_operations (operation_id,revision,request_json,actor,started_utc) VALUES (?,?,?,?,UTC_TIMESTAMP(6))',
             (operation,revision+1,json.dumps(request,sort_keys=True),receipt[0][0])),
            ('UPDATE parallax_server SET hotzones=? WHERE id=1',(request['enabled'],)),
            ('UPDATE parallax_hotzones_config SET mode=?,zone_ids=?,bonus_percent=?,revision=revision+1 WHERE id=1',
             (request['mode'],json.dumps(request['zone_ids']),request['bonus_percent'])),
            ("UPDATE parallax_hotzones_runtime SET operation_id=?,phase='queued',observation_after_utc=NULL WHERE id=1",(operation,))]
        try:
            self.sql.transaction(statements)
        except DatabaseUnavailable:
            if self.desired()['revision'] != revision:
                raise Refused('stale_preview') from None
            raise

    def admin_user(self, number):
        if type(number) is not int or not 1 <= number <= 2**32-1:
            return None
        rows = self.sql.execute("SELECT JSON_OBJECT('id',id,'is_admin',is_admin,'deleted_at',deleted) FROM spire_users WHERE id=? AND deleted IS NULL",(number,))
        return rows[0] if len(rows) == 1 else None

    def _columns(self, table):
        if table not in ('server_scheduled_events','rule_values'):
            raise ValueError('table is not owned by hot zones')
        rows = self.sql.execute('SELECT JSON_ARRAY(COLUMN_NAME) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name=? ORDER BY COLUMN_NAME',(table,))
        columns = [row[0] for row in rows]
        if not columns:
            raise DatabaseUnavailable('missing native content table')
        for column in columns:identifier(column)
        return columns

    def _object(self, columns, alias='t'):
        return 'JSON_OBJECT(' + ','.join("'"+name+"',CONVERT("+alias+'.'+identifier(name)+' USING utf8mb4)' for name in columns) + ')'

    def row(self, table, key):
        columns = self._columns(table)
        if not key or not set(key) <= set(columns):
            raise ValueError('invalid row key')
        names = sorted(key)
        where = ' AND '.join('t.' + identifier(k) + ' <=> ?' for k in names)
        rows = self.sql.execute('SELECT '+self._object(columns)+' FROM '+identifier(table)+' t WHERE '+where,tuple(key[k] for k in names))
        if len(rows) > 1:
            raise DatabaseUnavailable('ambiguous native content key')
        return rows[0] if rows else None

    def owned_events(self):
        return self.sql.execute("SELECT JSON_OBJECT('event_id',event_id,'operation_id',operation_id,'phase',phase,'expected',JSON_EXTRACT(expected_json,'$')) FROM parallax_hotzones_events WHERE phase IN ('active','expired') ORDER BY event_id")

    def _require_transactions(self, tables):
        marks = ','.join('?' for _ in tables)
        rows = self.sql.execute("SELECT JSON_ARRAY(COUNT(*),SUM(ENGINE='InnoDB')) FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name IN ("+marks+')',tuple(tables))
        if rows != [[len(tables),len(tables)]]:
            raise Refused('feature_unavailable')

    def create_event(self, operation, values):
        self._require_transactions(('server_scheduled_events','parallax_hotzones_events','parallax_hotzones_runtime'))
        columns = self._columns('server_scheduled_events')
        allowed = set(columns) - {'id','created_at','deleted_at'}
        if (not values or not set(values) <= allowed or values.get('event_type') != 'hot_zone_activate'
                or not isinstance(values.get('event_data'),str) or not values['event_data']):
            raise ValueError('invalid owned activation event')
        fields = sorted(values)
        statements = [
            ('SELECT JSON_ARRAY(operation_id) FROM parallax_hotzones_runtime WHERE id=1 FOR UPDATE',()),
            ('INSERT INTO hotzones_assert SELECT EXISTS (SELECT 1 FROM parallax_hotzones_runtime WHERE id=1 AND operation_id=?)',(operation,)),
            ("INSERT INTO hotzones_assert SELECT NOT EXISTS (SELECT 1 FROM parallax_hotzones_events WHERE phase IN ('active','expired'))",()),
            ("INSERT INTO hotzones_assert SELECT NOT EXISTS (SELECT 1 FROM server_scheduled_events WHERE deleted_at IS NULL AND event_type IN ('hot_zone_activate','rule_change','content_flag_change'))",()),
            ('INSERT INTO server_scheduled_events ('+','.join(identifier(k) for k in fields)+') VALUES ('+','.join('?' for _ in fields)+')',tuple(values[k] for k in fields)),
            ('SET @hotzones_event_id = LAST_INSERT_ID()',()),
            ("INSERT INTO parallax_hotzones_events (event_id,operation_id,phase,expected_json) SELECT t.id,?,'active',"+self._object(columns)+' FROM server_scheduled_events t WHERE t.id=@hotzones_event_id',(operation,)),
            ("UPDATE parallax_hotzones_runtime SET observation_after_utc=UTC_TIMESTAMP(6)+INTERVAL 120 SECOND WHERE id=1",()),
            ('SELECT JSON_ARRAY(@hotzones_event_id)',())]
        try:return int(self.sql.transaction(statements)[-1][0])
        except DatabaseUnavailable:raise Refused('foreign_conflict') from None

    def patch_event(self, number, expected, values, phase):
        self._require_transactions(('server_scheduled_events','parallax_hotzones_events','parallax_hotzones_runtime'))
        allowed = {'year_end','month_end','day_end','hour_end','minute_end'} if phase == 'expired' else {'deleted_at'} if phase == 'retired' else set()
        columns = self._columns('server_scheduled_events')
        if not values or not set(values) <= allowed or set(expected) != set(columns):
            raise ValueError('event payload is immutable; expiry/retirement only')
        current = self.row('server_scheduled_events',{'id':number})
        if current != expected:
            raise Refused('foreign_conflict')
        encoded = json.dumps(expected,sort_keys=True,ensure_ascii=False)
        where = ' AND '.join('BINARY CONVERT(t.'+identifier(k)+' USING utf8mb4) <=> BINARY ?' for k in columns)
        fields = sorted(values)
        statements = [
            ('SELECT JSON_ARRAY(id) FROM server_scheduled_events WHERE id=? FOR UPDATE',(number,)),
            ('SELECT JSON_ARRAY(event_id) FROM parallax_hotzones_events WHERE event_id=? FOR UPDATE',(number,)),
            ('INSERT INTO hotzones_assert SELECT EXISTS (SELECT 1 FROM server_scheduled_events t WHERE id=? AND '+where+')',(number,)+tuple(expected[k] for k in columns)),
            ('INSERT INTO hotzones_assert SELECT EXISTS (SELECT 1 FROM parallax_hotzones_events WHERE event_id=? AND JSON_CONTAINS(expected_json,?) AND JSON_CONTAINS(?,expected_json))',(number,encoded,encoded)),
            ('UPDATE server_scheduled_events SET '+','.join(identifier(k)+'=?' for k in fields)+' WHERE id=?',tuple(values[k] for k in fields)+(number,)),
            ('UPDATE parallax_hotzones_events e JOIN server_scheduled_events t ON t.id=e.event_id SET e.phase=?,e.expected_json='+self._object(columns)+' WHERE e.event_id=?',(phase,number))]
        # Retirement too: world sees a delete+insert in one minute as "no change" (count only + same-id fields).
        if phase in ('expired','retired'):
            statements.append(('UPDATE parallax_hotzones_runtime SET observation_after_utc=UTC_TIMESTAMP(6)+INTERVAL 120 SECOND WHERE id=1',()))
        try:self.sql.transaction(statements)
        except DatabaseUnavailable:raise Refused('foreign_conflict') from None


    def owned_rules(self):
        return self.sql.execute("SELECT JSON_OBJECT('ruleset_id',ruleset_id,'original',JSON_EXTRACT(original_json,'$'),'expected',JSON_EXTRACT(expected_json,'$'),'original_effective',original_effective) FROM parallax_hotzones_rules ORDER BY ruleset_id")

    def _assert_native_row(self, table, key, expected, columns):
        names=sorted(key)
        where=' AND '.join('t.'+identifier(k)+' <=> ?' for k in names)
        parameters=tuple(key[k] for k in names)
        if expected is None:
            return ('INSERT INTO hotzones_assert SELECT NOT EXISTS (SELECT 1 FROM '+identifier(table)+' t WHERE '+where+')',parameters)
        exact=' AND '.join('BINARY CONVERT(t.'+identifier(k)+' USING utf8mb4) <=> BINARY ?' for k in columns)
        return ('INSERT INTO hotzones_assert SELECT EXISTS (SELECT 1 FROM '+identifier(table)+' t WHERE '+where+' AND '+exact+')',parameters+tuple(expected[k] for k in columns))

    def _rule_transaction(self, operation):
        self._require_transactions(('rule_values','parallax_hotzones_rules','parallax_hotzones_runtime'))
        return [
            ('SELECT JSON_ARRAY(operation_id) FROM parallax_hotzones_runtime WHERE id=1 FOR UPDATE',()),
            ('INSERT INTO hotzones_assert SELECT EXISTS (SELECT 1 FROM parallax_hotzones_runtime WHERE id=1 AND operation_id=?)',(operation,))]

    def write_rules(self, operation, rulesets, percent, *, baselines=None):
        if (not isinstance(rulesets,list) or not rulesets or any(type(number) is not int or number<0 for number in rulesets)
                or len(set(rulesets))!=len(rulesets) or type(percent) is not int or not 0<=percent<=200):
            raise ValueError('invalid hot-zone rule selection')
        columns=self._columns('rule_values')
        owned={row['ruleset_id']:row for row in self.owned_rules()}
        statements=self._rule_transaction(operation)
        statements.append(('INSERT INTO hotzones_assert SELECT restoring_rules_json IS NULL FROM parallax_hotzones_runtime WHERE id=1',()))
        for number in sorted(rulesets):
            key={'ruleset_id':number,'rule_name':'Zone:HotZoneBonus'}
            current=self.row('rule_values',key)
            if number in owned and current!=owned[number]['expected']:
                raise Refused('foreign_conflict')
            statements += [
                ('SELECT JSON_ARRAY(ruleset_id) FROM rule_values WHERE ruleset_id=? AND rule_name=? FOR UPDATE',(number,'Zone:HotZoneBonus')),
                ('SELECT JSON_ARRAY(ruleset_id) FROM parallax_hotzones_rules WHERE ruleset_id=? FOR UPDATE',(number,)),
                self._assert_native_row('rule_values',key,current,columns)]
            if number not in owned:
                baseline=(baselines or {}).get(number,current['rule_value'] if current else None)
                try:
                    bits=rule_bits(baseline)
                    if current is not None and bits!=rule_bits(current['rule_value']):raise ValueError('baseline mismatch')
                except ValueError:raise Refused('foreign_conflict') from None
                encoded=json.dumps(current,sort_keys=True) if current is not None else None
                statements.append(('INSERT INTO parallax_hotzones_rules (ruleset_id,original_json,expected_json,original_effective) VALUES (?,?,?,?)',(number,encoded,'{}',baseline)))
            value=str(Decimal(percent)/100)
            if current is None:
                statements.append(('INSERT INTO rule_values (ruleset_id,rule_name,rule_value) VALUES (?,?,?)',(number,'Zone:HotZoneBonus',value)))
            else:
                statements.append(('UPDATE rule_values SET rule_value=? WHERE ruleset_id=? AND rule_name=?',(value,number,'Zone:HotZoneBonus')))
            statements.append(('UPDATE parallax_hotzones_rules r JOIN rule_values t ON t.ruleset_id=r.ruleset_id AND t.rule_name=? SET r.expected_json='+self._object(columns)+' WHERE r.ruleset_id=?',('Zone:HotZoneBonus',number)))
        statements.append(("UPDATE parallax_hotzones_runtime SET phase='rule_reload_pending',observation_after_utc=UTC_TIMESTAMP(6)+INTERVAL 120 SECOND WHERE id=1",()))
        try:self.sql.transaction(statements)
        except DatabaseUnavailable:raise Refused('foreign_conflict') from None

    def runtime(self):
        rows=self.sql.execute("SELECT JSON_OBJECT('install_id',r.install_id,'operation_id',r.operation_id,'phase',r.phase,'observation_after_utc',DATE_FORMAT(r.observation_after_utc,'%Y-%m-%dT%H:%i:%s.%fZ'),'started_at_utc',DATE_FORMAT(o.started_utc,'%Y-%m-%dT%H:%i:%s.%fZ'),'restoring_rules',JSON_EXTRACT(r.restoring_rules_json,'$'),'effective',JSON_EXTRACT(r.effective_json,'$'),'last_result',JSON_EXTRACT(r.last_result_json,'$')) FROM parallax_hotzones_runtime r LEFT JOIN parallax_hotzones_operations o ON o.operation_id=r.operation_id WHERE r.id=1")
        if len(rows)!=1:raise DatabaseUnavailable('missing hot-zone runtime')
        return rows[0]

    def restore_rules(self, operation):
        runtime=self.runtime()
        if runtime['operation_id']!=operation:raise Refused('stale_preview')
        if runtime['restoring_rules'] is not None:return
        columns=self._columns('rule_values');statements=self._rule_transaction(operation)
        records=self.owned_rules()
        if not records:return
        for record in records:
            number=record['ruleset_id'];key={'ruleset_id':number,'rule_name':'Zone:HotZoneBonus'}
            if self.row('rule_values',key)!=record['expected']:raise Refused('foreign_conflict')
            try:rule_bits(record['original_effective'])
            except ValueError:raise Refused('foreign_conflict') from None
            statements += [
                ('SELECT JSON_ARRAY(ruleset_id) FROM rule_values WHERE ruleset_id=? AND rule_name=? FOR UPDATE',(number,'Zone:HotZoneBonus')),
                ('SELECT JSON_ARRAY(ruleset_id) FROM parallax_hotzones_rules WHERE ruleset_id=? FOR UPDATE',(number,)),
                self._assert_native_row('rule_values',key,record['expected'],columns)]
            original=record['original']
            if original is not None:
                if set(original)!=set(columns):raise Refused('foreign_conflict')
                statements += [
                    ('DELETE FROM rule_values WHERE ruleset_id=? AND rule_name=?',(number,'Zone:HotZoneBonus')),
                    ('INSERT INTO rule_values ('+','.join(identifier(k) for k in columns)+') VALUES ('+','.join('?' for _ in columns)+')',tuple(original[k] for k in columns))]
            else:
                # A plain reload cannot reset a missing row. Keep this owned
                # temporary baseline until actual memory acknowledgement.
                statements.append(('UPDATE rule_values SET rule_value=? WHERE ruleset_id=? AND rule_name=?',(record['original_effective'],number,'Zone:HotZoneBonus')))
            statements.append(('UPDATE parallax_hotzones_rules r JOIN rule_values t ON t.ruleset_id=r.ruleset_id AND t.rule_name=? SET r.expected_json='+self._object(columns)+' WHERE r.ruleset_id=?',('Zone:HotZoneBonus',number)))
        snapshot="SELECT JSON_ARRAYAGG(JSON_OBJECT('ruleset_id',ruleset_id,'original',JSON_EXTRACT(original_json,'$'),'expected',JSON_EXTRACT(expected_json,'$'),'original_effective',original_effective) ORDER BY ruleset_id) FROM parallax_hotzones_rules"
        statements.append(("UPDATE parallax_hotzones_runtime SET phase='rule_reload_pending',observation_after_utc=UTC_TIMESTAMP(6)+INTERVAL 120 SECOND,restoring_rules_json=("+snapshot+") WHERE id=1",()))
        try:self.sql.transaction(statements)
        except DatabaseUnavailable:raise Refused('foreign_conflict') from None

    def acknowledge_rule_restore(self, operation, observed, *, now, default_ruleset):
        runtime=self.runtime();records=runtime['restoring_rules']
        try:
            at=_instant(observed['at_utc']);barrier=_instant(runtime['observation_after_utc']);now=_aware(now)
            if (runtime['operation_id']!=operation or not isinstance(records,list) or not records
                    or observed['state']!='observed' or observed['source']!='engine_probe' or observed['zone_ids']
                    or at<barrier or not 0<=(now-at).total_seconds()<=180
                    or not observed['raw_rules'] or type(default_ruleset) is not int):raise ValueError('missing observation')
            by_id={record['ruleset_id']:record for record in records}
            for probe in observed['raw_rules']:
                original=by_id.get(probe['configured_ruleset'],by_id.get(default_ruleset))
                if original is None or rule_bits(probe['raw_value'])!=rule_bits(original['original_effective']):raise ValueError('wrong observed rule')
        except (ValueError,TypeError,KeyError):raise Refused('foreign_conflict') from None
        if self.owned_rules()!=records:raise Refused('foreign_conflict')
        columns=self._columns('rule_values');statements=self._rule_transaction(operation)
        encoded=json.dumps(records,sort_keys=True)
        statements += [
            ('SELECT JSON_ARRAY(hotzones) FROM parallax_server WHERE id=1 FOR UPDATE',()),
            ('INSERT INTO hotzones_assert SELECT EXISTS(SELECT 1 FROM parallax_server WHERE id=1 AND hotzones=0)',()),
            ('SELECT JSON_ARRAY(ruleset_id) FROM parallax_hotzones_rules FOR UPDATE',()),
            ('INSERT INTO hotzones_assert SELECT COUNT(*)=? FROM parallax_hotzones_rules',(len(records),)),
            ('INSERT INTO hotzones_assert SELECT JSON_CONTAINS(restoring_rules_json,?) AND JSON_CONTAINS(?,restoring_rules_json) FROM parallax_hotzones_runtime WHERE id=1',(encoded,encoded))]
        for record in records:
            key={'ruleset_id':record['ruleset_id'],'rule_name':'Zone:HotZoneBonus'}
            if self.row('rule_values',key)!=record['expected']:raise Refused('foreign_conflict')
            statements.append(self._assert_native_row('rule_values',key,record['expected'],columns))
            if record['original'] is None:statements.append(('DELETE FROM rule_values WHERE ruleset_id=? AND rule_name=?',(record['ruleset_id'],'Zone:HotZoneBonus')))
            statements.append(('DELETE FROM parallax_hotzones_rules WHERE ruleset_id=?',(record['ruleset_id'],)))
        statements.append(("UPDATE parallax_hotzones_runtime SET phase='off',restoring_rules_json=NULL WHERE id=1",()))
        try:self.sql.transaction(statements)
        except DatabaseUnavailable:raise Refused('foreign_conflict') from None


    def recheck(self,operation):
        """A chosen zone booted but not hot after apply: look again after the zone's first scheduler minute."""
        self.sql.execute("UPDATE parallax_hotzones_runtime SET observation_after_utc=UTC_TIMESTAMP(6)+INTERVAL 75 SECOND WHERE id=1 AND operation_id=? AND phase='applied'",(operation,))

    def complete(self,operation,phase):
        if phase not in ('off','applied','inactive_era','failed'):raise ValueError('unsupported terminal phase')
        self._require_transactions(('parallax_server','parallax_hotzones_runtime','parallax_hotzones_operations'))
        statements=[
            ('SELECT JSON_ARRAY(operation_id) FROM parallax_hotzones_runtime WHERE id=1 FOR UPDATE',()),
            ('INSERT INTO hotzones_assert SELECT EXISTS(SELECT 1 FROM parallax_hotzones_runtime WHERE id=1 AND operation_id=?)',(operation,)),
            ('INSERT INTO hotzones_assert SELECT EXISTS(SELECT 1 FROM parallax_hotzones_operations WHERE operation_id=?)',(operation,))]
        if phase=='off':
            statements += [
                ('INSERT INTO hotzones_assert SELECT EXISTS(SELECT 1 FROM parallax_server WHERE id=1 AND hotzones=0)',()),
                ("INSERT INTO hotzones_assert SELECT NOT EXISTS(SELECT 1 FROM parallax_hotzones_events WHERE phase IN ('active','expired'))",()),
                ('INSERT INTO hotzones_assert SELECT NOT EXISTS(SELECT 1 FROM parallax_hotzones_rules)',())]
        elif phase in ('applied','inactive_era'):
            statements.append(('INSERT INTO hotzones_assert SELECT EXISTS(SELECT 1 FROM parallax_server WHERE id=1 AND hotzones=1)',()))
        statements.append(('UPDATE parallax_hotzones_runtime SET phase=? WHERE id=1 AND operation_id=?',(phase,operation)))
        try:self.sql.transaction(statements)
        except DatabaseUnavailable:raise Refused('foreign_conflict') from None
