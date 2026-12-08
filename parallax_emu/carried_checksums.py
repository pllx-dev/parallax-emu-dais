"""Logical checksums of the whole tables changed by a template's recorded audit layer."""
import hashlib
import re
import subprocess

_IDENTIFIER = re.compile(r"[A-Za-z0-9_]+")
_DIGEST = re.compile(r"[0-9a-f]{64}")
# A plain dump reload loses the sign of numeric -0. Quoted fields (including escaped
# quotes and commas) are opaque. Keep the decimal scale of FLOAT(M,D).
_ZERO_OR_STRING = re.compile(rb"'(?:[^'\\]|\\.)*'|(?<=[(,])-0(?:\.0+)?(?=[,)])")

# layer.apply_sql records one inverse per change. Select just the operation and
# table once for each kind of inverse, including tables whose last row was deleted.
_INVENTORY = """SELECT DISTINCT layer, CASE WHEN undo_sql LIKE 'UPDATE %'
    THEN SUBSTRING_INDEX(undo_sql, ' ', 2) ELSE SUBSTRING_INDEX(undo_sql, ' ', 3) END
    FROM parallax_audit_undo"""


def valid(checksums) -> bool:
    return isinstance(checksums, dict) and bool(checksums) and all(
        isinstance(name, str) and _IDENTIFIER.fullmatch(name) and
        isinstance(digest, str) and _DIGEST.fullmatch(digest) for name, digest in checksums.items())


def layer_tables(database: str, layer: str) -> list[str]:
    if not _IDENTIFIER.fullmatch(database):
        raise ValueError("invalid database name")
    output = subprocess.check_output(["mysql", "-NB", database, "-e", _INVENTORY], text=True)
    tables = set()
    for line in output.splitlines():
        recorded, operation = line.split("\t", 1)
        if recorded == layer:
            match = re.fullmatch(r"(?:UPDATE|REPLACE INTO|DELETE FROM) ([A-Za-z0-9_]+)", operation)
            if not match:
                raise ValueError("unrecognized operation in the audit layer's undo records")
            tables.add(match[1])
    if not tables:
        raise ValueError("no tables in the template layer's undo records")
    return sorted(tables)


def row_digest(stream, table: str) -> str:
    """Hash sorted, fixed-size row digests so storage order is immaterial and duplicates count."""
    prefix = f"INSERT INTO `{table}` VALUES (".encode("ascii")
    hashes = []
    for line in stream:
        if line.startswith(prefix) and line.endswith(b");\n"):
            if b"-0" in line:
                line = _ZERO_OR_STRING.sub(lambda m: m[0].removeprefix(b"-"), line)
            hashes.append(hashlib.sha256(line).digest())
        elif line.strip() and not line.startswith((b"/*", b"--")):
            raise ValueError(f"unexpected dump record for {table}")
    hashes.sort()
    digest = hashlib.sha256()
    for row in hashes:
        digest.update(row)
    return digest.hexdigest()


def collect(database: str, layer: str) -> dict[str, str]:
    checksums = {}
    for table in layer_tables(database, layer):
        # One escaped INSERT per row. Dump numeric values at the same precision as
        # the template, preserve binary fields, and keep TIMESTAMPs in UTC.
        args = ["mysqldump", "--single-transaction", "--skip-lock-tables", "--compact",
                "--no-create-info", "--skip-triggers", "--hex-blob", "--skip-extended-insert",
                "--default-character-set=utf8mb4", "--tz-utc", database, table]
        with subprocess.Popen(args, stdout=subprocess.PIPE) as dump:
            with dump.stdout as rows:
                checksums[table] = row_digest(rows, table)
            if dump.wait():
                raise ValueError(f"could not dump {table} for its carried checksum")
    return checksums
