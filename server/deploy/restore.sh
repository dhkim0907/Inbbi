#!/usr/bin/env bash
# Restore only a trusted dump to a NEW recovery database. Never use bash -x.
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
[[ $# -ge 1 && $# -le 2 ]] || { echo '사용법: bash server/deploy/restore.sh BACKUP.dump [inbbi_recovery_NAME]' >&2; exit 1; }
archive=$1
target=${2:-"inbbi_recovery_$(date -u +%Y%m%d_%H%M%S)_${RANDOM}"}
[[ -f "$archive" && ! -L "$archive" ]] || { echo '정상적인 로컬 백업 파일이 필요합니다.' >&2; exit 1; }
[[ "$target" =~ ^inbbi_recovery_[a-z0-9_]{1,40}$ ]] || { echo '새 inbbi_recovery_ 이름만 허용합니다. 운영 DB는 덮어쓰지 않습니다.' >&2; exit 1; }
compose=(docker compose --env-file "$root/.secrets/production/compose.env" -f "$root/server/deploy/compose.yaml")
if ! "${compose[@]}" exec -T --user postgres db createdb -U inbbi_admin --owner=inbbi_app --template=template0 "$target" >/dev/null 2>&1; then
    echo '복구 DB 생성 실패. 이미 있는 DB는 덮어쓰지 않습니다.' >&2
    exit 1
fi
if ! "${compose[@]}" exec -T --user postgres db pg_restore -U inbbi_admin --role=inbbi_app --dbname="$target" --no-owner --no-privileges --single-transaction --exit-on-error <"$archive" >/dev/null 2>&1; then
    echo '복구 실패. 생성한 복구 DB는 보존됩니다. 운영 연결은 변경하지 않았습니다.' >&2
    exit 1
fi
echo "별도 DB 복구 완료: $target (운영 연결 전환은 수행하지 않음)"
