import asyncio
import unittest
from unittest.mock import AsyncMock, Mock

from server.inbbi_server.iclass_login import IClassLogin, LoginResult, LoginStatus


class FakePage:
    def __init__(self, url="https://learn.inha.ac.kr/login.php"):
        self.url = url
        self.calls = []

    async def goto(self, url, **kwargs):
        self.calls.append(("goto", url))

    async def fill(self, selector, value):
        self.calls.append(("fill", selector))

    async def click(self, selector):
        self.calls.append(("click", selector))

    async def evaluate(self, expression):
        return True

    async def route(self, url, handler):
        self.route_handler = handler

    async def unroute(self, url, handler):
        self.route_handler = None


class FakeContext:
    def __init__(self, page):
        self.page = page
        self.closed = False

    async def new_page(self):
        return self.page

    async def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self, page=None):
        self.page = page or FakePage()
        self.contexts = []

    async def new_context(self, **kwargs):
        context = FakeContext(self.page)
        self.contexts.append(context)
        return context


class IClassLoginTest(unittest.IsolatedAsyncioTestCase):
    async def test_rejection_in_login_redirect_is_distinguished_from_generic_failure(self):
        message = "아이디 또는 패스워드가 잘못 입력되었습니다."

        class RedirectPage(FakePage):
            main_frame = object()

            async def click(self, selector):
                await self.route_handler(self.redirect)

        for text, expected in ((message, LoginStatus.INVALID_CREDENTIALS),
                               ("로그인 서비스 점검 중", LoginStatus.INDETERMINATE)):
            with self.subTest(text=text):
                page = RedirectPage()
                response = Mock(status=302, headers={"content-type": "text/html; charset=utf-8"})
                response.text = AsyncMock(return_value=(
                    '<form action="https://learn.inha.ac.kr/login/index.php">'
                    f'<p class="error_message text-danger" title="{text}">{text}</p></form>'
                ))
                response.dispose = AsyncMock()
                initial = Mock(status=303, headers={"location": "https://learn.inha.ac.kr/login.php"}, dispose=AsyncMock())
                page.request = Mock(get=AsyncMock(return_value=response))
                request = Mock(method="POST", frame=page.main_frame)
                request.is_navigation_request.return_value = True
                page.redirect = Mock(request=request, fetch=AsyncMock(return_value=initial), fulfill=AsyncMock())
                result = await IClassLogin(FakeBrowser(page)).login("fixture-user", "fixture-pass")
                self.assertEqual(result.status, expected)
                self.assertIsNone(page.route_handler)
                if expected == LoginStatus.INVALID_CREDENTIALS:
                    page.redirect.fulfill.assert_awaited_once_with(status=200, body="")
                else:
                    page.redirect.fulfill.assert_awaited_once_with(response=response, headers=response.headers)

    async def test_default_never_assumes_success(self):
        browser = FakeBrowser()
        result = await IClassLogin(browser).login("fixture-user", "fixture-pass")
        self.assertEqual(result.status, LoginStatus.INDETERMINATE)
        self.assertTrue(browser.contexts[0].closed)
        self.assertEqual(browser.page.calls[-1][0], "click")

    async def test_verified_identity_required(self):
        with self.assertRaises(ValueError):
            LoginResult(LoginStatus.AUTHENTICATED)

    async def test_result_uses_verified_identity_not_input(self):
        async def probe(page):
            return LoginResult(LoginStatus.AUTHENTICATED, "verified-uid")

        result = await IClassLogin(FakeBrowser(), probe=probe).login(
            "fixture-user", "fixture-pass"
        )
        self.assertEqual(result.user_id, "verified-uid")

    async def test_unexpected_origin_never_receives_credentials(self):
        browser = FakeBrowser(FakePage("https://other.example/login"))
        result = await IClassLogin(browser).login("fixture-user", "fixture-pass")
        self.assertEqual(result.status, LoginStatus.INDETERMINATE)
        self.assertFalse(any(call[0] == "fill" for call in browser.page.calls))
        self.assertTrue(browser.contexts[0].closed)

    async def test_probe_error_is_sanitized_and_context_closed(self):
        async def probe(page):
            raise RuntimeError("fixture-private-value")

        browser = FakeBrowser()
        result = await IClassLogin(browser, probe=probe).login("user", "pass")
        self.assertEqual(result.status, LoginStatus.UNAVAILABLE)
        self.assertNotIn("fixture-private-value", repr(result))
        self.assertTrue(browser.contexts[0].closed)

    async def test_timeout_and_capacity(self):
        entered = asyncio.Event()

        async def probe(page):
            entered.set()
            await asyncio.Event().wait()

        browser = FakeBrowser()
        service = IClassLogin(browser, probe=probe, max_concurrent=1, timeout_seconds=.1)
        pending = asyncio.create_task(service.login("user", "pass"))
        await entered.wait()
        busy = await service.login("user2", "pass2")
        self.assertEqual(busy.status, LoginStatus.BUSY)
        self.assertEqual((await pending).status, LoginStatus.UNAVAILABLE)
        self.assertTrue(browser.contexts[0].closed)

    async def test_cancellation_closes_context(self):
        entered = asyncio.Event()

        async def probe(page):
            entered.set()
            await asyncio.Event().wait()

        browser = FakeBrowser()
        pending = asyncio.create_task(
            IClassLogin(browser, probe=probe).login("user", "pass")
        )
        await entered.wait()
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertTrue(browser.contexts[0].closed)

    async def test_invalid_input_does_not_open_browser(self):
        browser = FakeBrowser()
        result = await IClassLogin(browser).login("", "pass")
        self.assertEqual(result.status, LoginStatus.INVALID_INPUT)
        self.assertFalse(browser.contexts)

    async def test_changed_form_is_rejected_before_input(self):
        class ChangedFormPage(FakePage):
            async def evaluate(self, expression):
                return False

        browser = FakeBrowser(ChangedFormPage())
        result = await IClassLogin(browser).login("user", "pass")
        self.assertEqual(result.status, LoginStatus.INDETERMINATE)
        self.assertFalse(any(call[0] == "fill" for call in browser.page.calls))
        self.assertTrue(browser.contexts[0].closed)


if __name__ == "__main__":
    unittest.main()
