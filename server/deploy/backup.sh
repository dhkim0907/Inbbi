#!/usr/bin/env bash
# Run from a trusted administrator terminal. Never use bash -x.
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
backup_dir=${1:-"$root/.secrets/backups"}
[[ ! -L "$backup_dir" ]] || { echo '백업 디렉터리 심볼릭 링크는 허용하지 않습니다.' >&2; exit 1; }
if [[ ! -d "$backup_dir" ]]; then
    mkdir -p -- "$backup_dir"
    chmod 700 -- "$backup_dir"
fi
tmp=$(mktemp "$backup_dir/.inbbi-backup-XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
compose=(docker compose --env-file "$root/.secrets/production/compose.env" -f "$root/server/deploy/compose.yaml")
if ! "${compose[@]}" exec -T --user postgres db pg_dump -U inbbi_admin -d inbbi --format=custom >"$tmp" 2>/dev/null; then
    echo '백업 실패. DB 상태를 확인하세요. 비밀을 포함한 원문 오류는 출력하지 않습니다.' >&2
    exit 1
fi
[[ -s "$tmp" ]] || { echo '백업이 비어 있습니다.' >&2; exit 1; }
chmod 600 -- "$tmp"
final="$backup_dir/inbbi-$(date -u +%Y%m%dT%H%M%SZ)-${tmp##*-}.dump"
mv -n -- "$tmp" "$final"
[[ ! -e "$tmp" ]] || { echo '백업 대상 파일이 이미 있습니다.' >&2; exit 1; }
echo "백업 완료: $final"
