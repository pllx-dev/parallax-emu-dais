"""Run in an isolated container with the public installer tree on /opt."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from parallax_eqemu import hotzones_command as cmd, hotzones_live as live
from parallax_eqemu.hotzones_world import ZoneProcessIdentity
from parallax_eqemu.hotzones_local import WorldListener


class ContainerTest(unittest.TestCase):
    def test_installer_and_runner_share_persistent_paths(self):
        self.assertEqual(live.CONFIG, cmd.CONFIG)
        self.assertTrue(cmd.CONFIG.is_relative_to('/opt'))
        self.assertTrue(Path(live.STATE_DIR).is_relative_to('/opt'))
        self.assertFalse(cmd.CONFIG.is_relative_to('/opt/parallax-eqemu'))

    def test_clock(self):
        with patch.object(subprocess, 'check_output', side_effect=FileNotFoundError), patch.dict(os.environ,TZ='America/New_York'):
            self.assertEqual(cmd.scheduler_zone(None), 'America/New_York')
            self.assertEqual(cmd.scheduler_zone('America/Chicago'), 'America/Chicago')
        with patch.object(subprocess, 'check_output', side_effect=subprocess.CalledProcessError(1,'timedatectl')), patch.dict(os.environ,clear=True):
            self.assertEqual(cmd.scheduler_zone(None), 'Etc/UTC')
            with self.assertRaises(ValueError):
                cmd.scheduler_zone('../etc')
        with patch.object(subprocess,'check_output',return_value='Europe/Paris\n'):
            self.assertEqual(cmd.scheduler_zone(None), 'Europe/Paris')

    def test_listener_and_zone_identity(self):
        server=Path('/home/eqemu/server')
        exe=str(Path(sys.executable).resolve())
        program="import os,socket,time;s=socket.socket();s.bind(('127.0.0.1',0));s.listen();print(s.getsockname()[1],flush=True);time.sleep(60)"
        with subprocess.Popen([exe,'-I','-c',program],cwd=server,user=1000,group=1000,extra_groups=(),stdout=subprocess.PIPE,text=True) as child:
            try:
                port=int(child.stdout.readline())
                self.assertIsNone(WorldListener(server,exe,1000,port)())
                self.assertIsNone(ZoneProcessIdentity(exe,server,1000)(child.pid))
                from parallax_eqemu.hotzones_probe import GameProbe
                probe=GameProbe(1000,1000)
                self.assertTrue(probe.world(server,exe,port).startswith(str(child.pid)+':'))
                self.assertIsNone(probe.world(server,exe,port+1))
                self.assertIsNone(probe.world('/',exe,port))
                self.assertIsNone(probe.world(server,'/bin/false',port))
                self.assertIsNone(GameProbe(1001,1001).world(server,exe,port))
                tick=probe.zones(server,exe,[child.pid])[0]
                self.assertTrue(type(tick) is int and tick>0)
                self.assertEqual(probe.zones('/',exe,[child.pid]),[None])
                self.assertEqual(os.geteuid(),0)
                self.assertEqual(os.getegid(),0)
                with self.assertRaises(ValueError):
                    GameProbe(0,0)
            finally:
                child.terminate()
                child.wait(timeout=5)
            self.assertEqual(probe.zones(server,exe,[child.pid]),[None])

if __name__=='__main__':
    unittest.main()
