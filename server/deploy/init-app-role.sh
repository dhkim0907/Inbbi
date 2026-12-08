#!/usr/bin/env bash
# Official postgres entrypoint runs this on a NEW volume only. Never enable xtrace.
set -euo pipefail
password=$(cat /run/inbbi/postgres-app-password)
[[ "$password" =~ ^[A-Za-z0-9_-]{43,}$ ]] || { echo '앱 DB 비밀 설정 오류' >&2; exit 1; }
# The validated generated password is passed through stdin, never argv/env/logs.
if ! printf "SET log_statement = 'none';\nSET log_min_error_statement = 'panic';\nCREATE ROLE inbbi_app LOGIN PASSWORD '%s';\nALTER DATABASE inbbi OWNER TO inbbi_app;\nGRANT USAGE, CREATE ON SCHEMA public TO inbbi_app;\n" "$password" | psql --username "$POSTGRES_USER" --dbname inbbi --set ON_ERROR_STOP=1 >/dev/null 2>&1; then
    unset password
    echo '앱 DB 역할 초기화 실패' >&2
    exit 1
fi
unset password
