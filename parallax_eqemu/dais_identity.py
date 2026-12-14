"""Verify the supervised Dais process before trusting its account ID."""
import os
from pathlib import Path
import subprocess


def dais_parent():
    """Only the service manager's Dais may submit an authenticated actor."""
    if Path("/.dockerenv").exists():
        return os.geteuid() == 0 and os.environ.get("PARALLAX_DAIS_PEER") == "verified"
    try:
        main = int(subprocess.check_output(["/usr/bin/systemctl", "show", "--property=MainPID",
                                            "--value", "dais.service"], text=True, timeout=5))
        pid = os.getppid()
        for _ in range(4):
            if pid == main and pid > 1:
                return True
            proc = Path("/proc") / str(pid)
            if not (proc / "exe").samefile("/usr/bin/sudo"):
                return False
            pid = int((proc / "stat").read_text().rsplit(")", 1)[1].split()[1])
        return False
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return False
