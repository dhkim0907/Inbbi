import unittest

from server.inbbi_server.iclass_courses import Course, DASHBOARD_URL, SCHOOL_ORIGIN, collect_courses
from server.inbbi_server.iclass_login import IClassLogin, LoginResult, LoginStatus


class Dashboard:
    def __init__(self, snapshot, *, url="https://learn.inha.ac.kr/", redirect=None):
        self.url = url
        self.snapshot = snapshot
        self.redirect = redirect
        self.visits = []
        self.evaluations = 0

    async def goto(self, url, **kwargs):
        self.visits.append(url)
        self.url = self.redirect or url

    async def evaluate(self, expression):
        self.evaluations += 1
        return self.snapshot


class CollectorTest(unittest.IsolatedAsyncioTestCase):
    async def test_landing_region_is_read_before_navigation(self):
        page = Dashboard({
            "complete": True,
            "empty": False,
            "links": [
                {"href": "/course/view.php?id=42", "title": "데이터   구조"},
                {"href": "/course/view.php?id=42", "title": "중복"},
                {"href": "/course/view.php?id=13&id=42", "title": "갈라지는 식별자"},
                {"href": "https://elsewhere.test/course/view.php?id=33", "title": "외부"},
                {"href": "https://user@learn.inha.ac.kr/course/view.php?id=34", "title": "userinfo"},
                {"href": "/user/view.php?id=35", "title": "학우"},
            ],
        })
        self.assertEqual(await collect_courses(page), (
            Course("42", "데이터 구조", "https://learn.inha.ac.kr/course/view.php?id=42"),
        ))
        self.assertEqual(page.visits, [])

    async def test_explicit_empty_is_distinct_from_unknown_markup(self):
        for snapshot, result in (
            ({"complete": True, "empty": True, "links": []}, ()),
            ({"complete": True, "empty": False, "links": []}, None),
            ({"complete": False, "empty": True, "links": []}, None),
            ({"complete": True, "empty": False, "links": [{}] * 101}, None),
        ):
            page = Dashboard(snapshot, url="https://learn.inha.ac.kr/login/index.php")
            self.assertEqual(await collect_courses(page, wait_seconds=0), result)
            self.assertEqual(page.visits, [SCHOOL_ORIGIN + "/"])

    async def test_waits_for_courses_on_home_without_switching_dashboard(self):
        page = Dashboard(None)
        snapshots = iter((
            {"complete": True, "empty": False, "links": []},
            {"complete": True, "empty": False, "links": [
                {"href": "/course/view.php?id=42", "title": "강좌"},
            ]},
        ))

        async def evaluate(_):
            return next(snapshots)

        page.evaluate = evaluate
        self.assertEqual(await collect_courses(page), (
            Course("42", "강좌", SCHOOL_ORIGIN + "/course/view.php?id=42"),
        ))
        self.assertEqual(page.visits, [])

    async def test_rejects_foreign_redirect_without_reading_it(self):
        page = Dashboard(
            {"complete": True, "empty": True, "links": []},
            url="https://learn.inha.ac.kr/login/index.php",
            redirect="https://elsewhere.test/my/",
        )
        self.assertIsNone(await collect_courses(page))
        self.assertEqual(page.evaluations, 0)


class LoginPage:
    async def route(self, url, handler):
        pass

    async def unroute(self, url, handler):
        pass

    url = "https://learn.inha.ac.kr/login.php"

    async def goto(self, url, **kwargs):
        self.url = url

    async def evaluate(self, expression):
        return True

    async def fill(self, selector, value):
        pass

    async def click(self, selector):
        self.url = DASHBOARD_URL


class LoginContext:
    closed = False

    async def new_page(self):
        return LoginPage()

    async def close(self):
        self.closed = True


class LoginBrowser:
    def __init__(self):
        self.context = LoginContext()

    async def new_context(self, **kwargs):
        return self.context


class CourseLoginTest(unittest.IsolatedAsyncioTestCase):
    async def test_collects_only_after_confirmation_with_context_open(self):
        browser = LoginBrowser()
        course = Course("17", "컴퓨터 구조", "https://learn.inha.ac.kr/course/view.php?id=17")
        order = []

        async def probe(page):
            order.append("probe")
            return LoginResult(LoginStatus.LOGIN_CONFIRMED)

        async def collector(page):
            self.assertFalse(browser.context.closed)
            self.assertEqual(page.url, DASHBOARD_URL)
            order.append("collect")
            return (course,)

        result = await IClassLogin(browser, probe=probe, course_collector=collector).login(
            "fixture-user", "fixture-password",
        )
        self.assertEqual(order, ["probe", "collect"])
        self.assertEqual(result.courses, (course,))
        self.assertTrue(browser.context.closed)

    async def test_timeout_cannot_invalidate_login(self):
        browser = LoginBrowser()

        async def probe(page):
            return LoginResult(LoginStatus.AUTHENTICATED, "stable-id")

        async def collector(page):
            raise TimeoutError("course timed out")

        result = await IClassLogin(browser, probe=probe, course_collector=collector).login(
            "fixture-user", "fixture-password",
        )
        self.assertEqual(result, LoginResult(LoginStatus.AUTHENTICATED, "stable-id"))
        self.assertTrue(browser.context.closed)

    async def test_no_collection_for_a_rejected_login(self):
        async def probe(page):
            return LoginResult(LoginStatus.INVALID_CREDENTIALS)

        async def collector(page):
            self.fail("collection ran before confirmation")

        result = await IClassLogin(
            LoginBrowser(), probe=probe, course_collector=collector,
        ).login("fixture-user", "fixture-password")
        self.assertEqual(result, LoginResult(LoginStatus.INVALID_CREDENTIALS))
