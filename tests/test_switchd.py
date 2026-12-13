"""parallax-switchd (Docker profile broker for the Dais's switch buttons): the grammar, the peer check, one change at a
time, and that the only command it can run is `docker exec ... parallax-switch <validated args>`."""
import importlib.util
import json
import os
import subprocess
import threading
import unittest

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy", "docker", "switchd",
                     "parallax_switchd.py")
_spec = importlib.util.spec_from_file_location("parallax_switchd", _PATH)
switchd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(switchd)

CID = "a" * 64
CG = f"0::/system.slice/docker-{CID}.scope\n"
TOKEN = "0123456789abcdef"


class Grammar(unittest.TestCase):
    def ok(self, argv, stdin=""):
        return switchd.validate(argv, stdin)

    def test_the_shapes_the_dais_sends(self):
        self.assertEqual(self.ok(["--policy", "--json"]), (["--policy", "--json"], False, ""))
        self.assertEqual(self.ok(["--list-settings", "--json"])[0], ["--list-settings", "--json"])
        args, change, _ = self.ok(["--id", "events.halloween", "--state", "on", "--dry-run", "--json", "--who", "ann"])
        self.assertEqual((args, change), (["--id", "events.halloween", "--state", "on", "--dry-run", "--json", "--who", "ann"], False))
        args, change, _ = self.ok(["--id", "adventures.pom_castle", "--state", "off", "--confirm", TOKEN, "--json", "--who", "a.b@c"])
        self.assertTrue(change)
        args, change, _ = self.ok(["--setting", "frostfell.daily_gift", "--value", "off", "--confirm", TOKEN, "--json", "--who", "x"])
        self.assertTrue(change)

    def test_order_is_rebuilt_not_trusted(self):
        args, _, _ = self.ok(["--id", "throne", "--json", "--state", "on", "--who", "w", "--dry-run"])
        self.assertEqual(args, ["--id", "throne", "--state", "on", "--dry-run", "--json", "--who", "w"])

    def test_hot_zones_shapes_and_stdin(self):
        self.assertEqual(self.ok(["--hotzones", "read", "--json"])[0], ["--hotzones", "read", "--json"])
        args, change, stdin = self.ok(["--hotzones", "confirm", "--enabled", "on", "--zones", "1,2,30", "--bonus-percent", "25",
                                       "--confirm", TOKEN, "--json"], "session")
        self.assertTrue(change)
        self.assertEqual(stdin, "session")
        self.ok(["--hotzones", "preview", "--enabled", "off", "--zones", "", "--bonus-percent", "0", "--json"], "s")

    def test_refused(self):
        bad = [
            [], ["--force"], ["--policy", "--force"], ["--policy", "--json", "--json"],
            ["--id", "throne", "--state", "on"],                                   # neither preview nor confirm
            ["--id", "throne", "--state", "on", "--dry-run", "--confirm", TOKEN],   # both
            ["--id", "throne", "--state", "maybe", "--dry-run"],
            ["--id", "a b", "--state", "on", "--dry-run"], ["--id", "x;rm", "--state", "on", "--dry-run"],
            ["--id", "$(id)", "--state", "on", "--dry-run"], ["--id", "../x", "--state", "on", "--dry-run"][:3] + ["on", "--dry-run", "--setting", "a.b"],
            ["--id", "throne", "--state", "on", "--confirm", "short"],
            ["--id", "throne", "--state", "on", "--dry-run", "--value", "1"],
            ["--setting", "frostfell", "--value", "1", "--dry-run"], ["--setting", "a.b", "--dry-run"],
            ["--setting", "a.b", "--value", "x y", "--dry-run"],
            ["--id", "throne", "--state", "on", "--dry-run", "--who", "a b"],
            ["--id", "throne", "--state", "on", "--dry-run", "--who", ""],
            ["--hotzones", "worker"], ["--hotzones"], ["--hotzones", "read", "--enabled", "on"],
            ["--hotzones", "preview", "--enabled", "on", "--zones", "1", "--bonus-percent", "x"],
            ["--hotzones", "preview", "--enabled", "on", "--zones", "1;2", "--bonus-percent", "5"],
            ["--hotzones", "confirm", "--enabled", "on", "--zones", "1", "--bonus-percent", "5"],
            ["sh", "-c", "id"], ["/bin/sh"], ["--list-settings", "--id", "x"],
        ]
        for argv in bad:
            with self.subTest(argv=argv), self.assertRaises(switchd.Refused):
                self.ok(argv, "s" if argv[:1] == ["--hotzones"] else "")

    def test_stdin_only_for_hot_zones(self):
        with self.assertRaises(switchd.Refused):
            self.ok(["--policy", "--json"], "x")
        with self.assertRaises(switchd.Refused):
            self.ok(["--hotzones", "read", "--json"], "x")

    def test_non_string_values_are_refused(self):
        for argv in ("--policy", ["--id", 5, "--state", "on", "--dry-run"], [["--policy"]], None, {"a": 1}):
            with self.assertRaises(switchd.Refused):
                self.ok(argv)

    def test_the_only_command_is_docker_exec_of_the_helper(self):
        argv = switchd.docker_argv(["--policy", "--json"], False)
        self.assertEqual(argv, ["/usr/bin/docker", "exec", "-u", "root", "-e", "SUDO_USER=eqemu", "parallax-game",
                                "/opt/parallax-eqemu/bin/parallax-switch", "--policy", "--json"])
        self.assertIn("-i", switchd.docker_argv(["--hotzones", "read"], True))


class Peer(unittest.TestCase):
    def test_uid_and_cgroup(self):
        self.assertTrue(switchd.peer_ok(1000, 5, CID, CG))
        self.assertFalse(switchd.peer_ok(1001, 5, CID, CG))
        self.assertFalse(switchd.peer_ok(0, 5, CID, CG))
        self.assertFalse(switchd.peer_ok(1000, 5, CID, "0::/user.slice/user-1000.slice/session-3.scope\n"), "a host uid 1000")
        self.assertFalse(switchd.peer_ok(1000, 5, None, CG), "no running container")


class Fake:
    def __init__(self, stdout=b'{"result":"ok"}', code=0, gate=None):
        self.calls, self.stdout, self.code, self.gate = [], stdout, code, gate

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if self.gate:
            self.gate.wait(5)
        return subprocess.CompletedProcess(argv, self.code, stdout=self.stdout, stderr=b"")


def request(argv, stdin=None):
    body = {"argv": argv}
    if stdin is not None:
        body["stdin"] = stdin
    return json.dumps(body).encode()


class Handling(unittest.TestCase):
    def broker(self, fake):
        self.audit = []
        broker = switchd.Broker(run=fake, container=lambda: CID, audit="")
        broker.log = lambda **e: self.audit.append(e)
        return broker

    def test_a_read_runs_the_helper_and_returns_its_output(self):
        fake = Fake(stdout=b'{"buttons":true}')
        reply = self.broker(fake).handle(request(["--policy", "--json"]), 1000, 7, CG)
        self.assertEqual(reply, {"exit": 0, "stdout": '{"buttons":true}'})
        self.assertEqual(fake.calls[0][0][-2:], ["--policy", "--json"])
        self.assertEqual(fake.calls[0][1]["env"], {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})
        self.assertNotIn("shell", fake.calls[0][1])

    def test_a_helper_refusal_exit_code_passes_through(self):
        reply = self.broker(Fake(stdout=b'{"result":"refused"}', code=2)).handle(
            request(["--id", "throne", "--state", "on", "--dry-run", "--json"]), 1000, 7, CG)
        self.assertEqual(reply["exit"], 2)

    def test_wrong_peer_runs_nothing(self):
        fake = Fake()
        for uid, cg in ((0, CG), (1000, "0::/user.slice\n")):
            reply = self.broker(fake).handle(request(["--policy", "--json"]), uid, 7, cg)
            self.assertEqual(reply["exit"], 126)
        self.assertEqual(fake.calls, [])

    def test_a_bad_request_runs_nothing_and_says_little(self):
        fake = Fake()
        for raw in (b"not json", request(["--force"]), json.dumps({"argv": ["--policy"], "extra": 1}).encode(), b"[]"):
            self.assertEqual(self.broker(fake).handle(raw, 1000, 7, CG)["exit"], 126)
        self.assertEqual(fake.calls, [])

    def test_a_second_change_is_busy_while_one_runs_but_reads_still_answer(self):
        gate = threading.Event()
        fake = Fake(gate=gate)
        broker = self.broker(fake)
        change = request(["--id", "throne", "--state", "on", "--confirm", TOKEN, "--json"])
        first = []
        thread = threading.Thread(target=lambda: first.append(broker.handle(change, 1000, 7, CG)))
        thread.start()
        while not fake.calls:
            pass
        self.assertEqual(broker.handle(change, 1000, 7, CG)["exit"], 75)
        gate.set()                      # reads do not wait for a change
        self.assertEqual(broker.handle(request(["--policy", "--json"]), 1000, 7, CG)["exit"], 0)
        thread.join()
        self.assertEqual(first[0]["exit"], 0)
        self.assertEqual(broker.handle(change, 1000, 7, CG)["exit"], 0, "the lock is released")

    def test_every_run_is_audited_without_stdin(self):
        broker = self.broker(Fake())
        broker.handle(request(["--hotzones", "confirm", "--enabled", "on", "--zones", "1", "--bonus-percent", "5",
                               "--confirm", TOKEN, "--json"], "SESSION-SECRET"), 1000, 7, CG)
        self.assertEqual([e["event"] for e in self.audit], ["run", "done"])
        self.assertNotIn("SESSION-SECRET", json.dumps(self.audit))

    def test_timeout_and_missing_docker(self):
        def timeout(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1)

        def missing(argv, **kw):
            raise FileNotFoundError()
        self.assertEqual(self.broker(timeout).handle(request(["--policy", "--json"]), 1000, 7, CG)["exit"], 124)
        self.assertEqual(self.broker(missing).handle(request(["--policy", "--json"]), 1000, 7, CG)["exit"], 126)

    def test_oversized_output_is_refused(self):
        reply = self.broker(Fake(stdout=b"x" * (switchd.MAX_OUTPUT + 1))).handle(request(["--policy", "--json"]), 1000, 7, CG)
        self.assertEqual(reply["exit"], 126)


if __name__ == "__main__":
    unittest.main()
