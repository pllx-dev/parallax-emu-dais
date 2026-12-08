"""The server's own login server configuration, for an install from an edition template (no stock installer):
login.json, written once (mode 0600, never over an existing file), and the reserved account row that sets where new
local login ids start. The database password always comes on stdin, never in argv or the environment."""
import argparse
import json
import os
import sys

from parallax_emu import pins


def login_json(db_password: str) -> dict:
    return {
        "database": {"host": "127.0.0.1", "port": "3306", "db": pins.LOGIN_DATABASE, "user": "eqemu",
                     "password": db_password},
        "account": {"auto_create_accounts": True},
        "worldservers": {"unregistered_allowed": True, "show_player_count": False,
                         "dev_test_servers_list_bottom": False, "special_character_start_list_bottom": False,
                         "reject_duplicate_servers": False},
        "web_api": {"enabled": False, "port": 6000},
        "security": {"mode": 14, "allow_password_login": True, "allow_token_login": True},
        "logging": {"trace": False, "world_trace": False, "dump_packets_in": False, "dump_packets_out": False},
        "client_configuration": {"titanium_port": 5998, "titanium_opcodes": "assets/opcodes/login_opcodes.conf",
                                 "sod_port": 5999, "sod_opcodes": "assets/opcodes/login_opcodes_sod.conf",
                                 "display_expansions": True, "max_expansions_mask": 524287},
    }


def local_login_json(db_password: str, *, database: str, user: str = "eqemu") -> dict:
    """login.json of a server's own login server (it reads the game database's login tables), as the stock installer
    wrote it from EQEmu's login_util/login.json (installer.go:2079), with the opcode paths it set and the web API off.
    user: the database user (a .74 rehearsal has its own)."""
    config = login_json(db_password)
    config["database"].update({"db": database, "user": user})
    return config


def write_new_private(path: str, content: dict) -> bool:
    """content as JSON in a new file, mode 0600; False (nothing written) when path exists, a link included."""
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w") as handle:
        json.dump(content, handle, indent=1)
    return True


def reserved_row_sql(first_id: int, only_if_empty: bool) -> str:
    """New local accounts get MAX(id)+1 (LoginAccountsRepository::GetFreeID); this row makes that first_id.
    Its password '!' is no valid hash, so the account can never log in."""
    columns = ("(id, account_name, account_password, account_email, source_loginserver, last_ip_address, "
               "last_login_date, created_at)")
    values = (f"{int(first_id) - 1}, '{pins.RESERVED_ACCOUNT}', '!', 'reserved: new ids start at "
              f"{int(first_id)}', 'local', '127.0.0.1', NOW(), NOW()")
    if only_if_empty:
        return (f"INSERT INTO login_accounts {columns} SELECT {values} FROM DUAL "
                "WHERE NOT EXISTS (SELECT 1 FROM login_accounts);\n")
    return f"INSERT IGNORE INTO login_accounts {columns} VALUES ({values});\n"


def local_config(file: str, database: str, password: str, user: str = "eqemu") -> int:
    if not password:
        print("no database password on stdin", file=sys.stderr)
        return 2
    if not write_new_private(file, local_login_json(password, database=database, user=user)):
        print(f"{file} exists; not changed", file=sys.stderr)
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    local = commands.add_parser("local-config", help="a new login.json for the server's own login server; the "
                                "database password on stdin")
    local.add_argument("--file", required=True)
    local.add_argument("--database", required=True)
    local.add_argument("--user", default="eqemu")
    reserved = commands.add_parser("reserved-sql")
    reserved.add_argument("--first-id", type=int, required=True)
    reserved.add_argument("--only-if-empty", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "local-config":
        return local_config(args.file, args.database, sys.stdin.read(), args.user)
    sys.stdout.write(reserved_row_sql(args.first_id, args.only_if_empty))
    return 0


if __name__ == "__main__":
    sys.exit(main())
