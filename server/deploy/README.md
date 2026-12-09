# Ubuntu 26.04 · Oracle 배포 준비

2026-10-20 기준 **실배포 전 준비 자료**다. Oracle 계정·VM·공개 DNS·TLS·실제 PostgreSQL·Docker build는 아직 검증하지 않았다. 아래 운영 명령은 검증 환경을 확보하고 담당자가 검토한 후 사용한다. 이 작업은 외부 자원 생성·계정 가입·학교 로그인·배포를 실행하지 않았다.

## 계정 가입 전에 준비할 것

- 운영 담당자·결제/예산 알림·원하는 리전·도메인 소유권·보관할 SSH 공개 키를 정한다. Oracle 무료 리소스는 리전 용량과 계정 조건에 영향을 받으므로 확보나 무료 운영을 보장하지 않는다. [Oracle Always Free 안내](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)를 가입 시 다시 확인한다.
- Ubuntu 26.04 이미지 제공 여부, VM의 amd64/arm64 아키텍처와 메모리를 확인한다. 현재 compose의 API 메모리 제한은 2GiB이고 PostgreSQL·프록시·호스트 여유 메모리가 추가로 필요하다. 작은 VM에서 강제로 실행하지 않는다. Oracle 플랫폼 이미지 제공 여부는 실제 콘솔에서 확인해야 한다.
- 실제 API 도메인과 Flutter 웹의 HTTPS 출처를 정한다. 가능하면 같은 사이트의 서브도메인을 사용한다. 현재 기본 SameSite=Lax이며 교차 사이트 사용은 None/Secure와 브라우저 정책을 별도로 검증한다.
- 이후 VM을 만든다면 SSH 22는 관리자 IP로 제한하고, 서비스 공개는 80/443만 허용한다. 5432·8766은 열지 않는다. 보안 목록/NSG와 호스트 방화벽을 함께 확인한다. Docker 공개 포트는 UFW 규칙을 우회할 수 있으므로 [Docker Ubuntu 설치 안내](https://docs.docker.com/engine/install/ubuntu/)의 방화벽 조건도 적용한다. 이 문서는 OS apt 저장소를 변경하지 않는다.

## 이미지와 네트워크 경계

`server/Dockerfile`은 저장소 루트 build context에서 lock과 `server/inbbi_server/`만 복사한다. `config/`, `.secrets/`, 전체 저장소를 복사하지 않는다. 루트 `.dockerignore`도 함께 적용해야 한다. 서버는 단일 API worker이며 init·1GiB shared memory·PID/CPU/메모리 제한을 둔다. UID/GID 1000으로 실행하고 추가 capability·privileged·unconfined 설정을 사용하지 않는다.

[Playwright Python Docker 문서](https://playwright.dev/python/docs/docker)는 1.63.0-resolute를 Ubuntu 26.04 이미지로 명시하고 SDK/이미지 버전 일치를 요구한다. [v1.63.0 upstream Dockerfile](https://github.com/microsoft/playwright-python/blob/v1.63.0/utils/docker/Dockerfile.resolute)은 pwuser를 생성하지만 UID를 고정하지 않는다. 따라서 이 이미지에서는 UID/GID1000이 있으면 재사용하고 없으면 생성하며 별도 home을 소유하게 한다. 이미지 pull/build 전에는 해당 아키텍처와 브라우저 실행을 검증했다고 주장할 수 없다.

공식 이미지는 테스트/개발 용도로 안내되어 있다. 현재 Chromium 실행은 기본 Playwright 설정을 유지한다. nonroot만으로 Chromium sandbox 사용이 입증되는 것은 아니다. 배포 전 실제 Chromium 기동과 호스트 보안 정책을 검증하고, 이 컨테이너를 일반적인 임의 URL 탐색에 사용하지 않는다. 권한 오류를 해결하기 위해 임의로 privileged/unconfined를 추가하지 않는다.

| 서비스 | 내부 주소 | 공개 |
| --- | --- | --- |
| Caddy | 172.30.0.2 | 호스트 TCP 80/443 |
| API | 172.30.0.3:8766 | 없음 |
| PostgreSQL 17 | 172.30.0.4:5432 | 없음 |
| 일회성 migration | 172.30.0.5 | 없음 |

서브넷은 `172.30.0.0/24`다. 호스트/VPN/다른 Docker 네트워크와 겹치면 compose와 `trustedProxyIps`를 함께 검토한다. API는 `0.0.0.0`에 바인드하되 Caddy `.2`만 forwarded header 발신자로 신뢰한다. 이 내부 네트워크에 다른 비신뢰 컨테이너를 붙이지 않는다. API는 학교 HTTPS 접근이 필요하므로 네트워크를 internal로 막지 않았다.

PostgreSQL은 `postgres:17-bookworm`, Caddy는 `caddy:2-alpine` 계열이다. 이 태그는 minor/patch가 움직일 수 있으므로 공개 전 검증된 digest로 고정하고 정기 업데이트 정책을 정한다. PostgreSQL major 변경은 볼륨 이미지 교체로 처리하지 않는다.

## 비밀 설정 생성

운영 Ubuntu에서 프로젝트 소유 UID1000 사용자 또는 root로 실행한다. 아래 변수는 공개 도메인/출처이며 비밀이 아니다. 실제 값을 입력해야 하고 `example.com`, `.test` 같은 예시 도메인은 생성기가 거절한다.

```bash
read -r -p '실제 API DNS 도메인: ' api_domain
read -r -p 'Flutter 웹 HTTPS 출처(경로 없이): ' web_origin
python3 server/deploy/generate_config.py --domain "$api_domain" --allowed-origin "$web_origin"
unset api_domain web_origin
```

여러 웹 출처는 `--allowed-origin`을 반복한다. 생성기는 다음 파일을 **단독 생성하며 하나라도 이미 있으면 모두 거절**한다. 비밀 값은 출력하지 않는다. 다시 실행하거나 삭제 후 재생성하여 키를 바꾸지 않는다.

- `.secrets/production/postgres-admin-password`: DB 관리 비밀번호.
- `.secrets/production/postgres-app-password`: 별도 앱 역할 비밀번호.
- `.secrets/production/compose.env`: 공개 DNS 변수만 포함.
- `config/production.local.json`: 앱 DB URL, identityKey, HTTPS 출처, 쿠키/프록시 설정.

POSIX 파일 모드는 0600, 신규 디렉터리는 0700이다. root 생성 시 앱 설정 파일은 UID/GID1000 소유로 둔다. 기존 상위 디렉터리 권한은 자동 변경하지 않는다. Windows ACL 보장은 별도이므로 Windows 생성물을 운영에 그대로 복사하지 말고 Ubuntu에서 생성한다. `config/`와 `.secrets/`의 Git 제외를 확인한다. 설정 본문, DB URL, identityKey, 토큰을 터미널·로그·스크린샷에 출력하지 않는다.

[Compose 파일 secret](https://docs.docker.com/compose/how-tos/use-secrets/)은 파일 bind mount이며 비밀 관리 서비스나 저장 암호화가 아니다. API는 UID1000 소유 config를 read-only secret으로 읽는다. DB는 시작 시 root가 secret을 tmpfs `/run/inbbi`의 postgres 소유 0600 파일로 복사한 뒤 공식 entrypoint로 권한을 낮춘다. host 파일의 0600 소유권 때문에 postgres가 원본 secret을 읽지 못하는 문제를 이 단계에서 해결한다. 비밀은 argv나 환경 변수 값으로 전달하지 않는다.

새 DB 볼륨만 init 스크립트가 실행되어 `inbbi_admin`(관리)과 `inbbi_app`(LOGIN·앱 DB 소유·public schema 생성)을 분리한다. 앱 URL은 superuser가 아닌 `inbbi_app`을 사용한다. 비밀번호 파일 변경만으로 이미 초기화된 DB 비밀번호가 바뀌지 않는다. 역할·비밀번호 교체는 별도 절차로 관리한다.

## 첫 부팅 순서: DB → migration → API/HTTPS

이 절차는 Docker와 Compose plugin을 설치한 **격리 검증 호스트**에서 먼저 수행한다. Docker 설치는 [공식 Ubuntu 문서](https://docs.docker.com/engine/install/ubuntu/)를 따른다. `dc` 함수가 secret 원문을 읽거나 출력하지 않는다.

```bash
dc() { docker compose --env-file .secrets/production/compose.env -f server/deploy/compose.yaml "$@"; }
dc config --quiet
dc build api
dc up -d --wait db
dc --profile maintenance run --rm migrate preflight --config /run/secrets/server_config
dc --profile maintenance run --rm migrate upgrade --config /run/secrets/server_config
dc --profile maintenance run --rm migrate check --config /run/secrets/server_config
# 사전 점검, 적용, 검사가 모두 성공한 후 진행
dc up -d --wait api proxy
curl --fail --silent --show-error "https://$(sed -n 's/^INBBI_DOMAIN=//p' .secrets/production/compose.env)/healthz"
```

root Docker 사용 환경은 각 docker 명령을 해당 관리자 권한으로 실행한다. 운영 API는 시작 시 스키마를 검사한다. 신규 DB와 세션 스키마 `0001`에서 가져오는 DB는 `upgrade` 후 시작한다. `0002`는 기존 세션을 보존하고 I-Class 수집 결과 테이블을 추가한다. 버전 기록 없는 기존 DB를 연결할 때는 백업 후 별도 검증 환경에서 `upgrade --adopt-existing`를 명시한다. cleanup은 다음과 같이 만료 세션과 수집 결과를 정리한다.

```bash
dc --profile maintenance run --rm migrate cleanup --config /run/secrets/server_config
```

Caddy는 실제 도메인이 VM을 가리키고 80/443 접근이 가능해야 인증서를 발급할 수 있다. [Caddy 자동 HTTPS 조건](https://caddyserver.com/docs/automatic-https)을 확인한다. Caddy/API 접근 로그는 활성화하지 않았다. `docker inspect`·전체 환경/설정·브라우저 DEBUG/PWDEBUG를 무차별 출력하지 않는다. 운영 볼륨 삭제 명령을 재시작 절차에 사용하지 않는다.

## 기존 DB를 0002로 올리기

`preflight`는 현재 버전과 스키마 구조를 확인하는 읽기 전용 명령이다. 정상 분류 시 `target=0002`와 아래 상태를 출력하고, 알 수 없는 버전이나 스키마 불일치는 종료 코드 1로 보고한다. 백업 복원과 마이그레이션에 필요한 쓰기 권한은 동일 PostgreSQL 버전의 격리 환경에서 별도로 확인한다. 아래 명령은 첫 부팅 절차의 `dc` 함수를 사용한다.

| 사전 점검 결과 | 다음 단계 |
| --- | --- |
| `empty` | `upgrade`로 초기 스키마를 생성한다. 기존 데이터가 있어야 할 대상에서 빈 DB가 나오면 설정 경로와 DB 이름부터 확인한다. |
| `legacy_adoption_required` | 구조가 일치하는 무버전 세션 DB다. 백업을 복구 DB에 복원해 기존 세션 확인 후 `upgrade --adopt-existing`을 리허설한다. |
| `upgrade_required` | 구조가 일치하는 `0001` DB다. 복구 DB에서 일반 `upgrade`를 리허설한다. |
| `current` | 구조가 일치하는 `0002` DB다. `check`로 최종 상태를 확인한다. |
| 점검 실패 | 적용을 중단하고 연결, 버전, 테이블과 인덱스 구조를 확인한다. |

1. 격리 환경에서 신뢰하는 백업을 새 `inbbi_recovery_...` DB에 복원한다. 복구 DB 이름만 지정한 별도 0600 설정 파일을 준비하고, 같은 애플리케이션 이미지에서 읽기 전용 점검, 업그레이드, 검사 순서로 실행한다. 사용할 경우 `--adopt-existing`은 무버전 구조가 일치하는 리허설에 한해 명시한다.

   ```bash
   dc build api
   # recovery 설정은 실제 복구 DB를 가리키는 별도 값이어야 한다.
   recovery_config="$PWD/config/recovery.local.json"
   recovery() {
     test -f "$recovery_config" || return 1
     dc --profile maintenance run --rm \
       --volume "$recovery_config:/run/secrets/recovery_config:ro" \
       migrate "$@" --config /run/secrets/recovery_config
   }
   recovery preflight
   recovery upgrade
   recovery check
   ```

2. 격리 검증에서 기존 세션 유지, 서버 재시작 후 수집 결과 조회, 사용자별 데이터 범위, 만료 정리를 확인하고 적용 대상 버전과 백업 파일명을 기록한다. 운영 적용 창에는 API와 DB에 쓰는 유지보수 작업을 먼저 중지한다. 쓰기가 중지된 상태를 기준으로 최종 백업을 확보하고, 사전 점검과 백업에 문제가 없을 때만 마이그레이션을 시작한다.

   ```bash
   dc stop api
   dc --profile maintenance run --rm migrate preflight --config /run/secrets/server_config
   bash server/deploy/backup.sh
   dc --profile maintenance run --rm migrate upgrade --config /run/secrets/server_config
   dc --profile maintenance run --rm migrate check --config /run/secrets/server_config
   dc up -d --wait api proxy
   curl --fail --silent --show-error "https://$(sed -n 's/^INBBI_DOMAIN=//p' .secrets/production/compose.env)/healthz"
   ```

   각 명령의 종료 상태를 확인하고 성공했을 때 다음 명령을 실행한다. 위 운영 예시는 `0001`에서 올리는 경우다. 무버전으로 확인된 DB는 별도로 성공한 채택 리허설에 따라 `upgrade --adopt-existing`을 명시한다. 기존 앱 인증에 사용하는 identityKey는 적용 전후 동일하게 유지한다.

3. `upgrade`, `check` 또는 API 기동이 실패하면 API 쓰기를 중지한 상태에서 사전 점검을 다시 실행한다. 이전 API는 `0002` 스키마를 검사할 때 실패할 수 있으므로 이미지 교체만으로 복구했다고 판단하지 않는다. 최종 백업을 새 복구 DB에 복원하고, 이전 API 버전으로 스키마와 데이터 조회를 확인한 후 연결 전환 여부를 결정한다. 이 절차에서 기존 DB를 덮어쓰거나 버전을 낮추지 않는다. API 재개 이후 복구하면 백업 이후 쓰기가 복원본에서 빠질 수 있으므로 먼저 쓰기 범위를 확인한다.

## PostgreSQL 통합 테스트: 운영과 분리

운영 DB 설정 파일을 테스트 변수에 지정하지 않는다. 아래 DB는 loopback 55432만 열고 tmpfs를 사용한다. 종료하면 데이터가 사라진다. 테스트는 각 실행에서 UUID schema를 생성/삭제한다.

```bash
python3 server/deploy/generate_config.py --test
docker compose -f server/deploy/compose.test.yaml up -d --wait
INBBI_TEST_POSTGRES_CONFIG="$PWD/config/postgres-test.local.json" \
  .venv/bin/python -m unittest server.tests.test_postgres_sessions -v
docker compose -f server/deploy/compose.test.yaml down
```

테스트 설정을 지정하지 않으면 opt-in 테스트는 skip이다. 지정했는데 실제 연결이 실패하면 실패로 처리해야 한다. Docker 명령 성공과 실PostgreSQL 수명 테스트 통과를 기록한 뒤에도 운영 DB 검증과 구분한다. Windows에서 PostgreSQL 호스트를 따로 준비했다면 파일 기반 설정을 사용하고 비밀번호를 환경 변수나 명령행에 넣지 않는다.

## 로컬 백업과 안전한 복구 연습

```bash
bash server/deploy/backup.sh
# 출력된 로컬 dump 경로를 입력한다. 운영 DB명을 인자로 받지 않는다.
bash server/deploy/restore.sh .secrets/backups/실제백업파일.dump
```

백업은 컨테이너 안에서 admin의 로컬 연결로 `pg_dump -Fc`를 실행한다. 0600 임시 파일에 저장하고 성공·비어 있지 않음을 확인한 후 최종 이름으로 이동한다. 실패한 임시 파일은 제거한다. 원문 DB 오류·SQL 파라미터는 출력하지 않는다. 현재 자동 스케줄이나 원격 업로드는 구성하지 않았다.

복구는 새 `inbbi_recovery_...` DB만 생성하고 기존 이름이면 실패한다. 운영 DB `inbbi`를 덮어쓰거나 연결을 자동 전환하지 않는다. `pg_restore --single-transaction --exit-on-error --no-owner --no-privileges --role=inbbi_app`를 사용하고 실패한 recovery DB는 진단용으로 보존한다. 신뢰하는 자기 백업만 복구한다. [pg_restore 문서](https://www.postgresql.org/docs/17/app-pgrestore.html)는 백업 복구 시 소스가 정의한 코드를 실행할 수 있음을 설명한다.

복구 후 별도 0600 recovery 설정을 만들어 DB 이름만 새 recovery DB로 지정하고 `database preflight`를 실행한다. 이후 복구본과 일치하는 애플리케이션 버전을 사용하거나 위 리허설 절차에 따라 업그레이드한다. API/사용자 데이터 일관성·세션 만료·재생 거절을 격리 환경에서 확인하고 결과를 기록한다. 운영 연결 전환이나 복구 DB 삭제는 담당자가 검토하는 별도 작업이다.

DB dump는 identityKey를 포함하지 않는다. **identityKey와 운영 설정을 별도 안전하게 보관**해야 사용자 매핑을 유지할 수 있다. DB+키 복원은 아직 만료되지 않은 세션도 복원할 수 있으므로 사고 복구 시 전체 세션 폐기 정책을 함께 검토한다. 로컬 백업은 같은 디스크 장애를 보호하지 못한다. 외부 저장소 업로드·외부 백업 서비스 연결은 사용자 승인 후 별도 진행한다.

## 검증 상태와 공개 전 게이트

현재 Windows에는 Docker/PostgreSQL/WSL이 없어 image pull/build, `docker compose config`, DB role 실제 생성, migration·backup/restore, UID/secret 접근·Chromium 실행·DNS/TLS·Oracle 자원은 실행하지 않았다. Python 생성기 테스트와 Bash 문법 검사는 별도 결과로 기록한다. POSIX 권한 검사는 Windows에서 skip한다.

공개 전에는 Ubuntu26.04/선택 아키텍처 build, nonroot Chromium 기동, 새 PostgreSQL migration/재시작/cleanup, app 역할의 superuser 부재, file secret 접근, 백업 복구 연습, 프록시 헤더 위조 거절, 허용/거절 Origin·웹 쿠키·모바일 토큰, DB/API 외부 포트 차단, HTTPS와 인증서 갱신을 확인한다. 실제 학교 로그인과 실제 전달 테스트는 사용자 테스트 계정 승인을 받은 별도 검증이다.
