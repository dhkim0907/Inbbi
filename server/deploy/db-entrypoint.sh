#!/usr/bin/env bash
# Compose file-backed secrets preserve host ownership. Stage root-readable files
# in tmpfs for the official postgres entrypoint after it drops privileges.
set -euo pipefail
install -d -m 700 -o postgres -g postgres /run/inbbi
install -m 600 -o postgres -g postgres "${INBBI_DB_PASSWORD_SOURCE:-/run/secrets/postgres_admin_password}" /run/inbbi/postgres-admin-password
if [[ -f /run/secrets/postgres_app_password ]]; then
    install -m 600 -o postgres -g postgres /run/secrets/postgres_app_password /run/inbbi/postgres-app-password
fi
exec /usr/local/bin/docker-entrypoint.sh "$@"
