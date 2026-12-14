"""The db memory limit and its buffer pool move together, and verify catches a game container cut off from the database."""
import importlib.util
import os
import subprocess
import unittest

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy", "docker", "parallax_docker.py")
_spec = importlib.util.spec_from_file_location("parallax_docker_res", _PATH)
pd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pd)

MIB = 1024 ** 2


def docker(limits, pool, tcp):
    def call(argv, **kw):
        if argv[1] == "inspect":
            return subprocess.CompletedProcess(argv, 0, str(limits[argv[-1]]) + "\n", "")
        if "mariadb" in argv:
            return subprocess.CompletedProcess(argv, 0, f"{pool}\n", "")
        return subprocess.CompletedProcess(argv, 0 if argv[2] in tcp else 1, "", "")
    return call


class Resources(unittest.TestCase):
    def test_pool_follows_the_limit(self):
        self.assertEqual(pd.db_pool("2560m"), "1024M")
        self.assertEqual(pd.db_pool("4g"), "1638M")
        self.assertEqual(pd.db_pool("512m"), "256M")

    def test_default_limit_leaves_the_headroom_over_its_pool(self):
        limit = pd.parse_bytes(pd.DEFAULTS["PARALLAX_MEM_DB"])
        self.assertGreaterEqual(limit, pd.parse_bytes(pd.db_pool(pd.DEFAULTS["PARALLAX_MEM_DB"])) + pd.DB_HEADROOM)

    def test_the_old_1536m_limit_with_a_512m_pool_fails_verify(self):
        d = docker({"parallax-db": 1536 * MIB, "parallax-game": 5120 * MIB}, 512 * MIB, {"parallax-db", "parallax-game"})
        result = pd.resource_check(d, 8 * 1024 * MIB)
        self.assertFalse(result[0][0], result[0][1])
        self.assertTrue(result[1][0] and result[2][0])

    def test_new_sizing_passes_on_an_8gb_host(self):
        d = docker({"parallax-db": 2560 * MIB, "parallax-game": 5120 * MIB}, 1024 * MIB, {"parallax-db", "parallax-game"})
        self.assertTrue(all(ok for ok, _ in pd.resource_check(d, 7941 * MIB)))

    def test_limits_that_exceed_the_host_fail(self):
        d = docker({"parallax-db": 4096 * MIB, "parallax-game": 5120 * MIB}, 1024 * MIB, {"parallax-db", "parallax-game"})
        self.assertFalse(pd.resource_check(d, 7941 * MIB)[1][0])

    def test_a_game_without_tcp_to_the_database_fails(self):
        d = docker({"parallax-db": 2560 * MIB, "parallax-game": 5120 * MIB}, 1024 * MIB, {"parallax-db"})
        ok, text = pd.resource_check(d, 7941 * MIB)[2]
        self.assertFalse(ok)
        self.assertIn("stale network namespace", text)


if __name__ == "__main__":
    unittest.main()
