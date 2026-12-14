import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import Mock

from test_switchd import switchd

from parallax_emu import calendar as cal
from parallax_eqemu.eradata import events


class Calendar(unittest.TestCase):
    def setUp(self):
        self.draft = cal.defaults()
        self.draft["events"] = True
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.store = cal.Store(Path(self.root.name))
        self.host = Mock()
        self.host.snapshot.return_value = dict(
            values=self.draft,
            zone="America/New_York",
            world="a",
            era=2,
            flags={},
            buttons=True,
            revision="a" * 64,
        )
        self.host.players.return_value = 0
        self.host.admin.return_value = True
        self.host.changes.return_value = ["frostfell"]
        self.host.reload_zones.return_value = ["halas"]
        self.now = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
        self.job = cal.Calendar(self.store, self.host, lambda: self.now)
        self.body = dict(values=self.draft, revision="a" * 64)

    def test_scope_and_windows(self):
        self.assertEqual(
            set(self.draft), {"events", "events.halloween", "events.frostfell", "events.anniversary"}
        )
        row = self.draft["events.frostfell"]
        for day, active in [("12-01", True), ("01-06", True), ("01-07", False), ("11-30", False)]:
            self.assertEqual(cal.active(row, day), active)
        for mode in ["on", "off"]:
            self.assertEqual(cal.active(dict(row, mode=mode), "12-25"), mode == "on")
        self.assertEqual(
            cal.next_change(dict(row, start="02-29", end="02-29"), date(2026, 1, 1)), "2028-02-29"
        )
        for bad in ["04-31", "02-30", 23, "1-01", "03-01\n"]:
            with self.assertRaises(ValueError):
                cal.validate({**self.draft, "events.frostfell": dict(row, start=bad)})
        for key in ("events.brewday", "events.gifty", "openworld_holidays"):
            with self.assertRaises(ValueError):
                cal.validate({**self.draft, key: row})
        self.assertNotIn("openworld_holidays", events.tick_sql())

    def test_admin_revision_single_use_and_expiry(self):
        self.host.admin.return_value = False
        with self.assertRaises(ValueError):
            self.job.preview(7, self.body)
        self.host.admin.return_value = True
        for reason in ("actor", "revision", "expired", "revoked", "ok"):
            receipt = self.job.preview(7, self.body)
            self.host.admin.return_value = reason != "revoked"
            self.host.snapshot.return_value["revision"] = ("b" if reason == "revision" else "a") * 64
            before = self.now
            if reason == "expired":
                self.now = before.replace(minute=5)
            if reason == "ok":
                self.job.confirm(7, receipt["token"])
            else:
                with self.assertRaises(ValueError):
                    self.job.confirm(8 if reason == "actor" else 7, receipt["token"])
            self.now = before
            self.host.admin.return_value = True
            self.host.snapshot.return_value["revision"] = "a" * 64
            if reason != "actor":
                with self.assertRaises(ValueError):
                    self.job.confirm(7, receipt["token"])
        self.host.save.assert_called_once()

    def test_deferral_retry_and_duplicate(self):
        for count in [None, 1]:
            self.host.players.return_value = count
            self.assertEqual(self.job.tick()["result"], "pending")
        self.host.save.assert_not_called()
        self.host.players.return_value = 0
        self.host.reload.side_effect = [RuntimeError(), None]
        with self.assertRaises(RuntimeError):
            self.job.tick()
        self.host.changes.return_value = []
        self.host.reload_zones.return_value = []
        self.job.tick()
        self.assertEqual(self.host.reload.call_count, 2)
        self.assertEqual(self.job.tick()["result"], "idle")
        self.assertEqual(self.host.reload.call_count, 2)

    def test_retry_keeps_original_zones_after_spawn_change(self):
        def fail_after_write(*args):
            self.assertEqual(self.store.load("a").get("pending_zones"), ["halas"])
            raise RuntimeError("lost acknowledgement")

        def apply(snap):
            saved = self.store.load("a")
            self.assertEqual(saved["pending"], ["frostfell"])
            self.assertEqual(saved["pending_zones"], ["halas"])

        self.host.apply.side_effect = apply
        self.host.reload.side_effect = fail_after_write
        with self.assertRaisesRegex(RuntimeError, "lost acknowledgement"):
            self.job.tick()
        self.host.reload.side_effect = None
        self.host.changes.return_value = []
        self.host.reload_zones.return_value = ["qeynos"]
        reopened = cal.Store(Path(self.root.name))
        self.addCleanup(reopened.db.close)
        cal.Calendar(reopened, self.host, lambda: self.now).tick()
        self.host.reload.assert_called_with(["halas", "qeynos"])
        self.assertEqual(reopened.load("a")["pending_zones"], [])
        self.assertEqual(reopened.load("a")["pending"], [])

    def test_clock_and_catchup(self):
        self.now = self.now.replace(hour=7, minute=59)
        self.job.tick()
        self.assertEqual(self.job.tick()["result"], "idle")
        self.now = self.now.replace(hour=8, minute=0)
        self.job.tick()
        self.assertEqual(self.host.reload.call_count, 2)
        self.assertEqual(
            cal.due_day(datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc), "America/New_York"),
            cal.due_day(datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc), "America/New_York"),
        )

    def test_broker(self):
        args = ["--calendar", "preview", "--who", "dais-user-7", "--json"]
        body = json.dumps(self.body)
        self.assertEqual(switchd.validate(args, body), (args, False, body))
        self.assertTrue(switchd.validate(["--calendar", "tick", "--json"])[1])
        for argv, raw in [
            (args + ["--force"], body),
            (args, "x" * 5000),
            (args[:3] + ["gm", "--json"], body),
            (["--calendar", "tick", "--json"], body),
        ]:
            with self.assertRaises(switchd.Refused):
                switchd.validate(argv, raw)


class HostTests(unittest.TestCase):
    @unittest.skipUnless(Path(events.DATA_DIR, "frostfell.json").is_file(), "requires the pinned era pack")
    def test_pinned_assets_and_registry(self):
        from parallax_emu.calendar_host import check_assets

        self.assertEqual(set(cal.registry()), set(cal.defaults()))
        self.assertTrue(check_assets())
        self.assertIn("events", events.apply_sql(events.load()))
        self.assertIn("events", events.undo_sql())

    def test_retained_hand_edit_and_changed_flags(self):
        from parallax_emu.calendar_host import Host

        values = cal.defaults()
        flags = {k: dict(enabled=False, edited=False) for k in values if k != "events"}
        flags["events.frostfell"]["edited"] = True
        values["events.halloween"]["mode"] = "on"
        self.assertEqual(Host.changes(dict(day="12-25", values=values, flags=flags)), ["halloween"])

    def test_reload_only_running_changed_zones(self):
        from parallax_emu.calendar_host import Host

        host = Host.__new__(Host)
        host.db = Mock()
        host.db.execute.return_value = [["poknowledge"], ["qeynos"]]
        host.console = Mock(
            side_effect=[
                '{"method":"reload","data":{"message":"Reloading [Content Flags] globally"}}',
                '{"method":"get_zone_list","data":[{"zone_name":"poknowledge"}]}',
                "Reloading Zone [poknowledge]...",
            ]
        )
        host.reload(host.reload_zones(["halloween"]))
        self.assertEqual(
            [c.args[0] for c in host.console.call_args_list],
            ["api reload 6", "api get_zone_list", "reloadzonequests poknowledge"],
        )
        host.console.return_value = ""
        host.console.side_effect = None
        with self.assertRaises(ValueError):
            host.reload(host.reload_zones(["halloween"]))


    def test_ack_must_match_the_command_and_zone(self):
        from parallax_emu.calendar_host import Host

        host = Host.__new__(Host)
        ok = '{"method":"reload","data":{"message":"Reloading [Content Flags] globally"}}'
        running = '{"method":"get_zone_list","data":[{"zone_name":"halas"}]}'
        for replies in (
            [ok.replace("Content Flags", "Rules")],
            [ok, running.replace("get_zone_list", "get_client_list")],
            [ok, '{"method":"get_zone_list","data":null}'],
            [ok, running, "Reloading Zone [qeynos]..."],
        ):
            host.console = Mock(side_effect=replies)
            with self.assertRaises((ValueError, RuntimeError)):
                host.reload(["halas"])
        host.console = Mock(side_effect=[ok])
        host.reload([])
        host.console.assert_called_once_with("api reload 6")


class Parent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = cal.Store(Path(self.tmp.name))
        self.addCleanup(self.store.db.close)
        self.host = Mock()
        self.host.admin.return_value = True
        self.host.players.return_value = 0
        self.host.backup.return_value = "/test/backup"
        self.before = cal.defaults()
        self.before["events"] = True
        self.host.snapshot.return_value = dict(
            values=self.before, world="one", zone="UTC", era=4, revision="one", buttons=True
        )
        self.job = cal.Calendar(self.store, self.host)
        self.draft = dict(revision="one", values=cal.defaults())

    def test_undo_rechecks_held_items_and_zero_after_backup(self):
        self.host.players.side_effect = [0, 0, 1]
        token = self.job.preview(7, self.draft)["token"]
        with self.assertRaises(cal.Refused):
            self.job.confirm(7, token)
        self.host.backup.assert_called_once()
        self.host.restart.assert_not_called()
        self.host.restore.assert_not_called()
        self.assertEqual(self.store.load("one").get("phase", "idle"), "idle")

    def test_preflight_refusal_never_restores_over_a_running_world(self):
        self.host.restart.side_effect = cal.BeforeMutation("Player arrived.")
        token = self.job.preview(7, self.draft)["token"]
        with self.assertRaises(cal.BeforeMutation):
            self.job.confirm(7, token)
        self.host.restore.assert_not_called()
        self.assertEqual(self.store.load("one")["phase"], "refused")

    def test_recovery_blocks_new_changes_if_restore_failed(self):
        self.host.restart.side_effect = RuntimeError("verify failed")
        self.host.restore.side_effect = RuntimeError("server busy")
        token = self.job.preview(7, self.draft)["token"]
        with self.assertRaises(RuntimeError):
            self.job.confirm(7, token)
        self.host.restore.assert_called_once_with("/test/backup")
        with self.assertRaises(cal.Refused):
            self.job.preview(7, self.draft)
        self.assertEqual(self.store.load("one")["phase"], "recovery")

    def test_one_restart_and_guarded_undo(self):
        preview = self.job.preview(7, self.draft)
        self.assertTrue(preview["restart"])
        self.job.confirm(7, preview["token"])
        self.host.restart.assert_called_once_with(self.draft["values"], 4)
        self.host.backup.assert_called_once()
        self.assertEqual(self.host.check_undo.call_count, 3)
        self.assertEqual(self.store.load("one")["phase"], "disabled")

    def test_boundaries_and_single_day(self):
        for item in events.DEFAULT_CALENDAR:
            row = cal.defaults()["events." + item.name]
            for day in (item.start, item.end):
                self.assertTrue(cal.active(row, day))
            for field, offset in [("start", -1), ("end", 1)]:
                at = date.fromisoformat("2026-" + row[field]) + cal.timedelta(days=offset)
                self.assertFalse(cal.active(row, at.strftime("%m-%d")))
        self.assertFalse(cal.active(dict(mode="auto", start="02-29", end="02-29"), "03-01"))


class Entry(unittest.TestCase):
    def setUp(self):
        from unittest.mock import MagicMock, patch

        from parallax_emu import calendar_host

        self.module = calendar_host
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.host = MagicMock()
        self.values = cal.defaults()
        self.values["events"] = True
        self.host.snapshot.return_value = dict(
            world="test", zone="UTC", era=4, buttons=True, revision="a" * 64, values=self.values, flags={}
        )
        self.host.admin.return_value = True
        self.host.players.return_value = 0
        self.host.changes.return_value = []
        self.host.reload_zones.return_value = []
        for item in (
            patch.object(calendar_host, "os", **{"geteuid.return_value": 0}),
            patch.object(calendar_host, "ROOT", Path(self.root.name)),
            patch.object(calendar_host, "Host", return_value=self.host),
        ):
            item.start()
            self.addCleanup(item.stop)

    def call(self, verb, body="", broker=False):
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch

        from parallax_emu import switchctl

        argv = ["--calendar", verb]
        if verb in ("preview", "confirm"):
            argv.extend(["--who", "dais-user-7"])
        argv.append("--json")
        if broker:
            argv, change, body = switchd.validate(argv, body)
            self.assertEqual(change, verb in ("confirm", "tick"))
        with (
            patch("sys.stdin", io.TextIOWrapper(io.BytesIO(body.encode()))),
            redirect_stdout(io.StringIO()) as out,
        ):
            code = switchctl.main(argv)
        return code, json.loads(out.getvalue())

    def test_native_and_broker_have_identical_contracts(self):
        for broker in (False, True):
            code, read = self.call("read", broker=broker)
            self.assertEqual((code, read["values"]), (0, self.values))
            body = json.dumps(dict(values=read["values"], revision=read["revision"]))
            code, preview = self.call("preview", body, broker)
            self.assertEqual(code, 0)
            token = json.dumps(dict(token=preview["token"]))
            self.assertEqual(self.call("confirm", token, broker)[0], 0)
            self.assertEqual(self.call("confirm", token, broker)[0], 2)
            self.assertEqual(self.call("tick", broker=broker)[1]["result"], "idle")
        self.assertEqual(self.host.save.call_count, 2)

    def test_refuse_duplicate_keys_and_mask_failures(self):
        self.assertEqual(self.call("preview", '{"a":1,"a":2}')[0], 2)
        self.assertEqual(self.call("confirm", '{"token":"oops"}')[0], 2)
        self.host.snapshot.side_effect = OSError("internal diagnostics")
        code, reply = self.call("read")
        self.assertEqual(code, 1)
        self.assertNotIn("diagnostics", reply["message"])


class Scripts(unittest.TestCase):
    def test_era_uses_inherited_lock_and_verifies_before_return(self):
        from unittest.mock import patch

        from parallax_emu import calendar_host as h

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "remote").mkdir()
            for script in ("backup", "era", "verify_era", "restore"):
                (root / "remote" / (script + ".sh")).write_text(
                    "test -e /proc/$$/fd/9 || exit 1\necho BACKUP_DIR=/test/snap\n"
                )
            with patch.object(h, "PACKAGE", root), open(root / "lock", "w") as lock:
                host = h.Host.__new__(h.Host)
                host.power = Mock(fd=lock.fileno())
                host.players = Mock(return_value=0)
                host.save = Mock()
                host.snapshot = Mock(return_value={"values": cal.defaults()})
                host.check_install = Mock()
                backup = host.backup()
                self.assertEqual(backup, "/test/snap")
                host.restart(cal.defaults(), 4)
                host.check_install.assert_called_once()
                host.restore(backup)
                host.players.return_value = 2
                with self.assertRaises(cal.Refused):
                    host.restore(backup)


class EraStaging(unittest.TestCase):
    def test_calendar_values_are_written_only_after_stop(self):
        from parallax_emu.calendar_host import save_sql

        choices = cal.defaults()
        sql = save_sql(choices)
        self.assertEqual(sql.count("EXECUTE parallax_stmt"), 3)
        self.assertNotIn("halloween", sql)
        with self.assertRaises(cal.Refused):
            save_sql({**choices, "events.gifty": True})
        script = (Path(__file__).resolve().parents[1] / "remote/era.sh").read_text()
        self.assertLess(script.index("|| launcher_stop"), script.index('echo "$calendar_sql" | apply'))
