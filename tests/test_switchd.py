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
    def test_numeric_actor_requires_supervised_dais(self):
        from unittest.mock import patch
        fake = Fake()
        raw = request(["--setting", "mercs_a.melee_wait", "--value", "0", "--dry-run",
                       "--json", "--who", "dais-user-3"])
        with patch.object(switchd, "dais_peer", return_value=False):
            self.assertEqual(self.broker(fake).handle(raw, 1000, 7, CG)["exit"], 126)
            self.assertFalse(fake.calls)
        with patch.object(switchd, "dais_peer", return_value=True):
            self.assertEqual(self.broker(fake).handle(raw, 1000, 7, CG)["exit"], 0)
            self.assertIn("PARALLAX_DAIS_PEER=verified", fake.calls[0][0])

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


class FakeDocker:
    """Stands in for the docker CLI: container state and TCP reachability per container, and every restart recorded."""
    def __init__(self, running=("parallax-db", "parallax-game"), tcp=("parallax-db", "parallax-game")):
        self.running, self.tcp, self.restarts = set(running), set(tcp), []

    def __call__(self, argv, **kw):
        cmd = argv[1]
        name = argv[-1] if cmd in ("inspect", "restart") else argv[2]
        if cmd == "inspect":
            return subprocess.CompletedProcess(argv, 0 if name in self.running else 1,
                                               "true\n" if name in self.running else "", "")
        if cmd == "restart":
            self.restarts.append(name)
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        if cmd == "exec":
            return subprocess.CompletedProcess(argv, 0 if name in self.tcp else 1, b"", b"")
        raise AssertionError(argv)


class NetGuard(unittest.TestCase):
    """The game container shares the db's network namespace; a db restart strands it (healthchecks still pass)."""
    def guard(self, docker, now=lambda: 1000.0):
        self.events = []
        return switchd.NetGuard(run=docker, clock=now, log=lambda **e: self.events.append(e))

    def test_healthy_does_nothing(self):
        docker = FakeDocker()
        guard = self.guard(docker)
        self.assertEqual([guard.step() for _ in range(5)], ["ok"] * 5)
        self.assertEqual(docker.restarts, [])

    def test_restarts_the_game_after_three_probes_and_only_the_game(self):
        docker = FakeDocker(tcp=("parallax-db",))
        guard = self.guard(docker)
        self.assertEqual([guard.step() for _ in range(3)], ["suspect", "suspect", "restarted"])
        self.assertEqual(docker.restarts, ["parallax-game"])
        self.assertEqual([e["event"] for e in self.events], ["netguard-restart", "netguard-restarted"])

    def test_one_blip_resets_the_count(self):
        docker = FakeDocker(tcp=("parallax-db",))
        guard = self.guard(docker)
        guard.step(); guard.step()
        docker.tcp.add("parallax-game")
        self.assertEqual(guard.step(), "ok")
        docker.tcp.discard("parallax-game")
        self.assertEqual([guard.step() for _ in range(2)], ["suspect", "suspect"])
        self.assertEqual(docker.restarts, [])

    def test_a_down_database_is_not_the_games_fault(self):
        docker = FakeDocker(tcp=())              # db answers nothing either: a restart in progress or a real outage
        guard = self.guard(docker)
        self.assertEqual([guard.step() for _ in range(6)], ["ok"] * 6)
        self.assertEqual(docker.restarts, [])

    def test_an_operators_stopped_game_or_db_is_left_alone(self):
        for running in (("parallax-db",), ("parallax-game",), ()):
            docker = FakeDocker(running=running, tcp=())
            guard = self.guard(docker)
            self.assertEqual([guard.step() for _ in range(5)], ["idle"] * 5)
            self.assertEqual(docker.restarts, [])

    def test_cooldown_stops_a_restart_loop(self):
        clock = [1000.0]
        docker = FakeDocker(tcp=("parallax-db",))
        guard = self.guard(docker, lambda: clock[0])
        [guard.step() for _ in range(3)]
        clock[0] += 10
        self.assertEqual([guard.step() for _ in range(3)], ["suspect", "suspect", "cooling"])
        clock[0] += switchd.GUARD_COOLDOWN
        self.assertEqual(guard.step(), "restarted")        # still stranded after the cooldown: try again
        self.assertEqual(docker.restarts, ["parallax-game", "parallax-game"])

    def test_three_restarts_an_hour_then_it_gives_up(self):
        clock = [1000.0]
        docker = FakeDocker(tcp=("parallax-db",))
        guard = self.guard(docker, lambda: clock[0])
        for _ in range(3):
            self.assertEqual([guard.step() for _ in range(3)][-1], "restarted")
            clock[0] += switchd.GUARD_COOLDOWN + 1
        self.assertEqual([guard.step() for _ in range(4)], ["suspect", "suspect", "capped", "capped"])
        self.assertEqual(len(docker.restarts), 3)
        self.assertEqual([e["event"] for e in self.events].count("netguard-gave-up"), 1)
        clock[0] += 3600
        self.assertEqual(guard.step(), "restarted")


if __name__ == "__main__":
    unittest.main()
