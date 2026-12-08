#!/usr/bin/env bash
# The root half of an install from an edition template (PLAN v2, coordinator approved 2026-12-04): Ubuntu 24.04's
# packages, the server user and EQEmu Perl, with no stock EQEmu installer, no sudo, and nothing from EQEmu, PEQ,
# GitHub or Spire (Ubuntu's apt only; CPAN offline from pinned tarballs when CPAN_DIR is staged). Run as root, then
# template_install.sh. The Docker profile runs it in the image build (DB_SERVER=none: the database is its own
# container); a native install runs it on the new container (DB_SERVER=local).
# The package list is base_install.sh's own plus the runtime half of what the official installer apt-installed
# (spire@95ef0be30e4a internal/eqemuserver getUbuntuPackages, as Dockerfile.game's final stage keeps it): the
# libraries the engine build links (lua, luabind, perl, sodium, ssl, mariadb) and the tools our scripts call.
# base_install.sh (vanilla editions, with the official installer) keeps its own copy of these steps.
# Env: UBUNTU_SNAPSHOT (settings.UBUNTU_SNAPSHOT), DB_SERVER (local|none), CPAN_DIR (optional: pinned CPAN tarballs
#      with ORDER and SHA256SUMS), PKG, SERVER_USER, SERVER_DIR.
set -Eeuo pipefail
# shellcheck disable=SC2154  # rc is assigned inside the trap
trap 'rc=$?; echo "[parallax] FAILED at host_setup.sh line $LINENO: $BASH_COMMAND (exit $rc)" >&2' ERR
PKG="${PKG:-/opt/parallax-eqemu}"
DB_SERVER="${DB_SERVER:-local}"
case "$DB_SERVER" in local|none) ;; *) echo "DB_SERVER must be local or none, not '$DB_SERVER'"; exit 2 ;; esac
# the dated Ubuntu snapshot (settings.UBUNTU_SNAPSHOT) for these apt runs only; the host's own apt is left as it is
[[ "${UBUNTU_SNAPSHOT:-}" =~ ^[0-9]{8}T[0-9]{6}Z$ ]] \
    || { echo "UBUNTU_SNAPSHOT must be a snapshot id like 20261204T000000Z, not '${UBUNTU_SNAPSHOT:-}'"; exit 2; }
# shellcheck source=remote/lib.sh
. "$PKG/remote/lib.sh"
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8

log "packages"
apt-get update -qq --snapshot "$UBUNTU_SNAPSHOT"
apt-get install -y -qq --snapshot "$UBUNTU_SNAPSHOT" --no-install-recommends wget jq netcat-openbsd zstd python3 \
    locales curl ca-certificates mariadb-client libmariadb-dev libmariadb-dev-compat build-essential polkitd cron \
    procps iproute2 file gzip tzdata \
    util-linux unzip zip telnet net-tools inotify-tools iputils-ping debconf-utils minizip lua5.1 liblua5.1-0-dev \
    libluabind-dev libperl-dev libsodium-dev libssl-dev libio-stringy-perl libjson-perl >/dev/null
locale-gen en_US.UTF-8 >/dev/null
if [ "$DB_SERVER" = local ]; then
    apt-get install -y -qq --snapshot "$UBUNTU_SNAPSHOT" mariadb-server >/dev/null
    systemctl enable --now mariadb >/dev/null
fi

log "user $SERVER_USER"
id "$SERVER_USER" >/dev/null 2>&1 || useradd -m -s /bin/bash "$SERVER_USER"
install -d -o "$SERVER_USER" -g "$(id -gn "$SERVER_USER")" "$SERVER_DIR"

log "EQEmu Perl"
rm -rf /opt/eqemu-perl
tar -xzf "$PKG/artifacts/eqemu-perl.tar.gz" -C /opt
chown -R "$SERVER_USER:$(id -gn "$SERVER_USER")" /opt/eqemu-perl
# cpanm is vendored (App::cpanminus 1.7049, pinned in settings); CPAN builds run as the server user with an empty
# environment, so they never see a secret. DBD::mysql 4.050 builds against libmariadb (mysql_config from -compat).
if [ -n "${CPAN_DIR:-}" ]; then
    (cd "$CPAN_DIR" && sha256sum -c --quiet --strict SHA256SUMS) \
        || { echo "REFUSED: the CPAN tarballs in $CPAN_DIR do not match their pins"; exit 1; }
    while read -r tarball; do
        runuser -u "$SERVER_USER" -- env -i HOME="/home/$SERVER_USER" PATH=/opt/eqemu-perl/bin:/usr/bin:/bin \
            LC_ALL=C.UTF-8 /opt/eqemu-perl/bin/perl "$PKG/remote/vendor/cpanm" --notest \
            --mirror file:///nonexistent --mirror-only "$CPAN_DIR/$tarball" >/dev/null \
            || { echo "cpanm failed on $tarball (offline; a missing prerequisite is not fetched)"; exit 1; }
    done < "$CPAN_DIR/ORDER"
else
    runuser -u "$SERVER_USER" -- env -i HOME="/home/$SERVER_USER" PATH=/opt/eqemu-perl/bin:/usr/bin:/bin \
        LC_ALL=C.UTF-8 /opt/eqemu-perl/bin/perl "$PKG/remote/vendor/cpanm" --notest Data::Dumper DBD::mysql@4.050 DBI \
        File::Find File::Path JSON List::Util Module::Refresh Net::Telnet Switch >/dev/null
fi
rm -rf "/home/$SERVER_USER/.cpanm"
log "host setup done"
