"""Compatibility entry point for template production and verification."""
from parallax_emu.template import (INSTALL_FILES, MANIFEST, REFERENCE_TABLES, SCHEMA, build_manifest,
                                   carried_pack, carried_rows, check_carried, edition, installable,
                                   main, requirements, verify)

if __name__ == "__main__":
    raise SystemExit(main())
