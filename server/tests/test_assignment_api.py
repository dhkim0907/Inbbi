"""앱 세션 기반 I-Class 과제 API와 스냅샷 보존 계약."""

import asyncio
import unittest

from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from server.inbbi_server.api import ApiSettings, create_app
from server.inbbi_server.course_snapshots import CourseSnapshotStore
from server.inbbi_server.iclass_assignments import Assignment, AssignmentBatch
from server.inbbi_server.iclass_course_notices import CourseNotice, CourseNoticeBatch
from server.inbbi_server.iclass_courses import Course
from server.inbbi_server.iclass_learning import LearningBatch, LearningItem
from server.inbbi_server.iclass_login import LoginResult, LoginStatus
from server.inbbi_server.sessions import SessionStore


_ORIGIN = "https://app.example"
_HOST = "https://learn.inha.ac.kr"
_FIRST_COURSE = Course("12", "테스트 수강 강좌", f"{_HOST}/course/view.php?id=12")
_SECOND_COURSE = Course("13", "다른 테스트 강좌", f"{_HOST}/course/view.php?id=13")
_FIRST_ASSIGNMENT = Assignment(
    assignment_id="81", course_id="12", title="테스트 과제",
    url=f"{_HOST}/mod/assign/view.php?id=81",
    due_at="2026-12-31T12:00:00Z", submission_status="unknown",
)
_SECOND_ASSIGNMENT = Assignment(
    assignment_id="82", course_id="13", title="다른 테스트 과제",
    url=f"{_HOST}/mod/assign/view.php?id=82",
)
_FIRST_LEARNING_ITEM = LearningItem(
    item_id="91", course_id="12", title="테스트 온라인 강의",
    url=f"{_HOST}/mod/vod/view.php?id=91", kind="video", completion="completed",
)
_SECOND_LEARNING_ITEM = LearningItem(
    item_id="92", course_id="13", title="테스트 퀴즈",
    url=f"{_HOST}/mod/quiz/view.php?id=92", kind="quiz", due_at="2026-12-31T12:00:00Z",
)


class _School:
    def __init__(self):
        self.results = {
            "test-a": ((_FIRST_COURSE, _SECOND_COURSE),
                       AssignmentBatch((_FIRST_ASSIGNMENT, _SECOND_ASSIGNMENT))),
            "test-b": ((), AssignmentBatch(())),
            "test-c": ((_SECOND_COURSE,), AssignmentBatch((), partial=True)),
            "test-d": ((_SECOND_COURSE,), None),
        }
        self.learning = {
            "test-a": LearningBatch((_FIRST_LEARNING_ITEM, _SECOND_LEARNING_ITEM), partial=True),
            "test-b": LearningBatch(()),
        }

    async def login(self, login_id, password):
        if login_id not in self.results or password != "test-password":
            return LoginResult(LoginStatus.INVALID_CREDENTIALS)
        courses, assignments = self.results[login_id]
        return LoginResult(
            LoginStatus.LOGIN_CONFIRMED, courses=courses, assignments=assignments,
            learning=self.learning.get(login_id),
        )


class DeferredCourseworkApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_returns_before_coursework_and_publishes_both_lists(self):
        release = asyncio.Event()
        jobs = []

        async def coursework():
            await release.wait()
            return LoginResult(
                LoginStatus.LOGIN_CONFIRMED, courses=(_FIRST_COURSE,),
                assignments=AssignmentBatch((_FIRST_ASSIGNMENT,)),
                learning=LearningBatch((_FIRST_LEARNING_ITEM,)),
            )

        class School:
            async def login(self, _login_id, _password):
                task = asyncio.create_task(coursework())
                jobs.append(task)
                return LoginResult(
                    LoginStatus.LOGIN_CONFIRMED, courses=(_FIRST_COURSE,), coursework_task=task,
                )

        store = SessionStore("sqlite://", b"test-identity-key-that-is-not-real")
        self.addCleanup(store.close)
        app = create_app(School(), store, ApiSettings(), course_snapshots=CourseSnapshotStore())
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://app") as client:
            try:
                login = await asyncio.wait_for(client.post("/api/v1/auth/login", json={
                    "loginId": "test-user", "password": "test-password",
                }), timeout=2)
                self.assertEqual(login.status_code, 200)
                headers = {"Authorization": "Bearer " + login.json()["accessToken"]}
                for endpoint in ("assignments", "learning-items"):
                    result = await client.get(f"/api/v1/{endpoint}", headers=headers)
                    self.assertEqual(result.json()["status"], "not_collected")
                release.set()
                await asyncio.gather(*jobs)
                await asyncio.gather(*app.state.coursework_publications)
                for endpoint in ("assignments", "learning-items"):
                    result = await client.get(f"/api/v1/{endpoint}", headers=headers)
                    self.assertEqual(result.json()["status"], "ready")
                    self.assertEqual(len(result.json()["items"]), 1)
            finally:
                release.set()
                await asyncio.gather(*jobs)


class AssignmentApiTests(unittest.TestCase):
    def test_course_notices_are_filtered_and_lecture_progress_uses_known_states(self):
        snapshots = CourseSnapshotStore()
        current = snapshots.record("member", (_FIRST_COURSE,), coursework_pending=True)
        notices = CourseNoticeBatch((
            CourseNotice("81", "12", "강좌 공지", f"{_HOST}/mod/ubboard/article.php?id=21&bwid=81", "2026-12-01"),
            CourseNotice("82", "13", "다른 강좌 공지", f"{_HOST}/mod/ubboard/article.php?id=22&bwid=82", None),
        ))
        lectures = LearningBatch((
            LearningItem("91", "12", "강의", f"{_HOST}/mod/vod/view.php?id=91",
                         "lecture", "completed", section_label="1주차"),
            LearningItem("92", "12", "강의", f"{_HOST}/mod/vod/view.php?id=92", "lecture", "incomplete"),
        ))
        snapshots.complete_coursework(
            "member", current, assignments=None, learning=lectures, course_notices=notices,
        )
        self.assertEqual(snapshots.get_course_notices("member")["status"], "partial")
        self.assertEqual([item["id"] for item in snapshots.get_course_notices("member")["items"]], ["81"])
        self.assertEqual(snapshots.get_course_notices("other")["items"], [])
        self.assertEqual(snapshots.get("member")["items"][0]["progress"], 50)
        self.assertEqual(snapshots.get_learning_items("member")["items"][0]["sectionLabel"], "1주차")

    def test_deferred_collection_rejects_older_membership_and_accepts_full_batch(self):
        snapshots = CourseSnapshotStore()
        earlier = snapshots.record("member", (_FIRST_COURSE,), coursework_pending=True)
        self.assertEqual(snapshots.get_assignments("member")["status"], "not_collected")
        latest = snapshots.record("member", (_SECOND_COURSE,), coursework_pending=True)
        snapshots.complete_coursework(
            "member", earlier, assignments=AssignmentBatch((_FIRST_ASSIGNMENT,)), learning=None,
        )
        self.assertEqual(snapshots.get_assignments("member")["status"], "not_collected")
        large_batch = tuple(
            LearningItem(str(index), "13", "자료", f"{_HOST}/mod/resource/view.php?id={index}", "resource")
            for index in range(1, 405)
        )
        snapshots.complete_coursework(
            "member", latest, assignments=AssignmentBatch((_SECOND_ASSIGNMENT,)),
            learning=LearningBatch(large_batch),
        )
        self.assertEqual(snapshots.get_assignments("member")["status"], "ready")
        self.assertEqual(len(snapshots.get_learning_items("member")["items"]), 404)
        self.assertEqual(snapshots.get_learning_items("another-member")["status"], "not_collected")

    def setUp(self):
        self.now = 0
        self.school = _School()
        self.sessions = SessionStore("sqlite://", b"test-identity-key-that-is-not-real")
        self.client = TestClient(create_app(
            self.school, self.sessions, ApiSettings(allowed_origins=(_ORIGIN,)),
            course_snapshots=CourseSnapshotStore(clock=lambda: self.now),
        ))
        self.addCleanup(self.sessions.close)
        self.addCleanup(self.client.close)

    def _login(self, account, **kwargs):
        response = self.client.post(
            "/api/v1/auth/login", json={"loginId": account, "password": "test-password"},
            **kwargs,
        )
        self.assertEqual(response.status_code, 200)
        return response

    def _get(self, access_token, path="/api/v1/assignments"):
        return self.client.get(path, headers={"Authorization": f"Bearer {access_token}"})

    def test_course_deadlines_are_scoped_and_follow_session_revocation(self):
        path = "/api/v1/course-deadlines"
        self.assertEqual(self.client.get(path).status_code, 401)
        first = self._login("test-a").json()
        second = self._login("test-b").json()
        deadline = self._get(first["accessToken"], path)
        self.assertEqual(deadline.status_code, 200)
        self.assertEqual(deadline.headers["cache-control"], "no-store")
        self.assertEqual(deadline.json()["status"], "partial")
        self.assertEqual({item["kind"] for item in deadline.json()["items"]}, {"assignment", "quiz"})
        self.assertEqual(self._get(second["accessToken"], path).json()["items"], [])
        self.client.post("/api/v1/auth/logout", json={"refreshToken": first["refreshToken"]})
        self.assertEqual(self._get(first["accessToken"], path).status_code, 401)

    def test_app_bearer_is_required_and_revocation_is_respected(self):
        self.assertEqual(self.client.get("/api/v1/assignments").status_code, 401)
        self.assertEqual(self._get("invalid").status_code, 401)
        tokens = self._login("test-a").json()
        self.client.post("/api/v1/auth/logout", json={"refreshToken": tokens["refreshToken"]})
        self.assertEqual(self._get(tokens["accessToken"]).status_code, 401)

    def test_isolates_assignments_and_preserves_login_contracts(self):
        first = self._login("test-a", headers={"Origin": _ORIGIN})
        self.assertEqual(set(first.json()), {"accessToken", "expiresIn"})
        self.assertIn("HttpOnly", first.headers["set-cookie"])
        response = self._get(first.json()["accessToken"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        body = response.json()
        self.assertEqual(body["status"], "ready")
        self.assertTrue(body["collectedAt"].endswith("Z"))
        self.assertEqual(body["items"][0], {
            "id": "81", "courseId": "12", "title": "테스트 과제",
            "url": f"{_HOST}/mod/assign/view.php?id=81", "dueAt": "2026-12-31T12:00:00Z",
            "submissionStatus": "unknown",
        })
        second = self._login("test-b").json()
        self.assertEqual(set(second), {"accessToken", "refreshToken", "expiresIn"})
        self.assertEqual(self._get(second["accessToken"]).json()["items"], [])
        self.assertEqual(len(self._get(first.json()["accessToken"]).json()["items"]), 2)

    def test_empty_partial_unavailable_and_not_collected_are_distinct(self):
        pair = self.sessions.issue("test-a")
        self.assertEqual(self._get(pair.access_token).json(), {
            "status": "not_collected", "collectedAt": None, "items": [],
        })
        for account, status in (("test-b", "ready"), ("test-c", "partial"),
                                ("test-d", "unavailable")):
            with self.subTest(status=status):
                token = self._login(account).json()["accessToken"]
                result = self._get(token).json()
                self.assertEqual(result["status"], status)
                self.assertEqual(result["items"], [])
                self.assertEqual(result["collectedAt"] is None, status == "unavailable")
                self.assertEqual(self._get(token, "/api/v1/courses").json()["status"], "ready")

    def test_retains_only_current_courses_on_failure_and_expires(self):
        token = self._login("test-a").json()["accessToken"]
        initial = self._get(token).json()
        self.now = 900
        self.assertEqual(self._get(token).json()["status"], "stale")

        self.now += 1
        self.school.results["test-a"] = ((_SECOND_COURSE,), None)
        fresh = self._login("test-a").json()["accessToken"]
        current = self._get(fresh).json()
        self.assertEqual(current["status"], "stale")
        self.assertEqual(current["collectedAt"], initial["collectedAt"])
        self.assertEqual([item["id"] for item in current["items"]], ["82"])
        self.now = 86_400
        self.assertEqual(self._get(fresh).json()["status"], "not_collected")

    def test_discards_assignments_outside_verified_membership(self):
        self.school.results["test-c"] = ((_SECOND_COURSE,),
                                          AssignmentBatch((_FIRST_ASSIGNMENT, _SECOND_ASSIGNMENT)))
        token = self._login("test-c").json()["accessToken"]
        result = self._get(token).json()
        self.assertEqual(result["status"], "partial")
        self.assertEqual([item["id"] for item in result["items"]], ["82"])

    def test_learning_items_are_bearer_scoped_and_independent_of_assignments(self):
        path = "/api/v1/learning-items"
        self.assertEqual(self.client.get(path).status_code, 401)
        pair = self.sessions.issue("test-a")
        self.assertEqual(self._get(pair.access_token, path).json(), {
            "status": "not_collected", "collectedAt": None, "items": [],
        })
        first = self._login("test-a").json()
        second = self._login("test-b").json()
        third = self._login("test-c").json()

        first_result = self._get(first["accessToken"], path)
        self.assertEqual(first_result.headers["cache-control"], "no-store")
        self.assertEqual(first_result.json()["status"], "partial")
        self.assertEqual(first_result.json()["items"][0], {
            "id": "91", "courseId": "12", "title": "테스트 온라인 강의",
            "url": f"{_HOST}/mod/vod/view.php?id=91", "kind": "video",
            "completion": "completed", "dueAt": None, "sectionLabel": None,
        })
        self.assertEqual(self._get(first["accessToken"]).json()["status"], "ready")
        self.assertEqual(self._get(second["accessToken"], path).json()["items"], [])
        self.assertEqual(self._get(second["accessToken"], path).json()["status"], "ready")
        self.assertEqual(self._get(third["accessToken"], path).json()["status"], "unavailable")
        self.client.post("/api/v1/auth/logout", json={"refreshToken": first["refreshToken"]})
        self.assertEqual(self._get(first["accessToken"], path).status_code, 401)

    def test_learning_fallback_removes_items_for_removed_courses(self):
        path = "/api/v1/learning-items"
        first = self._login("test-a").json()
        original = self._get(first["accessToken"], path).json()

        self.school.results["test-a"] = ((_SECOND_COURSE,), AssignmentBatch(()))
        self.school.learning["test-a"] = None
        self.now = 60
        changed = self._login("test-a").json()
        current = self._get(changed["accessToken"], path).json()
        self.assertEqual(current["status"], "stale")
        self.assertEqual(current["collectedAt"], original["collectedAt"])
        self.assertEqual([item["id"] for item in current["items"]], ["92"])
        self.assertEqual(self._get(changed["accessToken"]).json()["status"], "ready")
