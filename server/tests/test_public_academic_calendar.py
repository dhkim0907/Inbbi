"""공식 공개 월간 학사일정의 파싱·캐시·조회 계약."""

import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

from server.inbbi_server.public_academic_calendar import (
    SOURCE_URL,
    AcademicCalendarCache,
    add_academic_calendar_routes,
    fetch_academic_calendar,
    parse_academic_calendar,
)


def _html(period="2026년 12월", rows=()):
    body = "".join(
        f"<tbody><tr><td>{date}</td><td>{title}</td></tr></tbody>"
        for date, title in rows
    )
    return (
        f'<span id="PERIOD_TITLE">{period}</span>'
        '<table><tr><td>제외할 외부 데이터</td></tr></table>'
        '<div id="table"><table><thead><tr><th>기간</th><th>내용</th></tr></thead>'
        f"{body}</table></div>"
    )


class AcademicCalendarParserTests(unittest.TestCase):
    def test_collects_only_calendar_rows_and_resolves_year_boundary(self):
        result = parse_academic_calendar(_html(rows=(
            ("12.21.(월)~01.13.(수)", "겨울 일정"),
            ("12.07.(월)", "하루 일정"),
            ("12.07.(월)", "하루 일정"),
        )))
        self.assertEqual(result["month"], "2026-12")
        self.assertEqual(
            [(item["title"], item["startDate"], item["endDate"]) for item in result["items"]],
            [("하루 일정", "2026-12-07", "2026-12-07"),
             ("겨울 일정", "2026-12-21", "2027-01-13")],
        )

    def test_schedule_can_start_in_previous_year(self):
        result = parse_academic_calendar(_html(
            period="2027년 1월", rows=(("12.21.(월)~01.13.(수)", "겨울 일정"),),
        ))
        self.assertEqual(result["items"][0]["startDate"], "2026-12-21")
        self.assertEqual(result["items"][0]["endDate"], "2027-01-13")

    def test_missing_period_and_inconsistent_or_invalid_dates_are_rejected(self):
        for html in (
            _html(period="12월", rows=(("12.07.", "일정"),)),
            _html(rows=(("12.07.(화)", "다른 요일"),)),
            _html(rows=(("12.32.", "없는 날짜"),)),
            _html(rows=(("11.05. ~ 11.07.", "표시 월 밖의 일정"),)),
            _html().replace("<th>기간</th>", "<th>다른 표</th>"),
        ):
            with self.subTest(html=html), self.assertRaises(ValueError):
                parse_academic_calendar(html)

    def test_empty_recognized_table_is_distinct_from_unknown_markup(self):
        self.assertEqual(parse_academic_calendar(_html())["items"], [])
        with self.assertRaises(ValueError):
            parse_academic_calendar("<html><p>일정 안내</p></html>")


class AcademicCalendarServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_stale_on_error_and_discard_after_expiration(self):
        now = 0
        attempts = 0

        async def fetch():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return parse_academic_calendar(_html(rows=(("12.07.", "하루 일정"),)))
            raise httpx.ConnectError("공개 소스 테스트 연결 오류")

        service = AcademicCalendarCache(fetch=fetch, clock=lambda: now)
        initial = await service.get()
        self.assertEqual(initial["status"], "ready")
        self.assertEqual(await service.get(), initial)
        self.assertEqual(attempts, 1)
        now = 301
        self.assertEqual(await service.get(), {**initial, "status": "stale"})
        self.assertEqual((await service.get())["status"], "stale")
        self.assertEqual(attempts, 2)
        now = 86_400
        self.assertEqual(await service.get(), {
            "status": "unavailable", "month": None, "fetchedAt": None,
            "sourceUrl": SOURCE_URL, "items": [],
        })

    async def test_fetch_uses_fixed_https_source_and_rejects_redirect_or_large_html(self):
        client_factory = httpx.AsyncClient
        for response in (
            httpx.Response(302, headers={"Location": "https://example.com/"}),
            httpx.Response(200, headers={"Content-Type": "text/html"}, content=b"x" * (512 * 1024 + 1)),
            httpx.Response(200, headers={"Content-Type": "application/json"}, content=b"{}"),
        ):
            with self.subTest(status=response.status_code):
                def handle(request):
                    self.assertEqual(str(request.url), SOURCE_URL)
                    self.assertEqual(request.method, "GET")
                    return response

                transport = httpx.MockTransport(handle)

                def client(**kwargs):
                    self.assertFalse(kwargs["follow_redirects"])
                    return client_factory(transport=transport, **kwargs)

                with patch("server.inbbi_server.public_academic_calendar.httpx.AsyncClient", client):
                    with self.assertRaises((httpx.HTTPStatusError, ValueError)):
                        await fetch_academic_calendar()


class AcademicCalendarApiTests(unittest.TestCase):
    def test_public_route_supplies_a_calendar_month_without_session(self):
        async def fetch():
            return parse_academic_calendar(_html(rows=(("12.07.", "하루 일정"),)))

        app = FastAPI()
        add_academic_calendar_routes(app, cache=AcademicCalendarCache(fetch=fetch))
        with TestClient(app) as client:
            response = client.get("/api/v1/academic-calendar")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ready")
        self.assertEqual(body["month"], "2026-12")
        self.assertEqual(body["sourceUrl"], SOURCE_URL)
        self.assertTrue(body["fetchedAt"].endswith("Z"))
        self.assertEqual(len(body["items"]), 1)
