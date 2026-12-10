# I-Class 로그인 모듈

## 프런트용 수강 목록 API

앱 로그인 성공 직후 같은 I-Class 브라우저 세션에서 로그인 사용자의 수강 목록을 읽는다. 프런트는 기존 앱 Bearer로 `GET /api/v1/courses`를 호출한다. 로컬 모의 서버도 같은 경로를 제공한다. `fixture-student-a`는 두 강좌를, `fixture-student-b`는 빈 수강 목록을 반환한다.

```json
{
  "status": "ready",
  "collectedAt": "2026-12-08T12:00:00Z",
  "items": [
    {
      "id": "101",
      "title": "웹 프로그래밍 (테스트)",
      "url": "https://learn.inha.ac.kr/course/view.php?id=101",
      "progress": 40
    }
  ]
}
```

| 응답 | 프런트 처리 |
| --- | --- |
| `ready` | 목록 표시. `items: []`이면 수강 목록이 비어 있음 |
| `not_collected` | 유효한 수집 결과가 없는 상태. 다음 I-Class 로그인에서 수집 |
| `unavailable` | 학교 화면을 확인하지 못해 목록을 제공할 수 없는 상태 |
| `stale` | 직전 성공 결과와 수집 시각 표시 |
| HTTP 401·403 | 앱 세션 갱신 또는 재로그인 흐름 사용 |

`collectedAt`은 마지막 성공한 수집의 UTC 시각이며 수집 결과가 없으면 `null`이다. `progress`는 확인된 경우에만 0–100 숫자이며 값이 없으면 `null`이다. 수집 결과는 앱의 불투명 사용자 키로 서버 DB에 보관하며, 학교 비밀번호와 브라우저 쿠키는 저장하지 않는다. 기존 수집 결과는 서버 재시작 후에도 조회할 수 있고, 15분 이상 경과하면 오래된 데이터로 표시하며, 24시간이 지나면 조회에서 제외한다. 만료 행은 DB 관리 CLI의 `cleanup`으로 삭제한다.

Flutter 진행률 위젯에 연결할 때 확인된 값만 `progress / 100`으로 변환한다. `null`일 때는 진행률을 미확인 상태로 표시한다.

수집 범위는 로그인 뒤 확인할 수 있는 대시보드의 수강 영역이다. 필터나 페이지 나누기로 목록 일부만 표시되는 것이 감지되면 수집 불가로 처리한다. 학교 사이트의 현재 실계정 화면 구조는 별도 검증이 필요하다.

### 과제 목록

기존 앱 Bearer로 `GET /api/v1/assignments`를 호출한다. 각 과제의 `courseId`는 수강 목록의 `id`와 연결된다. 모의 계정 A는 과제 2개, B는 빈 과제 목록을 반환한다.

```json
{
  "status": "ready",
  "collectedAt": "2026-12-08T12:00:00Z",
  "items": [
    {
      "id": "501",
      "courseId": "101",
      "title": "웹 과제 (테스트)",
      "url": "https://learn.inha.ac.kr/mod/assign/view.php?id=501",
      "dueAt": "2026-12-08T14:59:00Z",
      "submissionStatus": "not_submitted"
    }
  ]
}
```

앱 로그인 응답과 별도로 같은 학교 브라우저 세션에서 확인된 활성 강좌 전체의 과제와 학습 항목을 수집한다. 새 수집 결과가 도착하기 전에는 `not_collected` 또는 이전 수집 결과의 `stale` 상태가 반환될 수 있다. 모든 대상이 확인되면 `ready`, 일부만 확인되면 `partial`이다. 각 목록 조회는 기존 앱 Bearer를 사용한다. 프런트에서는 `partial` 목록만으로 전체 과제 수를 표시하지 않는다.

`dueAt`은 시간대를 확인할 수 있을 때 UTC로 반환하며, 그렇지 않으면 `null`이다. `submissionStatus`는 `submitted`, `draft`, `not_submitted`, `unknown` 중 하나다. 프런트의 ‘오늘 마감’에는 확인된 마감만 한국 시간대로 환산해 사용한다. 과제 상세 페이지를 여는 작업과 제출은 수행하지 않는다.

### 학습 활동과 프로필

| 경로 | 앱 Bearer | 응답 |
| --- | --- | --- |
| `GET /api/v1/learning-items` | 필요 | `status`, `collectedAt`, `items[{id, courseId, title, url, kind, completion, dueAt, sectionLabel}]` |
| `GET /api/v1/learning-profile` | 필요 | `status`, `collectedAt`, `displayName`, `department`, `grade` |
| `GET /api/v1/course-progress` | 필요 | `status`, `sourceStatus`, `overall`, `thisWeek` |

`weekStart=YYYY-MM-DD`에 한국시간 기준 월요일을 지정하면 최근 수집한 출석 기록을 바탕으로 해당 주차를 집계한다. `thisWeek` 필드의 `startDate`와 `endDateExclusive`에 선택 범위를 반환한다.

진행률은 본인 활성 강좌의 I-Class 수집 결과를 집계한다. `overall`은 전체 과제 제출 및 강의 이수를, `thisWeek`는 한국시간 월요일부터 다음 월요일 직전까지의 과제 마감과 강의 주차를 집계한다. 주차 날짜가 없으면 강의의 마감 또는 학습 기간 종료를 사용한다. `byCourse`는 강좌별 주간 집계이며 `combined`는 주간 과제와 강의의 합계다. 날짜가 확인되지 않는 항목은 `undated`에 집계한다. `ratio`는 상태가 확인된 항목의 완료 비율(0~1)이며 확인된 항목이 없으면 `null`이다.
| `GET /api/v1/course-notices` | 필요 | `status`, `collectedAt`, `items[{id, courseId, title, url, publishedOn}]` |
| `GET /api/v1/course-deadlines` | 필요 | `status`, `collectedAt`, `items[{id, courseId, sourceId, kind, title, url, dueAt}]` |
| `GET /api/v1/notices/public/sources` | 선택 | 공식 공개 공지의 소스 ID·이름·URL |
| `GET /api/v1/notices/public?source=school` | 선택 | 선택한 공식 목록의 `status`, `collectedAt`, `items[{id, title, url, publishedOn}]` |
| `POST /api/v1/notices/custom` | 선택 | 추가 공개 게시판의 `url`과 선택적인 `row`·`title`·`link`·`date`를 받아 `status`와 `items`를 반환 |
| `GET /api/v1/academic-calendar` | 선택 | 공식 월간 학사일정의 `status`, `month`, `fetchedAt`, `sourceUrl`, `items[{id, title, startDate, endDate}]` |

`learning-items.kind`는 `lecture`, `quiz`, `course_notice`, `resource`다. `course_notice`는 강좌 공지 게시판 링크다. 게시글 목록은 `/api/v1/course-notices`에서 사용자 본인의 활성 강좌 범위로 조회한다. `sectionLabel`은 강좌 화면의 주차 또는 섹션 제목이며, `dueAt`은 확인된 마감 시각이다. 확인할 수 없는 값은 `null`이다. `completion`은 `completed`, `incomplete`, `unknown`이며, 미수강 집계에는 `lecture`의 확인된 `incomplete`만 사용한다. 강좌 진행률은 학교 화면의 명시적 수치를 우선 사용하며, 전체 학습 수집이 완료되고 강좌 내 모든 강의의 완료 여부를 확인했을 때는 완료 강의 비율을 사용할 수 있다. `displayName`은 본인 메뉴의 표시 이름을 반환한다.

공개 공지는 학교, 학사, 장학, 미래자동차사업단, 교수학습개발센터와 I-Class(`source=iclass`)의 등록된 게시판을 읽는다. `publishedOn`은 확인된 날짜만 YYYY-MM-DD로 반환한다. 학사일정은 [인하대학교 모바일 학사일정](https://m.inha.ac.kr/timetable/eCalendar.aspx)에 표시된 월의 일정이며 시작일·종료일을 모두 포함한다.

추가 공지 게시판은 기존 공식 공지 호스트와 인하대 인공지능융합연구센터를 지원한다. 다른 공개 게시판은 서버의 `INBBI_NOTICE_HOSTS`에 쉼표로 구분된 정확한 호스트명을 넣는다. HTTPS 기본 포트의 목록 HTML만 읽으며, 리디렉션과 JavaScript 실행은 지원하지 않는다. 자동으로 목록을 찾지 못하면 행·제목·링크의 CSS 선택자를 지정할 수 있다. 날짜는 선택 항목이며, 선택자는 태그·클래스·ID·기본 결합자를 지원한다.


마감 API는 사용자별 과제와 학습 스냅샷을 함께 읽어, 확인된 마감 시각을 UTC 마감순으로 반환한다. 대상은 과제·강의·퀴즈이며 제출 또는 완료가 확인된 항목은 제외한다. `id`는 원본 수집 출처·강좌·항목에 기반하며 마감이 바뀌어도 유지된다. `ready`는 두 원본 수집이 완료됐음을 뜻하며 마감 시각이 미확인인 항목은 목록에서 생략한다. `collectedAt`은 사용한 스냅샷 중 가장 이른 수집 시각이다.

Firebase Functions에서도 `GET /api/v1/course-deadlines`를 같은 앱 Bearer로 호출할 수 있다. Functions는 설정된 세션 서버의 고정 마감 경로로 조회를 전달한다. 캘린더와 알림 소비자는 이 목록의 상태와 일정 ID를 사용할 수 있다.

`POST /api/v1/calendar/sync-course-deadlines`에 앱 Bearer와 JSON `{}`를 보내면, Firebase Functions가 서버의 최신 마감 목록을 읽어 Firestore에 반영한다. `ready` 스냅샷에서만 동일한 마감 ID의 일정과 알림 예약을 생성하거나 갱신하고, 목록에서 사라진 항목은 제거한다. 앱에서 직접 만든 일정은 유지된다. 응답에는 수집 상태와 일정·알림 예약 변경 건수가 포함된다.

마감 알림 예약은 기본적으로 마감 24시간 전이다. `deliverCourseDeadlineReminders`가 5분마다 도래한 예약을 조회하고 현재 알림 설정과 마감 시각을 확인한다. 해당 사용자의 앱 알림 목록과 예약 처리 상태를 트랜잭션으로 저장한 뒤, 등록된 해당 사용자 기기에 FCM 전송을 시도한다. 동일 마감에 대한 예약 재실행은 중복 발송을 피하며, FCM 호출에 실패해도 이미 저장한 앱 알림은 유지된다. 에뮬레이터와 데모 프로젝트에서는 앱 알림 목록 저장까지만 처리한다.

## 실제 I-Class 계정과 로컬 Firebase 연결

Flutter 앱에서 실제 학교 계정을 입력해 로그인하려면 아래 세 프로세스를 저장소 루트의 별도 터미널에서 실행한다. 실제 I-Class 인증은 Playwright가 공식 학교 로그인 페이지에서 확인하고, 성공한 계정에는 기존 앱 세션을 발급한다. Firebase는 로컬 데모 프로젝트를 사용한다.

```powershell
# 실제 I-Class 서버. 기존 설정 파일이 없는 경우에만 --init-local-config를 한 번 실행한다.
.venv/Scripts/python.exe -m server.inbbi_server.main --firebase-emulator --browser-channel msedge
```

```powershell
# Firebase 에뮬레이터. Node.js 22, Java 21 이상과 Firebase CLI가 필요하다.
npm.cmd --prefix server/firebase ci
$env:INBBI_SESSION_API_URL = 'http://127.0.0.1:8766/api/v1/auth/me'
firebase emulators:start --only functions,auth,firestore --project demo-inbbi
```

```powershell
flutter run -d chrome --web-hostname=localhost --web-port=8080 `
  --dart-define=CALENDAR_API_URL=http://localhost:8766/ `
  --dart-define=FIREBASE_AUTH_EMULATOR_HOST=127.0.0.1 `
  --dart-define=FIREBASE_PROJECT_ID=demo-inbbi `
  --dart-define=FIREBASE_API_KEY=demo-key `
  --dart-define=FIREBASE_APP_ID=1:123456789:web:0123456789abcdef `
  --dart-define=FIREBASE_MESSAGING_SENDER_ID=123456789
```

Flutter 웹은 `http://localhost:8080`으로 접속한다. 같은 기본 주소에서 앱 로그인과 Firebase 토큰 교환 요청을 처리한다. 학교 계정과 비밀번호는 Flutter 로그인 화면에 입력한다. 학교가 추가 인증을 요구하면 기존 인증 API의 추가 인증 필요 응답을 유지한다. 공개 로그인 폼만 점검하려면 `.venv/Scripts/python.exe -m server.inbbi_server.check_iclass --check --channel msedge`를 실행한다.

기존 로컬 세션 DB가 현재 마이그레이션과 맞지 않으면 기존 파일을 보관하고, 별도 로컬 설정의 `databaseUrl`을 새 SQLite 파일로 지정해 `--config`로 실행할 수 있다. 기존 사용자 키를 유지하려면 동일한 로컬 `identityKey`를 사용한다.

## 프런트 개발용 로컬 인증·Firebase

가상 계정으로 기존 로그인·세션과 Firebase 프로필 API를 확인할 수 있다. 저장소 루트에서 Python 의존성을 설치한 뒤 아래 명령을 각 터미널에서 실행한다. Firebase 에뮬레이터에는 Node.js 22, Java 21 이상과 Firebase CLI가 필요하다.

1. 모의 I-Class 세션 서버를 실행한다. Firebase Auth 에뮬레이터 설정을 새로고침 후에도 복원하려면 Flutter 웹 출처를 `localhost`로 지정한다.

   ```powershell
   .venv/Scripts/python.exe server/firebase/fixtures/session_api.py 5010 --web-host localhost
   ```

2. Firebase 에뮬레이터를 실행한다.

   ```powershell
   npm.cmd --prefix server/firebase ci
   $env:INBBI_SESSION_API_URL = 'http://127.0.0.1:5010/api/v1/auth/me'
   $env:INBBI_FIREBASE_ALLOWED_ORIGINS = 'http://localhost:8080'
   firebase emulators:start --only functions,auth,firestore --project demo-inbbi
   ```

3. Flutter 웹을 디버그 모드로 실행한다. 웹과 앱 API 주소에 모두 `localhost`를 사용한다. 가상 계정은 `fixture-student-a`와 `fixture-student-b`이고 공통 테스트 비밀번호는 `fixture-password`다.

   ```powershell
   flutter run -d chrome --web-hostname=localhost --web-port=8080 --dart-define=CALENDAR_API_URL=http://localhost:5010/
   ```

   로컬 Firebase 로그인까지 확인하려면 같은 Flutter 명령에 다음 값을 추가한다.

   ```text
   --dart-define=FIREBASE_AUTH_EMULATOR_HOST=127.0.0.1
   --dart-define=FIREBASE_PROJECT_ID=demo-inbbi
   --dart-define=FIREBASE_API_KEY=demo-key
   --dart-define=FIREBASE_APP_ID=1:123456789:web:0123456789abcdef
   --dart-define=FIREBASE_MESSAGING_SENDER_ID=123456789
   ```

   Firebase 로그인은 I-Class 세션 발급 또는 복원 후 자동으로 진행된다. 서버 주소를 따로 사용하는 환경은 `FIREBASE_AUTH_API_URL`에 Functions 기본 URL을 지정한다. 생략 시 `CALENDAR_API_URL`의 토큰 교환 경로를 사용한다. Firebase 장애 시 기존 앱 세션으로 계속 사용하며 다음 세션 확인 때 재시도한다.

로그인 후 새로고침으로 세션 복원을 확인하고, 로그아웃 후 새로고침으로 로그인 화면 복귀를 확인한다. 웹 포트를 변경하면 세션 서버와 Flutter의 `--web-port`, Functions의 `INBBI_FIREBASE_ALLOWED_ORIGINS`를 같은 포트로 지정한다. 모의 세션 서버를 재시작하면 세션과 가상 계정의 사용자 키가 새로 생성된다.

Firebase Functions 기본 URL은 `http://127.0.0.1:5001/demo-inbbi/us-central1/api`다. Flutter는 앱 Bearer를 `POST /api/v1/auth/firebase/token`에 보내고, 받은 `customToken`으로 같은 프로젝트의 Firebase Auth에 로그인한다. `GET /api/v1/firebase/profile`을 별도로 확인하려면 앱의 `Authorization: Bearer <accessToken>`과 Firebase의 `X-Firebase-ID-Token`을 함께 보낸다. 본인은 `{uid, createdAt}`를 받으며 교차 사용자 요청은 403, 로그아웃한 앱 세션은 401을 받는다.

### 앱 일정과 알림 REST

모의 세션 서버의 `http://localhost:5010/`는 기존 인증과 아래 Firebase API를 같은 기본 URL에서 제공한다. Functions는 각 요청의 앱 Bearer를 FastAPI에서 확인한 뒤 해당 사용자의 Firestore 경로만 조회한다. 운영의 공용 API 주소에서도 아래 경로와 Firebase 토큰 교환 경로를 Functions로 전달하고 기존 `/api/v1/auth/login`, `refresh`, `logout`, `me`는 FastAPI에 연결해야 한다.

| 메서드와 경로 | 동작 |
| --- | --- |
| GET `/api/v1/calendar/events` | `timeMin`, `timeMax`, 선택 `cursor`로 겹치는 앱 일정 조회 |
| POST `/api/v1/calendar/app-events` | 앱 일정 생성 |
| PATCH·DELETE `/api/v1/calendar/app-events/{id}` | 현재 사용자의 일정 수정·삭제 |
| GET `/api/v1/notifications` | 선택 `cursor` 이후의 알림 페이지 조회 |
| POST `/api/v1/notifications/{eventId}/receipts` | `listed` 또는 `opened` 확인 상태 저장 |
| PUT·DELETE `/api/v1/devices/{deviceId}/fcm-token` | 해당 사용자의 기기 토큰 등록·해제 |
| PUT `/api/v1/notification-preferences` | 해당 사용자의 `enabledKinds` 저장 |

일정 조회는 최대 62일, 페이지당 100건으로 제한한다. 겹침은 `start < timeMax && end > timeMin`으로 판단한다. 종일 일정의 날짜는 한국 시간대의 자정 기준으로 비교하고, 응답에는 날짜와 배타적 종료일을 그대로 반환한다. 조회에 필요한 [Firestore 복합 인덱스](../firestore.indexes.json)는 에뮬레이터와 운영 설정에 포함한다.

알림 목록은 사용자별로 증가하는 순서에 따라 전달한다. 같은 이벤트의 동일하거나 낮은 버전은 서버 등록 시 무시하고, 늦게 도착한 `listed` 확인은 `opened`를 되돌리지 않는다. 마감 예약은 예약 처리기에서 알림 목록에 추가한다. 실제 기기 FCM 수신 검증은 별도 환경에서 진행한다.

자동 통합 검증에서는 위의 상시 실행 서버를 종료한 뒤 `$env:INBBI_FIREBASE_ALLOWED_ORIGINS = 'http://127.0.0.1:8080'`와 `$env:INBBI_TEST_PYTHON = '.venv/Scripts/python.exe'`를 지정하고 아래 명령을 실행한다. 테스트가 모의 I-Class 서버를 시작하고 종료한다.

```powershell
firebase emulators:exec --only functions,auth,firestore --project demo-inbbi "npm.cmd --prefix server/firebase run test:emulator"
```

통합 테스트 스크립트는 일정·알림과 인증을 순차 검증한다. 두 테스트가 같은 포트의 모의 세션 서버를 사용한다.

## 앱 인증 API 실행

`server/`는 현재 FastAPI 인증 API와 SQLAlchemy 영속 세션을 포함한다. 기존 Flutter JSON 계약과 UI를 유지한다. 저장소 루트의 Windows 실행 예:

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r server/requirements.lock.txt
# 해당 버전 Chromium이 이미 설치돼 있으면 생략
.venv/Scripts/python.exe -m playwright install chromium
.venv/Scripts/python.exe -m server.inbbi_server.main --init-local-config
.venv/Scripts/python.exe -m server.inbbi_server.main
```

초기화는 무작위 identityKey를 `config/server.local.json`에 한 번만 저장하고 값을 출력하거나 기존 설정을 덮어쓰지 않는다. 로컬 DB `.secrets/inbbi-auth.sqlite`와 설정은 Git 제외 대상이다. 기본 주소 `127.0.0.1:8766`, 접근 로그 비활성, 종료 Ctrl+C. 다른 설정은 `--config` 또는 `INBBI_SERVER_CONFIG`로 지정한다. 로컬 설정은 HTTP loopback·SQLite·비Secure 쿠키를 명시 허용하며 운영에 재사용하지 않는다.

| 경로 | 역할 |
|---|---|
| POST `/api/v1/auth/login` | `{loginId,password}` 학교 인증 후 앱 세션 발급 |
| POST `/api/v1/auth/refresh` | 네이티브 refreshToken 또는 웹 HttpOnly 쿠키 회전 |
| POST `/api/v1/auth/logout` | 해당 family 폐기, access도 거절 |
| GET `/api/v1/auth/me` | Bearer로 불투명 앱 userId 확인 |
| GET `/healthz` | 상태 확인 |

`POST /api/v1/auth/login`의 실패 응답에는 기존 `error`와 클라이언트 분기용 `code`가 함께 들어간다. 예를 들어 계정 정보가 맞지 않으면 HTTP `401`과 `{"error":"invalid_credentials","code":"invalid_credentials"}`를 반환한다.

| HTTP | `code` | 의미 |
|---|---|---|
| 400 | `invalid_input` | 요청 형식 또는 입력이 유효하지 않음 |
| 401 | `invalid_credentials` | 학교 계정 또는 비밀번호 불일치 |
| 403 | `forbidden` | 허용되지 않은 요청 출처 |
| 409 | `additional_auth_required` | I-Class에서 추가 인증 요구 |
| 429 | `busy` | 요청 제한 또는 인증 처리 중 |
| 503 | `indeterminate` | I-Class 로그인 성공·실패를 확정하지 못함. 기존 `error`는 `unavailable` |
| 503 | `unavailable` | 인증 서비스 또는 세션 처리 이용 불가 |

인증에 성공한 exact I-Class 입력 아이디를 HMAC-SHA256 앱 사용자 키로 연결한다. 원시 아이디·비밀번호·학교 세션은 저장하지 않는다. 학교 내부 숫자 ID를 확보한 것은 아니다. 계정 별칭·대소문자·학교 계정 재할당 정책은 별도 확인해야 한다. identityKey 교체는 사용자 매핑을 바꾸므로 보관·복구가 필요하다.

access는 15분, refresh는 최초 로그인부터 7일이다. 일회용 refresh 회전·재사용 시 family 폐기·로그아웃을 제공하고 DB에는 토큰 SHA256만 저장한다. 이전 access는 정상 회전 후 자신의 만료까지 유지되며 로그아웃·재사용 감지 시 모두 거절된다. 초기 테이블은 create_all이므로 스키마 변경 마이그레이션과 만료 레코드 정리는 운영 전에 준비한다.

웹은 allowlist Origin과 HttpOnly 쿠키를 사용하고 JSON refreshToken을 반환하지 않는다. Origin 없는 쿠키 갱신은 거절한다. 네이티브는 기존 JSON refreshToken 계약을 사용한다. 웹은 같은 사이트 HTTPS를 권장하며 교차 사이트는 Secure+SameSite=None 및 브라우저 정책을 별도 검증한다.

```sh
.venv/Scripts/python.exe -m unittest discover -s server/tests -p "test_*.py" -v
bash tool/verify.sh server
# 실행 중인 서버에 테스트 계정으로 실제 HTTP 수명 검사 (사용자 숨김 입력)
.venv/Scripts/python.exe -m server.inbbi_server.check_auth_api
```

HTTP 진단은 로그인·me·refresh·로그아웃·폐기를 검사하고 불리언 결과만 `config/auth-api-check.local.json`에 저장한다. 비밀번호·토큰을 출력하지 않으며 실패 시 알려진 refresh로 best-effort 폐기를 시도한다. 통신 불가 또는 최초 토큰 응답 미수령이면 폐기를 보장하지 못한다.

운영 설정은 PostgreSQL URL(`postgresql+psycopg://...`), 32바이트 이상 identityKey, HTTPS 출처와 Secure 쿠키를 요구한다. 비밀 DB URL은 설정 파일/비밀 관리로 주입하고 명령행·로그에 넣지 않는다. limiter가 프로세스별이므로 현재 단일 worker를 사용한다. 프록시 IP 신뢰·공유 제한, TLS·백업·마이그레이션·만료 정리·복구는 공개 전 검증 대상이다. Playwright 1.57.0은 기존 Windows 검증 버전이며 Ubuntu 26.04/ARM 지원 SDK·브라우저로 갱신하고 재검증하는 작업은 배포 게이트다. Oracle 자원·실제 PostgreSQL·Ubuntu 배포는 아직 미실행이다.

## 로컬 실제 로그인 진단

### 자동 로그인 여부 확인

실계정 진단에서 I-Class 출처 유지·로그인 폼 없음·로그아웃 링크 존재가 새로고침 전후 일치했다. 사용자 ID 후보는 발견되지 않았다. 로그인 여부 확인과 앱 사용자 식별을 분리한다.

```sh
python -m server.inbbi_server.check_iclass --auto-check --save-report
```

계정 숨김 입력 후 사용자 성공 판정 입력 없이 위 신호를 자동 확인하고 새로고침 후 재검사한다. `login_check.status=login_confirmed`는 학교 사이트 로그인 신호의 확인이며 user_id가 없고 앱 토큰을 발급하지 않는다. 실패·추가 인증 화면의 실제 구조를 아직 검증하지 않았으므로 성공 조건을 만족하지 않으면 indeterminate다. 판정 불가는 비0 종료다. 원시 비밀번호 오류를 추측해 invalid_credentials로 반환하지 않는다.

운영 어댑터의 기본 probe는 여전히 보수적인 indeterminate다. 명시적으로 `probe=confirm_login`을 주입한 경우에만 로그인 여부 확인을 사용한다. 안정적인 앱 사용자 키, 권한·세션 저장·갱신 정책은 다음 단계에서 확정한다.

식별자 후보 확인 단계에서는 다음 명령을 사용한다.

```sh
python -m server.inbbi_server.check_iclass --identity-check --save-report
```

성공 화면에서 s를 입력하면 사용자 메뉴의 본인 프로필 후보와 알림 영역의 사용자 ID 후보를 메모리에서 비교하고, 새로고침 후 동일 여부를 검사한다. 전체 강의·학생 프로필 링크에서 ID를 선택하지 않는다. 후보 위치가 실제 현재 사용자 ID인지 아직 확인되지 않았으므로 운영 인증은 계속 비활성이다. 값이 없거나 충돌하면 후보 검사를 통과하지 않는다.

`--save-report`는 아이디·비밀번호·원시 사용자 ID 없이 불리언 결과와 허용된 후보 소스 이름만 `config/iclass-check.local.json`에 저장한다. 이 파일은 기존 `config/*.local.json` 규칙으로 Git에서 제외된다. 이후 에이전트는 터미널이나 비밀을 읽지 않고 이 결과만 확인할 수 있다. 실제 사용자 ID를 노출하지 않으며 ID의 안정성·의미와 실제 실패 시나리오까지 검증되기 전 앱 토큰을 발급하지 않는다.

저장소 루트의 사용자 터미널에서 실행한다. 아이디·비밀번호는 숨김 입력이며 명령행 인자·환경 변수·파일로 받지 않는다. `DEBUG`, `PWDEBUG`를 해제하고 테스트 계정을 사용한다.

```sh
python -m pip install -r server/requirements.txt
python -m playwright install chromium
python -m server.inbbi_server.check_iclass --check
python -m server.inbbi_server.check_iclass
```

2026-10-20에는 Playwright 1.63.0과 설치된 Edge로 공개 로그인 폼 접근을 확인했다. 해당 버전의 Chromium 다운로드는 CDN 시간 초과로 완료하지 못했다. Ubuntu 26.04 컨테이너 실행은 아직 확인하지 않았다. 설치된 Chrome/Edge를 쓰려면 `--channel chrome` 또는 `--channel msedge`를 추가할 수 있다.

일반 실행은 브라우저를 열고 테스트 계정의 아이디·비밀번호를 터미널에서 받는다. 각 입력 후 Enter를 누른다. 제출 후 화면을 확인하고 터미널에서 s(성공), f(계정 오류), a(추가 인증), u(불명)를 선택한다. 계정 오류 시험은 의도적으로 반복하지 않는다. 추가 인증·CAPTCHA가 나오면 우회하지 말고 a로 기록한다.

출력 JSON은 사용자 관찰과 `trusted_origin`, `login_form`, `logout_link`, `profile_link` 존재 여부만 포함한다. 사용자 이름·아이디·전체 URL·쿠키·화면 본문·스크린샷·트레이스는 저장하지 않는다. 링크 플래그는 후보 증거이며 로그인 성공 증명이 아니다. `automatic_authentication_verified`는 항상 false다. 이 진단에서 앱 토큰을 발급하지 않는다. 결과 JSON만 공유해도 되며 비밀번호나 원본 화면 전체는 공유하지 않는다.

--check는 계정 입력 없이 공개 페이지 접근과 폼 존재 여부를 확인한다. 대화형 진단은 사용자가 진행해야 하므로 에이전트의 자동 검사와 구분한다. 결과가 불명확하면 추가 개인 데이터 수집 없이 성공 판정에 필요한 요소를 좁혀 조사한다.

아래는 초기 로그인 어댑터·진단 단계의 기록이다. 운영 배포는 아직 미완료이며 Flutter UI는 변경하지 않았다.

```sh
python -m unittest discover -s server/tests -p "test_*.py" -v
```

2026-10-19 비로그인 브라우저에서 `https://learn.inha.ac.kr/login.php`의 폼을 확인했다. 아이디 `#input-username`, 비밀번호 `#input-password`, 제출 `input[name="loginbutton"][type="submit"]`, action `https://learn.inha.ac.kr/login/index.php`, method POST였다. 계정은 입력·제출하지 않았다. 별도 웹 조회에서는 통합인증 서버로 이동한 결과도 있어 경로 차이를 고려해야 한다.

`IClassLogin`은 실행 중인 `playwright.async_api`의 Browser와 결과 판정 함수 `probe`를 받는다. 요청마다 context를 새로 만들고 완료·실패·취소 시 정리한다. context 상태·비밀번호·예외 원문을 저장하지 않는다. 사용자 식별자는 로그인 후 확인한 값만 사용한다.

기본 probe는 `indeterminate`를 반환한다. 실제 로그인 후 화면·사용자 식별자·잘못된 비밀번호 및 추가 인증 화면을 확인하지 않았으므로 성공·실패 셀렉터를 추정하지 않았다. URL 변화만으로 토큰을 발급하지 않는다. 동시 실행 기본값은 2, 브라우저 작업 제한은 10초, 정리는 최대 3초다. 앱의 15초 제한을 고려하되 실제 응답 시간은 실환경에서 검증해야 한다.

후속 작업: 테스트 계정으로 성공·실패 증거 확인, probe 구현, 실제 Playwright 버전·Chromium 의존성 및 Ubuntu 26.04/Oracle 아키텍처 호환 확인, HTTP API와 세션 저장·갱신·폐기, 요청 빈도 제한, 테스트 DB·배포 설정. 현재 동시 실행 한도는 프로세스 내부 제한이며 사용자/IP별 속도 제한을 대체하지 않는다. CAPTCHA·추가 인증은 우회하지 않고 별도 결과로 처리한다.


## PostgreSQL 및 Ubuntu 배포 준비 (2026-10-20)

[배포 안내](deploy/README.md)에 Ubuntu 26.04 컨테이너, Oracle 가입 전 준비, 설정 생성, 명시 마이그레이션, 백업·별도 DB 복구 절차를 정리했다. 실제 Oracle 계정과 VM은 아직 없다. Docker 빌드·실제 PostgreSQL·Ubuntu 권한·HTTPS·백업 복구는 해당 환경에서 검증해야 한다.

운영 API는 스키마를 자동 변경하지 않는다. 새 DB는 `python -m server.inbbi_server.database upgrade --config PATH`, 상태 확인은 `check --config PATH`, 만료 데이터 정리는 `cleanup --config PATH`로 수행한다. 기존 버전 표가 없는 DB는 먼저 백업하고 `upgrade --config PATH --adopt-existing`으로 구조를 확인한 후 명시적으로 편입한다. 기존 로컬 DB는 이번 작업에서 변경하지 않았다.

Windows에서 Chromium 설치가 불가능하고 Edge가 설치돼 있다면 로컬 개발에만 `.venv/Scripts/python.exe -m server.inbbi_server.main --browser-channel msedge`를 사용할 수 있다. 운영 컨테이너는 버전이 일치하는 번들 Chromium을 사용한다.

실제 PostgreSQL 통합 검사는 배포 안내의 별도 테스트 DB를 준비한 다음 `INBBI_TEST_POSTGRES_CONFIG`에 비밀 설정 파일 경로를 지정하고 `bash tool/verify.sh server-postgres`로 실행한다. 환경을 지정하지 않은 일반 검사에서 PostgreSQL 검사는 skip으로 구분된다.


## 브라우저 캐시와 I-Class 수집 결과 동기화

로그인 후 앱 Bearer로 `GET /api/v1/iclass/sync-manifest`를 호출한다. 과거 주차가 필요하면 `weekStart=YYYY-MM-DD`(한국시간 월요일)를 전달한다. 응답의 `cacheScope`는 계정별 캐시 키이며 `resources`에는 강좌, 과제, 학습 항목, 학과 프로필, 강좌 공지, 마감, 진행률 각각의 `path`, `revision`, `status`, `collectedAt`이 들어간다.

저장된 매니페스트 본문이 있으면 앞서 받은 `ETag`를 `If-None-Match`로 보낼 수 있다. HTTP `304`는 매니페스트 본문이 그대로라는 뜻이며, 이전 본문을 재사용한다. HTTP `200`이면 새 본문과 `ETag`를 함께 저장한다. 본문을 잃었으면 조건 헤더 없이 조회한다. `401`이면 해당 계정 캐시를 폐기한다.

1. 브라우저 저장소의 항목을 `cacheScope`와 `path`로 구분한다.
2. 저장된 본문이 있고 버전이 같으면 데이터 API를 다시 호출하지 않는다. 표시용 `collectedAt`은 매니페스트의 값으로 갱신한다. 수집 시각만 갱신된 경우 버전은 유지된다.
3. 본문이 없거나 버전이 다르면 반환된 `path`를 호출한다. 새 응답 본문과 실제 `X-IClass-Revision` 헤더를 함께 저장한다. 본문 조회 전에 수집 결과가 바뀔 수 있으므로 매니페스트에서 읽은 버전을 새 본문에 붙이지 않는다.
4. 로그아웃, 세션 폐기, 계정 전환 때 해당 캐시를 지우고 인증 없이 캐시 데이터를 표시하지 않는다. 서버 응답은 `Cache-Control: no-store`를 사용한다.

수집 원본은 기존 사용자별 `iclass_course_snapshots` 테이블에 저장된다. 운영 PostgreSQL과 로컬 SQLite에서 마이그레이션 `0002`를 사용한다. 마감과 진행률은 원본에서 계산하며, 매니페스트 호출은 재수집을 시작하지 않는다. 학과 프로필을 포함한 원본 수집은 기존 로그인 흐름에서 처리된다.
