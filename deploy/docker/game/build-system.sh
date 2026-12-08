#!/usr/bin/env bash
# Image build, builder stage only (PLAN v2, coordinator approved 2026-12-04): remote/host_setup.sh with no database
# server (the database is its own container) and the pinned CPAN tarballs offline. No database, no stock EQEmu
# installer, no credential: the first run installs the server from the edition template (template_install.sh).
# Leaves /home/eqemu and /opt/eqemu-perl for the final stage, which has no sudo.
set -euo pipefail
export PKG=/opt/parallax-eqemu
umask 022
# Every input an eqemu-run step reads (cpanm, the CPAN tarballs) readable by others, whatever modes the build context
# arrived with (VPS smoke 1: a 0700 context dir made `perl .../cpanm` fail as eqemu). Executables keep their bit.
chmod -R u=rwX,go=rX /opt/parallax-eqemu /build/cpan
UBUNTU_SNAPSHOT="${UBUNTU_SNAPSHOT:?the build arg}" DB_SERVER=none CPAN_DIR=/build/cpan bash "$PKG/remote/host_setup.sh"
rm -rf /build/cpan
