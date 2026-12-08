"""Read the installed server record from a local or container host."""
from parallax_emu import pins


class RecordUnreadable(RuntimeError):
    """The era record could not be read (the database or SSH failed), which is not the same as no record."""


MISSING_TABLE = "ERROR 1146"  # mysql: table doesn't exist


def server_record(host) -> dict | None:
    """The parallax_server row; None only when the table or the row does not exist."""
    done = host.run(f"mysql -N --batch \"$(jq -r .server.database.db {pins.SERVER_DIR}/eqemu_config.json)\" "
                    "-e 'SELECT edition, era, pack_version, hardening_version, throne FROM parallax_server WHERE id = 1'",
                    check=False)
    if done.returncode:
        if MISSING_TABLE in (done.stderr or ""):
            return None
        error = (done.stderr or "").strip() or (done.stdout or "").strip() or f"exit {done.returncode}"
        raise RecordUnreadable(error.splitlines()[-1])
    if not done.stdout.strip():
        return None
    fields = done.stdout.strip().split("\t")
    if len(fields) != 5:
        raise RecordUnreadable(f"unexpected reply {done.stdout.strip()[:200]!r}")
    edition, era_value, pack_version, hardening, throne = (None if v in ("NULL", "") else v for v in fields)
    return {"edition": edition, "era": None if era_value is None else int(era_value), "pack_version": pack_version,
            "hardening_version": hardening, "throne": None if throne is None else int(throne)}
