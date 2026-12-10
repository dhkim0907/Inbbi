"""I-Class 로그인 어댑터. 성공 증거는 실계정 화면 확인 후 주입한다."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, replace
from enum import Enum
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Awaitable, Callable, Protocol
from urllib.parse import urljoin, urlsplit

from .iclass_assignments import AssignmentBatch
from .iclass_course_pages import trace
from .iclass_courses import Course
from .learning_profile import LearningProfile

if TYPE_CHECKING:
    from .iclass_course_notices import CourseNoticeBatch
    from .iclass_learning import LearningBatch


LOGIN_URL = "https://learn.inha.ac.kr/login.php"
_LOGIN_ACTION = "https://learn.inha.ac.kr/login/index.php"
_LOGIN_RETURN = re.compile(r"^https://learn\.inha\.ac\.kr/login\.php(?:\?[^#]*)?$")
_REJECTED_CREDENTIALS = "아이디 또는 패스워드가 잘못 입력되었습니다."


class _LoginRejection(HTMLParser):
    def __init__(self):
        super().__init__()
        self.login_form = False
        self.rejected = False

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "form":
            self.login_form = attrs.get("action") == _LOGIN_ACTION
        elif self.login_form and tag == "p":
            classes = (attrs.get("class") or "").split()
            if "error_message" in classes and "text-danger" in classes:
                self.rejected |= attrs.get("title") == _REJECTED_CREDENTIALS

    def handle_endtag(self, tag):
        if tag == "form":
            self.login_form = False


class LoginStatus(str, Enum):
    # 학교 사이트 로그인 신호만 확인. 앱 사용자 식별·토큰 발급을 뜻하지 않는다.
    LOGIN_CONFIRMED = "login_confirmed"
    AUTHENTICATED = "authenticated"
    INVALID_CREDENTIALS = "invalid_credentials"
    ADDITIONAL_AUTH_REQUIRED = "additional_auth_required"
    UNAVAILABLE = "unavailable"
    INDETERMINATE = "indeterminate"
    BUSY = "busy"
    INVALID_INPUT = "invalid_input"


@dataclass(frozen=True)
class LoginResult:
    status: LoginStatus
    # 표시 이름이나 입력 아이디가 아닌 로그인 후 검증한 안정적인 식별자.
    user_id: str | None = None
    courses: tuple[Course, ...] | None = None
    assignments: AssignmentBatch | None = None
    learning: LearningBatch | None = None
    display_name: str | None = None
    coursework_task: asyncio.Task[LoginResult] | None = None
    course_notices: CourseNoticeBatch | None = None
    profile: LearningProfile | None = None

    def __post_init__(self):
        if self.status is LoginStatus.AUTHENTICATED:
            if not self.user_id or not self.user_id.strip():
                raise ValueError("Authenticated result requires a verified identity")
        elif self.user_id is not None:
            raise ValueError("Unverified identity must not be returned")
        if any(value is not None for value in (
            self.courses, self.assignments, self.learning, self.display_name, self.coursework_task,
            self.course_notices, self.profile,
        )) and self.status not in (
            LoginStatus.AUTHENTICATED, LoginStatus.LOGIN_CONFIRMED
        ):
            raise ValueError("Unverified coursework data must not be returned")


class Page(Protocol):
    url: str

    async def goto(self, url: str, **kwargs): ...
    async def fill(self, selector: str, value: str): ...
    async def click(self, selector: str): ...
    async def evaluate(self, expression: str): ...
    async def route(self, url, handler): ...
    async def unroute(self, url, handler): ...


class Context(Protocol):
    async def new_page(self) -> Page: ...
    async def close(self): ...


class Browser(Protocol):
    async def new_context(self, **kwargs) -> Context: ...


ResultProbe = Callable[[Page], Awaitable[LoginResult]]
CourseCollector = Callable[[Page], Awaitable[tuple[Course, ...] | None]]
AssignmentCollector = Callable[[Page, tuple[Course, ...]], Awaitable[AssignmentBatch | None]]
LearningCollector = Callable[[Page, tuple[Course, ...]], Awaitable["LearningBatch | None"]]


async def unverified_probe(page: Page) -> LoginResult:
    """성공 화면을 관찰하지 못한 기본값. URL 변화만으로 인증하지 않는다."""
    return LoginResult(LoginStatus.INDETERMINATE)


class IClassLogin:
    def __init__(
        self,
        browser: Browser,
        *,
        probe: ResultProbe = unverified_probe,
        course_collector: CourseCollector | None = None,
        assignment_collector: AssignmentCollector | None = None,
        learning_collector: LearningCollector | None = None,
        profile_collector: Callable[[Page], Awaitable[LearningProfile | None]] | None = None,
        course_notice_collector: Callable[
            [Page, tuple[Course, ...], LearningBatch | None],
            Awaitable[CourseNoticeBatch | None],
        ] | None = None,
        max_concurrent: int = 2,
        timeout_seconds: float = 10,
        defer_coursework: bool = False,
    ):
        if max_concurrent < 1 or timeout_seconds <= 0:
            raise ValueError("Concurrency and timeout must be positive")
        self._browser = browser
        self._probe = probe
        self._course_collector = course_collector
        self._assignment_collector = assignment_collector
        self._learning_collector = learning_collector
        self._profile_collector = profile_collector
        self._course_notice_collector = course_notice_collector
        self._limit = asyncio.Semaphore(max_concurrent)
        self._timeout = timeout_seconds
        self._defer_coursework = defer_coursework
        self._coursework_tasks: set[asyncio.Task] = set()
        self._cleanup_tasks: set[asyncio.Task] = set()

    async def login(self, login_id: str, password: str) -> LoginResult:
        if (
            not login_id.strip()
            or not password
            or len(login_id) > 256
            or len(password) > 1024
        ):
            return LoginResult(LoginStatus.INVALID_INPUT)
        # 같은 이벤트 루프에서 한도 확인 후 대기 없이 슬롯을 획득한다.
        if self._limit.locked():
            return LoginResult(LoginStatus.BUSY)
        await self._limit.acquire()
        result = None
        try:
            result = await self._attempt(login_id, password)
            return result
        finally:
            if result is None or result.coursework_task is None:
                self._limit.release()

    async def close(self):
        tasks = tuple(self._coursework_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(*self._cleanup_tasks, return_exceptions=True)

    def _start_coursework(self, page, context, result):
        started = False

        async def run():
            nonlocal started
            started = True
            try:
                return await self._collect_activities(page, result)
            finally:
                await self._close_context(context)

        task = asyncio.create_task(run())
        self._coursework_tasks.add(task)

        def finished(completed):
            self._coursework_tasks.discard(completed)
            if started:
                self._limit.release()
                return

            async def close_unstarted_context():
                try:
                    await self._close_context(context)
                finally:
                    self._limit.release()

            cleanup = asyncio.create_task(close_unstarted_context())
            self._cleanup_tasks.add(cleanup)
            cleanup.add_done_callback(self._cleanup_tasks.discard)

        task.add_done_callback(finished)
        return task

    async def _attempt(self, login_id: str, password: str) -> LoginResult:
        context = None
        try:
            async with asyncio.timeout(self._timeout):
                context = await self._browser.new_context(
                    ignore_https_errors=False,
                    accept_downloads=False,
                )
                page = await context.new_page()
                await page.goto(LOGIN_URL, wait_until="domcontentloaded")
                # 확인한 폼과 다른 출처에 인증 정보를 입력하지 않는다.
                if not self._trusted_origin(page.url):
                    return LoginResult(LoginStatus.INDETERMINATE)
                if not await page.evaluate("""() => {
                    const user = document.querySelector('#input-username');
                    const password = document.querySelector('#input-password');
                    const submit = document.querySelector('input[name="loginbutton"][type="submit"]');
                    const form = user?.form;
                    return Boolean(form && password && submit &&
                        password.form === form && submit.form === form &&
                        form.method.toLowerCase() === 'post' &&
                        form.action === 'https://learn.inha.ac.kr/login/index.php' &&
                        !submit.hasAttribute('formaction') &&
                        !submit.hasAttribute('formmethod'));
                }"""):
                    return LoginResult(LoginStatus.INDETERMINATE)
                await page.fill("#input-username", login_id)
                await page.fill("#input-password", password)
                rejected = await self._submit(page)
                if rejected:
                    return LoginResult(LoginStatus.INVALID_CREDENTIALS)
                result = await self._probe(page)
                if result.status in (LoginStatus.AUTHENTICATED, LoginStatus.LOGIN_CONFIRMED):
                    if not self._trusted_origin(page.url):
                        return LoginResult(LoginStatus.INDETERMINATE)
            if result.status in (LoginStatus.AUTHENTICATED, LoginStatus.LOGIN_CONFIRMED):
                if self._defer_coursework:
                    result = await self._collect_dashboard(page, result)
                    if result.courses is not None:
                        task = self._start_coursework(page, context, result)
                        context = None
                        return replace(result, coursework_task=task)
                    return result
                return await self._collect_optional(page, result)
            return result
        except asyncio.CancelledError:
            raise
        except Exception:
            # 예외가 호출 인자를 포함할 수 있으므로 원문을 기록·반환하지 않는다.
            return LoginResult(LoginStatus.UNAVAILABLE)
        finally:
            if context is not None:
                await self._close_context(context)

    async def _submit(self, page):
        rejected = False

        async def read_login_response(route):
            nonlocal rejected
            request = route.request
            if (request.method != "POST" or not request.is_navigation_request()
                    or request.frame != page.main_frame):
                await route.continue_()
                return
            # I-Class can send the credential error in the HTML of a redirect.
            response = await route.fetch(max_redirects=0, timeout=self._timeout * 1000)
            returned = None
            try:
                location = urljoin(_LOGIN_ACTION, response.headers.get("location", ""))
                if response.status != 303 or not _LOGIN_RETURN.fullmatch(location):
                    await route.fulfill(response=response)
                    return
                returned = await page.request.get(location, max_redirects=0, timeout=self._timeout * 1000)
                parser = _LoginRejection()
                if returned.status in (200, 302) and returned.headers.get("content-type", "").startswith("text/html"):
                    parser.feed(await returned.text())
                if parser.rejected:
                    rejected = True
                    await route.fulfill(status=200, body="")
                else:
                    headers = dict(returned.headers)
                    if "location" in headers:
                        headers["location"] = urljoin(location, headers["location"])
                    await route.fulfill(response=returned, headers=headers)
            finally:
                if returned is not None:
                    await returned.dispose()
                await response.dispose()

        await page.route(_LOGIN_ACTION, read_login_response)
        try:
            await page.click('input[name="loginbutton"][type="submit"]')
        finally:
            await page.unroute(_LOGIN_ACTION, read_login_response)
        return rejected

    @staticmethod
    async def _close_context(context):
        try:
            async with asyncio.timeout(3):
                await context.close()
        except Exception:
            pass

    async def _collect_activities(self, page, result, *, timeout=None):
        async def collect(field, collector, *inputs):
            nonlocal result
            try:
                batch = await collector(page, *inputs)
            except Exception:
                trace.info("%s collection failed before publication", field)
                return
            result = replace(result, **{field: batch})

        try:
            async with asyncio.timeout(timeout), asyncio.TaskGroup() as activities:
                if self._assignment_collector is not None:
                    activities.create_task(collect("assignments", self._assignment_collector, result.courses))
                if self._learning_collector is not None:
                    activities.create_task(collect("learning", self._learning_collector, result.courses))
            if self._course_notice_collector is not None:
                await collect("course_notices", self._course_notice_collector, result.courses, result.learning)
        except TimeoutError:
            pass
        return result

    async def _collect_dashboard(self, page, result):
        try:
            async with asyncio.timeout(2):
                if self._course_collector is not None:
                    courses = await self._course_collector(page)
                    result = replace(result, courses=courses)
        except Exception:
            pass
        if self._profile_collector is not None:
            try:
                async with asyncio.timeout(3):
                    profile = await self._profile_collector(page)
                result = replace(result, profile=profile)
            except Exception:
                pass
        return result

    async def _collect_optional(self, page: Page, result: LoginResult) -> LoginResult:
        result = await self._collect_dashboard(page, result)
        if result.courses is not None:
            result = await self._collect_activities(page, result, timeout=3.5)
        return result

    @staticmethod
    def _trusted_origin(url: str) -> bool:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "learn.inha.ac.kr"
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
        )
