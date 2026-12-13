"""Read process identity as the game account without sharing the caller's credentials."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys


class GameProbe:
    def __init__(self, uid, gid):
        if any(type(value) is not int or value <= 0 for value in (uid, gid)):
            raise ValueError("unprivileged game account required")
        self.uid, self.gid = uid, gid

    def _read(self, kind, *args):
        try:
            done = subprocess.run(
                [sys.executable, "-I", "-B", str(Path(__file__).resolve())],
                user=self.uid, group=self.gid, extra_groups=(), cwd="/", close_fds=True,
                env={"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"},
                input=json.dumps([self.uid, self.gid, kind, args]), capture_output=True,
                timeout=6, text=True, check=True)
            return json.loads(done.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise RuntimeError("game identity probe failed") from exc

    def _listener(self, kind, *args):
        value = self._read(kind, *args)
        if value is not None and not (isinstance(value, str) and re.fullmatch(r"[1-9]\d*:[1-9]\d*:[1-9]\d*(?:,[1-9]\d*)*", value)):
            raise ValueError("invalid listener identity")
        return value

    def world(self, server, executable, port):
        return self._listener("world", str(server), str(executable), port)

    def dais(self, unit, port, executable):
        identity = self._read("dais", unit, port, str(executable))
        if identity is not None and not (isinstance(identity, str) and
                                         re.fullmatch(r"[1-9]\d*(?::[1-9]\d*){5}", identity)):
            raise ValueError("invalid service identity")
        return identity

    def zones(self, server, executable, pids):
        values = self._read("zones", str(server), str(executable), pids)
        if not isinstance(values, list) or len(values) != len(pids) or any(
                tick is not None and (type(tick) is not int or tick <= 0) for tick in values):
            raise ValueError("invalid zone process identities")
        return values


def main():
    uid, gid, kind, args = json.load(sys.stdin)
    if uid <= 0 or gid <= 0 or os.getresuid() != (uid,)*3 or os.getresgid() != (gid,)*3 or os.getgroups():
        raise ValueError("unexpected probe credentials")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if kind == "world":
        from parallax_eqemu.hotzones_local import WorldListener
        server, executable, port = args
        return WorldListener(server, executable, uid, port)()
    if kind == "zones":
        from parallax_eqemu.hotzones_world import ZoneProcessIdentity
        server, executable, pids = args
        identity = ZoneProcessIdentity(executable, server, uid)
        return [identity(pid) for pid in pids]
    if kind == "dais":
        from parallax_eqemu.hotzones_auth import SystemdDaisListener
        unit, port, executable = args
        return SystemdDaisListener(unit, port, executable, uid).container()
    raise ValueError("unknown probe")


if __name__ == "__main__":
    print(json.dumps(main()))
