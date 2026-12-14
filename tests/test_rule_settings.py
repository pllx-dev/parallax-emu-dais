"""Numeric policy, helper and isolated MariaDB coverage for either edition."""
import contextlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from parallax_eqemu.hotzones_db import SQL

BUILD = '22ce9de78e5da50fba9d3bb46f77c2a081bae0b6ef2fce0db4697cde519fe928'
MANA = 'mercs_a.healer_mana_reserve'
WAIT = 'mercs_a.melee_wait'
RULE = 'MercsA:HealerManaReservePct'


class Numeric(unittest.TestCase):
    def test_registry(self):
        block = json.loads(Path('parallax_eqemu/eradata/switches.json').read_text())
        rows = {r['id']: r for r in block['numbers']}
        for name, maximum, default in [(MANA,100,30),(WAIT,600,5)]:
            row = rows[name]
            self.assertEqual((row['kind'],row['min'],row['max'],row['default'],row['era'],row['impact']),
                             ('bounded-number',0,maximum,default,None,'rules-reload'))

    def test_input(self):
        from parallax_eqemu import rule_settings as rules
        for key, high in [(MANA,100),(WAIT,600)]:
            row = rules.registry()[key]
            for bad in ('', '1.1', '0e1', '00', '-1', '+1', '1 ', str(high+1), '1;DROP', True, None):
                with self.assertRaises(ValueError):
                    rules.integer(row,bad)
            for n in (0,high):
                self.assertEqual(rules.integer(row,str(n)),n)

    def test_missing_and_unsupported(self):
        from parallax_eqemu import rule_settings as rules
        db = Mock()
        db.execute.return_value = []
        for build in ('', 'unknown', '8efd016917ee25858f9936b50ae952f99aaf51e7871e456155bdd9f4ad370639'):
            self.assertEqual(rules.read(db,build),[])
        db.execute.assert_not_called()
        row = rules.read(db,BUILD)[0]
        self.assertEqual((row['saved'],row['effective'],row['observed']),(None,30,None))
        db.execute.return_value = [['120']]
        self.assertEqual(rules.read(db,BUILD)[0]['effective'],100)
        db.execute.return_value = [['invalid']]
        with self.assertRaises(ValueError):
            rules.read(db,BUILD)


@unittest.skipUnless(os.getenv('NUMERIC_SOCKET'), 'needs disposable local MariaDB')
class Integration(unittest.TestCase):
    def setUp(self):
        from parallax_eqemu import rule_settings
        if Path('parallax_eqemu/switchctl.py').exists():
            from parallax_eqemu import switchctl
            self.enterContext(patch.object(switchctl,'_local_addresses',return_value=[]))
        else:
            from parallax_emu import switchctl
        self.ctl, self.rules = switchctl, rule_settings
        self.db = SQL('numbers_test',socket=os.environ['NUMERIC_SOCKET'])
        self.db.raw("""DROP TABLE IF EXISTS spire_users,rule_values;
            CREATE TABLE spire_users(id INT PRIMARY KEY,is_admin INT,deleted DATETIME);
            INSERT INTO spire_users VALUES(3,1,NULL),(4,0,NULL);
            CREATE TABLE rule_values(ruleset_id INT,rule_name VARCHAR(100),rule_value VARCHAR(100),
                PRIMARY KEY(ruleset_id,rule_name));
            INSERT INTO rule_values VALUES(2,'MercsA:HealerManaReservePct','22');""")
        self.world = Mock()
        self.world.reload_rules.return_value = True
        self.players = self.enterContext(patch.object(switchctl,'_players',return_value=0))
        self.buttons = self.enterContext(patch.object(switchctl,'_buttons_on',return_value=True))
        self.enterContext(patch.object(switchctl,'_log'))
        self.enterContext(patch.object(rule_settings,'database',return_value=self.db))
        self.enterContext(patch.object(rule_settings,'build',return_value=BUILD))
        self.enterContext(patch.object(rule_settings,'world',return_value=self.world))
        self.enterContext(patch.object(rule_settings,'lease',side_effect=contextlib.nullcontext))
        self.enterContext(patch.object(rule_settings,'trusted',return_value=True))

    def call(self,value='31',token=None,code=0,actor='3',key=MANA):
        args = ['--setting',key,'--value',value,'--who','dais-user-'+actor,'--json']
        args += ['--dry-run'] if token is None else ['--confirm',token]
        import io
        with contextlib.redirect_stdout(io.StringIO()) as out:
            actual = self.ctl.main(args)
        self.assertEqual(actual,code,out.getvalue())
        return json.loads(out.getvalue())

    def test_apply(self):
        token = self.call()['confirm']
        self.world.reload_rules.assert_not_called()
        self.assertIsNone(self.rules.read(self.db,BUILD)[0]['saved'])
        result = self.call(token=token)
        self.assertFalse(result['restart'])
        self.world.reload_rules.assert_called_once()
        self.assertEqual(self.db.execute("SELECT JSON_ARRAY(rule_value) FROM rule_values ORDER BY ruleset_id"),[['31'],['22']])
        self.call(token=token,code=2)
        self.call('0',self.call('0',key=WAIT)['confirm'],key=WAIT)
        self.assertEqual(self.rules.read(self.db,BUILD)[1]['effective'],0)

    def test_refusals(self):
        self.call(actor='4',code=2)
        self.call(value='101',code=2)
        token = self.call()['confirm']
        for count in (1,None):
            self.players.return_value = count
            self.call(token=token,code=2)
        self.players.return_value = 0
        self.buttons.return_value = False
        self.call(token=token,code=2)
        self.buttons.return_value = True
        with patch.object(self.rules,'build',return_value='old'):
            self.call(token=token,code=2)
        self.world.reload_rules.assert_not_called()

    def test_failed_reload_is_visible_and_retryable(self):
        self.world.reload_rules.return_value = False
        result = self.call(token=self.call()['confirm'],code=1)
        self.assertIn('reload',result['message'])
        self.assertEqual(self.rules.read(self.db,BUILD)[0]['saved'],31)
        self.world.reload_rules.return_value = True
        self.call(token=self.call()['confirm'])
        self.assertEqual(self.world.reload_rules.call_count,2)

    def test_state_changes_and_actor_mismatch(self):
        with patch.object(self.rules,'trusted',return_value=False):
            self.call(code=2)
        token = self.call()['confirm']
        self.db.execute("INSERT INTO rule_values VALUES (1,?,?)",(RULE,'32'))
        self.call(token=token,code=2)
        self.assertEqual(self.rules.policy()[0]['observed'],32)
        self.assertEqual(self.rules.policy()[0]['effective'],32)
        self.world.reload_rules.assert_not_called()

    def test_stale_conditional_update_cannot_replace_another_edit(self):
        self.db.execute("INSERT INTO rule_values VALUES (1,?,?)",(RULE,'32'))
        with self.assertRaises(ValueError):
            self.rules.write(self.db,RULE,30,31)
        self.assertEqual(self.rules.stored(self.db,RULE),32)
