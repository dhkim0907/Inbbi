# 공지 원문 링크

상태는 완료입니다.

## 목표와 범위

공지 모아보기 카드에서 API가 반환한 원문 URL을 엽니다. 기존 카드의 디자인과 수집·검색·분류 동작을 보존합니다. Android·iOS·웹의 링크 열기에 Flutter의 `url_launcher`를 사용합니다.

## 완료 조건

- [x] 모바일 및 데스크톱 너비에서 카드를 누르면 공지 URL이 브라우저로 전달된다.
- [x] 관련 테스트와 정적 분석을 확인한다.

## 검증 결과

- `flutter test --no-pub test/features/notice_feed` 17개 통과. 390·839·840·1207px에서 원문 URL 전달을 확인했습니다.
- `flutter analyze --no-pub`에서 기존 Material 사용 중단 안내와 미사용 import 경고가 보고되었습니다.
- 실제 브라우저와 모바일 기기에서의 원문 열기는 미검증입니다.
