"""I-Class 로그인 어댑터. 성공 증거는 실계정 화면 확인 후 주입한다."""

import asyncio
from dataclasses import dataclass, replace
from enum import Enum
from typing import Awaitable, Callable, Protocol
from urllib.parse import urlsplit

from .iclass_courses import Course


LOGIN_URL = "https://learn.inha.ac.kr/login.php"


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

    def __post_init__(self):
        if self.status is LoginStatus.AUTHENTICATED:
            if not self.user_id or not self.user_id.strip():
                raise ValueError("Authenticated result requires a verified identity")
        elif self.user_id is not None:
            raise ValueError("Unverified identity must not be returned")
        if self.courses is not None and self.status not in (
            LoginStatus.AUTHENTICATED, LoginStatus.LOGIN_CONFIRMED
        ):
            raise ValueError("Unverified courses must not be returned")


class Page(Protocol):
    url: str

    async def goto(self, url: str, **kwargs): ...
    async def fill(self, selector: str, value: str): ...
    async def click(self, selector: str): ...
    async def evaluate(self, expression: str): ...


class Context(Protocol):
    async def new_page(self) -> Page: ...
    async def close(self): ...


class Browser(Protocol):
    async def new_context(self, **kwargs) -> Context: ...


ResultProbe = Callable[[Page], Awaitable[LoginResult]]
CourseCollector = Callable[[Page], Awaitable[tuple[Course, ...] | None]]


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
        max_concurrent: int = 2,
        timeout_seconds: float = 10,
    ):
        if max_concurrent < 1 or timeout_seconds <= 0:
            raise ValueError("Concurrency and timeout must be positive")
        self._browser = browser
        self._probe = probe
        self._course_collector = course_collector
        self._limit = asyncio.Semaphore(max_concurrent)
        self._timeout = timeout_seconds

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
        async with self._limit:
            return await self._attempt(login_id, password)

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
                await page.click('input[name="loginbutton"][type="submit"]')
                result = await self._probe(page)
                if result.status in (LoginStatus.AUTHENTICATED, LoginStatus.LOGIN_CONFIRMED):
                    if not self._trusted_origin(page.url):
                        return LoginResult(LoginStatus.INDETERMINATE)
            if self._course_collector is not None and result.status in (
                LoginStatus.AUTHENTICATED, LoginStatus.LOGIN_CONFIRMED
            ):
                try:
                    async with asyncio.timeout(1.5):
                        courses = await self._course_collector(page)
                except Exception:
                    # Optional course data cannot invalidate verified school login.
                    courses = None
                result = replace(result, courses=courses)
            return result
        except asyncio.CancelledError:
            raise
        except Exception:
            # 예외가 호출 인자를 포함할 수 있으므로 원문을 기록·반환하지 않는다.
            return LoginResult(LoginStatus.UNAVAILABLE)
        finally:
            if context is not None:
                try:
                    async with asyncio.timeout(3):
                        await context.close()
                except Exception:
                    pass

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
