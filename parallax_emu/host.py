"""The hosts the public install path runs on: LocalHost (this machine, the public CLI on the server itself) and
DockerHost (the Docker profile's game container, over `docker exec` and `docker cp`).

Every host has the same interface: run, run_input, run_script, put, get, send_files. Environment values (DB_PASSWORD
and the like) travel on stdin as `export` lines, never as argv, which any user could read in the process list
(security review 2026-12-04). The private installer's ssh host (parallax_eqemu.remote) has the same interface; ssh is
not part of the public path."""

import re
import shlex
import shutil
import subprocess

DOCKER_PREFIX = "docker:"
LOCAL = "local"
CONTAINER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def env_header(env: dict | None) -> str:
    return "".join(f"export {key}={shlex.quote(str(value))}\n" for key, value in (env or {}).items())


def package_tar(directory: str) -> list[str]:
    """tar reading NUL-separated paths on stdin: every member root-owned and without group/other write, since root
    runs these files on the server (this machine's owners and g+w must not travel)."""
    return ["tar", "-c", "-C", directory, "--owner=0", "--group=0", "--numeric-owner", "--mode=go-w", "--null",
            "-T", "-"]


class Host:
    """What a host must give: _shell(command), the argv that runs one bash command on it, plus put and get."""
    address = ""

    def _shell(self, command: str) -> list[str]:
        raise NotImplementedError

    def run(self, command: str, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(self._shell("bash -s"), input=env_header(env) + command + "\n",
                              capture_output=True, text=True, check=check)

    def run_input(self, command: str, text: str, check: bool = False) -> subprocess.CompletedProcess:
        """command on the host with text on its stdin."""
        return subprocess.run(self._shell(command), input=text, capture_output=True, text=True, check=check)

    def run_script(self, path: str, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
        with open(path) as handle:
            body = handle.read()
        return subprocess.run(self._shell("bash -s"), input=env_header(env) + body,
                              capture_output=True, text=True, check=check)

    def unpack_command(self, remote_dir: str) -> str:
        return f"tar -x --no-same-owner --no-same-permissions -C {shlex.quote(remote_dir)}"

    def send_files(self, directory: str, files: list[str], remote_dir: str) -> None:
        """Copy files (paths relative to directory) into remote_dir, keeping their paths, as one tar stream."""
        listing = b"".join(path.encode() + b"\0" for path in files)
        with subprocess.Popen(package_tar(directory), stdin=subprocess.PIPE, stdout=subprocess.PIPE) as packer:
            unpacker = subprocess.Popen(self._shell(self.unpack_command(remote_dir)), stdin=packer.stdout)
            packer.stdout.close()
            try:
                packer.stdin.write(listing)
                packer.stdin.close()
            except BrokenPipeError:
                pass                        # tar or the host side stopped early; their exit codes say why
            finally:
                unpacked = unpacker.wait()
        if unpacked:
            raise subprocess.CalledProcessError(unpacked, "tar -x on the host")
        if packer.returncode:
            raise subprocess.CalledProcessError(packer.returncode, "tar -c")


class LocalHost(Host):
    address = LOCAL

    def _shell(self, command: str) -> list[str]:
        return ["bash", "-c", command]

    @staticmethod
    def _copy(source: str, target: str) -> None:
        subprocess.run(["cp", "-r", "--", source, target], check=True)

    def put(self, local: str, remote_path: str) -> None:
        self._copy(local, remote_path)

    def get(self, remote_path: str, local: str) -> None:
        self._copy(remote_path, local)


def container_name(address: str) -> str:
    name = address[len(DOCKER_PREFIX):] if address.startswith(DOCKER_PREFIX) else ""
    if not CONTAINER.fullmatch(name):
        raise ValueError(f"{address!r} is not docker:<container name>")
    return name


class DockerHost(Host):
    def __init__(self, address: str, *_ignored, **_also_ignored):
        self.container = container_name(address)
        self.address = address
        self.options: list[str] = []      # no ssh here: a code path that builds an ssh line fails loudly

    def _exec(self, *argv: str) -> list[str]:
        return ["docker", "exec", "-i", "-u", "root", self.container, *argv]

    def _shell(self, command: str) -> list[str]:
        return self._exec("bash", "-c", command) if command != "bash -s" else self._exec("bash", "-s")

    def _target(self) -> str:
        raise RuntimeError(f"{self.address} is a container, not an ssh target")

    _ssh = _shell                          # the private remote.Host's name for the same thing

    def put(self, local: str, remote_path: str) -> None:
        subprocess.run(["docker", "cp", local, f"{self.container}:{remote_path}"], check=True)

    def get(self, remote_path: str, local: str) -> None:
        subprocess.run(["docker", "cp", f"{self.container}:{remote_path}", local], check=True)


def host_for(address: str) -> Host:
    """The public path's host for an address: 'local' or docker:<container>."""
    if address == LOCAL:
        return LocalHost()
    if address.startswith(DOCKER_PREFIX):
        return DockerHost(address)
    raise ValueError(f"{address!r}: the public install runs on 'local' or docker:<container>")
