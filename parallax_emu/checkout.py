"""Read tracked files from the installer checkout."""
import fnmatch
import subprocess


def git(repo: str, *args: str) -> list[str]:
    """git run in repo, named safe: root on CT 101 reads a checkout owned by an unmapped uid, which git refuses."""
    return ["git", "-c", f"safe.directory={repo}", "-C", repo, *args]


def tracked_files(repo: str, parts: tuple[str, ...]) -> list[str]:
    """The files git tracks under parts (working-tree content): stray untracked files never reach a server."""
    done = subprocess.run(git(repo, "ls-files", "-z", "--", *parts), capture_output=True, check=True)
    return sorted(path for path in done.stdout.decode().split("\0") if path)


def rules(text):
    include, exclude = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        (exclude if line.startswith("!") else include).append(line.lstrip("!"))
    return include, exclude


def selected(path, include, exclude):
    allowed = any(path.startswith(rule) if rule.endswith("/") else path == rule for rule in include)
    return allowed and not any(fnmatch.fnmatchcase(path.casefold(), rule.casefold()) for rule in exclude)
