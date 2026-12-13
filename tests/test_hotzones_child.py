import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from parallax_eqemu.hotzones_auth import DaisSession, Refused, SystemdDaisListener


class ChildListener(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.proc = Path(scratch.name)
        (self.proc/'net').mkdir()
        self.tcp()
        self.process(11, 1)
        self.process(13, 11)
        self.socket(13)
        self.show = Mock(return_value=Mock(returncode=0, stdout='11'))
        self.listener = SystemdDaisListener('dais.service', 3000, '/opt/dais', 1000,
                                            proc=self.proc, runner=self.show)

    def tcp(self, sock=71, extra=''):
        (self.proc/'net/tcp').write_text(f'header\n0: 0100007F:0BB8 x 0A x x x x x {sock}\n'+extra)

    def socket(self, pid, number=71):
        fd = self.proc/str(pid)/'fd/1'
        fd.unlink(missing_ok=True)
        fd.symlink_to(f'socket:[{number}]')

    def process(self, pid, parent, group=11, start=200, uid=1000, exe='/opt/dais'):
        base = self.proc/str(pid)
        (base/'fd').mkdir(parents=True,exist_ok=True)
        (base/'exe').unlink(missing_ok=True)
        (base/'exe').symlink_to(exe)
        (base/'status').write_text(f'Uid: {uid} {uid} {uid} {uid}\n')
        (base/'stat').write_text(f'{pid} (dais) S {parent} {group} '+'0 '*16+str(start))

    def test_direct_only_for_container(self):
        self.assertIsNone(self.listener())
        self.assertEqual(self.listener.container(), '11:200:11:13:200:71')
        (self.proc/'13/fd/1').unlink()
        self.socket(11)
        self.assertEqual(self.listener.container(), '11:200:11:11:200:71')

    def test_refuse_mismatch(self):
        for pid,parent in [(11,1),(13,11)]:
            for changes in [dict(uid=1001),dict(exe='/opt/other'),dict(group=99)]:
                with self.subTest(pid=pid, changes=changes):
                    self.process(pid,parent,**changes)
                    self.assertIsNone(self.listener.container())
                    self.process(pid,parent)
        self.process(13,12)
        self.assertIsNone(self.listener.container())

    def test_reject_ambiguity(self):
        self.tcp(extra='1: 00000000:0BB8 x 0A x x x x x 72\n')
        self.assertIsNone(self.listener.container())
        self.tcp()
        self.process(15,11)
        self.socket(15)
        self.assertIsNone(self.listener.container())

    def test_reject_change_during_auth(self):
        for field in ('parent','child','pid','socket','group'):
            with self.subTest(field=field):
                self.show.return_value.stdout='11'
                self.process(11,1)
                self.process(13,11)
                self.tcp()
                self.socket(13)
                def replace(*args, **kwargs):
                    if field=='parent': self.process(11,1,start=201)
                    if field=='child': self.process(13,11,start=201)
                    if field=='pid': self.show.return_value.stdout='15'
                    if field=='socket':
                        self.tcp(73)
                        self.socket(13,73)
                    if field=='group':
                        self.process(11,1,group=17)
                        self.process(13,11,group=17)
                    reply=io.BytesIO(b'{"id":1}')
                    reply.status=200
                    return reply
                opener=Mock()
                opener.open.side_effect=replace
                session=DaisSession(3000,Mock(),opener=opener,verify_listener=self.listener.container)
                with self.assertRaises(Refused):
                    session.authorize('a.b.c')
                opener.open.assert_called_once()
