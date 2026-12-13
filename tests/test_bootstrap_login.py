"""Exercise the actual bootstrap answer path without touching Docker or /srv."""
from pathlib import Path
import subprocess
import tempfile
import unittest

BOOT = Path(__file__).resolve().parents[1] / "deploy/bootstrap/bootstrap.sh"
LOGIN = ("--shared-login", "10.2.3.4", "--shared-login-registered", "yes")


class LoginAnswers(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.answers = Path(temp.name) / "answers.env"

    def prepare(self, *flags, ok=True):
        result = subprocess.run(["bash", "-c", """
            source "$1"
            state_dir=$2
            shift 2
            profile_name='' era='' hostname='' display_name='' timezone='' bind_ip='' advertise=''
            mesh='' tunnel='' portal_hostname='' shared_login='' shared_registered=''
            parse_args --profile vps-docker --era 6 --hostname example "$@"
            collect_answers
            prepare_answers
        """, "test", str(BOOT), str(self.answers.parent), *flags], capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)

    def test_registered_and_resume(self):
        self.prepare(*LOGIN)
        saved = self.answers.read_text()
        self.assertIn("PARALLAX_SHARED_LOGIN=10.2.3.4\nPARALLAX_SHARED_LOGIN_REGISTERED=yes\n", saved)
        self.prepare()
        self.prepare(*LOGIN)
        self.prepare("--shared-login", "10.2.3.5", ok=False)
        self.prepare("--shared-login-registered", "no", ok=False)
        self.assertEqual(saved, self.answers.read_text())

    def test_legacy_and_manual_pair(self):
        self.prepare()
        original = self.answers.read_text()
        self.assertNotIn("SHARED_LOGIN", original)
        self.prepare(*LOGIN, ok=False)
        self.answers.write_text(original + "PARALLAX_SHARED_LOGIN_REGISTERED=yes\n"
                                "PARALLAX_DAIS_BIND_IP=127.0.0.1\nPARALLAX_SHARED_LOGIN=100.64.0.9\n")
        self.prepare()
        self.prepare("--shared-login", "100.64.0.9")
        self.prepare("--shared-login", "100.64.0.9", "--shared-login", "10.0.0.1", ok=False)

    def test_refuse_invalid_or_incomplete(self):
        self.prepare("--shared-login", "10.1.1.1", ok=False)
        self.prepare("--shared-login-registered", "yes", ok=False)
        self.prepare(*LOGIN, ok=True)
        original = self.answers.read_text()
        for bad in ("127.0.0.1", "8.8.8.8", "10.0.0.256", "10.0.0.01", "100.128.1.1", "10.0.0.1=x"):
            with self.subTest(bad=bad):
                self.answers.write_text(original.replace("10.2.3.4", bad))
                self.prepare(ok=False)
        for bad in (original.replace("=yes", "=maybe"), original.replace("=yes", "=no"),
                    original + "PARALLAX_SHARED_LOGIN=10.2.3.4\n", original + "UNRELATED=yes\n",
                    original.replace("PARALLAX_SHARED_LOGIN_REGISTERED=yes\n", "")):
            self.answers.write_text(bad)
            self.prepare(ok=False)
