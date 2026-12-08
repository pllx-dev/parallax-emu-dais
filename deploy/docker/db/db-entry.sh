#!/bin/bash
# The db container's start: a first boot makes the system tables (root by unix_socket only), then MariaDB runs in
# the foreground as mysql. SIGTERM (compose stop, 60 s grace) gives a clean InnoDB shutdown.
set -euo pipefail
chown mysql:mysql /var/lib/mysql /run/mysqld
if [ ! -d /var/lib/mysql/mysql ]; then
    echo "[db] first boot: creating the system tables"
    mariadb-install-db --user=mysql --datadir=/var/lib/mysql --auth-root-authentication-method=socket \
        --skip-test-db >/dev/null
fi
exec mariadbd --user=mysql "$@"
