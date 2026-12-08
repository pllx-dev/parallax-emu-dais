"""The Fellowships aura-kits child step (fellowships.py has the data and the reasons): the standard step commands
under its own name, so remote/tradeskills_undo.sh (`python3 -m parallax_eqemu.eradata.$STEP`) can run it."""

import sys

from parallax_eqemu.eradata import fellowships as fs
from parallax_eqemu.eradata import imports

STEP = fs.KITS_STEP


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    command, rest = (args[0], args[1:]) if args else ("", [])
    try:
        directory = rest[rest.index("--dir") + 1] if "--dir" in rest else fs.DATA_DIR
        commands = {"apply-sql": lambda: imports.apply_sql(fs.KITS_CONFIG, fs.load_kits(directory)),
                    "restore-sql": lambda: imports.restore_sql(fs.KITS_CONFIG),
                    "check-sql": lambda: imports.check_sql(fs.KITS_CONFIG, fs.load_kits(directory)),
                    "checks-sql": lambda: fs.kits_checks_sql(fs.load_kits(directory)),
                    "undo-sql": lambda: imports.undo_sql(fs.KITS_CONFIG),
                    "status-sql": lambda: imports.status_sql(fs.KITS_CONFIG),
                    "held-sql": lambda: imports.held_sql(fs.KITS_CONFIG)}
        if command not in commands:
            print("usage: python3 -m parallax_eqemu.eradata.fellowship_kits " + " | ".join(commands) + " [--dir D]",
                  file=sys.stderr)
            return 2
        sys.stdout.write(commands[command]())
    except (ValueError, OSError, KeyError, IndexError) as error:
        print(f"fellowship_kits {command}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
