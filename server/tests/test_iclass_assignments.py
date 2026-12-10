import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from server.inbbi_server.iclass_assignments import Assignment, AssignmentBatch, collect_assignments
from server.inbbi_server.iclass_courses import Course, DASHBOARD_URL, SCHOOL_ORIGIN
from server.inbbi_server.iclass_login import IClassLogin, LoginResult, LoginStatus


def course(course_id):
    return Course(course_id, "테스트 강좌", f"{SCHOOL_ORIGIN}/course/view.php?id={course_id}")


def assignment_url(assignment_id):
    return f"{SCHOOL_ORIGIN}/mod/assign/view.php?id={assignment_id}"


def index_url(course_id):
    return f"{SCHOOL_ORIGIN}/mod/assign/index.php?id={course_id}"


class AssignmentPage:
    async def route(self, url, handler):
        pass

    async def unroute(self, url, handler):
        pass

    def __init__(self, snapshots, redirect=None):
        self.url = DASHBOARD_URL
        self.snapshots = iter(snapshots)
        self.redirect = redirect
        self.visited = []
        self.evaluations = 0

    async def goto(self, url, **kwargs):
        self.visited.append(url)
        self.url = self.redirect or url

    async def evaluate(self, expression):
        self.evaluations += 1
        return next(self.snapshots)

    async def fill(self, selector, value):
        pass

    async def click(self, selector):
        self.url = DASHBOARD_URL


class AssignmentCollectorTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = patch("server.inbbi_server.iclass_assignments.collect_course_pages", new_callable=AsyncMock)
        self.read_pages = patcher.start()
        self.addCleanup(patcher.stop)

    async def test_normalizes_due_dates_and_only_known_submission_states(self):
        snapshot = {"recognized": True, "partial": False, "rows": [
            {"href": "/mod/assign/view.php?id=12", "title": "  정렬   실습  ",
             "due": "2026-12-08 13:00", "submission": "제출 완료"},
            {"href": "/mod/assign/view.php?id=13", "title": "그래프",
             "due": "2026년 12월 8일 오후 3시", "submission": "8"},
            {"href": "/mod/assign/view.php?id=14", "title": "트리",
             "due": "1767225600000", "submission": "미제출"},
        ]}
        page = AssignmentPage([])
        self.read_pages.return_value = (snapshot,)
        self.assertEqual(await collect_assignments(page, (course("41"),)), AssignmentBatch((
            Assignment("12", "41", "정렬 실습", assignment_url("12"), "2026-12-08T04:00:00Z", "submitted"),
            Assignment("13", "41", "그래프", assignment_url("13")),
            Assignment("14", "41", "트리", assignment_url("14"), "2026-01-01T00:00:00Z", "not_submitted"),
        )))
        self.assertEqual(self.read_pages.await_args.args[:2], (page, (index_url("41"),)))
        self.assertEqual(page.visited, [])

    async def test_ignores_foreign_and_action_links_marks_invalid_rows_partial(self):
        valid = {"href": "/mod/assign/view.php?id=12", "title": "정상"}
        page = AssignmentPage([])
        self.read_pages.return_value = ({"recognized": True, "partial": False, "rows": [
            {"href": "https://other.example/mod/assign/view.php?id=14", "title": "외부"},
            {"href": "/mod/assign/view.php?id=14&action=editsubmission", "title": "변경"},
            valid, valid,
        ]},)
        self.assertEqual(await collect_assignments(page, (course("41"),)), AssignmentBatch((
            Assignment("12", "41", "정상", assignment_url("12")),
        ), partial=True))

    async def test_every_verified_course_is_requested_even_after_the_fourth(self):
        empty = {"recognized": False, "empty": True, "rows": []}
        page = AssignmentPage([])
        self.assertEqual(await collect_assignments(page, ()), AssignmentBatch(()))
        self.read_pages.assert_not_called()
        self.read_pages.return_value = (empty,) * 6
        self.assertEqual(
            await collect_assignments(page, tuple(course(str(i)) for i in range(1, 7))),
            AssignmentBatch(()),
        )
        self.assertEqual(self.read_pages.await_args.args[1], tuple(index_url(str(i)) for i in range(1, 7)))

    async def test_failed_pages_do_not_discard_items_from_successful_courses(self):
        valid = {"href": "/mod/assign/view.php?id=12", "title": "정상"}
        self.read_pages.return_value = (None, {"recognized": True, "partial": False, "rows": [valid]})
        self.assertEqual(await collect_assignments(AssignmentPage([]), (course("41"), course("42"))), AssignmentBatch((
            Assignment("12", "42", "정상", assignment_url("12")),
        ), partial=True))

    async def test_recognized_page_keeps_assignments_after_the_hundredth_row(self):
        rows = [
            {"href": f"/mod/assign/view.php?id={index}", "title": f"과제 {index}"}
            for index in range(1, 106)
        ]
        self.read_pages.return_value = ({"recognized": True, "partial": False, "rows": rows},)
        batch = await collect_assignments(AssignmentPage([]), (course("41"),))
        self.assertEqual(len(batch.items), 105)
        self.assertEqual(batch.items[-1].assignment_id, "105")
        self.assertFalse(batch.partial)

    async def test_only_explicit_empty_is_complete(self):
        for snapshot in (
            {"recognized": False, "empty": False, "rows": []},
            {"recognized": True, "rows": [], "partial": False},
        ):
            self.read_pages.return_value = (snapshot,)
            self.assertIsNone(await collect_assignments(AssignmentPage([]), (course("1"),)))

    async def test_rejects_source_page_outside_school_origin(self):
        page = AssignmentPage([])
        page.url = "https://other.example/"
        self.assertIsNone(await collect_assignments(page, (course("41"), course("42"))))
        self.read_pages.assert_not_called()


class LoginBrowser:
    def __init__(self):
        self.page = AssignmentPage([True])
        self.closed = False

    async def new_context(self, **kwargs):
        return self

    async def new_page(self):
        return self.page

    async def close(self):
        self.closed = True


class AssignmentLoginTest(unittest.IsolatedAsyncioTestCase):
    async def test_activity_collectors_run_concurrently_and_failure_is_isolated(self):
        browser = LoginBrowser()
        courses = (course("41"),)
        started = asyncio.Event()
        batch = AssignmentBatch(())

        async def probe(page):
            return LoginResult(LoginStatus.LOGIN_CONFIRMED)

        async def collect_courses(page):
            return courses

        async def collect_assign(page, verified_courses):
            self.assertFalse(browser.closed)
            self.assertEqual(verified_courses, courses)
            await started.wait()
            return batch

        async def collect_learning(page, verified_courses):
            started.set()
            raise RuntimeError("학습 목록 실패")

        result = await IClassLogin(
            browser, probe=probe, course_collector=collect_courses,
            assignment_collector=collect_assign, learning_collector=collect_learning,
        ).login("fixture-user", "fixture-password")
        self.assertEqual(result, LoginResult(LoginStatus.LOGIN_CONFIRMED, courses=courses, assignments=batch))
        self.assertTrue(browser.closed)

    async def test_shared_timeout_preserves_completed_assignment_and_courses(self):
        browser = LoginBrowser()
        courses = (course("41"),)
        batch = AssignmentBatch(())
        started = asyncio.Event()

        async def probe(page):
            return LoginResult(LoginStatus.LOGIN_CONFIRMED)

        async def collect_courses(page):
            return courses

        async def collect_assign(page, verified_courses):
            await started.wait()
            return batch

        async def collect_learning(page, verified_courses):
            started.set()
            await asyncio.Event().wait()

        result = await IClassLogin(
            browser, probe=probe, course_collector=collect_courses,
            assignment_collector=collect_assign, learning_collector=collect_learning,
        ).login("fixture-user", "fixture-password")
        self.assertEqual(result, LoginResult(LoginStatus.LOGIN_CONFIRMED, courses=courses, assignments=batch))
        self.assertTrue(browser.closed)
