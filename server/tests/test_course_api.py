"""앱 세션과 수강 데이터 API의 사용자 격리 및 오래된 결과 처리."""

from datetime import UTC, datetime
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.inbbi_server.api import ApiSettings, create_app
from server.inbbi_server.course_snapshots import CourseSnapshotStore
from server.inbbi_server.iclass_courses import Course
from server.inbbi_server.iclass_login import LoginResult, LoginStatus
from server.inbbi_server.learning_profile import LearningProfile
from server.inbbi_server.sessions import SessionStore


COURSE = Course(course_id="12", title="테스트 수강 강좌",
                url="https://learn.inha.ac.kr/course/view.php?id=12", progress=None)
WEB_ORIGIN = "https://app.example"


class _School:
    def __init__(self):
        self.courses = {"test-a": (COURSE,), "test-b": (), "test-unavailable": None}

    async def login(self, login_id, password):
        if login_id not in self.courses or password != "test-password":
            return LoginResult(LoginStatus.INVALID_CREDENTIALS)
        profile = LearningProfile(department="컴퓨터공학과") if login_id == "test-a" else None
        return LoginResult(LoginStatus.LOGIN_CONFIRMED, courses=self.courses[login_id], profile=profile)


class CourseApiTests(unittest.TestCase):
    def test_course_progress_requires_an_app_session(self):
        path = "/api/v1/course-progress"
        self.assertEqual(self.client.get(path).status_code, 401)
        pair = self.sessions.issue("test-a")
        response = self.client.get(path, headers={"Authorization": f"Bearer {pair.access_token}"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "not_collected")
        self.assertIsNone(response.json()["thisWeek"]["combined"]["ratio"])
        headers = {"Authorization": f"Bearer {pair.access_token}"}
        prior = self.client.get(path, headers=headers, params={"weekStart": "2026-09-28"})
        self.assertEqual(prior.json()["thisWeek"]["startDate"], "2026-09-28")
        self.assertEqual(self.client.get(path, headers=headers, params={"weekStart": "2026-09-29"}).status_code, 400)

    def test_learning_profile_returns_only_the_authenticated_department(self):
        path = "/api/v1/learning-profile"
        first = self._login("test-a").json()
        second = self._login("test-b").json()
        first_headers = {"Authorization": f"Bearer {first['accessToken']}"}
        second_headers = {"Authorization": f"Bearer {second['accessToken']}"}
        response = self.client.get(path, headers=first_headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["department"], "컴퓨터공학과")
        self.assertIsNone(self.client.get(path, headers=second_headers).json()["department"])
        self.assertEqual(self.client.get(path).status_code, 401)
        self.client.post("/api/v1/auth/logout", json={"refreshToken": first["refreshToken"]})
        self.assertEqual(self.client.get(path, headers=first_headers).status_code, 401)

    def test_sync_manifest_compares_payloads_and_is_account_scoped(self):
        path = "/api/v1/iclass/sync-manifest?weekStart=2026-09-28"
        self.assertEqual(self.client.get(path).status_code, 401)
        tokens = self._login("test-a").json()
        headers = {"Authorization": f"Bearer {tokens['accessToken']}", "Origin": WEB_ORIGIN}
        first = self.client.get(path, headers=headers)
        self.assertEqual(first.headers["cache-control"], "no-store")
        first = first.json()
        self.assertEqual(len(first["resources"]), 7)
        for resource in first["resources"].values():
            response = self.client.get(resource["path"], headers=headers)
            self.assertEqual(response.headers["x-iclass-revision"], resource["revision"])
            self.assertIn("x-iclass-revision", response.headers["access-control-expose-headers"].lower())

        self.now += 10
        with patch("server.inbbi_server.course_snapshots.datetime") as clock:
            clock.now.return_value = datetime(2026, 9, 29, tzinfo=UTC)
            self._login("test-a")
        same = self.client.get(path, headers=headers).json()
        self.assertEqual(first["resources"]["courses"]["revision"], same["resources"]["courses"]["revision"])
        self.assertNotEqual(first["resources"]["courses"]["collectedAt"], same["resources"]["courses"]["collectedAt"])
        next_week = self.client.get(path.replace("09-28", "10-05"), headers=headers).json()
        self.assertNotEqual(first["resources"]["course-progress"]["revision"],
                            next_week["resources"]["course-progress"]["revision"])
        self.now += 900
        stale = self.client.get(path, headers=headers).json()["resources"]["courses"]
        self.assertEqual(stale["status"], "stale")
        self.assertNotEqual(stale["revision"], same["resources"]["courses"]["revision"])

        other = self._login("test-b").json()
        other_data = self.client.get(path, headers={"Authorization": f"Bearer {other['accessToken']}"}).json()
        self.assertNotEqual(other_data["cacheScope"], first["cacheScope"])
        self.assertNotEqual(other_data["resources"]["assignments"]["revision"],
                            first["resources"]["assignments"]["revision"])
        self.client.post("/api/v1/auth/logout", json={"refreshToken": tokens["refreshToken"]})
        self.assertEqual(self.client.get(path, headers=headers).status_code, 401)

    def test_manifest_validator_still_checks_account_session_and_data(self):
        path = "/api/v1/iclass/sync-manifest?weekStart=2026-09-28"
        tokens = self._login("test-a").json()
        headers = {"Authorization": f"Bearer {tokens['accessToken']}", "Origin": WEB_ORIGIN}
        first = self.client.get(path, headers=headers)
        etag = first.headers["etag"]
        self.assertIn("etag", first.headers["access-control-expose-headers"].lower())
        self.assertIn("authorization", first.headers["vary"].lower())
        conditional = {**headers, "If-None-Match": f'"other", W/{etag}'}
        matched = self.client.get(path, headers=conditional)
        self.assertEqual(matched.status_code, 304)
        self.assertEqual(matched.headers["etag"], etag)
        self.assertEqual(matched.headers["cache-control"], "no-store")
        self.assertEqual(matched.content, b"")

        second = self._login("test-b").json()
        other = self.client.get(path, headers={**conditional, "Authorization": f"Bearer {second['accessToken']}"})
        self.assertEqual(other.status_code, 200)
        self.assertNotEqual(other.headers["etag"], etag)

        self.now = 86_400
        expired = self.client.get(path, headers=conditional)
        self.assertEqual(expired.status_code, 200)
        self.assertEqual(expired.json()["resources"]["courses"]["status"], "not_collected")

        self.client.post("/api/v1/auth/logout", json={"refreshToken": tokens["refreshToken"]})
        self.assertEqual(self.client.get(path, headers=conditional).status_code, 401)

    def setUp(self):
        self.now = 0
        self.school = _School()
        self.sessions = SessionStore("sqlite://", b"test-identity-key-that-is-not-real")
        self.store = CourseSnapshotStore(clock=lambda: self.now)
        self.client = TestClient(create_app(
            self.school, self.sessions, ApiSettings(allowed_origins=(WEB_ORIGIN,)),
            course_snapshots=self.store,
        ))
        self.addCleanup(self.sessions.close)
        self.addCleanup(self.client.close)

    def _login(self, account, **kwargs):
        response = self.client.post(
            "/api/v1/auth/login",
            json={"loginId": account, "password": "test-password"},
            **kwargs,
        )
        self.assertEqual(response.status_code, 200)
        return response

    def _courses(self, access_token):
        return self.client.get("/api/v1/courses", headers={
            "Authorization": f"Bearer {access_token}",
        })

    def test_bearer_is_required_and_revocation_is_respected(self):
        for response in (self.client.get("/api/v1/courses"), self._courses("invalid")):
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json(), {"error": "invalid_credentials"})
        tokens = self._login("test-a").json()
        self.client.post("/api/v1/auth/logout", json={"refreshToken": tokens["refreshToken"]})
        self.assertEqual(self._courses(tokens["accessToken"]).status_code, 401)

    def test_isolates_courses_and_preserves_web_and_native_login_contracts(self):
        web = self._login("test-a", headers={"Origin": WEB_ORIGIN})
        self.assertEqual(set(web.json()), {"accessToken", "expiresIn"})
        self.assertIn("HttpOnly", web.headers["Set-Cookie"])
        native = self._login("test-b")
        self.assertEqual(set(native.json()), {"accessToken", "refreshToken", "expiresIn"})
        first = self._courses(web.json()["accessToken"])
        self.assertEqual(first.headers["cache-control"], "no-store")
        self.assertEqual(first.json()["items"], [{
            "id": COURSE.course_id, "title": COURSE.title, "url": COURSE.url,
            "progress": None,
        }])
        self.assertEqual(first.json()["status"], "ready")
        self.assertTrue(first.json()["collectedAt"].endswith("Z"))
        second = self._courses(native.json()["accessToken"]).json()
        self.assertEqual(second["status"], "ready")
        self.assertEqual(second["items"], [])

    def test_missing_and_unavailable_snapshots_are_distinct(self):
        pair = self.sessions.issue("test-a")
        self.assertEqual(self._courses(pair.access_token).json(), {
            "status": "not_collected", "collectedAt": None, "items": [],
        })
        tokens = self._login("test-unavailable").json()
        self.assertEqual(self._courses(tokens["accessToken"]).json(), {
            "status": "unavailable", "collectedAt": None, "items": [],
        })

    def test_keeps_last_success_on_failure_and_expires_it(self):
        access_token = self._login("test-a").json()["accessToken"]
        initial = self._courses(access_token).json()
        self.now = 900
        self.assertEqual(self._courses(access_token).json()["status"], "stale")
        self.now = 901
        self.school.courses["test-a"] = None
        new_access = self._login("test-a").json()["accessToken"]
        self.assertEqual(self._courses(new_access).json(), {**initial, "status": "stale"})
        self.now = 86_400
        self.assertEqual(self._courses(new_access).json()["status"], "not_collected")

    def test_evicts_the_least_recently_used_entry(self):
        for index in range(500):
            self.store.record(str(index), (COURSE,))
        self.store.get("0")
        self.store.record("new", ())
        self.assertEqual(self.store.get("1")["status"], "not_collected")
        self.assertEqual(self.store.get("0")["status"], "ready")
        self.assertEqual(self.store.get("new")["status"], "ready")
